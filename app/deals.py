"""Builds the dashboard's deal list from the latest observations, applying current settings live."""
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional

from sqlmodel import Session, select

from app.models import PriceObservation, Product, Rule, Settings, Source, now
from app.rules import discount_pct, passes_price, passes_rules, size_matches
from app.scraper.base import price_hidden

# Shoes leave the Deals page this long after they were last seen on their site.
KEEP_UNSEEN = timedelta(days=7)


@dataclass
class Deal:
    product: Product
    source: Source
    price: Optional[float]
    original_price: Optional[float]
    discount: float
    size_status: str  # yes | unknown | n/a
    is_new: bool
    dropped_from: Optional[float]
    history: list[float] = field(default_factory=list)
    variants: int = 1  # colorways of the same shoe collapsed into this card
    note: Optional[str] = None


@dataclass
class DealList:
    deals: list[Deal]
    hidden_unknown: int = 0  # matched price/rules but size availability not yet known

    def __iter__(self):
        return iter(self.deals)

    def __len__(self):
        return len(self.deals)

    def __getitem__(self, i):
        return self.deals[i]


def _collapse_colorways(deals: list[Deal]) -> list[Deal]:
    """Many retailers list each color as its own product; show one card per shoe (cheapest)."""
    groups: dict[tuple, list[Deal]] = defaultdict(list)
    for d in deals:
        key = (d.source.id, (d.product.brand or "").lower(), d.product.name.strip().lower(), d.size_status)
        groups[key].append(d)
    out = []
    for group in groups.values():
        best = min(group, key=lambda d: (d.price is None, d.price or 0, -d.discount))
        best.variants = len(group)
        best.is_new = any(d.is_new for d in group)
        out.append(best)
    return out


def build_deals(
    session: Session,
    sort: str = "discount",
    source_id: Optional[int] = None,
    show_unknown: bool = False,
) -> DealList:
    settings = session.get(Settings, 1) or Settings()
    rules = list(session.exec(select(Rule)))
    sources = {s.id: s for s in session.exec(select(Source))}

    q = select(Product).where(Product.active == True, Product.last_seen >= now() - KEEP_UNSEEN)  # noqa: E712
    if source_id:
        q = q.where(Product.source_id == source_id)
    products = list(session.exec(q))
    if not products:
        return DealList([])

    obs_by_product: dict[int, list[PriceObservation]] = defaultdict(list)
    obs_q = (
        select(PriceObservation)
        .where(PriceObservation.product_id.in_([p.id for p in products]))
        .order_by(PriceObservation.seen_at, PriceObservation.id)
    )
    for o in session.exec(obs_q):
        obs_by_product[o.product_id].append(o)

    deals = []
    hidden_unknown = 0
    for p in products:
        hist = obs_by_product.get(p.id)
        src = sources.get(p.source_id)
        if not hist or src is None or not src.enabled:
            continue
        last = hist[-1]
        if not passes_rules(p.brand, p.name, rules):
            continue
        hidden_price = price_hidden(last.price, last.note)
        if not hidden_price and not passes_price(last.price, last.original_price, settings):
            continue

        if settings.size:
            if last.sizes_json is None:
                if not show_unknown:
                    hidden_unknown += 1
                    continue
                size_status = "unknown"
            elif size_matches(json.loads(last.sizes_json), settings.size, settings.width,
                              settings.gender, p.name):
                size_status = "yes"
            else:
                continue
        else:
            size_status = "n/a"

        prev = next((o.price for o in reversed(hist[:-1]) if o.price is not None), None)
        dropped = prev if (prev is not None and last.price is not None and last.price < prev) else None
        deals.append(
            Deal(
                product=p,
                source=src,
                price=last.price,
                original_price=last.original_price,
                discount=discount_pct(last.price, last.original_price),
                size_status=size_status,
                is_new=p.first_seen_run_id is not None and p.first_seen_run_id == src.last_run_id,
                dropped_from=dropped,
                history=[o.price for o in hist if o.price is not None],
                note=last.note,
            )
        )

    deals = _collapse_colorways(deals)
    if sort == "price":
        deals.sort(key=lambda d: (d.price is None, d.price or 0))
    elif sort == "newest":
        deals.sort(key=lambda d: d.product.first_seen, reverse=True)
    else:
        deals.sort(key=lambda d: (d.discount, -(d.price or 0)), reverse=True)
    return DealList(deals, hidden_unknown)


_TOKEN = re.compile(r'(-?)"([^"]+)"|(-?)([^\s"]+)')


def parse_search(q: str) -> tuple[list[list[str]], list[str]]:
    """'EVO or Adizero, Ghost 17 -spike' -> ([['evo'], ['adizero'], ['ghost', '17']], ['spike']).

    Groups split on "or", "|" or commas match if any group matches; words in a group must all
    match; "quoted phrases" stay together; -word excludes.
    """
    groups, excludes = [], []
    for part in re.split(r",|\||\s+or\s+", q or "", flags=re.I):
        words = []
        for m in _TOKEN.finditer(part):
            neg = m.group(1) or m.group(3)
            term = (m.group(2) or m.group(4) or "").strip().lower()
            if not term or term == "or":
                continue
            (excludes if neg else words).append(term)
        if words:
            groups.append(words)
    return groups, excludes


def _has(text: str, term: str) -> bool:
    # whole words: "rebel" hits "Rebel v5" but not "Rebellion"; "cloud*" is a prefix match
    if term.endswith("*"):
        pat = re.escape(term.rstrip("*"))
    else:
        pat = re.escape(term) + r"(?![a-z0-9])"
    return re.search(r"(?<![a-z0-9])" + pat, text) is not None


def filter_deals(deals: DealList, q: str = "", brands=(), site_ids=None) -> DealList:
    groups, excludes = parse_search(q)
    wanted = {b.lower() for b in brands if b}
    out = []
    for d in deals:
        if site_ids is not None and d.source.id not in site_ids:
            continue
        if wanted and (d.product.brand or "").lower() not in wanted:
            continue
        text = f"{d.product.brand or ''} {d.product.name}".lower()
        if any(_has(text, t) for t in excludes):
            continue
        if groups and not any(all(_has(text, t) for t in g) for g in groups):
            continue
        out.append(d)
    return DealList(out, deals.hidden_unknown)


def sparkline(values: list[float], width: int = 120, height: int = 28) -> str:
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    step = width / (len(values) - 1)
    pts = " ".join(
        f"{i * step:.1f},{height - 3 - (v - lo) / span * (height - 6):.1f}" for i, v in enumerate(values)
    )
    return (
        f'<svg class="spark" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="price history"><polyline points="{pts}" /></svg>'
    )
