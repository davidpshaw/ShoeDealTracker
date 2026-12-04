# Shoe Deal Tracker

Checks retailer sale pages daily and shows running shoes that are in stock in your size and meet your price/discount and include/exclude rules.

## Run

With [`docker-compose.yml`](docker-compose.yml) in the current folder:

```bash
docker compose up -d        # http://localhost:8000
```

This uses the public image [`davidshawcodes/shoedealtracker`](https://hub.docker.com/r/davidshawcodes/shoedealtracker) (amd64, about 600 MB to download). To update to the latest version:

```bash
docker compose pull && docker compose up -d
```

Data lives in `./data/shoes.db`. The daily check time is set on the **Size & Rules** page. The timezone comes from `TZ` in `docker-compose.yml`.

On first start, the tracker loads the default sources in [`app/sources.txt`](app/sources.txt), already set to use Playwright or **Send to tracker** where the site needs it. Their URLs filter to men's size 12, so edit them on the **Sources** page if you wear another size.

To load your own URLs from a file (one per line, `#` comments allowed; URLs already loaded are skipped):

```bash
docker compose exec -T tracker sh -c 'cat > /tmp/s.txt' < urls.txt
docker compose exec -T tracker python -m app.seed /tmp/s.txt
```

## Site status (Dec 2026)

| Site | Adapter | Notes |
|---|---|---|
| REI | `rei` (manual: Send to tracker) | Automated checks timed out. The URL filters to size 12, so tick *URL already filtered to my size*. Product pages are blocked, so size checks rely on the URL filter. |
| Running Warehouse | `runningwarehouse` (Playwright) | Men's clearance page. Sizes are checked on product pages (up to *Size checks per source* each run; results are reused for 3 days). |
| Fleet Feet | `fleetfeet` (Playwright) | `?clearance=on&shoeSize=12`, size-filtered. Don't use commas in browse URLs; robots.txt disallows them. |
| Joe's New Balance Outlet | `joesnb` (manual: Send to tracker) | Tiles from the category page. "Extra N% off applied in bag" is applied when the shown color qualifies; the card notes the tag price. |
| Sierra | `sierra` (manual: Send to tracker) | Product cards: our price + "Compare at". |
| Nordstrom Rack | `nordstromrack` (manual: Send to tracker) | Reads the page's embedded `__INITIAL_CONFIG__` JSON (class names are generated). Price ranges use the low end, with a note. |
| DICK'S | `dicks` (manual: Send to tracker) | Reads the rendered cards (the embedded JSON is the unfiltered first load). Skips sponsored cards. "See Price in Cart" uses the embedded offer price when present, else shows *See price in cart*. |
| Road Runner Sports | `roadrunner` (manual: Send to tracker) | Tiles have the "Was" price (the JSON-LD doesn't). VIP prices are kept as a note. |
| ShopSimon | `shopsimon` (manual: Send to tracker) | "Extra N% Off with Code" is applied to the price; the card notes the code and tag price. Skips sponsored cards. |
| eBay | - | Blocked; the official Browse API (free developer key) would be the route. |

This app doesn't try to get around bot protection. Sites that block it are left disabled, or are updated only from pages you send from your own browser.

## Send to tracker (sites that block automated checks)

REI, Sierra, Joe's New Balance Outlet, Nordstrom Rack, DICK'S and Road Runner Sports block or time out automated checks, so by default the tracker never contacts them. Instead, open **Send to tracker** in the app and drag the bookmark to your bookmarks toolbar. On a sale page in your own browser, click it: it opens the tracker's `/receive` tab and hands it the page with `postMessage` (so sites whose security policy blocks form posts to other sites, like REI, still work; if the popup is blocked it falls back to a form POST, and if nothing arrives the tab offers a saved-file upload). The page then goes to `/capture`, its shoes are added to Deals, and a copy is saved in `data/captures/` (last 5 per site) so a site-specific parser can be written from real markup.

- Sources marked **manual** are skipped by scheduled runs, Run and Test.
- A page sent from a site with no source creates a manual source. Sending from a disabled or failing source turns it manual.
- Shoes from sent pages stay listed until they've been missing from sent pages for 7 days (pages arrive one at a time), even if no new page is sent.
- After adding or fixing a parser, re-run a saved page: `docker compose exec tracker python -m app.capture /data/captures/FILE.html [URL]`.
- The bookmark carries a private token (`settings.capture_token`), so other websites can't post into the tracker.

## Local development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/uvicorn app.main:app --reload
```

To run your local code in Docker, build it under the image name the compose file uses:

```bash
docker build --build-arg INSTALL_PLAYWRIGHT=true -t davidshawcodes/shoedealtracker:latest .
docker compose up -d
```

`docker compose pull` switches back to the published image.

## How it works

- **Sources** are sale/category URLs. Filter them on the retailer's site first (category, brand, size), then paste the URL. If the URL already filters to your size, tick *URL already filtered to my size*. That skips fetching product pages to check sizes.
- **Adapters** turn a page into products. `auto` picks a site-specific adapter by domain (`app/scraper/sites/`), else the generic schema.org JSON-LD reader. Use **Test** on the Sources page to see what a URL yields.
- Each run saves a price observation per product. The dashboard applies your current settings live and marks **NEW** and **PRICE DROP** deals.
- **Pacing (per source, on its Edit page):** at most one request to a site every *Seconds between requests* (default 60). This covers sale pages, product pages and robots.txt, and holds across runs and Test clicks. The browser skips images, fonts and video.
- **Wait between checks (per source):** after a run contacts a site, it isn't contacted again (by scheduled runs, Check now, Run or Test) for *Hours before checking again* (default 8; 0 = no wait).
- **Expiry:** a shoe leaves the Deals page when an automatic check no longer finds it, or 7 days after it was last seen. Its price history is kept.
- If a site blocks a request (401/403/406/429/503 or a captcha page), the run stops sending that site product-page requests and says so in its status.
- Respects robots.txt and reports blocks on the Sources page instead of failing silently.
- `FETCH_INTERVAL` (env) sets the default pacing for code paths without a source.

## Sites needing JavaScript

The published image includes Playwright and Chromium, so just tick *Needs JavaScript* on the source. If you build the image yourself, pass `--build-arg INSTALL_PLAYWRIGHT=true`.

## Adding a site adapter

Subclass `SiteAdapter` (`app/scraper/base.py`), implement `parse_listing` (and optionally `next_page` / `parse_detail`), add it to `SITE_ADAPTERS` in `app/scraper/sites/__init__.py`, and add a fixture test like `tests/test_rei.py`.
