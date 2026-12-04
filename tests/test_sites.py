"""Adapters for JS-rendered sites, tested against trimmed copies of their rendered markup."""
from app.scraper.base import Listing, guess_brand
from app.scraper.sites import adapter_for_url
from app.scraper.sites.fleetfeet import FleetFeetAdapter
from app.scraper.sites.runningwarehouse import RunningWarehouseAdapter

RW_URL = "https://www.runningwarehouse.com/catpage-SALEMS.html"
RW_LISTING = """
<div class="cattable-wrap-cell gtm_impression" data-code="AESLWMA" data-gtm_impression_brand="adidas"
     data-gtm_impression_name="adidas adizero Evo SL Woven Men's Shoes Black/White/Car" data-gtm_impression_price="119.88">
 <div class="cattable-wrap-cell-inner">
  <div class="cattable-wrap-cell-imgwrap"><a class="cattable-wrap-cell-imgwrap-inner" href=" https://www.runningwarehouse.com/adidas_adizero_Evo_SL_Woven/descpage-AESLWMA.html ">
   <img src="https://img.runningwarehouse.com/watermark/rs.php?path=AESLWMA-1.jpg&amp;nw=339"/></a></div>
  <a class="cattable-wrap-cell-info" href=" https://www.runningwarehouse.com/adidas_adizero_Evo_SL_Woven/descpage-AESLWMA.html ">
   <div class="cattable-wrap-cell-info-flag sale">Clearance -20%</div>
   <div class="cattable-wrap-cell-info-name">adidas adizero Evo SL Woven</div>
   <div class="cattable-wrap-cell-info-sub">Men's Shoes - Black/White/Car</div>
   <div class="cattable-wrap-cell-info-price is-sale"> $<span>119.88</span><span class="cattable-wrap-cell-info-price-msrp"><span class="is-crossout">$150.00</span>*</span></div>
  </a>
 </div>
</div>
<div class="cattable-wrap-cell gtm_impression" data-gtm_impression_brand="Brooks" data-gtm_impression_price="140.00">
  <a class="cattable-wrap-cell-info" href="/Brooks_Ghost_17/descpage-BG17M1.html">
   <div class="cattable-wrap-cell-info-name">Brooks Ghost 17</div>
   <div class="cattable-wrap-cell-info-price"> $<span>140.00</span></div>
  </a>
</div>
"""
RW_DETAIL = """
<ul>
<li class="js-ordering-style" data-styleabbrev="SIZE" data-styleitemcode="110"><strong class="js-ordering-style-name style">Men's Shoe US Sizes</strong>: <span class="js-ordering-style-item-name styleitem">11.0</span></li>
<li class="js-ordering-style" data-styleabbrev="SIZE" data-styleitemcode="120"><strong class="js-ordering-style-name style">Men's Shoe US Sizes</strong>: <span class="js-ordering-style-item-name styleitem">12.0</span></li>
<li class="js-ordering-style" data-styleabbrev="Width" data-styleitemcode="D"><span class="js-ordering-style-item-name styleitem">D - Medium</span></li>
</ul>
"""

FF_URL = "https://www.fleetfeet.com/browse/shoes/mens?clearance=on&shoeSize=12"
FF_LISTING = """
<div class="product-tile" data-sku="1179194-BRLYF"><div class="partial product-tile-link">
  <div class="product-tile-gray"><img class="product-tile-image" src="https://cdn.fleetfeet.com/skuTile2/1179194-BRLYF"/></div>
  <div class="product-tile-text"><h2 class="product-tile-title"><a class="link" href="/products/mens-hoka-bondi-9?sku=1179194-BRLYF">Men's HOKA Bondi 9</a></h2>
  <div class="product-tile-price isDiscounted"><span aria-hidden="true" class="price-visual"><span class="original">$175</span><span class="discounted">$140</span></span>
  <span class="visually-hidden">Regular price $175, sale price $140</span></div></div></div></div>
<div class="product-tile"><div class="product-tile-text"><h2 class="product-tile-title"><a class="link" href="/products/mens-on-cloudsurfer-max?sku=1">Men's On Cloudsurfer Max</a></h2>
  <div class="product-tile-price"><span aria-hidden="true" class="price-visual">$170</span><span class="visually-hidden">Price $170</span></div></div></div>
<nav class="pagination"><a href="/browse/shoes/mens?clearance=on&amp;shoeSize=12">1</a><a href="/browse/shoes/mens?clearance=on&amp;shoeSize=12&amp;page=2">Next</a></nav>
"""
FF_DETAIL = """
<label class="option-item -size" for="size-11.5"><input aria-disabled="false" id="size-11.5" name="size" type="radio" value="11.5"/></label>
<label class="option-item -size" for="size-12"><input aria-disabled="false" id="size-12" name="size" type="radio" value="12"/></label>
<label class="option-item -size" for="size-15"><input aria-disabled="true" id="size-15" name="size" type="radio" value="15"/></label>
<input name="width" type="radio" value="2E"/>
"""


def test_rw_listing():
    a, b = RunningWarehouseAdapter().parse_listing(RW_LISTING, RW_URL)
    assert a.url == "https://www.runningwarehouse.com/adidas_adizero_Evo_SL_Woven/descpage-AESLWMA.html"
    assert (a.brand, a.name, a.price, a.original_price) == ("adidas", "adidas adizero Evo SL Woven", 119.88, 150.0)
    assert a.image.startswith("https://img.runningwarehouse.com/")
    assert b.url == "https://www.runningwarehouse.com/Brooks_Ghost_17/descpage-BG17M1.html"
    assert b.price == 140.0 and b.original_price is None
    # lazy-loaded tile (no real src) -> image built from the product code
    assert b.image == "https://img.runningwarehouse.com/watermark/rs.php?path=BG17M1-1.jpg&nw=339"


def test_rw_lazy_placeholder_image():
    html = RW_LISTING.replace(
        'src="https://img.runningwarehouse.com/watermark/rs.php?path=AESLWMA-1.jpg&amp;nw=339"',
        'src="https://img.runningwarehouse.com/blank.gif"',
    )
    a, _ = RunningWarehouseAdapter().parse_listing(html, RW_URL)
    assert a.image == "https://img.runningwarehouse.com/watermark/rs.php?path=AESLWMA-1.jpg&nw=339"


def test_rw_detail_sizes():
    assert RunningWarehouseAdapter().parse_detail(RW_DETAIL, Listing(url="x", name="x")) == ["11.0", "12.0"]
    assert RunningWarehouseAdapter().parse_detail("<html></html>", Listing(url="x", name="x")) is None


def test_ff_listing_and_pagination():
    ad = FleetFeetAdapter()
    a, b = ad.parse_listing(FF_LISTING, FF_URL)
    assert a.url == "https://www.fleetfeet.com/products/mens-hoka-bondi-9?sku=1179194-BRLYF"
    assert (a.brand, a.price, a.original_price) == ("HOKA", 140.0, 175.0)
    assert (b.brand, b.price, b.original_price) == ("On", 170.0, None)
    assert ad.next_page(FF_LISTING, FF_URL) == FF_URL + "&page=2"


def test_ff_detail_excludes_disabled_sizes():
    assert FleetFeetAdapter().parse_detail(FF_DETAIL, Listing(url="x", name="x")) == ["11.5", "12"]


def test_registry_and_brands():
    assert adapter_for_url(RW_URL).key == "runningwarehouse"
    assert adapter_for_url(FF_URL).key == "fleetfeet"
    assert guess_brand("Men's New Balance Fresh Foam X 880 v15") == "New Balance"
    assert guess_brand("Men's Brooks Ghost 17") == "Brooks"
    assert guess_brand("Mystery Shoe") is None
    assert guess_brand("Men's KARHU Fusion 3.5") == "Karhu"
    assert guess_brand("Men's Asics Trabuco Max 5") == "ASICS"
    assert guess_brand("Men's On Cloudsurfer Max") == "On"
    assert guess_brand("Easy Slip on shoe") is None


def test_joesnb_listing_with_in_bag_promotions():
    from pathlib import Path

    from app.scraper.sites.joesnb import JoesNBAdapter

    url = "https://www.joesnewbalanceoutlet.com/men/shoes/running/?prefn1=mensFootwearSize&prefv1=12"
    html = (Path(__file__).parent / "fixtures" / "joesnb_listing.html").read_text(encoding="utf-8")
    assert adapter_for_url(url).key == "joesnb"
    by_name = {l.name: l for l in JoesNBAdapter().parse_listing(html, url)}
    assert set(by_name) == {"Kaiha Road v2", "Ellipse Breathe", "Fresh Foam X 880v15", "FuelCell Rebel v5"}

    kaiha = by_name["Kaiha Road v2"]  # $99.99 (was $104.99) and the shown color gets 50% more in bag
    assert kaiha.url == "https://www.joesnewbalanceoutlet.com/pd/kaiha-road-v2/MKAIRV2_RU-FTW-802434.html"
    assert (kaiha.brand, kaiha.price, kaiha.original_price) == ("New Balance", 50.0, 104.99)
    assert kaiha.note == "Extra 50% off in bag (tag price $99.99)"
    assert kaiha.image.startswith("https://nb.scene7.com/")

    ellipse = by_name["Ellipse Breathe"]  # no markdown, but 50% off in bag
    assert (ellipse.price, ellipse.original_price) == (72.5, 144.99)

    nb880 = by_name["Fresh Foam X 880v15"]  # plain markdown, no promotion
    assert (nb880.price, nb880.original_price, nb880.note) == (114.99, 149.99, None)

    rebel = by_name["FuelCell Rebel v5"]  # promo exists but not for the shown color: keep the tag price
    assert rebel.note == "Extra 50% off in bag on some other colors"
    assert rebel.price == 109.99


def test_sfcc_size_filter_url_detected():
    from app.seed import _SIZE_IN_URL

    assert _SIZE_IN_URL.search("https://www.joesnewbalanceoutlet.com/men/shoes/running/?prefn1=mensFootwearSize&prefv1=12")


def _fixture(name):
    from pathlib import Path

    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


def test_sierra_listing():
    url = "https://www.sierra.com/mens-running-shoes~d~395/adidas~b~1057,2275,13457,19050,18140/sizefamily~shoe%20size!12/"
    ad = adapter_for_url(url)
    assert ad.key == "sierra"
    items = ad.parse_listing(_fixture("sierra_listing.html"), url)
    assert len(items) == 2
    a = items[0]
    assert a.url == "https://www.sierra.com/adidas-x-plrpath-sneaker-for-men~p~8jght/"
    assert (a.name, a.brand, a.price, a.original_price) == ("adidas X-PlrPath Sneaker", "adidas", 39.99, 65.0)
    assert a.image.startswith("https://i.stpost.com/")
    assert all(l.price and l.original_price and l.original_price > l.price for l in items)


def test_nordstromrack_listing_from_embedded_json():
    url = "https://www.nordstromrack.com/shop/men/shoes/sneakers?filterBySize=men-s-shoes_12"
    ad = adapter_for_url(url)
    assert ad.key == "nordstromrack"
    rev, free = ad.parse_listing(_fixture("nordstromrack_listing.html"), url)
    assert rev.url == "https://www.nordstromrack.com/s/revolution-8-running-shoe-men/8176796"
    assert (rev.name, rev.brand, rev.price, rev.original_price) == ("Nike Revolution 8 Running Shoe", "Nike", 14.99, 70.0)
    assert rev.note == "Price varies by color/size: $14.99-$59.97; Includes extra 40% off select items"
    assert rev.image.startswith("https://n.nordstrommedia.com/")
    assert (free.price, free.original_price, free.note) == (59.97, 100.0, None)
    assert ad.parse_listing("<html><script>var x = 1;</script></html>", url) == []


def test_canonical_brand():
    from app.scraper.base import canonical_brand

    assert canonical_brand("SKECHERS") == "Skechers"
    assert canonical_brand("Hoka") == "HOKA"
    assert canonical_brand("On Running") == "On"
    assert canonical_brand("Cole Haan") == "Cole Haan"
    assert canonical_brand("ASICS®") == "ASICS"
    assert canonical_brand("Altra Run Natural") == "Altra"
    assert canonical_brand("Skechers Performance") == "Skechers"
    assert canonical_brand("New Balance") == "New Balance"
    assert canonical_brand("Topo Athletic") == "Topo Athletic" == canonical_brand("Topo")
    assert canonical_brand("The North Face") == "The North Face"


def test_dicks_listing_cards_sponsored_and_cart_prices():
    from datetime import datetime, timezone

    url = "https://www.dickssportinggoods.com/f/shop-running-shoes?filterFacets=5004:Sale;5212:12.0;5495:Men%27s"
    ad = adapter_for_url(url)
    assert ad.key == "dicks"
    html = _fixture("dicks_listing.html")
    items = ad.parse_listing(html, url, now=datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc))
    by = {l.name: l for l in items}
    assert "Brooks Men's Anthem 8 Running Shoes" not in by  # sponsored card ignores the filters
    assert len(items) == 4

    cm = by["On Men's Cloudmonster 3 Running Shoes"]  # "See Price in Cart", price in the page data
    assert cm.url == ("https://www.dickssportinggoods.com/p/on-mens-cloudmonster-3-running-shoes-"
                      "26onxmrunncldmnstrktz/26onxmrunncldmnstrktz")
    assert (cm.brand, cm.price, cm.original_price) == ("On", 144.97, 189.99)
    # an older offer window was $130.47 - picked by date
    early = ad.parse_listing(html, url, now=datetime(2026, 11, 25, tzinfo=timezone.utc))
    assert {l.name: l for l in early}[cm.name].price == 130.47

    rebel = by["New Balance Men's FuelCell Rebel v5 Running Shoes"]
    assert (rebel.brand, rebel.price, rebel.original_price, rebel.note) == ("New Balance", 109.98, 144.99, None)
    hyp = by["Brooks Men's Hyperion 3 Running Shoes"]
    assert hyp.price == 100.97 and hyp.note == "Price varies by color/size: $100.97-$111.97"

    surf = by["On Men's Cloudsurfer Max Running Shoes"]  # price only in the cart
    assert surf.price is None and surf.original_price == 179.99
    assert surf.note.startswith("See price in cart")
    assert surf.image.startswith("https://dks.scene7.com/")


def test_dicks_size_facet_url_detected():
    from app.seed import _SIZE_IN_URL

    assert _SIZE_IN_URL.search("https://www.dickssportinggoods.com/f/shop-running-shoes?filterFacets=5004:Sale;5212:12.0")


def test_roadrunner_listing_was_price_range_vip_and_full_price():
    url = "https://www.roadrunnersports.com/category/mens/shoes/running?r=Shoe_Size:12,sale:On+Sale&p=48"
    ad = adapter_for_url(url)
    assert ad.key == "roadrunner"
    by = {l.name: l for l in ad.parse_listing(_fixture("roadrunner_listing.html"), url)}
    gts = by["Men's Brooks Adrenaline GTS 25"]
    assert gts.url == "https://www.roadrunnersports.com/product/48304/mens-brooks-adrenaline-gts-25"
    assert (gts.brand, gts.price, gts.original_price, gts.note) == ("Brooks", 124.95, 154.95, None)
    assert gts.image.startswith("https://roadrunnersports.widen.net/")
    cum = by["Men's ASICS GEL-Cumulus 28"]
    assert (cum.price, cum.original_price) == (109.95, 144.95) and cum.note.startswith("Price varies")
    tri = by["Men's Saucony Triumph 23"]
    assert (tri.price, tri.original_price, tri.note) == (114.95, 119.95, "VIP price $103.45")
    guide = by["Men's Saucony Guide 19"]  # not marked down
    assert (guide.price, guide.original_price) == (149.95, None)


def test_shopsimon_listing_applies_promo_codes():
    url = "https://shop.simon.com/collections/men-shoes-athletic?ShoeSize=US%252012&page=1"
    ad = adapter_for_url(url)
    assert ad.key == "shopsimon"
    html = _fixture("shopsimon_listing.html")
    evo, flex, arishi, ascend = ad.parse_listing(html, url)
    assert evo.url == "https://shop.simon.com/products/mens-adidas-adizero-evo-sl-shoes-3"
    assert (evo.name, evo.brand) == ("adidas men's adizero evo sl shoes", "adidas")
    assert (evo.price, evo.original_price) == (49.5, 150.0)
    assert evo.note == "Extra 50% off with code DEC50 (tag price $99.00)"
    assert all(l.image.startswith("https://cdn.shopify.com/") for l in (evo, flex, arishi, ascend))
    assert (flex.price, flex.original_price, flex.note) == (41.97, 80.0, None)
    assert (arishi.price, arishi.original_price) == (79.99, None)  # not marked down
    assert (ascend.price, ascend.original_price) == (56.25, 75.0)  # only the code discounts it

    # App-only codes don't change the price; sponsored cards are skipped.
    app_only = ad.parse_listing(html.replace("Extra 50% Off", "APP ONLY: Extra 50% Off"), url)[0]
    assert app_only.price == 99.0 and app_only.note == "APP ONLY: Extra 50% Off with Code: DEC50"
    ad_card = html.replace('<div class="promoBanner">', '<div class="sponsoredad">Sponsored</div><div class="promoBanner">', 1)
    assert len(ad.parse_listing(ad_card, url)) == 3


def test_shopsimon_size_filter_url_detected():
    from app.seed import _SIZE_IN_URL

    base = "https://shop.simon.com/collections/men-shoes-athletic?_su_rec=x"
    assert _SIZE_IN_URL.search(base + "&ShoeSize=US%252012&page=1")
    assert _SIZE_IN_URL.search(base + "&ShoeSize=US%2012")
    assert not _SIZE_IN_URL.search(base + "&page=1")
