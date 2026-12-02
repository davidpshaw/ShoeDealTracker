import os
import secrets
from pathlib import Path

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app.models import Settings

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/shoes.db")


def make_engine(url: str = DATABASE_URL):
    if url.startswith("sqlite:///") and ":memory:" not in url:
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _sqlite_pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return eng


engine = make_engine()


# Columns added after the first release: (table, column, SQL type + default).
_ADDED_COLUMNS = [
    ("source", "min_interval_s", "INTEGER NOT NULL DEFAULT 60"),
    ("source", "cooldown_hours", "FLOAT NOT NULL DEFAULT 8"),
    ("source", "manual", "BOOLEAN NOT NULL DEFAULT 0"),
    ("settings", "capture_token", "VARCHAR NOT NULL DEFAULT ''"),
    ("priceobservation", "note", "VARCHAR"),
]


def _migrate(eng) -> None:
    """create_all doesn't add new columns to existing SQLite tables, so add them here."""
    with eng.begin() as conn:
        for table, col, ddl in _ADDED_COLUMNS:
            cols = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            if cols and col not in cols:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def _normalize_brands(eng) -> None:
    """Re-spell stored brands with the current rules (and fill missing ones from the name)."""
    from app.scraper.base import canonical_brand, guess_brand

    with eng.begin() as conn:
        rows = conn.exec_driver_sql("SELECT id, brand, name FROM product").fetchall()
        for pid, brand, name in rows:
            new = canonical_brand(brand) or guess_brand(name or "")
            if new != brand:
                conn.exec_driver_sql("UPDATE product SET brand = ? WHERE id = ?", (new, pid))


def init_db(eng=None) -> None:
    eng = eng or engine
    SQLModel.metadata.create_all(eng)
    _migrate(eng)
    _normalize_brands(eng)
    with Session(eng) as s:
        st = s.get(Settings, 1) or Settings(id=1)
        if not st.capture_token:
            st.capture_token = secrets.token_urlsafe(16)
        s.add(st)
        s.commit()


def get_session():
    with Session(engine) as session:
        yield session
