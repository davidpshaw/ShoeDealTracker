"""Fallback adapter that reads schema.org Product data embedded as JSON-LD."""
import json
import re
from typing import Any, Iterator, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter

_IN_STOCK = ("instock", "limitedavailability", "onlineonly", "presale", "backorder")
_LIST_PRICE = ("listprice", "strikethroughprice", "msrp", "srp")


def jsonld_blocks(html: str) -> list[Any]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = tag.string or tag.get_text() or ""
        try:
            out.append(json.loads(raw))
        except ValueError:
            # Some sites emit trailing commas or several objects; try a lenient cleanup.
            try:
                out.append(json.loads(re.sub(r",\s*([}\]])", r"\1", raw)))
            except ValueError:
                continue
    return out


def _types(d: dict) -> list[str]:
    t = d.get("@type", [])
    return [t] if isinstance(t, str) else list(t or [])


def iter_products(node: Any) -> Iterator[dict]:
    """Yield Product/ProductGroup dicts anywhere in a JSON-LD tree (not descending into products)."""
    if isinstance(node, list):
        for item in node:
            yield from iter_products(item)
    elif isinstance(node, dict):
        if any(t in ("Product", "ProductGroup", "IndividualProduct") for t in _types(node)):
            yield node
            return
        for v in node.values():
            if isinstance(v, (dict, list)):
                yield from iter_products(v)


def to_price(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(v))
    return float(m.group(0).replace(",", "")) if m else None


def _text(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, list):
        return _text(v[0]) if v else None
    if isinstance(v, dict):
        return _text(v.get("name") or v.get("url") or v.get("@id"))
    s = str(v).strip()
    return s or None


def _offers(p: dict) -> list[dict]:
    raw = p.get("offers")
    items = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    out = []
    for o in items:
        if not isinstance(o, dict):
            continue
        out.append(o)
        nested = o.get("offers")  # AggregateOffer.offers
        if isinstance(nested, list):
            out.extend(x for x in nested if isinstance(x, dict))
        elif isinstance(nested, dict):
            out.append(nested)
    return out


def _in_stock(offer_or_offers: Any) -> bool:
    offers = offer_or_offers if isinstance(offer_or_offers, list) else [offer_or_offers]
    offers = [o for o in offers if isinstance(o, dict)]
    if not offers:
        return True
    for o in offers:
        avail = str(o.get("availability") or "").lower()
        if not avail or any(a in avail for a in _IN_STOCK):
            return True
    return False


def _list_price(offers: list[dict]) -> Optional[float]:
    for o in offers:
        specs = o.get("priceSpecification")
        specs = specs if isinstance(specs, list) else [specs] if isinstance(specs, dict) else []
        for s in specs:
            ptype = str(s.get("priceType") or "").lower()
            if any(k in ptype for k in _LIST_PRICE):
                return to_price(s.get("price"))
    return None


def extract_sizes(p: dict) -> Optional[list[str]]:
    """In-stock size labels from variants/offers, or None when the data has no size info."""
    found = False
    sizes: list[str] = []
    variants = p.get("hasVariant") or []
    for v in variants if isinstance(variants, list) else [variants]:
        if not isinstance(v, dict):
            continue
        size = _text(v.get("size"))
        if size:
            found = True
            if _in_stock(v.get("offers")) and size not in sizes:
                sizes.append(size)
    for o in _offers(p):
        item = o.get("itemOffered") if isinstance(o.get("itemOffered"), dict) else {}
        size = _text(item.get("size") or o.get("size"))
        if size:
            found = True
            if _in_stock(o) and size not in sizes:
                sizes.append(size)
    return sizes if found else None


def product_to_listing(p: dict, page_url: str, fallback_url: Optional[str] = None) -> Optional[Listing]:
    name = _text(p.get("name"))
    url = _text(p.get("url")) or fallback_url
    if not name or not url:
        return None
    offers = _offers(p)
    for v in p.get("hasVariant") or []:
        if isinstance(v, dict):
            offers.extend(_offers(v))
    priced = [(to_price(o.get("price") or o.get("lowPrice")), o) for o in offers]
    priced = [(pr, o) for pr, o in priced if pr is not None]
    in_stock = [x for x in priced if _in_stock(x[1])] or priced
    price = min((pr for pr, _ in in_stock), default=None)
    original = _list_price(offers)
    if original is not None and price is not None and original <= price:
        original = None
    return Listing(
        url=urljoin(page_url, url),
        name=name,
        brand=_text(p.get("brand")),
        price=price,
        original_price=original,
        image=urljoin(page_url, img) if (img := _text(p.get("image"))) else None,
        sizes=extract_sizes(p),
    )


class GenericAdapter(SiteAdapter):
    key = "generic"
    label = "Generic (schema.org JSON-LD)"

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        out: list[Listing] = []
        for block in jsonld_blocks(html):
            for p in iter_products(block):
                listing = product_to_listing(p, page_url)
                if listing:
                    out.append(listing)
        return out

    def next_page(self, html: str, page_url: str) -> Optional[str]:
        soup = BeautifulSoup(html, "html.parser")
        tag = soup.find(["link", "a"], attrs={"rel": "next"}, href=True)
        return urljoin(page_url, tag["href"]) if tag else None

    def parse_detail(self, html: str, listing: Listing) -> Optional[list[str]]:
        for block in jsonld_blocks(html):
            for p in iter_products(block):
                sizes = extract_sizes(p)
                if sizes is not None:
                    return sizes
        return None
