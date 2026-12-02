"""Road Runner Sports. Intermittent Cloudflare challenge, so pages arrive via Send to tracker.

The page's JSON-LD lists every colorway with its price but no "was" price, so discounts would
all read 0%. The rendered tiles have both: .product-card-widget with h2.product-card-name,
.price-sales ("$124.95" or a range "$109.95 - $144.95"; .price-original when not marked down),
.price-offer ("Was $154.95") and sometimes
a VIP price ("VIP Price $103.45", members only - kept as a note, not used as the price).
CSS-module class names are hashed (Foo-module__x1y2__price-sales), so selectors match the
readable suffix.
"""
import re
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter, guess_brand

_MONEY = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)")
_VIP = re.compile(r"VIP\s+Price\s*\$\s*([\d,]+(?:\.\d{2})?)", re.I)


def _prices(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in _MONEY.findall(text or "")]


def _by_suffix(el, suffix: str):
    """First descendant whose class (plain or CSS-module hashed) ends with suffix."""
    return el.find(lambda t: any(c == suffix or c.endswith("__" + suffix) for c in t.get("class") or []))


class RoadRunnerAdapter(SiteAdapter):
    key = "roadrunner"
    label = "Road Runner Sports"
    domains = ("roadrunnersports.com",)

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        out, seen = [], set()
        for tile in soup.select(".product-card-widget"):
            link = tile.select_one('a[href*="/product/"]')
            name_el = _by_suffix(tile, "product-card-name")
            if not link or not name_el:
                continue
            parts = urlsplit(urljoin(page_url, link["href"].strip()))
            url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if url in seen:
                continue
            seen.add(url)
            name = " ".join(name_el.get_text(" ").split())

            # not marked down: only a full price is shown
            sales_el = _by_suffix(tile, "price-sales") or _by_suffix(tile, "price-original")
            offer_el = _by_suffix(tile, "price-offer")
            sale = _prices(sales_el.get_text(" ")) if sales_el else []
            was_list = _prices(offer_el.get_text(" ")) if offer_el else []
            price = min(sale) if sale else None
            was = max(was_list) if was_list else None
            if price is not None and was is not None and was <= price:
                was = None
            notes = []
            if len(sale) > 1 and max(sale) > min(sale):
                notes.append(f"Price varies by color/size: ${min(sale):.2f}-${max(sale):.2f}")
            price_box = _by_suffix(tile, "product-card-price") or tile
            vip = _VIP.search(" ".join(price_box.get_text(" ").split()))
            if vip:
                notes.append(f"VIP price ${float(vip.group(1).replace(',', '')):.2f}")

            img = tile.select_one("img[src]")
            image = None
            if img:
                src = img["src"].strip()
                if src and not src.startswith("data:"):
                    image = urljoin(page_url, src)

            out.append(Listing(url=url, name=name, brand=guess_brand(name), price=price,
                               original_price=was, image=image, note="; ".join(notes) or None))
        return out
