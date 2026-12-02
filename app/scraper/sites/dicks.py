"""DICK'S Sporting Goods. Blocks automated access, so pages only arrive via Send to tracker.

The filtered results are the rendered product cards (shared-totf-components-product-card). The
embedded dcsg-ngx-plp-server-state JSON is the *unfiltered* first load (other sizes, women's), so
it's only used to fill in prices for cards that say "See Price in Cart".

Cards: a.product-title-link (name), .price-sale (current; "See Price in Cart" when hidden),
.hmf-text-decoration-linethrough (previous price). Sponsored cards (id="sponsored-product-N",
data-em="Criteo:...") ignore the page's filters and are skipped.
"""
import json
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.scraper.base import PRICE_IN_CART, Listing, SiteAdapter, guess_brand

_MONEY = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)")


def _prices(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in _MONEY.findall(text or "")]


def _offer_prices(soup: BeautifulSoup, at_ms: float) -> dict[str, float]:
    """parentPartnumber -> DICK'S offer price valid at at_ms, from the server-state JSON."""
    script = soup.select_one("script#dcsg-ngx-plp-server-state")
    if not script:
        return {}
    try:
        state = json.loads(script.get_text())
    except ValueError:
        return {}
    out = {}
    for p in state.get("DISPLAYABLE_PRODUCT_LIST_DATA") or []:
        offers = [
            f for f in p.get("floatFacets") or []
            if f.get("identifier") == "dickssportinggoodsofferprice"
            and (f.get("startDateTime") or 0) <= at_ms <= (f.get("endDateTime") or float("inf"))
        ]
        if offers and p.get("parentPartnumber"):
            out[p["parentPartnumber"].upper()] = min(float(f["value"]) for f in offers)
    return out


class DicksAdapter(SiteAdapter):
    key = "dicks"
    label = "DICK'S Sporting Goods"
    domains = ("dickssportinggoods.com",)

    def parse_listing(self, html: str, page_url: str, now: Optional[datetime] = None) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        at_ms = (now or datetime.now(timezone.utc)).timestamp() * 1000
        offers = _offer_prices(soup, at_ms)
        out, seen = [], set()
        for card in soup.select("shared-totf-components-product-card"):
            em = card.get("data-em") or ""
            if (card.get("id") or "").startswith("sponsored") or em.lower().startswith("criteo"):
                continue
            link = card.select_one("a.product-title-link[href]")
            if not link:
                continue
            parts = urlsplit(urljoin(page_url, link["href"].strip()))
            url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if url in seen:
                continue
            seen.add(url)
            name = link.get_text(" ", strip=True)

            sale_el = card.select_one(".price-sale")
            was_el = card.select_one(".hmf-text-decoration-linethrough")
            sale = _prices(sale_el.get_text(" ", strip=True)) if sale_el else []
            was_list = _prices(was_el.get_text(" ", strip=True)) if was_el else []
            was = max(was_list) if was_list else None
            price, note = (min(sale) if sale else None), None
            if len(sale) > 1 and max(sale) > min(sale):
                note = f"Price varies by color/size: ${min(sale):.2f}-${max(sale):.2f}"
            if price is None and card.select_one(".see-price-wrap, .see-price-text"):
                pid = re.sub(r"^plp_\d+_", "", em).upper()
                if pid in offers:
                    price, note = offers[pid], "Price shown only in cart on DICK'S"
                else:
                    note = f"{PRICE_IN_CART} - DICK'S only shows this price in the cart"
            if price is not None and was is not None and was <= price:
                was = None

            img = card.select_one(".product-card-image img")
            image = None
            if img:
                src = (img.get("src") or img.get("data-src") or "").strip()
                if src and not src.startswith("data:"):
                    image = urljoin(page_url, src)

            out.append(Listing(url=url, name=name, brand=guess_brand(name), price=price,
                               original_price=was, image=image, note=note))
        return out
