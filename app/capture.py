"""'Send to tracker': store a page the user loaded in their own browser.

The tracker never contacts the site for these. The bookmark posts the page's rendered HTML
here, it's parsed with the site's adapter (or the generic JSON-LD one), and the deals land in the
same dashboard/price history as fetched sources. Every capture is also saved to data/captures/ so
a site-specific parser can be written from real markup.
"""
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from sqlmodel import Session, select

from app.db import DATABASE_URL
from app.models import Rule, Run, Settings, Source, now
from app.scraper.base import SiteAdapter
from app.scraper.fetch import site_key
from app.scraper.runner import store_listings
from app.scraper.sites import get_adapter
from app.seed import KNOWN, _SIZE_IN_URL

# Products from a manual source stay listed until they haven't been in any sent page for this long.
KEEP_UNSEEN = timedelta(days=7)
KEEP_CAPTURES_PER_SITE = 5


def capture_dir() -> Path:
    if DATABASE_URL.startswith("sqlite:///"):
        return Path(DATABASE_URL.removeprefix("sqlite:///")).parent / "captures"
    return Path("data/captures")


@dataclass
class CaptureResult:
    source: Source
    adapter: SiteAdapter
    created: bool
    products: int
    candidates: int
    size_filtered: bool
    saved_as: Optional[Path]
    message: str


def find_source(session: Session, url: str) -> tuple[Source, bool]:
    """The source for this page: same URL, else the same site (closest path), else a new one."""
    site = site_key(url)
    same_site = [s for s in session.exec(select(Source)) if site_key(s.url) == site]
    for s in same_site:
        if s.url.rstrip("/") == url.rstrip("/"):
            return s, False
    if same_site:
        path = urlsplit(url).path

        def common(s: Source) -> int:
            other = urlsplit(s.url).path
            n = 0
            while n < min(len(path), len(other)) and path[n] == other[n]:
                n += 1
            return n

        return max(same_site, key=common), False
    known = next((v for k, v in KNOWN.items() if site.endswith(k)), None)
    name = known[0] if known else site
    return Source(name=name, url=url, manual=True, size_filtered=bool(_SIZE_IN_URL.search(url))), True


_FROM = re.compile(r"^<!-- sent-from: (\S+) -->\n")


def _save_html(site: str, html: str, url: str = "") -> Optional[Path]:
    try:
        d = capture_dir()
        d.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^a-z0-9.-]", "_", site.lower())
        path = d / f"{safe}-{now():%Y%m%d-%H%M%S}.html"
        path.write_text(f"<!-- sent-from: {url} -->\n{html}" if url else html, encoding="utf-8")
        for old in sorted(d.glob(f"{safe}-*.html"))[:-KEEP_CAPTURES_PER_SITE]:
            old.unlink(missing_ok=True)
        return path
    except OSError:
        return None


def ingest(session: Session, url: str, html: str, save: bool = True) -> CaptureResult:
    src, created = find_source(session, url)
    # A site the tracker can't (or shouldn't) fetch becomes manual: only sent pages update it.
    if created or not src.enabled or src.last_ok is False:
        src.manual, src.enabled = True, True
    # A source seeded with a bare homepage takes the address of the first real page sent.
    if urlsplit(src.url).path in ("", "/") and urlsplit(url).path not in ("", "/"):
        src.url = url
        src.name = re.sub(r"\s*\(homepage[^)]*\)", "", src.name).strip() or src.name
        src.size_filtered = bool(_SIZE_IN_URL.search(url))
    session.add(src)
    session.commit()
    session.refresh(src)

    settings = session.get(Settings, 1) or Settings()
    rules = list(session.exec(select(Rule)))
    adapter = get_adapter(src)
    listings = adapter.parse_listing(html, url)
    size_filtered = bool(src.size_filtered or _SIZE_IN_URL.search(url))
    if size_filtered and settings.size:
        for l in listings:
            if l.sizes is None:
                l.sizes = [settings.size]

    saved = _save_html(site_key(url), html, url) if save else None
    run = Run(status="ok")
    session.add(run)
    session.commit()
    session.refresh(run)

    st = store_listings(session, src, listings, settings, rules, run, keep_unseen_for=KEEP_UNSEEN)
    if listings:
        msg = f"Sent from browser: {st.products} products, {st.candidates} pass price/rules"
        if st.unknown:
            msg += f", {st.unknown} with unknown size"
    else:
        msg = "Sent from browser: 0 products found - this site needs a parser (page saved for it)"

    src = session.get(Source, src.id)
    src.last_status, src.last_ok, src.last_run_at = msg, bool(listings), now()
    src.last_run_id = run.id
    session.add(src)
    run = session.get(Run, run.id)
    run.finished_at = now()
    run.status = "ok" if listings else "failed"
    run.log = f"{src.name}: {msg}\nPage: {url}" + (f"\nSaved: {saved.name}" if saved else "")
    session.add(run)
    session.commit()
    session.refresh(src)
    return CaptureResult(src, adapter, created, st.products, st.candidates, size_filtered, saved, msg)


def reprocess(session: Session, path: Path, url: Optional[str] = None) -> CaptureResult:
    """Re-run a saved page through the current parsers (e.g. after adding a site parser)."""
    text = path.read_text(encoding="utf-8")
    m = _FROM.match(text)
    if m:
        url, text = url or m.group(1), text[m.end():]
    if not url:
        raise ValueError(f"{path.name}: no sent-from URL recorded; pass the page URL")
    return ingest(session, url, text, save=False)


if __name__ == "__main__":  # python -m app.capture FILE [URL]
    import sys

    from app.db import engine, init_db

    init_db()
    with Session(engine) as s:
        r = reprocess(s, Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else None)
        print(f"{r.source.name}: {r.message}")
