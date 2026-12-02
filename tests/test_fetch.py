"""Per-site request pacing."""
import time

from app.scraper import fetch
from app.scraper.fetch import Fetcher, site_key


def test_site_key_groups_subdomains():
    assert site_key("https://www.runningwarehouse.com/x") == "runningwarehouse.com"
    assert site_key("https://img.runningwarehouse.com/y") == "runningwarehouse.com"
    assert site_key("https://rei.com/") == "rei.com"


def test_requests_to_same_site_are_spaced(monkeypatch):
    monkeypatch.setattr(fetch, "RESPECT_ROBOTS", False)
    fetch._LAST_HIT.clear()
    calls = []

    f = Fetcher()
    monkeypatch.setattr(f, "_get_http", lambda url: calls.append((url, time.monotonic())) or "<html>ok</html>")
    f.set_interval("https://a.test/", 0.3)
    f.set_interval("https://b.test/", 0)
    try:
        f.get("https://a.test/1")
        f.get("https://b.test/1")  # other site: not delayed by a.test
        f.get("https://a.test/2")
        f.get("https://a.test/2")  # cached: no request at all
    finally:
        f.close()
    assert [u for u, _ in calls] == ["https://a.test/1", "https://b.test/1", "https://a.test/2"]
    assert calls[1][1] - calls[0][1] < 0.2
    assert calls[2][1] - calls[0][1] >= 0.3

    # pacing is shared: a new Fetcher (e.g. a Test click) still waits for a.test
    g = Fetcher()
    g.set_interval("https://a.test/", 0.3)
    monkeypatch.setattr(g, "_get_http", lambda url: calls.append((url, time.monotonic())) or "<html>ok</html>")
    try:
        g.get("https://a.test/3")
    finally:
        g.close()
    assert calls[3][1] - calls[2][1] >= 0.3


def test_default_interval_is_one_minute():
    assert Fetcher().default_interval == 60
