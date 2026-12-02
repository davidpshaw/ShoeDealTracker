"""Orchestrates a scrape run: listing pages -> prefilter -> size check -> save observations."""
import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional

from sqlmodel import Session, select

from app.models import PriceObservation, Product, Rule, Run, Settings, Source, now
from app.rules import passes_price, passes_rules
from app.scraper.base import Listing, SiteAdapter, canonical_brand, guess_brand, price_hidden
from app.scraper.fetch import Fetcher, FetchError
from app.scraper.sites import get_adapter

log = logging.getLogger(__name__)
_lock = threading.Lock()
SIZE_CHECK_TTL = timedelta(days=3)


def is_running() -> bool:
    return _lock.locked()


def next_allowed(src: Source) -> Optional[datetime]:
    """When this site may be contacted again, or None if it may be contacted now."""
    if not src.last_run_at or not src.cooldown_hours:
        return None
    t = src.last_run_at + timedelta(hours=src.cooldown_hours)
    return t if t > now() else None


def collect_listings(fetcher, adapter: SiteAdapter, url: str, js: bool, max_pages: int) -> list[Listing]:
    seen: set[str] = set()
    visited: set[str] = set()
    out: list[Listing] = []
    pages = 0
    next_url: Optional[str] = url
    while next_url and pages < max_pages and next_url not in visited:
        visited.add(next_url)
        html = fetcher.get(next_url, js)
        for listing in adapter.parse_listing(html, next_url):
            if listing.url not in seen:
                seen.add(listing.url)
                out.append(listing)
        next_url = adapter.next_page(html, next_url)
        pages += 1
    return out


@dataclass
class StoreStats:
    products: int = 0
    candidates: int = 0
    checked: int = 0
    reused: int = 0
    unknown: int = 0
    detail_errors: int = 0
    blocked: Optional[str] = None  # set when the site refuses us; no more requests to it this run


def store_listings(
    session: Session,
    src: Source,
    listings: list[Listing],
    settings: Settings,
    rules: list[Rule],
    run: Run,
    *,
    fetch_detail: Optional[Callable[[Listing], Optional[list[str]]]] = None,
    max_detail: int = 0,
    keep_unseen_for: Optional[timedelta] = None,
) -> StoreStats:
    """Upsert products + price observations for one batch of listings.

    fetch_detail: returns in-stock sizes from a product page (None = never contact the site).
    keep_unseen_for: None = products missing from this batch are marked inactive (a full run);
    otherwise they stay active until unseen for this long (browser captures arrive one page at a time).
    """
    st = StoreStats(products=len(listings))
    existing = {p.url: p for p in session.exec(select(Product).where(Product.source_id == src.id))}
    for p in existing.values():
        if keep_unseen_for is None or (p.last_seen and p.last_seen < now() - keep_unseen_for):
            p.active = False

    # Size checks younger than SIZE_CHECK_TTL are reused, so the per-run budget goes to unchecked shoes.
    recent: dict[int, tuple[str, datetime]] = {}
    rows = session.exec(
        select(PriceObservation.product_id, PriceObservation.sizes_json, PriceObservation.sizes_checked_at)
        .join(Product, Product.id == PriceObservation.product_id)
        .where(Product.source_id == src.id, PriceObservation.sizes_checked_at >= now() - SIZE_CHECK_TTL)
        .order_by(PriceObservation.sizes_checked_at)
    )
    for pid, sizes_json, checked_at in rows:
        recent[pid] = (sizes_json, checked_at)

    for l in listings:
        p = existing.get(l.url) or session.exec(select(Product).where(Product.url == l.url)).first()
        if p is None:
            p = Product(source_id=src.id, url=l.url, name=l.name, first_seen_run_id=run.id)
        p.source_id = src.id
        p.name = l.name
        p.brand = canonical_brand(l.brand) or p.brand or guess_brand(l.name)
        p.image = l.image or p.image
        p.active = True
        p.last_seen = now()
        session.add(p)
        session.flush()

        sizes, checked_at = l.sizes, None
        if sizes is None and src.size_filtered and settings.size:
            sizes = [settings.size]
        if passes_rules(l.brand, l.name, rules) and (
            price_hidden(l.price, l.note) or passes_price(l.price, l.original_price, settings)
        ):
            st.candidates += 1
            if settings.size and sizes is None:
                if p.id in recent:
                    sizes_json, checked_at = recent[p.id]
                    sizes = json.loads(sizes_json)
                    st.reused += 1
                elif fetch_detail and st.checked < max_detail and not st.blocked:
                    try:
                        sizes = fetch_detail(l)
                        checked_at = now() if sizes is not None else None
                        st.checked += 1
                    except FetchError as e:
                        st.detail_errors += 1
                        log.warning("Detail fetch failed for %s: %s", l.url, e)
                        if e.blocked:
                            st.blocked = str(e)
                if sizes is None:
                    st.unknown += 1

        session.add(
            PriceObservation(
                product_id=p.id,
                run_id=run.id,
                price=l.price,
                original_price=l.original_price,
                sizes_json=json.dumps(sizes) if sizes is not None else None,
                sizes_checked_at=checked_at,
                note=l.note,
            )
        )

    src.last_count = len(listings)
    session.commit()
    return st


def run_source(session: Session, fetcher, src: Source, settings: Settings, rules: list[Rule], run: Run) -> str:
    adapter = get_adapter(src)
    js = src.needs_js or adapter.needs_js
    fetcher.set_interval(src.url, src.min_interval_s)
    listings = collect_listings(fetcher, adapter, src.url, js, settings.max_pages)
    st = store_listings(
        session, src, listings, settings, rules, run,
        fetch_detail=lambda l: adapter.parse_detail(fetcher.get(l.url, js), l),
        max_detail=settings.max_detail_fetches,
    )
    if not listings:
        return ("0 products parsed - the page may need JavaScript (tick 'needs JS') "
                "or a site-specific adapter")
    msg = f"{st.products} products, {st.candidates} pass price/rules, {st.checked} size-checked"
    if st.reused:
        msg += f" ({st.reused} recent size checks reused)"
    if st.unknown:
        msg += f", {st.unknown} with unknown size (raise 'Size checks per source' or add include rules)"
    if st.detail_errors:
        msg += f", {st.detail_errors} product-page errors"
    if st.blocked:
        msg += f". Stopped size checks after the site blocked a request ({st.blocked})"
    return msg


def run_all(
    source_ids: Optional[list[int]] = None,
    *,
    engine=None,
    fetcher_factory: Callable[[], Fetcher] = Fetcher,
) -> Optional[int]:
    """Run all enabled sources (or the given ones). Returns the run id, or None if a run is in progress."""
    if not _lock.acquire(blocking=False):
        return None
    if engine is None:
        from app.db import engine
    try:
        with Session(engine) as session:
            run = Run()
            session.add(run)
            session.commit()
            session.refresh(run)
            run_id = run.id

            settings = session.get(Settings, 1) or Settings()
            rules = list(session.exec(select(Rule)))
            q = select(Source).where(Source.id.in_(source_ids)) if source_ids else select(Source).where(Source.enabled == True)  # noqa: E712
            sources = list(session.exec(q))

            lines, failures, skipped = [], 0, 0
            fetcher = fetcher_factory()
            try:
                for src in sources:
                    src_id, src_name = src.id, src.name
                    if src.manual:
                        skipped += 1
                        lines.append(f"{src_name}: skipped - manual source, updated only by Send to tracker")
                        continue
                    wait_until = next_allowed(src)
                    if wait_until:
                        skipped += 1
                        lines.append(f"{src_name}: skipped - checked {src.last_run_at:%b %d %H:%M}, "
                                     f"next check allowed after {wait_until:%b %d %H:%M}")
                        continue
                    try:
                        msg = run_source(session, fetcher, src, settings, rules, run)
                        ok = True
                    except Exception as e:  # keep going with other sources
                        log.exception("Source %s failed", src_name)
                        session.rollback()
                        msg, ok = f"ERROR: {e}", False
                        failures += 1
                    src = session.get(Source, src_id)
                    src.last_status, src.last_ok, src.last_run_at = msg, ok, now()
                    if ok:
                        src.last_run_id = run_id
                    session.add(src)
                    session.commit()
                    lines.append(f"{src_name}: {msg}")
            finally:
                fetcher.close()

            run = session.get(Run, run_id)
            run.finished_at = now()
            attempted = len(sources) - skipped
            if sources and not attempted:
                run.status = "skipped"
            elif not failures:
                run.status = "ok"
            else:
                run.status = "failed" if failures == attempted else "partial"
            run.log = "\n".join(lines) or "No enabled sources."
            session.add(run)
            session.commit()
            return run_id
    finally:
        _lock.release()
