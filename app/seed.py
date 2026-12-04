"""Default sources, and what each known retailer needs (Playwright, or Send to tracker).

A new database is filled from the bundled sources.txt on first start. To load more URLs (one per line):

    python -m app.seed path/to/urls.txt

Existing URLs are skipped.
"""
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from sqlmodel import Session, select

from app.db import engine, init_db
from app.models import Source

DEFAULT_SOURCES = Path(__file__).parent / "sources.txt"

# domain -> (display name, source defaults).
# needs_js: fetched with Playwright. manual: blocks automated checks, so it's updated by Send to tracker.
KNOWN = {
    "rei.com": ("REI", {"manual": True}),
    "runningwarehouse.com": ("Running Warehouse", {"needs_js": True}),
    "fleetfeet.com": ("Fleet Feet", {"needs_js": True}),
    "nordstromrack.com": ("Nordstrom Rack", {"manual": True}),
    "roadrunnersports.com": ("Road Runner Sports", {"manual": True}),
    "joesnewbalanceoutlet.com": ("Joe's New Balance Outlet", {"manual": True}),
    "dickssportinggoods.com": ("Dick's Sporting Goods", {"manual": True}),
    "sierra.com": ("Sierra", {"manual": True}),
    "simon.com": ("ShopSimon", {"manual": True}),
    "ebay.com": ("eBay", {"enabled": False,
        "last_status": "Blocked (HTTP 403) - eBay's official Browse API (free developer key) is the route"}),
}

# Size facets in retailer URLs, e.g. Fleet Feet "shoeSize=12", REI "size:12", Sierra "shoe size!12", Nordstrom "shoes_12", Dick's "5212:12.0",
# ShopSimon "ShoeSize=US%252012"
_SIZE_IN_URL = re.compile(r"((?:^|[;=])5212(?::|%3A)\d|size&prefv\d=\d|(?<![a-z])size=\d{1,2}(\.[05])?(&|$)|shoesize=(?:us(?:%(?:25)?20|\+))?\d|size(%3a|:|!|%21|%20)|shoe%20size|shoes_\d|%(25)?3A\d{1,2}\.\d%(25)?3B)", re.I)


def known_site(url: str) -> tuple[str, dict]:
    """(display name, source defaults) for this URL's site."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return next((v for d, v in KNOWN.items() if host == d or host.endswith("." + d)), (host, {}))


def apply_site_needs(src: Source) -> None:
    """Turn on Playwright / manual if the source's site is known to need it."""
    opts = known_site(src.url)[1]
    src.needs_js = src.needs_js or opts.get("needs_js", False)
    src.manual = src.manual or opts.get("manual", False)


def source_for(url: str) -> Source:
    name, opts = known_site(url)
    homepage = urlsplit(url).path in ("", "/") and not urlsplit(url).query
    if homepage:
        name += " (homepage - replace with a sale/category URL)"
        opts = {**opts, "enabled": False}
    return Source(name=name, url=url, size_filtered=bool(_SIZE_IN_URL.search(url)), **opts)


def read_urls(path: str | Path) -> list[str]:
    lines = (line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def seed_defaults(eng=None) -> None:
    """Once per database: add the default sources if there are none, else fill in what existing ones need.

    PRAGMA user_version records that it's done, so later edits and deletions are kept.
    """
    with Session(eng or engine) as s:
        conn = s.connection()
        if conn.exec_driver_sql("PRAGMA user_version").scalar():
            return
        sources = list(s.exec(select(Source)))
        for src in sources:
            was_manual = src.manual
            apply_site_needs(src)
            # Earlier versions loaded blocked sites disabled; as manual sources they can be on.
            if src.manual and not was_manual and src.last_run_at is None and urlsplit(src.url).path not in ("", "/"):
                src.enabled, src.last_status = True, None
            s.add(src)
        if not sources:
            s.add_all(source_for(url) for url in read_urls(DEFAULT_SOURCES))
        s.flush()
        conn.exec_driver_sql("PRAGMA user_version = 1")
        s.commit()


def main(path: str | Path) -> None:
    init_db()
    seed_defaults()
    urls = read_urls(path)
    with Session(engine) as s:
        existing = set(s.exec(select(Source.url)))
        for url in urls:
            if url in existing:
                print(f"skip (exists): {url}")
                continue
            src = source_for(url)
            s.add(src)
            print(f"added: {src.name} [{'on' if src.enabled else 'off'}{', size-filtered' if src.size_filtered else ''}]")
        s.commit()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SOURCES)
