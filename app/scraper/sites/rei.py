"""REI: category/search pages embed results as JSON in <script id="initial-props">.

Product pages are behind bot protection (HTTP 403 to plain fetches), so size checks rely on
the source URL's own size filter (tick "URL already filtered to my size").
"""
import json
from typing import Optional
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.scraper.base import Listing, SiteAdapter
from app.scraper.generic import to_price


class REIAdapter(SiteAdapter):
    key = "rei"
    label = "REI"
    domains = ("rei.com",)

    def _search_results(self, html: str) -> Optional[dict]:
        tag = BeautifulSoup(html, "html.parser").find("script", id="initial-props")
        if not tag or not tag.string:
            return None
        try:
            return json.loads(tag.string)["ProductSearch"]["products"]["searchResults"]
        except (ValueError, KeyError, TypeError):
            return None

    def parse_listing(self, html: str, page_url: str) -> list[Listing]:
        sr = self._search_results(html)
        if not sr:
            return []
        out = []
        for r in sr.get("results") or []:
            link, title = r.get("link"), r.get("cleanTitle") or r.get("title")
            if not link or not title:
                continue
            dp = r.get("displayPrice") or {}
            price = to_price(dp.get("min"))
            original = to_price(dp.get("compareAt")) or to_price(r.get("regularPrice"))
            if original is not None and (price is None or original <= price):
                original = None
            out.append(
                Listing(
                    url=urljoin("https://www.rei.com", link),
                    name=title,
                    brand=r.get("brand"),
                    price=price,
                    original_price=original,
                    image=r.get("thumbnailImageLink"),
                )
            )
        return out

    def next_page(self, html: str, page_url: str) -> Optional[str]:
        sr = self._search_results(html) or {}
        try:
            page = int((sr.get("searchRequest") or {}).get("page") or 1)
            total = int((sr.get("pagination") or {}).get("totalPages") or 1)
        except (TypeError, ValueError):
            return None
        if page >= total:
            return None
        parts = urlsplit(page_url)
        qs = parse_qs(parts.query, keep_blank_values=True)
        qs["page"] = [str(page + 1)]
        return urlunsplit(parts._replace(query=urlencode(qs, doseq=True)))
