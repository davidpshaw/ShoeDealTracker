"""Default sources and per-site needs (Playwright / Send to tracker)."""
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app.db import init_db
from app.models import Source
from app.seed import seed_defaults


def _engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    return engine


def test_new_database_gets_default_sources():
    engine = _engine()
    seed_defaults(engine)
    with Session(engine) as s:
        by_name = {x.name: x for x in s.exec(select(Source))}
        assert {n for n, x in by_name.items() if x.needs_js} == {"Running Warehouse", "Fleet Feet"}
        assert {n for n, x in by_name.items() if x.manual} == {
            "REI", "Nordstrom Rack", "Road Runner Sports", "Joe's New Balance Outlet", "Dick's Sporting Goods", "Sierra",
            "ShopSimon"}
        assert {n for n, x in by_name.items() if not x.enabled} == {"eBay"}
        for x in by_name.values():
            s.delete(x)
        s.commit()
    seed_defaults(engine)  # deleted sources don't come back on restart
    with Session(engine) as s:
        assert not list(s.exec(select(Source)))


def test_existing_sources_are_updated_once():
    engine = _engine()
    with Session(engine) as s:
        s.add(Source(name="FF", url="https://www.fleetfeet.com/browse/shoes/mens"))
        s.add(Source(name="Sierra", url="https://www.sierra.com/mens-running-shoes/", enabled=False, last_status="Blocked"))
        s.add(Source(name="Other", url="https://shop.example.com/sale"))
        s.commit()
    seed_defaults(engine)
    with Session(engine) as s:
        ff, sierra, other = s.exec(select(Source).order_by(Source.id))
        assert ff.needs_js and not ff.manual
        assert sierra.manual and sierra.enabled and sierra.last_status is None
        assert not other.needs_js and not other.manual
        sierra.manual = False
        s.add(sierra)
        s.commit()
    seed_defaults(engine)  # the user's own change is kept
    with Session(engine) as s:
        assert not s.exec(select(Source).where(Source.name == "Sierra")).one().manual
