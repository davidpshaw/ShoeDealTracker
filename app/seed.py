"""Load sources from a text file of URLs (one per line).

    python -m app.seed path/to/urls.txt

Existing URLs are skipped. Known retailers get sensible defaults based on how they responded
to a plain fetch when this was written; sites known to block plain fetches start disabled.
"""
import re
import sys
from urllib.parse import urlsplit

from sqlmodel import Session, select

from app.db import engine, init_db
from app.models import Source

# domain -> (display name, notes / defaults)
_BLOCKED = "Blocked by bot protection even in a real browser (Dec 2026) - check this one manually"
KNOWN = {
    "rei.com": ("REI", {}),
    "runningwarehouse.com": ("Running Warehouse", {"needs_js": True}),
    "fleetfeet.com": ("Fleet Feet", {"needs_js": True}),
    "nordstromrack.com": ("Nordstrom Rack", {"enabled": False, "last_status": _BLOCKED}),
    "roadrunnersports.com": ("Road Runner Sports", {"enabled": False,
        "last_status": "Cloudflare challenge (intermittent, even in a real browser) - check manually"}),
    "joesnewbalanceoutlet.com": ("Joe's New Balance Outlet", {"enabled": False, "last_status": _BLOCKED}),
    "dickssportinggoods.com": ("Dick's Sporting Goods", {"enabled": False, "last_status": _BLOCKED}),
    "sierra.com": ("Sierra", {"enabled": False, "last_status": _BLOCKED}),
    "ebay.com": ("eBay", {"enabled": False,
        "last_status": "Blocked (HTTP 403) - eBay's official Browse API (free developer key) is the route"}),
}

# Size facets in retailer URLs, e.g. Fleet Feet "shoeSize=12", REI "size:12", Sierra "shoe size!12", Nordstrom "shoes_12", Dick's "5212:12.0"
_SIZE_IN_URL = re.compile(r"((?:^|[;=])5212(?::|%3A)\d|size&prefv\d=\d|(?<![a-z])size=\d{1,2}(\.[05])?(&|$)|shoesize=\d|size(%3a|:|!|%21|%20)|shoe%20size|shoes_\d|%(25)?3A\d{1,2}\.\d%(25)?3B)", re.I)


def source_for(url: str) -> Source:
    host = urlsplit(url).netloc.lower().removeprefix("www.")
    name, opts = KNOWN.get(host, (host, {}))
    homepage = urlsplit(url).path in ("", "/") and not urlsplit(url).query
    if homepage:
        name += " (homepage - replace with a sale/category URL)"
        opts = {**opts, "enabled": False}
    return Source(name=name, url=url, size_filtered=bool(_SIZE_IN_URL.search(url)), **opts)


def main(path: str) -> None:
    init_db()
    urls = [u.strip() for u in open(path, encoding="utf-8") if u.strip() and not u.startswith("#")]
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
    main(sys.argv[1] if len(sys.argv) > 1 else "urls.txt")
