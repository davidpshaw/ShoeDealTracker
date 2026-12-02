import json

from app.scraper.base import Listing
from app.scraper.generic import GenericAdapter

PAGE = "https://shop.example.com/sale/running"


def ld(obj) -> str:
    return f'<script type="application/ld+json">{json.dumps(obj)}</script>'


LISTING_HTML = (
    "<html><head>"
    + ld(
        {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "item": {
                        "@type": "Product",
                        "name": "Clifton 9",
                        "brand": {"@type": "Brand", "name": "HOKA"},
                        "url": "/p/clifton-9",
                        "image": ["/img/c9.jpg"],
                        "offers": {
                            "@type": "Offer",
                            "price": "109.95",
                            "priceCurrency": "USD",
                            "priceSpecification": [
                                {"@type": "UnitPriceSpecification", "priceType": "https://schema.org/ListPrice", "price": 145}
                            ],
                        },
                    },
                },
                {
                    "@type": "ListItem",
                    "position": 2,
                    "item": {
                        "@type": "Product",
                        "name": "Ghost 16",
                        "brand": "Brooks",
                        "url": "https://shop.example.com/p/ghost-16",
                        "offers": {"@type": "AggregateOffer", "lowPrice": 99.0, "highPrice": 140.0},
                    },
                },
            ],
        }
    )
    + '</head><body><a rel="next" href="?page=2">Next</a></body></html>'
)

DETAIL_HTML = ld(
    {
        "@context": "https://schema.org",
        "@type": "ProductGroup",
        "name": "Clifton 9",
        "hasVariant": [
            {"@type": "Product", "size": "11", "offers": {"@type": "Offer", "price": 109.95, "availability": "https://schema.org/InStock"}},
            {"@type": "Product", "size": "12", "offers": {"@type": "Offer", "price": 109.95, "availability": "https://schema.org/OutOfStock"}},
            {"@type": "Product", "size": "12 2E", "offers": {"@type": "Offer", "price": 109.95, "availability": "https://schema.org/InStock"}},
        ],
    }
)


def test_parse_listing():
    a = GenericAdapter()
    items = a.parse_listing(LISTING_HTML, PAGE)
    assert [i.name for i in items] == ["Clifton 9", "Ghost 16"]
    c9, ghost = items
    assert c9.url == "https://shop.example.com/p/clifton-9"
    assert c9.brand == "HOKA"
    assert c9.price == 109.95 and c9.original_price == 145
    assert c9.image == "https://shop.example.com/img/c9.jpg"
    assert c9.sizes is None
    assert ghost.brand == "Brooks" and ghost.price == 99.0 and ghost.original_price is None


def test_next_page():
    assert GenericAdapter().next_page(LISTING_HTML, PAGE) == PAGE + "?page=2"
    assert GenericAdapter().next_page("<html></html>", PAGE) is None


def test_parse_detail_sizes_in_stock_only():
    sizes = GenericAdapter().parse_detail(DETAIL_HTML, Listing(url="x", name="Clifton 9"))
    assert sizes == ["11", "12 2E"]


def test_detail_without_size_data_is_unknown():
    html = ld({"@type": "Product", "name": "X", "offers": {"price": 50}})
    assert GenericAdapter().parse_detail(html, Listing(url="x", name="X")) is None


def test_bad_json_is_skipped():
    html = '<script type="application/ld+json">{not json</script>' + LISTING_HTML
    assert len(GenericAdapter().parse_listing(html, PAGE)) == 2
