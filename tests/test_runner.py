"""End-to-end run with a fake adapter/fetcher against an in-memory DB."""
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.db import init_db
from app.deals import build_deals
from app.models import Rule, Run, Settings, Source
from app.scraper import runner
from app.scraper.base import Listing, SiteAdapter
from app.scraper.sites import ADAPTERS


class FakeAdapter(SiteAdapter):
    key = "fake"
    label = "Fake"
    catalog: list[Listing] = []
    detail_sizes: dict[str, list[str]] = {}

    def parse_listing(self, html, page_url):
        return [Listing(**vars(l)) for l in self.catalog]

    def parse_detail(self, html, listing):
        return self.detail_sizes.get(listing.url)


class FakeFetcher:
    def __init__(self):
        self.urls = []

    def get(self, url, js=False):
        self.urls.append(url)
        return "<html></html>"

    def set_interval(self, url, seconds):
        pass

    def close(self):
        pass


def setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    ADAPTERS["fake"] = FakeAdapter()
    with Session(engine) as s:
        st = s.get(Settings, 1)
        st.size, st.min_discount_pct = "12", 20
        s.add(st)
        s.add(Source(name="Fake", url="https://fake.test/sale", adapter="fake", cooldown_hours=0))
        s.add(Rule(kind="exclude", field="name", pattern="trail"))
        s.commit()
    return engine


def test_run_and_deals():
    engine = setup()
    FakeAdapter.catalog = [
        Listing(url="u/a", name="Clifton 9", brand="Hoka", price=100, original_price=145),  # 31% off
        Listing(url="u/b", name="Ghost 16", brand="Brooks", price=130, original_price=140),  # 7% off -> no
        Listing(url="u/c", name="Speedgoat Trail", brand="Hoka", price=80, original_price=155),  # excluded
        Listing(url="u/d", name="Novablast 5", brand="Asics", price=90, original_price=140),  # no size 12
    ]
    FakeAdapter.detail_sizes = {"u/a": ["11", "12"], "u/d": ["9", "10"]}
    fetcher = FakeFetcher()
    rid = runner.run_all(engine=engine, fetcher_factory=lambda: fetcher)
    # 1 listing page + detail pages only for the 2 candidates that passed rules + price
    assert fetcher.urls == ["https://fake.test/sale", "u/a", "u/d"]

    with Session(engine) as s:
        assert s.get(Run, rid).status == "ok"
        deals = build_deals(s)
        assert [d.product.name for d in deals] == ["Clifton 9"]
        assert deals[0].is_new and deals[0].dropped_from is None and deals[0].size_status == "yes"

    # Second run: Clifton drops in price, Novablast disappears from the listing.
    FakeAdapter.catalog = [
        Listing(url="u/a", name="Clifton 9", brand="Hoka", price=90, original_price=145),
        Listing(url="u/b", name="Ghost 16", brand="Brooks", price=130, original_price=140),
    ]
    fetcher2 = FakeFetcher()
    runner.run_all(engine=engine, fetcher_factory=lambda: fetcher2)
    assert fetcher2.urls == ["https://fake.test/sale"]  # Clifton's size check from run 1 is reused
    with Session(engine) as s:
        deals = build_deals(s)
        assert len(deals) == 1
        d = deals[0]
        assert not d.is_new
        assert d.dropped_from == 100 and d.price == 90
        assert d.history == [100, 90]

        # Settings apply live: tightening the discount hides it without re-running.
        st = s.get(Settings, 1)
        st.min_discount_pct = 50
        s.add(st)
        s.commit()
        assert len(build_deals(s)) == 0


def test_colorways_collapse_and_unknown_sizes_hidden():
    engine = setup()
    FakeAdapter.catalog = [
        Listing(url="u/c9-black", name="Clifton 9", brand="Hoka", price=110, original_price=145),
        Listing(url="u/c9-blue", name="Clifton 9", brand="Hoka", price=100, original_price=145),
        Listing(url="u/nb", name="Rebel v5", brand="New Balance", price=90, original_price=145),
    ]
    FakeAdapter.detail_sizes = {"u/c9-black": ["12.0"], "u/c9-blue": ["12"]}  # u/nb: no size data
    runner.run_all(engine=engine, fetcher_factory=FakeFetcher)
    with Session(engine) as s:
        deals = build_deals(s)
        assert len(deals) == 1 and deals.hidden_unknown == 1
        assert deals[0].variants == 2 and deals[0].price == 100
        with_unknown = build_deals(s, show_unknown=True)
        assert sorted(d.size_status for d in with_unknown) == ["unknown", "yes"]


def test_failed_source_is_reported():
    engine = setup()

    class Boom(FakeFetcher):
        def get(self, url, js=False):
            from app.scraper.fetch import FetchError

            raise FetchError("HTTP 403 - blocked")

    rid = runner.run_all(engine=engine, fetcher_factory=Boom)
    with Session(engine) as s:
        assert s.get(Run, rid).status == "failed"
        src = s.get(Source, 1)
        assert src.last_ok is False and "403" in src.last_status


def test_dashboard_filters():
    from app.deals import filter_deals

    engine = setup()
    FakeAdapter.catalog = [
        Listing(url="u/1", name="adizero Evo SL", brand="adidas", price=100, original_price=150),
        Listing(url="u/2", name="FuelCell Rebel v5", brand="New Balance", price=90, original_price=140),
        Listing(url="u/3", name="Ghost 17", brand="Brooks", price=100, original_price=145),
        Listing(url="u/4", name="Revolution 7", brand="Nike", price=40, original_price=70),
        Listing(url="u/5", name="Havok XC 3 Spike", brand="Saucony", price=60, original_price=85),
    ]
    FakeAdapter.detail_sizes = {f"u/{i}": ["12"] for i in range(1, 6)}
    runner.run_all(engine=engine, fetcher_factory=FakeFetcher)
    with Session(engine) as s:
        deals = build_deals(s)
        names = lambda dl: sorted(d.product.name for d in dl)
        assert len(deals) == 5
        # "evo" must not hit "Revolution"
        assert names(filter_deals(deals, q="EVO or Adizero or Rebel")) == ["FuelCell Rebel v5", "adizero Evo SL"]
        assert names(filter_deals(deals, q="rev")) == []
        assert names(filter_deals(deals, q="rev*")) == ["Revolution 7"]
        assert names(filter_deals(deals, q="-spike")) == ["FuelCell Rebel v5", "Ghost 17", "Revolution 7", "adizero Evo SL"]
        assert names(filter_deals(deals, brands=["brooks", "Nike"])) == ["Ghost 17", "Revolution 7"]
        assert names(filter_deals(deals, site_ids={999})) == []
        assert len(filter_deals(deals, site_ids={1})) == 5


def test_cooldown_skips_recently_checked_site():
    engine = setup()
    with Session(engine) as s:
        src = s.get(Source, 1)
        src.cooldown_hours = 8
        s.add(src)
        s.commit()
    FakeAdapter.catalog = [Listing(url="u/a", name="Clifton 9", brand="Hoka", price=100, original_price=145)]
    FakeAdapter.detail_sizes = {"u/a": ["12"]}
    runner.run_all(engine=engine, fetcher_factory=FakeFetcher)
    second = FakeFetcher()
    rid = runner.run_all(engine=engine, fetcher_factory=lambda: second)
    assert second.urls == []  # nothing sent to the site within the wait
    with Session(engine) as s:
        run = s.get(Run, rid)
        assert run.status == "skipped" and "next check allowed after" in run.log
        assert runner.next_allowed(s.get(Source, 1)) is not None
        assert len(build_deals(s)) == 1  # earlier results stay on the dashboard


def test_block_on_product_page_stops_further_requests():
    from app.scraper.fetch import FetchError

    engine = setup()
    FakeAdapter.catalog = [
        Listing(url=f"u/{i}", name=f"Shoe {i}", brand="Hoka", price=100, original_price=145) for i in range(5)
    ]
    FakeAdapter.detail_sizes = {}

    class BlockOnDetail(FakeFetcher):
        def get(self, url, js=False):
            self.urls.append(url)
            if url.startswith("u/"):
                raise FetchError("HTTP 406 - likely blocked", blocked=True)
            return "<html></html>"

    f = BlockOnDetail()
    runner.run_all(engine=engine, fetcher_factory=lambda: f)
    assert f.urls == ["https://fake.test/sale", "u/0"]  # stopped after the first refusal
    with Session(engine) as s:
        assert "Stopped size checks" in s.get(Source, 1).last_status


def test_price_hidden_until_cart_is_still_shown():
    from app.scraper.base import PRICE_IN_CART

    engine = setup()
    FakeAdapter.catalog = [
        Listing(url="u/a", name="Cloudsurfer Max", brand="On", price=None, original_price=179.99,
                note=f"{PRICE_IN_CART} - only in the cart"),
        Listing(url="u/b", name="Mystery", brand="On", price=None, original_price=150),  # no price, no note
        Listing(url="u/c", name="Clifton 9", brand="Hoka", price=100, original_price=145),
    ]
    FakeAdapter.detail_sizes = {"u/a": ["12"], "u/b": ["12"], "u/c": ["12"]}
    runner.run_all(engine=engine, fetcher_factory=FakeFetcher)
    with Session(engine) as s:
        deals = build_deals(s)
        assert [d.product.name for d in deals] == ["Clifton 9", "Cloudsurfer Max"]  # hidden price sorts last
        assert deals[1].price is None and deals[1].note.startswith(PRICE_IN_CART)
        assert [d.product.name for d in build_deals(s, sort="price")] == ["Clifton 9", "Cloudsurfer Max"]
