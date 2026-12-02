"""Fleet Feet: the product grid is rendered client-side, so pages are rendered with Playwright.

Listing tiles: div.product-tile. Browse URLs accept ?shoeSize=12 (then tick "URL already filtered
to my size"). Product pages have size radios; out-of-stock sizes carry aria-disabled="true".
Robots.txt disallows browse URLs containing commas, so use one value per filter.
"""
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter, guess_brand
from app.scraper.generic import to_price


class FleetFeetAdapter(SiteAdapter):
    key = "fleetfeet"
    label = "Fleet Feet"
    domains = ("fleetfeet.com",)
    needs_js = True

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        soup = BeautifulSoup(html, "html.parser")
        out = []
        for tile in soup.select("div.product-tile"):
            link = tile.select_one(".product-tile-title a[href]") or tile.select_one("a[href]")
            if not link:
                continue
            name = link.get_text(" ", strip=True)
            price_box = tile.select_one(".product-tile-price")
            disc = tile.select_one(".product-tile-price .discounted")
            orig = tile.select_one(".product-tile-price .original")
            if disc:
                price = to_price(disc.get_text())
            else:
                visual = tile.select_one(".product-tile-price .price-visual") or price_box
                price = to_price(visual.get_text()) if visual else None
            original = to_price(orig.get_text()) if (orig and disc) else None
            if original is not None and (price is None or original <= price):
                original = None
            img = tile.select_one("img.product-tile-image[src]") or tile.select_one("img[src]")
            out.append(
                Listing(
                    url=urljoin(page_url, link["href"]),
                    name=name,
                    brand=guess_brand(name),
                    price=price,
                    original_price=original,
                    image=urljoin(page_url, img["src"]) if img else None,
                )
            )
        return out

    def next_page(self, html: str, page_url: str) -> Optional[str]:
        soup = BeautifulSoup(html, "html.parser")
        tag = soup.find(["a", "link"], attrs={"rel": "next"}, href=True)
        if not tag:
            tag = next((a for a in soup.select("a[href]") if a.get_text(strip=True).lower() == "next"), None)
        return urljoin(page_url, tag["href"]) if tag else None

    def parse_detail(self, html: str, listing: Listing) -> Optional[list[str]]:
        soup = BeautifulSoup(html, "html.parser")
        radios = soup.select('input[name="size"]')
        if not radios:
            return None
        return [
            r["value"]
            for r in radios
            if r.get("value") and r.get("aria-disabled") != "true" and not r.has_attr("disabled")
        ]
