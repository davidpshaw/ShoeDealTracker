"""Sierra (TJX). Blocks automated access (Akamai), so pages only arrive via Send to tracker.

Cards: div.productThumbnailContainer with .productCard-title-brand / .productCard-title-name,
.ourPrice ("$39.99", sometimes a range) and .retailPrice "Compare at $65.00".
"""
import re
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter

_MONEY = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)")


def _prices(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in _MONEY.findall(text or "")]


class SierraAdapter(SiteAdapter):
    key = "sierra"
    label = "Sierra"
    domains = ("sierra.com",)

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        out, seen = [], set()
        for card in soup.select("div.productThumbnailContainer"):
            name_link = card.select_one(".productCard-title-name a[href]")
            if not name_link:
                continue
            parts = urlsplit(urljoin(page_url, name_link["href"].strip()))
            url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if url in seen:
                continue
            seen.add(url)

            brand_el = card.select_one(".productCard-title-brand-text") or card.select_one(".productBrand")
            brand = brand_el.get_text(" ", strip=True) if brand_el else None
            model = re.sub(r"\s*\(For Men\)\s*$", "", name_link.get_text(" ", strip=True))
            name = f"{brand} {model}" if brand and not model.lower().startswith(brand.lower()) else model

            ours = _prices(card.select_one(".ourPrice").get_text(" ", strip=True)) if card.select_one(".ourPrice") else []
            compare: list[float] = []
            for el in card.select(".retailPrice"):
                txt = el.get_text(" ", strip=True)
                if "compare" in txt.lower():
                    compare = _prices(txt)
                    break
            price = min(ours) if ours else None
            was = max(compare) if compare else None
            if price is not None and was is not None and was <= price:
                was = None
            note = None
            if len(ours) > 1 and max(ours) != min(ours):
                note = f"Price varies by color/size: ${min(ours):.2f}-${max(ours):.2f}"

            img = card.select_one("img.productThumbnail")
            image = None
            if img:
                src = (img.get("src") or img.get("data-src") or "").strip()
                if src and not src.startswith("data:"):
                    image = urljoin(page_url, src)

            out.append(Listing(url=url, name=name, brand=brand, price=price,
                               original_price=was, image=image, note=note))
        return out
