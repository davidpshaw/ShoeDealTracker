"""Adapter registry. Add site-specific adapters to SITE_ADAPTERS."""
from urllib.parse import urlsplit

from app.scraper.base import SiteAdapter
from app.scraper.generic import GenericAdapter
from app.scraper.sites.dicks import DicksAdapter
from app.scraper.sites.fleetfeet import FleetFeetAdapter
from app.scraper.sites.joesnb import JoesNBAdapter
from app.scraper.sites.nordstromrack import NordstromRackAdapter
from app.scraper.sites.shopsimon import ShopSimonAdapter
from app.scraper.sites.sierra import SierraAdapter
from app.scraper.sites.rei import REIAdapter
from app.scraper.sites.roadrunner import RoadRunnerAdapter
from app.scraper.sites.runningwarehouse import RunningWarehouseAdapter

SITE_ADAPTERS: list[SiteAdapter] = [
    REIAdapter(),
    RunningWarehouseAdapter(),
    JoesNBAdapter(),
    SierraAdapter(),
    NordstromRackAdapter(),
    DicksAdapter(),
    RoadRunnerAdapter(),
    FleetFeetAdapter(),
    ShopSimonAdapter(),
]

ADAPTERS: dict[str, SiteAdapter] = {a.key: a for a in [GenericAdapter(), *SITE_ADAPTERS]}


def adapter_for_url(url: str) -> SiteAdapter:
    host = urlsplit(url).netloc.lower()
    for a in SITE_ADAPTERS:
        if any(host == d or host.endswith("." + d) for d in a.domains):
            return a
    return ADAPTERS["generic"]


def get_adapter(source) -> SiteAdapter:
    if source.adapter and source.adapter != "auto" and source.adapter in ADAPTERS:
        return ADAPTERS[source.adapter]
    return adapter_for_url(source.url)
