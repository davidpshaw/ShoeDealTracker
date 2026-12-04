"""ShopSimon (shop.simon.com, formerly Shop Premium Outlets). Shopify, with a grid drawn by JavaScript.

Cards: #SearchMain .product-item with .brandName, .grid-product__title and .grid-product__price
(<b> = current price, --original = was). .promoBanner "Extra 50% Off with Code: DEC50" is not included
in the price shown, so percentage codes are applied here and the note keeps the code and tag price.
App-only and dollar-amount codes (which can need a minimum spend) are only noted.
"""
import re
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter
from app.scraper.generic import to_price
from app.scraper.sites.joesnb import _money

_CODE = re.compile(r"^extra\s+(\d{1,2})\s*%\s*off\s+with\s+code:\s*(\S+)", re.I)
_BG_IMAGE = re.compile(r"url\(\s*['\"]?([^'\")]+)")


def _text(card, selector: str) -> Optional[str]:
    el = card.select_one(selector)
    return (el.get_text(" ", strip=True) or None) if el else None


def _image(card, page_url: str) -> Optional[str]:
    el = card.select_one(".grid-product__image")
    if not el:
        return None
    m = _BG_IMAGE.search(el.get("style") or "")
    src = m.group(1) if m else el.get("data-background-image-url")  # not scrolled into view yet
    return urljoin(page_url, src.strip()) if src else None


class ShopSimonAdapter(SiteAdapter):
    key = "shopsimon"
    label = "ShopSimon"
    domains = ("shop.simon.com",)
    needs_js = True

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        out, seen = [], set()
        for card in soup.select("#SearchMain .product-item"):
            link = card.select_one("a.grid-product__link[href]")
            title = _text(card, ".grid-product__title")
            if not link or not title or card.select_one(".sponsoredad"):  # ads may ignore the size filter
                continue
            parts = urlsplit(urljoin(page_url, link["href"].strip()))
            url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if url in seen:
                continue
            seen.add(url)

            brand = _text(card, ".brandName")
            name = f"{brand} {title}" if brand and not title.lower().startswith(brand.lower()) else title
            price = to_price(_text(card, ".grid-product__price b"))
            was = to_price(_text(card, ".grid-product__price--original"))
            if price is not None and was is not None and was <= price:
                was = None

            notes = []
            promo = _text(card, ".promoBanner")
            m = _CODE.match(promo or "")
            if m and price is not None:
                tag = price
                price = _money(tag * (100 - int(m.group(1))) / 100)
                was = was or tag
                notes.append(f"Extra {m.group(1)}% off with code {m.group(2)} (tag price ${tag:.2f})")
            elif promo:
                notes.append(promo)
            if card.select_one(".preownedbadge"):
                notes.append("Preloved (used)")

            out.append(Listing(url=url, name=name, brand=brand, price=price, original_price=was,
                               image=_image(card, page_url), note="; ".join(notes) or None))
        return out
