"""Running Warehouse: plain fetches get HTTP 406, so pages are rendered with Playwright.

Listing tiles: div.cattable-wrap-cell (brand/price in data-gtm_* attributes, MSRP in .is-crossout).
Product pages list orderable sizes as li.js-ordering-style[data-styleabbrev=SIZE].
"""
import re
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter
from app.scraper.generic import to_price


class RunningWarehouseAdapter(SiteAdapter):
    key = "runningwarehouse"
    label = "Running Warehouse"
    domains = ("runningwarehouse.com",)
    needs_js = True

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        out = []
        for cell in soup.select("div.cattable-wrap-cell"):
            link = cell.select_one("a.cattable-wrap-cell-info[href]") or cell.select_one("a[href]")
            name_el = cell.select_one(".cattable-wrap-cell-info-name")
            if not link or not name_el:
                continue
            price_el = cell.select_one(".cattable-wrap-cell-info-price")
            price = to_price(cell.get("data-gtm_impression_price"))
            if price is None and price_el:
                first = price_el.find("span")
                price = to_price(first.get_text() if first else price_el.get_text())
            msrp_el = cell.select_one(".is-crossout")
            original = to_price(msrp_el.get_text()) if msrp_el else None
            if original is not None and (price is None or original <= price):
                original = None
            url = urljoin(page_url, link["href"].strip())
            out.append(
                Listing(
                    url=url,
                    name=name_el.get_text(" ", strip=True),
                    brand=cell.get("data-gtm_impression_brand"),
                    price=price,
                    original_price=original,
                    image=self._image(cell, url, page_url),
                )
            )
        return out

    @staticmethod
    def _image(cell, product_url: str, page_url: str) -> Optional[str]:
        """Tiles below the fold are lazy-loaded: src is blank.gif until scrolled into view."""
        img = cell.select_one("img")
        if img:
            for attr in ("data-src", "data-original", "data-lazy", "src"):
                val = (img.get(attr) or "").strip()
                if val and "blank.gif" not in val and not val.startswith("data:"):
                    return urljoin(page_url, val)
        code = cell.get("data-code") or image_code(product_url)
        return image_url(code) if code else None

    def parse_detail(self, html: str, listing: Listing) -> Optional[list[str]]:
        soup = BeautifulSoup(html, "html.parser")
        items = soup.select('li.js-ordering-style[data-styleabbrev="SIZE"]')
        if not items:
            return None
        sizes = []
        for li in items:
            el = li.select_one(".js-ordering-style-item-name") or li
            label = el.get_text(strip=True)
            if label and label not in sizes:
                sizes.append(label)
        return sizes


def image_code(product_url: str) -> Optional[str]:
    m = re.search(r"descpage-([A-Za-z0-9]+)\.html", product_url or "")
    return m.group(1) if m else None


def image_url(code: str) -> str:
    return f"https://img.runningwarehouse.com/watermark/rs.php?path={code}-1.jpg&nw=339"
