"""Nordstrom Rack. Blocks automated access, so pages only arrive via Send to tracker.

The page's CSS class names are generated and change often, so this reads the embedded
window.__INITIAL_CONFIG__ JSON instead: productResults.productsById (+ productUi.byId for order and
the color shown). Prices come from propositions[0]:
  sellingRetailPriceRange  - what you pay now (already includes any extra promotion)
  compareAtRetailPriceRange - "Comparable value"
Ranges mean the price differs by color/size; the low end is used and the range is kept as a note.
"""
import json
from typing import Optional

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter
from app.scraper.generic import to_price

BASE = "https://www.nordstromrack.com"
_MARKER = "__INITIAL_CONFIG__"


def _state(html: str) -> Optional[dict]:
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script"):
        text = script.get_text()
        if _MARKER in text[:200]:
            try:
                data, _ = json.JSONDecoder().raw_decode(text, text.index("{"))
                return data
            except ValueError:
                return None
    return None


def _range(prop: dict, key: str) -> tuple[Optional[float], Optional[float]]:
    r = prop.get(key) or {}
    return to_price(r.get("min")), to_price(r.get("max"))


def _image(product: dict, color_id: Optional[str]) -> Optional[str]:
    wanted = color_id or product.get("defaultCoreChoice")
    first = None
    for core in product.get("coreProducts") or []:
        for choice in core.get("coreChoices") or []:
            shots = [s for s in choice.get("orderedShots") or [] if s.get("shotName") != "swatch"]
            if not shots:
                continue
            url = shots[0].get("imageUrl")
            if choice.get("coreChoiceId") == wanted:
                return url
            first = first or url
    return first


class NordstromRackAdapter(SiteAdapter):
    key = "nordstromrack"
    label = "Nordstrom Rack"
    domains = ("nordstromrack.com",)

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        data = _state(html)
        results = (data or {}).get("productResults") or {}
        products = results.get("productsById") or {}
        ui = sorted(((results.get("productUi") or {}).get("byId") or {}).values(),
                    key=lambda u: u.get("sourceIndex", 0))
        order = [(u.get("productId"), u.get("selectedColorId")) for u in ui if u.get("productId") in products]
        order += [(pid, None) for pid in products if pid not in {o[0] for o in order}]

        out = []
        for pid, color in order:
            p = products[pid]
            props = p.get("propositions") or [{}]
            prop = props[0]
            if (prop.get("salability") or {}).get("status", "SELLABLE") != "SELLABLE":
                continue
            lo, hi = _range(prop, "sellingRetailPriceRange")
            cmp_lo, cmp_hi = _range(prop, "compareAtRetailPriceRange")
            was = cmp_lo if (cmp_lo and lo and cmp_lo > lo) else None
            notes = []
            if lo is not None and hi is not None and hi > lo:
                notes.append(f"Price varies by color/size: ${lo:.2f}-${hi:.2f}")
            promo_lo, _ = _range(prop, "promotionPercentageOffClearanceRange")
            if prop.get("promotionPriceRange") and promo_lo:
                notes.append(f"Includes extra {promo_lo:.0f}% off select items")

            brand = p.get("labelDisplayName")
            title = p.get("copyProductTitle") or ""
            name = f"{brand} {title}" if brand and not title.lower().startswith(brand.lower()) else title
            slug = p.get("webPathAlias")
            url = f"{BASE}/s/{slug}/{pid}" if slug else f"{BASE}/s/{pid}"
            out.append(Listing(url=url, name=name.strip(), brand=brand, price=lo, original_price=was,
                               image=_image(p, color), note="; ".join(notes) or None))
        return out
