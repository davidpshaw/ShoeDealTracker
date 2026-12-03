import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
import secrets
from urllib.parse import parse_qs, quote

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, delete, select

from app.db import get_session, init_db
from app.deals import build_deals, filter_deals, sparkline
from app.models import PriceObservation, Product, Rule, Run, Settings, Source
from app.rules import discount_pct, passes_price, passes_rules
from app.scraper import runner
from app.scraper.fetch import Fetcher, FetchError
from app.scraper.sites import ADAPTERS, get_adapter
from app.seed import apply_site_needs, seed_defaults

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
BASE = Path(__file__).parent
templates = Jinja2Templates(directory=BASE / "templates")
templates.env.globals["sparkline"] = sparkline
templates.env.globals["next_allowed"] = runner.next_allowed
scheduler = BackgroundScheduler()


def schedule_daily(settings: Settings) -> None:
    scheduler.add_job(
        runner.run_all,
        CronTrigger(hour=settings.run_hour, minute=settings.run_minute),
        id="daily",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_defaults()
    if os.environ.get("DISABLE_SCHEDULER") != "1":
        from app.db import engine

        with Session(engine) as s:
            schedule_daily(s.get(Settings, 1))
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Shoe Deal Tracker", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


def go(url: str, msg: Optional[str] = None) -> RedirectResponse:
    return RedirectResponse(url + (f"?msg={quote(msg)}" if msg else ""), status_code=303)


def _float(v: str) -> Optional[float]:
    v = (v or "").strip().replace("$", "").replace("%", "")
    return float(v) if v else None


# --- deals ------------------------------------------------------------------


@app.get("/")
def deals_page(
    request: Request,
    sort: str = "discount",
    q: str = "",
    brand: list[str] = Query([]),
    site: list[int] = Query([]),
    show_unknown: str = "",
    session: Session = Depends(get_session),
):
    all_deals = build_deals(session, sort=sort, show_unknown=bool(show_unknown))
    # no site boxes ticked (or first visit) = all sites
    deals = filter_deals(all_deals, q=q, brands=brand, site_ids=set(site) or None)
    sources = [s for s in session.exec(select(Source).order_by(Source.name)) if s.enabled]
    counts: dict = {}
    for d in all_deals:
        counts[d.source.id] = counts.get(d.source.id, 0) + 1
    brands = sorted({(d.product.brand or '').lower(): d.product.brand for d in all_deals if d.product.brand}.values(),
                    key=str.lower)
    return templates.TemplateResponse(
        request,
        "deals.html",
        {
            "deals": deals,
            "total": len(all_deals),
            "settings": session.get(Settings, 1),
            "sources": sources,
            "site_counts": counts,
            "brands": brands,
            "sel_brands": set(brand),
            "sel_sites": set(site),
            "q": q,
            "sort": sort,
            "show_unknown": bool(show_unknown),
            "running": runner.is_running(),
            "last_run": session.exec(select(Run).order_by(Run.id.desc())).first(),
        },
    )


@app.post("/hide/{product_id}")
def hide_product(product_id: int, session: Session = Depends(get_session)):
    p = session.get(Product, product_id)
    if p:
        session.add(Rule(kind="exclude", field="name", pattern=p.name))
        session.commit()
    return go("/", f"Hidden: {p.name}" if p else None)


# --- sources ----------------------------------------------------------------


@app.get("/sources")
def sources_page(request: Request, session: Session = Depends(get_session)):
    sources = list(session.exec(select(Source).order_by(Source.name)))
    return templates.TemplateResponse(
        request,
        "sources.html",
        {"sources": sources, "adapters": ADAPTERS, "resolved": {s.id: get_adapter(s).label for s in sources}},
    )


@app.post("/sources")
def add_source(
    name: str = Form(...),
    url: str = Form(...),
    adapter: str = Form("auto"),
    needs_js: str = Form(""),
    size_filtered: str = Form(""),
    min_interval_s: int = Form(60),
    cooldown_hours: float = Form(8),
    session: Session = Depends(get_session),
):
    src = Source(name=name.strip(), url=url.strip(), adapter=adapter,
                 needs_js=bool(needs_js), size_filtered=bool(size_filtered),
                 min_interval_s=max(0, min_interval_s), cooldown_hours=max(0.0, cooldown_hours))
    apply_site_needs(src)
    session.add(src)
    session.commit()
    return go("/sources", f"Added {name}")


@app.get("/sources/{source_id}")
def edit_source_page(request: Request, source_id: int, session: Session = Depends(get_session)):
    return templates.TemplateResponse(
        request, "source_edit.html", {"source": session.get(Source, source_id), "adapters": ADAPTERS}
    )


@app.post("/sources/{source_id}")
def edit_source(
    source_id: int,
    name: str = Form(...),
    url: str = Form(...),
    adapter: str = Form("auto"),
    needs_js: str = Form(""),
    size_filtered: str = Form(""),
    enabled: str = Form(""),
    min_interval_s: int = Form(60),
    cooldown_hours: float = Form(8),
    manual: str = Form(""),
    session: Session = Depends(get_session),
):
    s = session.get(Source, source_id)
    s.manual = bool(manual)
    s.name, s.url, s.adapter = name.strip(), url.strip(), adapter
    s.needs_js, s.size_filtered, s.enabled = bool(needs_js), bool(size_filtered), bool(enabled)
    s.min_interval_s, s.cooldown_hours = max(0, min_interval_s), max(0.0, cooldown_hours)
    session.add(s)
    session.commit()
    return go("/sources", f"Saved {s.name}")


@app.post("/sources/{source_id}/toggle")
def toggle_source(source_id: int, session: Session = Depends(get_session)):
    s = session.get(Source, source_id)
    s.enabled = not s.enabled
    session.add(s)
    session.commit()
    return go("/sources")


@app.post("/sources/{source_id}/delete")
def delete_source(source_id: int, session: Session = Depends(get_session)):
    ids = list(session.exec(select(Product.id).where(Product.source_id == source_id)))
    if ids:
        session.exec(delete(PriceObservation).where(PriceObservation.product_id.in_(ids)))
        session.exec(delete(Product).where(Product.id.in_(ids)))
    s = session.get(Source, source_id)
    session.delete(s)
    session.commit()
    return go("/sources", f"Deleted {s.name}")


@app.post("/sources/{source_id}/run")
def run_one_source(source_id: int):
    return _start_run([source_id])


@app.get("/sources/{source_id}/test")
def test_source(request: Request, source_id: int, session: Session = Depends(get_session)):
    """Fetch page 1 and show what the adapter extracts, without saving anything."""
    s = session.get(Source, source_id)
    settings = session.get(Settings, 1)
    rules = list(session.exec(select(Rule)))
    adapter = get_adapter(s)
    js = s.needs_js or adapter.needs_js
    error, listings, detail = None, [], None
    wait_until = runner.next_allowed(s)
    if s.manual:
        error = ("This is a manual source: the tracker never contacts this site. "
                 "Open the page in your browser and use the Send to tracker bookmark.")
        return templates.TemplateResponse(
            request, "source_test.html",
            {"source": s, "adapter": adapter, "error": error, "rows": [], "detail": None},
        )
    if wait_until:
        error = (f"Not contacting this site until {wait_until:%b %d %H:%M} (last checked "
                 f"{s.last_run_at:%b %d %H:%M}; wait is {s.cooldown_hours:g} h - change it under Edit)")
        return templates.TemplateResponse(
            request, "source_test.html",
            {"source": s, "adapter": adapter, "error": error, "rows": [], "detail": None},
        )
    fetcher = Fetcher()
    fetcher.set_interval(s.url, s.min_interval_s)
    try:
        listings = runner.collect_listings(fetcher, adapter, s.url, js, max_pages=1)
        if listings:
            first = listings[0]
            try:
                sizes = first.sizes if first.sizes is not None else adapter.parse_detail(fetcher.get(first.url, js), first)
                detail = {"listing": first, "sizes": sizes}
            except FetchError as e:
                detail = {"listing": first, "error": str(e)}
    except FetchError as e:
        error = str(e)
    finally:
        fetcher.close()
    rows = [
        {
            "l": l,
            "discount": discount_pct(l.price, l.original_price),
            "passes": passes_rules(l.brand, l.name, rules) and passes_price(l.price, l.original_price, settings),
        }
        for l in listings
    ]
    return templates.TemplateResponse(
        request,
        "source_test.html",
        {"source": s, "adapter": adapter, "error": error, "rows": rows, "detail": detail},
    )


# --- send to tracker (pages from the user's own browser) --------------------


def _bookmarklet(base: str, token: str) -> str:
    # Opens the tracker's /receive tab and hands it the page with postMessage. Unlike a form POST,
    # this isn't blocked by a site's form-action policy (REI). If the popup is blocked, fall back to
    # a form POST in a new tab. Only the page's HTML and URL are sent, and only to the tracker.
    js = (
        f"(function(){{var B='{base}',T='{token}',u=location.href,h=document.documentElement.outerHTML;"
        "function post(){var f=document.createElement('form');f.method='POST';f.action=B+'/capture';"
        "f.target='_blank';f.acceptCharset='utf-8';f.style.display='none';"
        "function a(n,v){var t=document.createElement('textarea');t.name=n;t.value=v;f.appendChild(t);}"
        "a('token',T);a('url',u);a('html',h);document.body.appendChild(f);f.submit();f.remove();}"
        "var w=window.open(B+'/receive','_blank');if(!w){post();return;}"
        "function m(e){if(e.origin!==B||e.source!==w||!e.data||e.data.type!=='shoe-tracker-ready')return;"
        "window.removeEventListener('message',m);"
        "w.postMessage({type:'shoe-tracker-page',token:T,url:u,html:h},B);}"
        "window.addEventListener('message',m);})();"
    )
    return "javascript:" + quote(js, safe="(){}[];,.:=+'!*/_-~&|<>?$@ ")


@app.get("/send")
def send_page(request: Request, session: Session = Depends(get_session)):
    settings = session.get(Settings, 1)
    base = str(request.base_url).rstrip("/")
    manual = list(session.exec(select(Source).where(Source.manual == True).order_by(Source.name)))  # noqa: E712
    return templates.TemplateResponse(
        request, "send.html",
        {"bookmarklet": _bookmarklet(base, settings.capture_token), "manual": manual},
    )


@app.get("/receive")
def receive_page(request: Request, session: Session = Depends(get_session)):
    """Tab opened by the bookmark. Gets the page by postMessage (or a file upload) and submits it."""
    return templates.TemplateResponse(
        request, "receive.html", {"token": session.get(Settings, 1).capture_token}
    )


@app.post("/capture")
async def capture(request: Request, session: Session = Depends(get_session)):
    from app.capture import ingest

    body = (await request.body()).decode("utf-8", "replace")
    form = parse_qs(body, keep_blank_values=True, max_num_fields=10)
    token = (form.get("token") or [""])[0]
    url = (form.get("url") or [""])[0].strip()
    html = (form.get("html") or [""])[0]
    settings = session.get(Settings, 1)
    if not secrets.compare_digest(token, settings.capture_token):
        return HTMLResponse("This bookmark is out of date. Get a fresh one from the tracker's "
                            "Send to tracker page.", status_code=403)
    if not url.startswith(("http://", "https://")) or not html:
        return HTMLResponse("Nothing was sent - click the bookmark while viewing a sale page.",
                            status_code=400)
    result = ingest(session, url, html)
    return templates.TemplateResponse(request, "capture_result.html", {"r": result, "url": url})


# --- settings & rules -------------------------------------------------------


@app.get("/settings")
def settings_page(request: Request, session: Session = Depends(get_session)):
    rules = list(session.exec(select(Rule).order_by(Rule.kind, Rule.pattern)))
    return templates.TemplateResponse(
        request, "settings.html", {"settings": session.get(Settings, 1), "rules": rules}
    )


@app.post("/settings")
def save_settings(
    gender: str = Form("mens"),
    size: str = Form(""),
    width: str = Form("regular"),
    max_price: str = Form(""),
    min_discount_pct: str = Form(""),
    match_mode: str = Form("either"),
    run_time: str = Form("06:00"),
    max_pages: int = Form(5),
    max_detail_fetches: int = Form(150),
    session: Session = Depends(get_session),
):
    s = session.get(Settings, 1)
    s.gender, s.size, s.width, s.match_mode = gender, size.strip(), width, match_mode
    s.max_price, s.min_discount_pct = _float(max_price), _float(min_discount_pct)
    hh, _, mm = run_time.partition(":")
    s.run_hour, s.run_minute = int(hh or 6), int(mm or 0)
    s.max_pages, s.max_detail_fetches = max(1, max_pages), max(0, max_detail_fetches)
    session.add(s)
    session.commit()
    if scheduler.running:
        schedule_daily(s)
    return go("/settings", "Settings saved")


@app.post("/rules")
def add_rule(
    kind: str = Form(...), field: str = Form("any"), pattern: str = Form(...),
    session: Session = Depends(get_session),
):
    if pattern.strip():
        session.add(Rule(kind=kind, field=field, pattern=pattern.strip()))
        session.commit()
    return go("/settings")


@app.post("/rules/{rule_id}/delete")
def delete_rule(rule_id: int, session: Session = Depends(get_session)):
    r = session.get(Rule, rule_id)
    if r:
        session.delete(r)
        session.commit()
    return go("/settings")


# --- runs -------------------------------------------------------------------


@app.get("/runs")
def runs_page(request: Request, session: Session = Depends(get_session)):
    runs = list(session.exec(select(Run).order_by(Run.id.desc()).limit(30)))
    job = scheduler.get_job("daily") if scheduler.running else None
    return templates.TemplateResponse(
        request,
        "runs.html",
        {"runs": runs, "running": runner.is_running(), "next_run": job.next_run_time if job else None},
    )


def _start_run(source_ids: Optional[list[int]] = None):
    if runner.is_running():
        return go("/runs", "A run is already in progress")
    threading.Thread(target=runner.run_all, args=(source_ids,), daemon=True).start()
    return go("/runs", "Run started - refresh in a minute")


@app.post("/runs/now")
def run_now():
    return _start_run()
