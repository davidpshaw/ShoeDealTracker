import re
from dataclasses import dataclass
from typing import Optional

BRANDS = [
    "New Balance", "Under Armour", "Mizuno", "Brooks", "HOKA", "ASICS", "Saucony", "adidas", "Nike",
    "Altra", "PUMA", "Topo Athletic", "Topo", "Salomon", "Karhu", "Diadora", "Craft", "Reebok",
    "Merrell", "La Sportiva", "inov-8", "Newton", "Skechers", "Veja", "KIPRUN", "Kiprun",
]
_CANON = {b.lower(): b for b in BRANDS}
_CANON.update({"topo": "Topo Athletic", "kiprun": "KIPRUN"})  # one spelling for aliases
_BRAND_RE = re.compile(r"\b(" + "|".join(re.escape(b) for b in BRANDS) + r")\b", re.I)
_ON_RE = re.compile(r"\bOn\b(?= [A-Z])")  # "On Cloudmonster", not "Slip on"


def canonical_brand(brand: Optional[str]) -> Optional[str]:
    """One spelling per brand across sites: "Hoka" -> "HOKA", "SKECHERS" -> "Skechers",
    "ASICS®" -> "ASICS", "Altra Run Natural" -> "Altra", "On Running" -> "On"."""
    if not brand:
        return brand
    b = re.sub(r"[®™©]", "", brand).strip()
    low = b.lower()
    if low in ("on", "on running", "on-running"):
        return "On"
    if low in _CANON:
        return _CANON[low]
    m = _BRAND_RE.match(b)  # a known brand at the start: "Skechers Performance"
    if m and (m.end() == len(b) or not b[m.end()].isalnum()):
        return _CANON[m.group(1).lower()]
    return b


def guess_brand(name: str) -> Optional[str]:
    """Pick a known brand out of a title like "Men's HOKA Bondi 9"."""
    m = _BRAND_RE.search(name or "")
    if m:
        return _CANON[m.group(1).lower()]
    return "On" if _ON_RE.search(name or "") else None


# Note for shoes whose price the retailer only shows in the cart (usually below the brand's minimum
# advertised price). They can't be checked against price rules, so they're shown with this label.
PRICE_IN_CART = "See price in cart"


def price_hidden(price: Optional[float], note: Optional[str]) -> bool:
    return price is None and (note or "").startswith(PRICE_IN_CART)


@dataclass
class Listing:
    url: str
    name: str
    brand: Optional[str] = None
    price: Optional[float] = None
    original_price: Optional[float] = None
    image: Optional[str] = None
    sizes: Optional[list[str]] = None  # in-stock size labels; None = unknown from this page
    note: Optional[str] = None  # e.g. "Extra 50% off in bag (tag price $144.99)"


class SiteAdapter:
    """Turns a retailer's pages into Listings. Subclass per retailer when the generic one fails."""

    key = "base"
    label = "Base"
    domains: tuple[str, ...] = ()  # hostnames this adapter handles, e.g. ("www.example.com",)
    needs_js = False

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        raise NotImplementedError

    def next_page(self, html: str, page_url: str) -> Optional[str]:
        return None

    def parse_detail(self, html: str, listing: Listing) -> Optional[list[str]]:
        """Return in-stock size labels from a product page, or None if they can't be determined."""
        return None
