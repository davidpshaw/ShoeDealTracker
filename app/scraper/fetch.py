"""HTTP fetching with polite per-host delays, robots.txt checks, and optional Playwright."""
import os
import random
import threading
import time
from typing import Optional
from urllib import robotparser
from urllib.parse import urlsplit

import httpx

# Blank env values fall back to the defaults (docker-compose passes "" when unset).
USER_AGENT = os.environ.get("SCRAPER_USER_AGENT", "").strip() or (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0"
)
# Chromium should identify as Chrome, not Firefox.
BROWSER_USER_AGENT = os.environ.get("BROWSER_USER_AGENT", "").strip() or (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
RESPECT_ROBOTS = os.environ.get("RESPECT_ROBOTS", "1") != "0"
# Minimum seconds between requests to the same site (overridable per source).
DEFAULT_INTERVAL = float(os.environ.get("FETCH_INTERVAL", "60"))
_BLOCK_MARKERS = ("captcha", "access denied", "are you a robot", "px-captcha", "cf-chl")
_BLOCK_CODES = (401, 403, 406, 429, 503)
# Shared across Fetcher instances, so a "Test" click during a run still respects the pace.
_LAST_HIT: dict[str, float] = {}
_PACE_LOCK = threading.Lock()


class FetchError(Exception):
    def __init__(self, msg: str, blocked: bool = False):
        super().__init__(msg)
        self.blocked = blocked  # the site refused us; stop sending it more requests this run


def site_key(url: str) -> str:
    """runningwarehouse.com for www.runningwarehouse.com, so subdomains share one pace."""
    host = (urlsplit(url).hostname or "").lower()
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) > 2 else host


class Fetcher:
    def __init__(self, interval: float = DEFAULT_INTERVAL):
        self.default_interval = interval
        self._intervals: dict[str, float] = {}
        self.client = httpx.Client(
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            follow_redirects=True,
            timeout=30,
        )
        self._cache: dict[tuple[str, bool], str] = {}
        self._robots: dict[str, Optional[robotparser.RobotFileParser]] = {}
        self._pw = None
        self._browser = None
        self._context = None

    # -- public -------------------------------------------------------------

    def set_interval(self, url: str, seconds: Optional[float]) -> None:
        """Minimum seconds between requests to url's site (None = default)."""
        if seconds is None:
            self._intervals.pop(site_key(url), None)
        else:
            self._intervals[site_key(url)] = max(0.0, float(seconds))

    def get(self, url: str, js: bool = False) -> str:
        key = (url, js)
        if key in self._cache:
            return self._cache[key]
        self._check_robots(url)
        self._wait(url)
        html = self._get_js(url) if js else self._get_http(url)
        low = html[:20000].lower()
        if len(html) < 5000 and any(m in low for m in _BLOCK_MARKERS):
            raise FetchError("Got a bot-check/captcha page instead of content", blocked=True)
        self._cache[key] = html
        return html

    def close(self) -> None:
        self.client.close()
        if self._context:
            self._context.close()
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    # -- internals ----------------------------------------------------------

    def _wait(self, url: str) -> None:
        """Block until this site's interval has passed since our last request to it."""
        site = site_key(url)
        interval = self._intervals.get(site, self.default_interval)
        with _PACE_LOCK:
            last = _LAST_HIT.get(site)
            now = time.monotonic()
            # small jitter so requests don't land on an exact clock beat
            start = now if last is None else max(now, last + interval * random.uniform(1.0, 1.1))
            _LAST_HIT[site] = start  # reserve the slot before sleeping
        if start > now:
            time.sleep(start - now)

    def _check_robots(self, url: str) -> None:
        if not RESPECT_ROBOTS:
            return
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp = None
            try:
                self._wait(url)  # robots.txt counts as a request to the site too
                r = self.client.get(origin + "/robots.txt")
                if r.status_code == 200:
                    rp = robotparser.RobotFileParser()
                    rp.parse(r.text.splitlines())
            except httpx.HTTPError:
                pass
            self._robots[origin] = rp
        rp = self._robots[origin]
        if rp is not None and not rp.can_fetch(USER_AGENT, url):
            raise FetchError("Disallowed by the site's robots.txt")

    def _get_http(self, url: str) -> str:
        try:
            r = self.client.get(url)
        except httpx.HTTPError as e:
            raise FetchError(f"Request failed: {e}") from e
        if r.status_code in _BLOCK_CODES:
            raise FetchError(f"HTTP {r.status_code} - likely blocked by bot protection or rate limiting",
                             blocked=True)
        if r.status_code >= 400:
            raise FetchError(f"HTTP {r.status_code}")
        return r.text

    def _get_js(self, url: str) -> str:
        if self._browser is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as e:
                raise FetchError(
                    "This source needs JavaScript rendering but Playwright isn't installed "
                    "(build the Docker image with INSTALL_PLAYWRIGHT=true)"
                ) from e
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch()
            self._context = self._browser.new_context(user_agent=BROWSER_USER_AGENT, locale="en-US")
            # We only need the HTML: skip images, fonts and video to keep each page load light.
            self._context.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("image", "media", "font")
                else route.continue_(),
            )
        page = self._context.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if resp is not None and resp.status in _BLOCK_CODES:
                raise FetchError(f"HTTP {resp.status} - likely blocked by bot protection", blocked=True)
            try:  # retail pages rarely go fully idle (trackers), so this is best-effort
                page.wait_for_load_state("networkidle", timeout=12000)
            except Exception:
                pass
            return page.content()
        except FetchError:
            raise
        except Exception as e:  # playwright errors
            raise FetchError(f"Browser fetch failed: {e}") from e
        finally:
            page.close()
