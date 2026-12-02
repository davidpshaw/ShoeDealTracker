import json

from app.scraper.sites import adapter_for_url
from app.scraper.sites.rei import REIAdapter
from app.seed import source_for

URL = "https://www.rei.com/c/mens-road-running-shoes/f/scd-deals?r=c%3Bsize%3A12"


def page(results, page=1, total=1):
    data = {
        "ProductSearch": {
            "products": {
                "searchResults": {
                    "searchRequest": {"page": page},
                    "pagination": {"totalPages": total},
                    "results": results,
                }
            }
        }
    }
    return f'<script id="initial-props" type="application/json">{json.dumps(data)}</script>'


RESULTS = [
    {
        "cleanTitle": "Arahi 8 Road-Running Shoes - Men's",
        "brand": "HOKA",
        "link": "/product/249138/hoka-arahi-8-road-running-shoes-mens",
        "regularPrice": "150.0",
        "displayPrice": {"min": 104.93, "max": 104.93, "compareAt": None},
        "thumbnailImageLink": "https://www.rei.com/media/product/249138",
    },
    {
        "cleanTitle": "Clifton 11 Road-Running Shoes - Men's",
        "brand": "HOKA",
        "link": "/product/C06635/x",
        "regularPrice": "155.0",
        "displayPrice": {"min": 155, "compareAt": 155},
    },
]


def test_rei_listing():
    items = REIAdapter().parse_listing(page(RESULTS), URL)
    a, c = items
    assert a.url == "https://www.rei.com/product/249138/hoka-arahi-8-road-running-shoes-mens"
    assert (a.brand, a.price, a.original_price) == ("HOKA", 104.93, 150.0)
    assert c.price == 155 and c.original_price is None  # not discounted


def test_rei_pagination():
    a = REIAdapter()
    assert a.next_page(page(RESULTS, 1, 1), URL) is None
    nxt = a.next_page(page(RESULTS, 1, 3), URL)
    assert "page=2" in nxt and "size%3A12" in nxt


def test_rei_garbage_page():
    assert REIAdapter().parse_listing("<html>blocked</html>", URL) == []


def test_registry_and_seed():
    assert adapter_for_url(URL).key == "rei"
    assert adapter_for_url("https://example.com/x").key == "generic"
    s = source_for(URL)
    assert s.name == "REI" and s.enabled and s.size_filtered
    home = source_for("https://www.fleetfeet.com/")
    assert not home.enabled and "homepage" in home.name and not home.size_filtered
