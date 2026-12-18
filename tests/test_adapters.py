import collections
import json
from pathlib import Path

import pytest

from hunter.adapters import agentpoint, boxdice, eagle, epl, eview, highland, houzez, pulse, pushcreative, raywhite, rex, sanders, theagency
from hunter.config import Source
from hunter.models import ListingKind, PriceKind, PropertyType
from hunter.sources.web import FetchError

FIXTURES = Path(__file__).parent / "fixtures"


class FakeFetcher:
    def __init__(self, responses):
        self.responses = responses
        self.urls = []

    def get_json(self, url, params=None, headers=None):
        self.urls.append((url, params))
        self.headers = headers
        return self.responses.pop(0)

    def get(self, url, method="httpx"):
        self.urls.append((url, None))
        return self.responses.pop(0)


def test_raywhite():
    data = json.loads((FIXTURES / "raywhite_api.json").read_text())
    fetcher = FakeFetcher([data["current"]])
    source = Source(name="rw", agency="Ray White", adapter="raywhite",
                    list_urls=["https://raywhitesutherlandshire.com.au"], options={"organisation_ids": [1, 2]})
    listings = raywhite.collect(source, fetcher, None)

    assert "organisationId:!(1,2)" in fetcher.urls[0][0] and "statusCode:CUR" in fetcher.urls[0][0]
    unit, contact = listings
    assert len(fetcher.urls) == 1  # status OFF is no longer queried: the proxy refuses it
    assert unit.address == "2/26-30 Harrow Road" and unit.suburb == "Sylvania"
    assert unit.property_type == PropertyType.UNIT and unit.price.kind == PriceKind.GUIDE
    assert unit.feed_price is None  # advertised price wins
    assert (unit.lat, unit.lng, unit.land_m2) == (-34.01, 151.1, None)
    assert unit.url == "https://raywhitesutherlandshire.com.au/L1"

    assert contact.kind == ListingKind.UNDER_OFFER
    assert contact.price.kind == PriceKind.CONTACT_AGENT and contact.feed_price == 1_600_000
    assert contact.land_m2 == 556


def test_raywhite_sold_price_text():
    source = Source(name="rw", agency="Ray White", adapter="raywhite", list_urls=["https://raywhitesutherlandshire.com.au"])
    base = source.list_urls[0]

    def kind(display_price):
        value = {"id": 1, "statusCode": "CUR", "displayPrice": display_price}
        return raywhite._listing(value, source, base).kind

    assert kind("Sold | Contact Agent") == ListingKind.SOLD  # the feed still says Current
    assert kind("Auction | Unless Sold Prior") == ListingKind.FOR_SALE
    assert kind("For Sale | Contact Agent") == ListingKind.FOR_SALE


def test_pulse():
    data = json.loads((FIXTURES / "pulse_api.json").read_text())
    withdrawn_data = json.loads((FIXTURES / "pulse_offmarket.json").read_text())
    fetcher = FakeFetcher([data, withdrawn_data])
    source = Source(name="pulse", agency="Pulse", adapter="pulse", list_urls=["https://www.pulseproperty.com.au"])
    public, hidden, coming, withdrawn = pulse.collect(source, fetcher, None)

    assert public.address == "4/85-87 Jannali Avenue" and public.suburb == "Jannali"
    assert public.kind == ListingKind.FOR_SALE and public.price.min == 1_050_000
    assert public.property_type == PropertyType.VILLA and public.lat == -34.021774291992

    assert hidden.kind == ListingKind.OFF_MARKET and hidden.address is None
    assert hidden.suburb == "Gymea Bay"  # from the slug
    assert hidden.url == "https://www.pulseproperty.com.au/property/house-nsw-gymea-bay-1p11468/"
    assert hidden.property_type == PropertyType.HOUSE

    assert coming.kind == ListingKind.COMING_SOON and coming.property_type == PropertyType.DUPLEX

    # Pulse's "offmarket" status: taken off the market unsold, address usually kept
    assert [params["status"] for _, params in fetcher.urls] == ["current", "offmarket"]
    assert withdrawn.kind == ListingKind.WITHDRAWN and withdrawn.address == "3 Kendall Place"
    assert withdrawn.price.min == 1_800_000


def test_eview():
    data = json.loads((FIXTURES / "eview_api.json").read_text())
    fetcher = FakeFetcher([data["current"], data["offmarket"], data["comingsoon"]])
    source = Source(name="fw", agency="Fox & Wood", adapter="eview",
                    list_urls=["https://foxandwood.com.au"], options={"office_id": 1496})
    house, unit, coming = eview.collect(source, fetcher, None)

    assert [params["status"] for _, params in fetcher.urls] == ["current", "offmarket", "comingsoon"]
    assert fetcher.headers == {"PageFrom": "archive"}  # without it, every eview office in Australia
    # the Airport West listing belongs to another office and is dropped

    assert house.address == "36 Freya Street" and house.suburb == "Kareela" and house.postcode == "2232"
    assert house.property_type == PropertyType.HOUSE and house.kind == ListingKind.FOR_SALE
    assert house.price.kind == PriceKind.GUIDE and house.price.min == 1_500_000
    assert (house.beds, house.baths, house.cars, house.land_m2) == (4, 2, 2, 556)
    assert (house.lat, house.lng) == (-34.0155034, 151.0826795)
    assert house.ref == "L42843920" and house.url.startswith("https://foxandwood.com.au/property/")

    assert unit.kind == ListingKind.UNDER_OFFER and unit.property_type == PropertyType.UNIT
    assert unit.land_m2 is None  # reported as 0

    assert coming.kind == ListingKind.COMING_SOON and coming.address is None and coming.suburb == "Gymea Bay"
    assert coming.lat is None and coming.price.kind == PriceKind.CONTACT_AGENT


def test_pushcreative():
    fetcher = FakeFetcher([(FIXTURES / "pushcreative_list.html").read_text()])
    source = Source(name="ta", agency="The Agency", adapter="pushcreative",
                    list_urls=["https://theagency.com.au/properties-for-sale?office=250"])
    villa, duplex, sold, apartment, under_offer = pushcreative.collect(source, fetcher, None)

    assert villa.address == "3/93 Gannons Road" and villa.suburb == "Caringbah South"
    assert villa.property_type == PropertyType.VILLA and villa.kind == ListingKind.FOR_SALE
    assert (villa.beds, villa.baths, villa.cars) == (2, 1, 1) and villa.ref == "89659"
    assert villa.price.kind == PriceKind.AUCTION  # "Forthcoming Auction | Contact Agent"
    assert villa.url == "https://theagency.com.au/property-villa-nsw-caringbah-south-89659"
    assert villa.photo_url.startswith("https://theagency.edge.pushcreative.com.au/")

    assert duplex.property_type == PropertyType.DUPLEX
    assert duplex.price.kind == PriceKind.AUCTION and "14th November" in duplex.price.text

    assert sold.kind == ListingKind.SOLD and sold.land_m2 == 470

    assert apartment.property_type == PropertyType.UNIT
    assert (apartment.price.min, apartment.price.max) == (850_000, 880_000)

    # Century 21: the banner says Under Offer while the price slot says "SOLD BY STEWART & JOEL"
    assert under_offer.kind == ListingKind.UNDER_OFFER and under_offer.land_m2 == 790.1


class SiteFetcher:
    """Serves pages by URL and records the order they were asked for."""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def get(self, url, method="httpx"):
        self.urls.append(url)
        return self.pages[url]


def test_highland():
    omaru, port_hacking, premier, kingsway = [
        card + "</article>" for card in (FIXTURES / "highland_cards.html").read_text().split("</article>")[:4]
    ]

    def page(*cards, next_href=None):
        link = f'<a href="{next_href}" class=next>Next</a>' if next_href else ""
        return f"<html><body>{len(cards)} Properties Found{''.join(cards)}{link}</body></html>"

    base = "https://www.highlandproperty.com.au/buying/?offices=83"
    detail = "https://www.highlandproperty.com.au/property/{}/"
    pages = {f"{base}&category={c}": page() for c in (5, 7, 19, 1)}
    pages |= {
        f"{base}&category=2": page(omaru, next_href="?offices=83&category=2&page=2"),
        "https://www.highlandproperty.com.au/buying/?offices=83&category=2&page=2": page(port_hacking),
        f"{base}&category=3": page(premier),
        base: page(omaru, port_hacking, premier, kingsway),
        detail.format("1987428/12-omaru-avenue-miranda-nsw-2228"): "<h2 class=listing-price> Auction, Unless sold prior </h2>",
        detail.format("1954393/6289-port-hacking-road-miranda-nsw-2228"):
            "<h2 class=listing-price>For Sale - $1,150,000 - $1,200,000</h2>",
        detail.format("1992662/3415-premier-street-gymea-nsw-2227"): "<h2 class=listing-price>For Sale</h2>",
    }
    fetcher = SiteFetcher(pages)
    source = Source(name="highland", agency="Highland", adapter="highland", list_urls=[base],
                    buyer_suburbs=["Miranda", "Gymea"])
    house, second_house, unit, site = highland.collect(source, fetcher, None)

    assert house.address == "12 Omaru Avenue" and house.suburb == "Miranda" and house.ref == "1987428"
    assert house.property_type == PropertyType.HOUSE and (house.beds, house.baths, house.cars) == (3, 2, 1)
    assert house.price.kind == PriceKind.AUCTION and house.kind == ListingKind.FOR_SALE
    assert house.lat and house.lng and house.photo_url.startswith("https://images.listonce.com.au/")

    assert second_house.property_type == PropertyType.HOUSE  # from page 2 of the house category
    assert (second_house.price.min, second_house.price.max) == (1_150_000, 1_200_000)

    assert unit.property_type == PropertyType.UNIT and unit.kind == ListingKind.OFF_MARKET  # the banner
    assert unit.price.kind == PriceKind.UNKNOWN and unit.price.text == "For Sale"

    # in no category and outside the buyer's suburbs: listed, but its detail page isn't fetched
    assert site.property_type is None and site.beds is None and site.price.kind == PriceKind.UNKNOWN
    assert not any("kingsway" in url for url in fetcher.urls)


def test_boxdice(monkeypatch):
    monkeypatch.setattr(boxdice, "PAGE_SIZE", 2)  # the site's batches are 15 cards
    house, under_offer, unit, shop = (
        card + "</div>" for card in (FIXTURES / "boxdice_cards.html").read_text().split("\n</div>\n")[:4]
    )

    def separator(label, value):
        return f'<div class="listing-property-separator"><strong>{label}</strong><br>{value}</div>'

    base = "https://oneagency.com.au"
    detail = base + "/listing?listing_id={}"
    pages = {
        f"{base}/listings?type=Buy&office_id=117": f"<html><body>21 properties{house}{under_offer}</body></html>",
        f"{base}/ajax-listings?offset_val=2&type=Buy&office_id=117": unit + shop,
        f"{base}/ajax-listings?offset_val=4&type=Buy&office_id=117": "\n  \n",  # nothing more
        detail.format("27214530"): (FIXTURES / "boxdice_detail.html").read_text(),
        detail.format("27423922"): separator("Property Type", "Residential") + separator("Property Category", "Apartment"),
        detail.format("19557823"): separator("Property Type", "Commercial") + separator("Property Category", "Offices"),
    }
    fetcher = SiteFetcher(pages)
    source = Source(name="oa", agency="One Agency The Shire", adapter="boxdice",
                    list_urls=[f"{base}/listings?type=Buy&office_id=117"], buyer_suburbs=["Sutherland", "Miranda"])
    listings = boxdice.collect(source, fetcher, None)
    assert [listing.ref for listing in listings] == ["27214530", "27565409", "27423922", "19557823"]
    house, under_offer, unit, shop = listings

    assert house.address == "50 Leonay Street" and house.suburb == "Sutherland"
    assert house.url == detail.format("27214530") and house.photo_url.startswith("https://assets.boxdice.com.au/")
    assert (house.beds, house.baths, house.cars) == (5, 3, 4)
    assert house.price.kind == PriceKind.ASKING and house.price.value == 1_900_000  # "FOR SALE - $1,900,000"
    assert house.property_type == PropertyType.HOUSE and house.land_m2 == 769
    assert (house.lat, house.lng) == (-34.02603375, 151.05133216)

    # Menai is outside the buyer's suburbs: card only, no detail page
    assert under_offer.kind == ListingKind.UNDER_OFFER  # the badge; the price says "AUCTION UNLESS SOLD PRIOR"
    assert under_offer.price.kind == PriceKind.AUCTION and under_offer.property_type is None
    assert detail.format("27565409") not in fetcher.urls

    assert unit.kind == ListingKind.FOR_SALE and unit.property_type == PropertyType.UNIT
    assert unit.price.kind == PriceKind.GUIDE and unit.price.min == 780_000  # "AUCTION - GUIDE $780,000"
    assert shop.property_type == PropertyType.OTHER and shop.beds is None


def test_rex(monkeypatch):
    monkeypatch.setattr(rex, "PAGE_SIZE", 1)  # the site's pages hold 12 cards
    house, off_market, apartment, land, vanity = (FIXTURES / "rex_cards.html").read_text().split("<!-- card -->")

    def page(*cards):
        return f'<html><body><input type="hidden" name="sortby">{"".join(cards)}</body></html>'

    base = "https://koreproperty.com.au/listings/?saleOrRental=Sale&status=available_under_contract&sortby=dateListed"
    pages = {f"{base}&category={category}&page=1": page() for category in rex.CATEGORIES}
    pages |= {
        f"{base}&category=House&page=1": page(house),
        f"{base}&category=House&page=2": page(off_market),
        f"{base}&category=House&page=3": page(),
        f"{base}&category=Apartment&page=1": page(apartment),
        f"{base}&category=Apartment&page=2": page(),
        f"{base}&page=1": page(off_market),
        f"{base}&page=2": page(vanity),  # a duplicate of an off-market listing under /listings/private
        f"{base}&page=3": page(land),
        f"{base}&page=4": page(),
    }
    fetcher = SiteFetcher(pages)
    source = Source(name="kore", agency="KORE", adapter="rex", list_urls=[base])
    house, off_market, apartment, land = rex.collect(source, fetcher, None)

    assert house.address == "56 Dumbarton Place" and house.suburb == "Engadine" and house.postcode == "2233"
    assert house.url == "https://koreproperty.com.au/listings/residential_sale-10P8665-engadine"
    assert house.ref == "10P8665" and house.property_type == PropertyType.HOUSE
    assert (house.beds, house.baths, house.cars, house.land_m2) == (4, 2, 1, None)  # only land cards show area
    assert house.price.kind == PriceKind.RANGE and house.price.min == 1_450_000
    assert house.kind == ListingKind.FOR_SALE and house.photo_url.startswith("https://au-crm.cdns.rexsoftware.com/")

    assert off_market.address == "12 Abbott Road" and off_market.property_type == PropertyType.HOUSE  # from page 2
    assert off_market.kind == ListingKind.OFF_MARKET  # "Off Market Opportunity"

    assert apartment.address == "12/43-49 Railway Parade" and apartment.property_type == PropertyType.UNIT

    # land has no category of its own: the link says land_sale
    assert land.property_type == PropertyType.LAND and land.address == "Lot 3008/5 Solstice Road"
    assert land.land_m2 == 354 and land.beds is None and land.price.value == 789_000


def test_epl():
    posts = json.loads((FIXTURES / "epl_properties.json").read_text())
    fetcher = FakeFetcher([posts])
    source = Source(name="rd", agency="Rosalie Douglas", adapter="epl", list_urls=["https://rosaliedouglasrealestate.com.au/"])
    listings = {listing.ref: listing for listing in epl.collect(source, fetcher, None)}

    assert fetcher.urls[0][0] == "https://rosaliedouglasrealestate.com.au/wp-json/wp/v2/property"
    assert fetcher.urls[0][1]["per_page"] == 100 and fetcher.urls[0][1]["page"] == 1
    assert set(listings) == {"1971", "1836", "933", "1674"}  # the sold one is skipped

    house = listings["1971"]
    assert (house.address, house.suburb, house.postcode) == ("12 Stephen Road", "Engadine", "2233")
    assert house.kind == ListingKind.FOR_SALE and house.property_type == PropertyType.HOUSE
    assert house.price.kind == PriceKind.RANGE and house.feed_price is None
    assert (house.beds, house.baths, house.cars, house.land_m2) == (3, 2, 2, 569.1)
    assert house.url.endswith("/property/spacious-family-living-with-private-courtyard-workshop-and-bushland-appeal/")
    assert house.photo_url.startswith("https://rosaliedouglasrealestate.com.au/wp-content/uploads/")

    hidden = listings["1836"]  # address and price withheld on the site; "DEPOSIT TAKEN" in the description
    assert hidden.address is None and hidden.suburb == "Airds"
    assert hidden.kind == ListingKind.UNDER_OFFER
    assert not hidden.price.is_known and hidden.feed_price == 960_000

    assert listings["933"].kind == ListingKind.WITHDRAWN
    unit = listings["1674"]
    assert unit.address == "2/6-8 Moani Avenue" and unit.property_type == PropertyType.UNIT
    assert unit.feed_price is None and unit.land_m2 is None


def test_epl_off_market_price_text():
    post = json.loads((FIXTURES / "epl_properties.json").read_text())[0]  # a current listing
    post["meta"]["property_price_view"] = "OFF MARKET"  # how McDonald Partners files them
    source = Source(name="mp", agency="McDonald Partners", adapter="epl", list_urls=["https://www.mcdonaldpartners.com.au"])
    listing = epl.collect(source, FakeFetcher([[post]]), None)[0]
    assert listing.kind == ListingKind.OFF_MARKET and not listing.price.is_known


def test_sanders():
    cards = (FIXTURES / "sanders_cards.html").read_text()
    detail = (FIXTURES / "sanders_detail.html").read_text()
    fetcher = FakeFetcher([cards, "<html><body>no results</body></html>", detail])
    source = Source(name="sanders", agency="Sanders", adapter="sanders",
                    list_urls=["https://www.sanders.com.au/search/buy/-/-/-/0/0?pg=1&sort=&agent="])
    source.buyer_suburbs = ["Kirrawee"]
    listings = {listing.ref: listing for listing in sanders.collect(source, fetcher, None)}

    assert [url for url, _ in fetcher.urls] == [
        "https://www.sanders.com.au/search/buy/-/-/-/0/0?pg=1&sort=&agent=",
        "https://www.sanders.com.au/search/buy/-/-/-/0/0?pg=2&sort=&agent=",
        "https://www.sanders.com.au/1P9307/",  # details only for the buyer's suburbs
    ]
    assert set(listings) == {"1P11236", "1P9307", "1P10223"}

    unit = listings["1P11236"]
    assert (unit.address, unit.suburb) == ("29/20-26 Leonay Street", "Sutherland")
    assert unit.price.kind == PriceKind.ASKING and unit.kind == ListingKind.FOR_SALE
    assert (unit.beds, unit.baths, unit.cars) == (3, 2, 2)
    assert unit.property_type is None and unit.lat is None  # no detail page fetched
    assert unit.photo_url.startswith("https://www.sanders.com.au/app/uploads/external/")

    house = listings["1P9307"]
    assert house.url == "https://www.sanders.com.au/1P9307/"
    assert house.property_type == PropertyType.HOUSE and house.land_m2 == 1018
    assert (house.postcode, house.lat, house.lng) == ("2232", -34.022171020508, 151.07418823242)
    assert house.price.kind == PriceKind.GUIDE and "1200x630" in house.photo_url

    assert listings["1P10223"].kind == ListingKind.UNDER_OFFER  # "Under Contract" in the price text


def test_sanders_no_cards(monkeypatch):
    monkeypatch.setattr(sanders, "save_debug", lambda url, html: None)
    fetcher = FakeFetcher(["<html><body>Just a moment...</body></html>"])  # e.g. a Cloudflare challenge
    source = Source(name="sanders", agency="Sanders", adapter="sanders",
                    list_urls=["https://www.sanders.com.au/search/buy/-/-/-/0/0?pg=1&sort=&agent="])
    with pytest.raises(FetchError):
        sanders.collect(source, fetcher, None)


def test_houzez():
    statuses = json.loads((FIXTURES / "houzez_status.json").read_text())
    posts = json.loads((FIXTURES / "houzez_properties.json").read_text())
    detail = (FIXTURES / "houzez_detail.html").read_text()
    fetcher = FakeFetcher([statuses, posts, detail])
    source = Source(name="watkins", agency="Watkins", adapter="houzez", list_urls=["https://watkinsrealestate.com.au"])
    source.buyer_suburbs = ["Sutherland"]
    listings = {listing.ref: listing for listing in houzez.collect(source, fetcher, None)}

    assert fetcher.urls[0][0] == "https://watkinsrealestate.com.au/wp-json/wp/v2/status"
    assert fetcher.urls[1][1]["status"] == "24"  # "For Sale", looked up by name
    assert fetcher.urls[2][0] == "https://watkinsrealestate.com.au/property/villa-style-apartment-with-expansive-outdoor-living/"
    assert len(fetcher.urls) == 3  # no detail page for the Cronulla listing

    unit = listings["179161"]
    assert (unit.address, unit.suburb, unit.postcode) == ("201/674 Old Princes Hwy", "Sutherland", "2232")
    assert unit.property_type == PropertyType.UNIT and unit.kind == ListingKind.FOR_SALE
    assert unit.price.kind == PriceKind.RANGE and (unit.price.low, unit.price.high) == (800_000, 850_000)
    assert (unit.beds, unit.baths, unit.cars) == (2, 1, 1)
    assert unit.photo_url.startswith("https://i0.wp.com/watkinsrealestate.com.au/")

    house = listings["1"]
    assert house.kind == ListingKind.UNDER_OFFER  # "UNDER OFFER/CONTRACT" label, despite "Auction"
    assert house.suburb == "Cronulla" and house.property_type == PropertyType.HOUSE and house.address is None


def test_agentpoint(monkeypatch):
    monkeypatch.setattr(agentpoint, "PAGE_SIZE", 3)  # the sites' pages hold 18 cards
    cards = (FIXTURES / "agentpoint_cards.html").read_text()
    detail = (FIXTURES / "agentpoint_detail.html").read_text()
    fetcher = FakeFetcher([cards, cards, detail])  # page 2 repeats page 1, as JRE does past the end
    source = Source(name="harwood", agency="Harwood", adapter="agentpoint",
                    list_urls=["https://www.harwoodproperty.com.au/buy/properties-for-sale"])
    source.buyer_suburbs = ["Gymea Bay"]
    listings = {listing.ref: listing for listing in agentpoint.collect(source, fetcher, None)}

    assert [url for url, _ in fetcher.urls] == [
        "https://www.harwoodproperty.com.au/buy/properties-for-sale/",
        "https://www.harwoodproperty.com.au/buy/properties-for-sale/page/2/",
        "https://www.harwoodproperty.com.au/sale/nsw/sutherland/gymea-bay/residential/house/8837419",
    ]
    assert set(listings) == {"8837419", "8814475", "8852008"}

    house = listings["8837419"]
    assert (house.address, house.suburb) == ("48 Alkaringa Road", "Gymea Bay")
    assert house.property_type == PropertyType.HOUSE and house.kind == ListingKind.FOR_SALE
    assert house.price.kind == PriceKind.GUIDE and (house.beds, house.baths, house.cars) == (3, 2, 1)
    assert (house.lat, house.lng) == (-34.047485351562, 151.09678649902)
    assert house.photo_url == "https://phimg.reapit.website/b68e9b9d2bb1f89149e046892d829d89e9b32db1"

    assert listings["8814475"].kind == ListingKind.UNDER_OFFER
    assert listings["8814475"].property_type == PropertyType.DUPLEX  # from the URL, no detail page
    assert listings["8852008"].suburb == "Cronulla" and listings["8852008"].lat is None


def test_agentpoint_single_address_line():
    cards = (FIXTURES / "agentpoint_cards_single_line.html").read_text()
    detail = (FIXTURES / "agentpoint_detail_single_line.html").read_text()
    fetcher = FakeFetcher([cards, detail])
    source = Source(name="tpc", agency="The Property Co.", adapter="agentpoint",
                    list_urls=["https://www.thepropertyco.com.au/buy/current-listings/"])
    source.buyer_suburbs = ["Kirrawee", "Gymea"]
    listings = {listing.ref: listing for listing in agentpoint.collect(source, fetcher, None)}

    assert len(fetcher.urls) == 2  # fewer than a full page: no page 2; one detail page
    premarket = listings["8853122"]  # "1/9 Dunkeld Close Burraneer NSW", "Pre Market Exclusive."
    assert (premarket.address, premarket.suburb) == ("1/9 Dunkeld Close", "Burraneer")
    assert premarket.kind.is_off_market and premarket.property_type == PropertyType.VILLA

    house = listings["8769312"]
    assert (house.address, house.suburb) == ("44 Oak Road", "Kirrawee")
    assert house.property_type == PropertyType.HOUSE and house.price.kind == PriceKind.GUIDE
    assert (house.lat, house.lng) == (-34.024505615234, 151.07344055176)

    hidden = listings["8747272"]
    assert hidden.address is None and hidden.suburb == "Woolooware"


THE_AGENCY_SUBURBS = ["Kirrawee", "Miranda", "Gymea", "Yangebup", "Kambah", "Cottesloe", "Margate", "Vasse"]


def test_theagency():
    data = json.loads((FIXTURES / "theagency_search.json").read_text())
    fetcher = FakeFetcher([data])
    source = Source(name="ta", agency="The Agency", adapter="theagency", buyer_suburbs=THE_AGENCY_SUBURBS)
    listings = {listing.ref: listing for listing in theagency.collect(source, fetcher, None)}

    url, params = fetcher.urls[0]
    assert url == "https://theagency.com.au/wp-json/the-agency/v1/listings/search"
    assert params["locations"] == "cottesloe-nsw,gymea-nsw,kambah-nsw,kirrawee-nsw,margate-nsw,miranda-nsw,vasse-nsw,yangebup-nsw"
    assert params["mode"] == "for_sale" and params["include_under_offer"] == 1 and params["per_page"] == 60
    assert len(listings) == 12

    duplex = listings["386444"]
    assert (duplex.address, duplex.suburb, duplex.postcode) == ("515a The Boulevarde", "Kirrawee", "2232")
    assert duplex.property_type == PropertyType.DUPLEX and duplex.kind == ListingKind.FOR_SALE
    assert (duplex.beds, duplex.baths, duplex.cars, duplex.land_m2) == (4, 3, 2, None)  # land 0: not given
    assert (duplex.price.min, duplex.price.max) == (1_705_000, 1_760_000) and duplex.feed_price is None
    assert duplex.url == "https://theagency.com.au/property/515a-the-boulevarde-kirrawee-nsw-2232-386444/"
    assert duplex.lat == pytest.approx(-34.0244) and duplex.photo_url.startswith("https://storage.malcolm.")

    contact = listings["385418"]
    assert contact.price.kind == PriceKind.CONTACT_AGENT and contact.feed_price == 6_750_000
    assert contact.property_type == PropertyType.OTHER and contact.land_m2 == 613  # "RESIDENTIAL": a block of units

    no_date = listings["386377"]  # auction without a date yet
    assert no_date.price.kind == PriceKind.AUCTION and no_date.price.text == "Auction Price on request"

    dated = listings["406473"]
    assert dated.price.text == "Auction 20 January at 6:00pm $1,700,000 +"

    assert listings["417368"].kind == ListingKind.UNDER_OFFER
    assert listings["399048"].address == "8/110 Marine Parade"
    assert listings["409743"].address is None  # hide_address
    assert listings["416843"].property_type == PropertyType.OTHER  # "AcreageSemi-rural", not a semi


def test_theagency_pages_and_batches_suburbs():
    hit = json.loads((FIXTURES / "theagency_search.json").read_text())["hits"][0]
    page = lambda n, total: {"total": total, "hits": [{**hit, "id": n}], "degraded": False}  # noqa: E731
    fetcher = FakeFetcher([page(1, 61), page(2, 61), page(3, 1)])
    suburbs = ["Kirrawee"] + [f"Suburb {i}" for i in range(10)]
    source = Source(name="ta", agency="The Agency", adapter="theagency", buyer_suburbs=suburbs)

    listings = theagency.collect(source, fetcher, None)

    assert [p["page"] for _, p in fetcher.urls] == [1, 2, 1]
    assert [len(p["locations"].split(",")) for _, p in fetcher.urls] == [10, 10, 1]
    assert sorted(listing.ref for listing in listings) == ["1", "2", "3"]


@pytest.mark.parametrize("response, message", [
    ({"total": 1, "hits": [{"id": 1, "suburb_or_town": "Perth", "display_address": "1 Hay Street, Perth"}]}, "ignored the suburb filter"),
    ({"total": 0, "hits": [], "degraded": True}, "degraded"),
    ({"code": "rest_invalid_param"}, "unexpected search response"),
])
def test_theagency_fails_loudly(response, message):
    source = Source(name="ta", agency="The Agency", adapter="theagency", buyer_suburbs=["Kirrawee"])
    with pytest.raises(FetchError, match=message):
        theagency.collect(source, FakeFetcher([response]), None)


def test_eagle():
    base = "https://www.mcdonaldpartners.com.au"
    by_type = lambda *ids: "".join(f'<a href="/property?property_id={i}/x">x</a>' for i in ids)  # noqa: E731
    pages = {
        f"{base}/buy": (FIXTURES / "eagle_buy.html").read_text(encoding="utf-8"),
        f"{base}/buy?property_type=House": by_type(1899521, 1899526, 1899527, 1899531, 1899535, 1899565),
        f"{base}/buy?property_type=Villa": by_type(1899536, 1899574),
    }
    fetcher = SiteFetcher(pages)
    source = Source(name="mp", agency="McDonald Partners", adapter="eagle", list_urls=[base])
    listings = {listing.ref: listing for listing in eagle.collect(source, fetcher, None)}

    assert len(listings) == 8
    house = listings["1899521"]
    assert (house.address, house.suburb) == ("228 Sylvania Road", "Miranda")
    assert house.url == f"{base}/property?property_id=1899521/228-sylvania-road-miranda"
    assert (house.beds, house.baths, house.cars, house.land_m2) == (3, 2, 4, 524)
    assert house.price.kind == PriceKind.GUIDE and house.price.min == 1_200_000 and house.kind == ListingKind.FOR_SALE
    assert house.property_type == PropertyType.HOUSE and house.photo_url.startswith("https://base64.eagleagent.com.au/")

    villa = listings["1899536"]
    assert villa.address == "2/237 Gymea Bay Road" and villa.suburb == "Gymea Bay"
    assert villa.property_type == PropertyType.VILLA and villa.land_m2 is None and villa.beds == 1

    assert listings["1899565"].price.min == 2_490_000  # "For Sale $2,490,000 to $2,590,000"
    assert listings["1899527"].land_m2 == 581.7
    assert listings["1899574"].address == "1/25-27 First Avenue"
    assert len(fetcher.urls) == 3  # /buy, then House and Villa place all eight


def test_eagle_type_left_unknown_when_no_search_has_it():
    base = "https://www.mcdonaldpartners.com.au"
    fetcher = SiteFetcher({f"{base}/buy": (FIXTURES / "eagle_buy.html").read_text(encoding="utf-8")})
    fetcher.pages = collections.defaultdict(str, fetcher.pages)
    source = Source(name="mp", agency="McDonald Partners", adapter="eagle", list_urls=[base])
    assert {listing.property_type for listing in eagle.collect(source, fetcher, None)} == {None}
    assert len(fetcher.urls) == 1 + len(eagle.TYPES)


def test_eagle_stops_asking_once_every_type_is_known():
    base = "https://www.mcdonaldpartners.com.au"
    card = (FIXTURES / "eagle_buy.html").read_text(encoding="utf-8")
    fetcher = SiteFetcher({f"{base}/buy": card, f"{base}/buy?property_type=House": card})
    source = Source(name="mp", agency="McDonald Partners", adapter="eagle", list_urls=[base])
    assert {listing.property_type for listing in eagle.collect(source, fetcher, None)} == {PropertyType.HOUSE}
    assert len(fetcher.urls) == 2


def test_eagle_no_cards():
    base = "https://www.mcdonaldpartners.com.au"
    source = Source(name="mp", agency="McDonald Partners", adapter="eagle", list_urls=[base])
    with pytest.raises(FetchError, match="no property cards"):
        eagle.collect(source, SiteFetcher({f"{base}/buy": "<html></html>"}), None)
