from datetime import datetime
from typing import Optional

from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Source(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    url: str
    adapter: str = "auto"  # "auto", "generic", or a site adapter key
    enabled: bool = True
    needs_js: bool = False
    # The URL itself filters to the user's size, so every result counts as in-stock in that size.
    size_filtered: bool = False
    # Minimum seconds between requests to this site (listing pages, product pages, robots.txt).
    min_interval_s: int = 60
    # After a run contacts this site, leave it alone for this many hours (0 = no wait).
    cooldown_hours: float = 8
    # Updated only by pages sent from the user's own browser ("Send to tracker"); never fetched.
    manual: bool = False
    last_run_id: Optional[int] = None  # last *successful* run
    last_run_at: Optional[NaiveDatetime] = None
    last_status: Optional[str] = None
    last_ok: Optional[bool] = None
    last_count: int = 0


class Settings(SQLModel, table=True):
    id: int = Field(default=1, primary_key=True)
    gender: str = "mens"  # mens | womens
    size: str = ""  # e.g. "10.5"; blank = don't filter on size
    width: str = "regular"  # any | narrow | regular | wide | xwide
    max_price: Optional[float] = None
    min_discount_pct: Optional[float] = None
    match_mode: str = "either"  # either | both (how max price & min discount combine)
    run_hour: int = 6
    run_minute: int = 0
    max_pages: int = 5  # listing pages followed per source
    max_detail_fetches: int = 150  # product pages fetched per source for size checks
    # Secret in the "Send to tracker" bookmark so other websites can't post captures.
    capture_token: str = ""


class Rule(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str  # include | exclude
    field: str = "any"  # brand | name | any
    pattern: str


class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="source.id", index=True)
    url: str = Field(unique=True, index=True)
    name: str
    brand: Optional[str] = None
    image: Optional[str] = None
    active: bool = True  # still listed as of the source's last successful run
    first_seen: NaiveDatetime = Field(default_factory=now)
    first_seen_run_id: Optional[int] = None
    last_seen: NaiveDatetime = Field(default_factory=now)


class PriceObservation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="product.id", index=True)
    run_id: Optional[int] = None
    seen_at: NaiveDatetime = Field(default_factory=now)
    price: Optional[float] = None
    original_price: Optional[float] = None
    sizes_json: Optional[str] = None  # JSON list of in-stock size labels; NULL = not checked
    sizes_checked_at: Optional[NaiveDatetime] = None  # when sizes_json was actually fetched
    note: Optional[str] = None  # how the price was derived, e.g. an in-bag promotion


class Run(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    started_at: NaiveDatetime = Field(default_factory=now)
    finished_at: Optional[NaiveDatetime] = None
    status: str = "running"  # running | ok | partial | failed
    log: str = ""
