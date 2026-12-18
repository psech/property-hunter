"""Eagle Software sites (McDonald Partners since December 2026) list every residential sale on /buy as
cards carrying the address, suburb, status, price text, land area and rooms. No coordinates, so these
are geocoded.

Neither the cards nor the detail pages give the property type, but /buy filters by it
(`?property_type=House`), so the types are learned by asking per type, most common first, until every
listing is placed. A type the site doesn't know returns no cards rather than all of them.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode, urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode

from hunter.config import Source
from hunter.extract import Extractor
from hunter.models import Listing, ListingKind, PropertyType
from hunter.parsing import parse_area_m2, parse_kind, parse_price
from hunter.sources.web import Fetcher, FetchError, save_debug

# The /buy search form's residential types, most common first, with what each one means here.
TYPES = {
    "House": PropertyType.HOUSE, "Villa": PropertyType.VILLA, "Townhouse": PropertyType.TOWNHOUSE,
    "Unit": PropertyType.UNIT, "Apartment": PropertyType.UNIT, "Duplex": PropertyType.DUPLEX,
    "Semi-detached": PropertyType.DUPLEX, "Terrace": PropertyType.TOWNHOUSE, "Flat": PropertyType.UNIT,
    "Studio": PropertyType.UNIT, "Serviced Apartment": PropertyType.UNIT, "Block Of Units": PropertyType.OTHER,
    "Retirement Living": PropertyType.OTHER, "Acreage/Semi-Rural": PropertyType.OTHER, "Warehouse": PropertyType.OTHER,
}
ID = re.compile(r"property_id=(\d+)")


def collect(source: Source, fetcher: Fetcher, extractor: Extractor) -> list[Listing]:
    base = source.list_urls[0].rstrip("/")
    url = f"{base}/buy"
    html = fetcher.get(url, source.fetch)
    cards = HTMLParser(html).css("div.card")
    if not cards:
        save_debug(url, html)
        raise FetchError(f"no property cards on {url}")
    listings = [_listing(card, source, base) for card in cards]

    unplaced = {listing.ref for listing in listings}
    types: dict[str, PropertyType] = {}
    for name, property_type in TYPES.items():
        if not unplaced:
            break
        page = fetcher.get(f"{url}?{urlencode({'property_type': name})}", source.fetch)
        for ref in set(ID.findall(page)) & unplaced:
            types[ref] = property_type
            unplaced.discard(ref)
    for listing in listings:
        listing.property_type = types.get(listing.ref)
    return listings


def _text(node: LexborNode | None) -> str | None:
    if node is None:
        return None
    return " ".join(node.text().replace("\xa0", " ").split()) or None


def _count(card_html: str, icon: str) -> int | None:
    match = re.search(rf"flaticon-{icon}[^>]*></i>\s*(\d+)", card_html)
    return int(match.group(1)) if match else None


def _listing(card: LexborNode, source: Source, base: str) -> Listing:
    card_html = card.html or ""
    title = card.css_first(".title a")
    href = title.attributes.get("href") if title else None
    ref = ID.search(href or "")
    address = _text(title)
    suburb = _text(card.css_first(".content-wrap .meta-list"))
    status, price_text = _text(card.css_first(".status")), _text(card.css_first(".price"))
    area = re.search(r"flaticon-display6[^>]*></i>\s*([\d.,]+\s*sqm)", card_html)
    photo = re.search(r"background-image:\s*url\(([^)]+)\)", card_html)
    return Listing(
        source=source.name,
        ref=ref.group(1) if ref else None,
        agency=source.agency,
        url=urljoin(base + "/", href) if href else None,
        address=re.sub(r"\s*/\s*", "/", address) if address else None,  # "1 / 25-27 First Avenue"
        suburb=suburb.title() if suburb else None,
        kind=parse_kind(status, price_text) or ListingKind.FOR_SALE,
        beds=_count(card_html, "person1"),
        baths=_count(card_html, "shower5"),
        cars=_count(card_html, "car95"),
        land_m2=parse_area_m2(area.group(1)) if area else None,
        price=parse_price(price_text),
        photo_url=photo.group(1).strip("'\"") if photo else None,
    )
