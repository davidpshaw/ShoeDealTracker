"""Joe's New Balance Outlet (Salesforce Commerce Cloud).

The site blocks automated access, so pages only arrive via Send to tracker (manual source).
Tiles: [data-pid] > div.product-tile; name in a.pname; price in .price-value
(current: .sales span[content], tag/was: del .value[content]).

Many tiles carry "Extra N% off applied in bag to select styles." with the qualifying colorway
codes in data-style-id. When the shown colorway qualifies, the price used is the after-bag price
and a note keeps the tag price, so a $144.99 shoe that really costs $72.50 isn't filtered out.
"""
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter
from app.scraper.generic import to_price

_BAG = re.compile(r"extra\s+(\d{1,2})\s*%\s*off\s+applied\s+in\s+bag", re.I)
_STYLE = re.compile(r"_style=([A-Za-z0-9]+)")


def _money(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _content_price(el) -> Optional[float]:
    if el is None:
        return None
    return to_price(el.get("content") or el.get_text(" ", strip=True))


class JoesNBAdapter(SiteAdapter):
    key = "joesnb"
    label = "Joe's New Balance Outlet"
    domains = ("joesnewbalanceoutlet.com",)

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        out, seen = [], set()
        for tile in soup.select("div.product-tile"):
            box = tile.find_parent(attrs={"data-pid": True}) or tile
            link = box.select_one("a.pname[href]") or box.select_one(".pdp-link a[href]")
            if not link:
                continue
            parts = urlsplit(urljoin(page_url, link["href"].strip()))
            url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if url in seen:
                continue
            seen.add(url)

            pv = box.select_one(".price-value") or box.select_one(".price")
            price = was = None
            if pv:
                for el in pv.select(".sales span[content]"):
                    if el.find_parent("del") is None:
                        price = _content_price(el)
                        break
                was = _content_price(pv.select_one("del .value[content]"))
            if price is not None and was is not None and was <= price:
                was = None

            note = None
            callout = next((c for c in box.select(".promotions .callout, .promotions [data-style-id]")
                            if _BAG.search(c.get_text(" ", strip=True))), None)
            if callout and price is not None:
                pct = int(_BAG.search(callout.get_text(" ", strip=True)).group(1))
                styles = [s for s in (callout.get("data-style-id") or "").split(",") if s]
                img_link = box.select_one(".image-container a[href]")
                m = _STYLE.search(img_link["href"]) if img_link else None
                shown = m.group(1) if m else None
                if not styles or (shown and shown in styles):
                    tag = price
                    price = _money(tag * (100 - pct) / 100)
                    was = was or tag
                    note = f"Extra {pct}% off in bag (tag price ${tag:.2f})"
                else:
                    note = f"Extra {pct}% off in bag on some other colors"

            img = box.select_one("img.tile-image")
            image = None
            if img:
                src = img.get("src") or img.get("data-src") or ""
                if src and not src.startswith("data:"):
                    image = urljoin(page_url, src)

            name = link.get_text(" ", strip=True)
            out.append(Listing(url=url, name=name, brand="New Balance", price=price,
                               original_price=was, image=image, note=note))
        return out
