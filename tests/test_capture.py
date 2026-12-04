"""Send to tracker: pages posted from the user's browser."""
import json
from urllib.parse import unquote, urlencode

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import capture
from app.db import get_session, init_db
from app.deals import build_deals
from app.models import Product, Run, Settings, Source
from app.scraper import runner

PAGE = "https://shop.example.com/mens/running/sale?size=12"


def _jsonld_page(*items):
    products = [
        {"@type": "Product", "name": n, "brand": {"name": b}, "url": f"https://shop.example.com/p/{n.lower().replace(' ', '-')}",
         "offers": {"@type": "Offer", "price": p, "priceCurrency": "USD",
                    "priceSpecification": {"@type": "UnitPriceSpecification", "priceType":
                                           "https://schema.org/StrikethroughPrice", "price": was}}}
        for n, b, p, was in items
    ]
    return f'<html><script type="application/ld+json">{json.dumps({"@graph": products})}</script></html>'


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(capture, "capture_dir", lambda: tmp_path)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    with Session(engine) as s:
        st = s.get(Settings, 1)
        st.size, st.min_discount_pct = "12", 20
        s.add(st)
        s.commit()
    return engine


def test_capture_creates_manual_source_with_deals(tmp_path, monkeypatch):
    engine = setup(tmp_path, monkeypatch)
    html = _jsonld_page(("Ghost 17", "Brooks", 100, 145), ("Rebel v5", "New Balance", 130, 140))
    with Session(engine) as s:
        r = capture.ingest(s, PAGE, html)
        assert r.created and r.source.manual and r.source.enabled
        assert r.products == 2 and r.candidates == 1 and r.size_filtered
        assert r.saved_as is not None and r.saved_as.read_text() == f"<!-- sent-from: {PAGE} -->\n{html}"
        deals = build_deals(s)
        assert [d.product.name for d in deals] == ["Ghost 17"]
        assert deals[0].size_status == "yes" and deals[0].is_new

        # Page 2 arrives later: page-1 shoes stay listed (captures come one page at a time).
        capture.ingest(s, PAGE + "&page=2", _jsonld_page(("Clifton 9", "HOKA", 99, 145)))
        assert len(list(s.exec(select(Source)))) == 1  # same site -> same source
        assert sorted(d.product.name for d in build_deals(s)) == ["Clifton 9", "Ghost 17"]


def test_unparsed_page_is_saved_and_blocked_source_becomes_manual(tmp_path, monkeypatch):
    engine = setup(tmp_path, monkeypatch)
    url = "https://www.sierra.com/mens-running-shoes~d~395/"
    with Session(engine) as s:
        s.add(Source(name="Sierra", url=url, enabled=False, last_ok=False))
        s.commit()
        r = capture.ingest(s, url, "<html><div class='tile'>no structured data</div></html>")
        assert not r.created and r.products == 0
        assert r.source.manual and r.source.enabled and r.source.last_ok is False
        assert r.saved_as.name.startswith("sierra.com-")
        assert s.exec(select(Run)).first().status == "failed"


def test_runs_never_contact_manual_sources(tmp_path, monkeypatch):
    engine = setup(tmp_path, monkeypatch)
    with Session(engine) as s:
        s.add(Source(name="Joe's", url="https://www.joesnewbalanceoutlet.com/sale", manual=True, cooldown_hours=0))
        s.commit()

    class NoFetch:
        def get(self, url, js=False):
            raise AssertionError(f"contacted {url}")

        def set_interval(self, url, seconds):
            pass

        def close(self):
            pass

    rid = runner.run_all(engine=engine, fetcher_factory=NoFetch)
    rid2 = runner.run_all([1], engine=engine, fetcher_factory=NoFetch)  # the per-source Run button
    with Session(engine) as s:
        for r in (rid, rid2):
            run = s.get(Run, r)
            assert run.status == "skipped" and "manual source" in run.log


def test_capture_endpoint_checks_token(tmp_path, monkeypatch):
    from app.main import _bookmarklet, app

    engine = setup(tmp_path, monkeypatch)

    def session_override():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = session_override
    try:
        client = TestClient(app)  # no context manager: skip the lifespan (real DB, scheduler)
        with Session(engine) as s:
            token = s.get(Settings, 1).capture_token
        html = _jsonld_page(("Ghost 17", "Brooks", 100, 145))
        hdr = {"Content-Type": "application/x-www-form-urlencoded"}

        bad = client.post("/capture", content=urlencode({"token": "nope", "url": PAGE, "html": html}), headers=hdr)
        assert bad.status_code == 403
        ok = client.post("/capture", content=urlencode({"token": token, "url": PAGE, "html": html}), headers=hdr)
        assert ok.status_code == 200 and "Added <b>1</b> shoes" in ok.text
        with Session(engine) as s:
            assert len(list(s.exec(select(Product)))) == 1

        bm = _bookmarklet("http://localhost:8000", token)
        assert bm.startswith("javascript:")
        js = unquote(bm)
        assert "'http://localhost:8000'" in js and "/receive" in js and "/capture" in js
        assert token in js and "outerHTML" in js and "postMessage" in js
        recv = client.get("/receive")
        assert recv.status_code == 200 and "shoe-tracker-ready" in recv.text and token in recv.text
    finally:
        app.dependency_overrides.clear()


def test_reprocess_saved_capture(tmp_path, monkeypatch):
    engine = setup(tmp_path, monkeypatch)
    html = _jsonld_page(("Ghost 17", "Brooks", 100, 145))
    with Session(engine) as s:
        first = capture.ingest(s, PAGE, html)
        again = capture.reprocess(s, first.saved_as)  # URL comes from the saved file's header
        assert again.source.id == first.source.id and again.products == 1 and again.saved_as is None
        assert len(list(tmp_path.glob("*.html"))) == 1  # reprocessing doesn't save another copy


def test_homepage_source_takes_sent_page_url(tmp_path, monkeypatch):
    engine = setup(tmp_path, monkeypatch)
    with Session(engine) as s:
        s.add(Source(name="Joe's New Balance Outlet (homepage - replace with a sale/category URL)",
                     url="https://www.joesnewbalanceoutlet.com/", enabled=False))
        s.commit()
        url = "https://www.joesnewbalanceoutlet.com/men/shoes/running/?prefn1=mensFootwearSize&prefv1=12"
        r = capture.ingest(s, url, "<html></html>")
        assert r.source.url == url and r.source.name == "Joe's New Balance Outlet" and r.source.size_filtered


def test_shopsimon_page_creates_named_size_filtered_source(tmp_path, monkeypatch):
    from pathlib import Path

    engine = setup(tmp_path, monkeypatch)
    html = (Path(__file__).parent / "fixtures" / "shopsimon_listing.html").read_text(encoding="utf-8")
    with Session(engine) as s:
        r = capture.ingest(s, "https://shop.simon.com/collections/men-shoes-athletic?ShoeSize=US%252012&page=1", html)
        assert r.source.name == "ShopSimon" and r.adapter.key == "shopsimon"
        assert r.products == 4 and r.size_filtered
        assert all(d.size_status == "yes" for d in build_deals(s))


def test_deals_expire_a_week_after_last_seen_without_a_new_page(tmp_path, monkeypatch):
    from datetime import timedelta

    engine = setup(tmp_path, monkeypatch)
    with Session(engine) as s:
        capture.ingest(s, PAGE, _jsonld_page(("Ghost 17", "Brooks", 100, 145), ("Clifton 9", "HOKA", 99, 145)))
        ghost = s.exec(select(Product).where(Product.name == "Ghost 17")).one()
        clifton = s.exec(select(Product).where(Product.name == "Clifton 9")).one()
        ghost.last_seen -= timedelta(days=7, minutes=1)
        clifton.last_seen -= timedelta(days=6)
        s.add_all([ghost, clifton])
        s.commit()
        assert [d.product.name for d in build_deals(s)] == ["Clifton 9"]

        capture.ingest(s, PAGE, _jsonld_page(("Ghost 17", "Brooks", 90, 145)))  # back on sale, history kept
        back = next(d for d in build_deals(s) if d.product.name == "Ghost 17")
        assert back.history == [100, 90]
