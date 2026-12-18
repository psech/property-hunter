"""The Agency (theagency.com.au) moved to WordPress in December 2026. Its search API filters by suburb,
not by office, so this asks for the buyer's suburbs: every The Agency listing there, whichever office has
it. The old per-office page (`?office=250`) now shows the national list.

`/wp-json/the-agency/v1/listings/search` takes `locations` as up to 10 comma-separated slugs
("gymea-bay-nsw") and pages of at most 60. A slug the site doesn't know is dropped silently, and if none
are known the filter goes and every listing in Australia comes back: so any hit outside the asked-for
suburbs fails the source instead of being reported. `price_search` holds the agency's figure even when
the advertised price is "Contact Agent", so it becomes `feed_price`. Coordinates come with each listing.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

from hunter.config import Source
from hunter.extract import Extractor
from hunter.models import Listing, ListingKind, PropertyType
from hunter.parsing import parse_kind, parse_price, parse_property_type
from hunter.sources.web import Fetcher, FetchError

SEARCH = "https://theagency.com.au/wp-json/the-agency/v1/listings/search"
PAGE = 60  # the API's maximum
MAX_LOCATIONS = 10  # the API's maximum per search
MAX_PAGES = 10
# Rural types: parse_property_type would read "AcreageSemi-rural" as a semi (duplex).
OTHER_TYPES = re.compile(r"acreage|rural|lifestyle|farm", re.I)


def slug(suburb: str, state: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", f"{suburb} {state}".lower()).strip("-")


def collect(source: Source, fetcher: Fetcher, extractor: Extractor) -> list[Listing]:
    if not source.buyer_suburbs:
        raise FetchError("no suburbs to search: The Agency's API is searched by suburb")
    state = source.options.get("state", "nsw")
    wanted = {suburb.lower() for suburb in source.buyer_suburbs}
    hits: dict[str, dict[str, Any]] = {}
    suburbs = sorted(source.buyer_suburbs)
    for i in range(0, len(suburbs), MAX_LOCATIONS):
        locations = ",".join(slug(s, state) for s in suburbs[i : i + MAX_LOCATIONS])
        for hit in _search(fetcher, locations):
            if (hit.get("suburb_or_town") or "").lower() not in wanted:
                raise FetchError(f"search ignored the suburb filter ({locations}): got {hit.get('display_address')!r}")
            hits[str(hit["id"])] = hit
    return [_listing(hit, source) for hit in hits.values() if hit.get("state") == "for_sale"]


def _search(fetcher: Fetcher, locations: str) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        data = fetcher.get_json(SEARCH, params={
            "mode": "for_sale", "locations": locations, "include_under_offer": 1,
            "sort": "newest", "per_page": PAGE, "page": page,
        })
        if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
            raise FetchError(f"unexpected search response: {str(data)[:200]}")
        if data.get("degraded"):  # partial results would mark the rest as gone
            raise FetchError("The Agency's search is degraded")
        hits += data["hits"]
        if page >= math.ceil((data.get("total") or 0) / PAGE):
            return hits
    raise FetchError(f"more than {MAX_PAGES * PAGE} listings for {locations}")


def _street(hit: dict[str, Any]) -> str | None:
    if hit.get("hide_address"):
        return None
    # "8 / 110 Marine Parade, Cottesloe WA 6011": the street address is the part before the suburb.
    street = (hit.get("display_address") or "").split(",")[0]
    street = re.sub(r"\s*/\s*", "/", " ".join(street.split()))
    return street if re.match(r"\d", street) else None


def _auction_text(hit: dict[str, Any], shown: str) -> str:
    when = ""
    if ts := hit.get("auction_date"):
        day = datetime.fromtimestamp(ts, timezone.utc)  # a date, sent as midnight UTC; the time is separate
        when = f" {day.day} {day:%B}"
        if (time := hit.get("auction_time")) and time != "00:00:00":
            hour, minute = (int(part) for part in time.split(":")[:2])
            when += f" at {hour % 12 or 12}:{minute:02d}{'am' if hour < 12 else 'pm'}"
    return f"Auction{when} {shown}".strip()


def _number(value: Any) -> float | None:
    try:
        return float(value) or None  # 0 means not given
    except (TypeError, ValueError):
        return None


def _listing(hit: dict[str, Any], source: Source) -> Listing:
    shown = " ".join((hit.get("price_display") or "").split())
    price_text = _auction_text(hit, shown) if hit.get("sale_method") == "auction" and "auction" not in shown.lower() else shown
    price = parse_price(price_text or None)
    # The price label can say more than `state` (always "for_sale" here): "COMING SOON", "UNDER OFFER | By ...".
    kind = ListingKind.UNDER_OFFER if hit.get("under_contract") else parse_kind(shown) or ListingKind.FOR_SALE
    type_text = hit.get("property_type")
    property_type = PropertyType.OTHER if type_text and OTHER_TYPES.search(type_text) else parse_property_type(type_text)
    feed = _number(hit.get("price_search"))
    beds, baths, cars = (_number(hit.get(k)) for k in ("bedrooms", "bathrooms", "total_car_accom"))
    return Listing(
        source=source.name,
        ref=str(hit["id"]),
        agency=source.agency,
        url=f"https://theagency.com.au/property/{hit['slug']}/" if hit.get("slug") else None,
        title=(hit.get("headline") or "").strip() or None,
        address=_street(hit),
        suburb=hit.get("suburb_or_town") or None,
        postcode=hit.get("postcode") or None,
        property_type=property_type,
        kind=kind,
        beds=int(beds) if beds else None,
        baths=int(baths) if baths else None,
        cars=int(cars) if cars else None,
        land_m2=_number(hit.get("landarea_m2")),
        price=price,
        feed_price=int(feed) if feed and not price.is_known else None,
        lat=_number(hit.get("latitude")),
        lng=_number(hit.get("longitude")),
        photo_url=hit.get("primary_image") or None,
    )
