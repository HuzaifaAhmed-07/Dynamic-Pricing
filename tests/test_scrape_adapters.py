"""Adapters, tested on small invented pages and, when present, on real saved pages."""

import json

import pytest

from pricing.scrape import junaidtech, techarc, techmatched
from pricing.scrape.parse import parse_price
from pricing.scrape.run import SAVED_PAGES_DIR


def techarc_card(name, price_html, stock="instock"):
    return f"""<div class="product-grid-item product type-product {stock}">
      <h3 class="wd-entities-title"><a href="https://t.test/{name}/">{name}</a></h3>
      <span class="price">{price_html}</span></div>"""


TECHARC_PAGE = f"""
<div class="category-grid-item product-category product">Mouse Skates</div>
{techarc_card("Normal", "<bdi>₨ 2,130</bdi>")}
{techarc_card("Sale", "<del>₨ 5,000</del> <ins>₨ 4,250</ins>")}
{techarc_card("Range", "₨ 1,000 – ₨ 2,000")}
{techarc_card("NoPrice", "", "outofstock")}
<a class="page-numbers" href="https://t.test/mouse/page/2/?per_page=25">2</a>
<a class="page-numbers" href="https://t.test/mouse/page/13/?per_page=25">13</a>
"""


def techmatched_card(name, price_html, badge="In stock", heading="h2", extra=""):
    return f"""<article class="tm-product-card"><span class="tm-code">ASUS</span>
      <{heading} class="tm-product-card__title"><a href="https://m.test/{name}/">{name}</a>
      </{heading}>
      <div class="tm-product-card__badges-row"><span class="tm-badge">{badge}</span>{extra}</div>
      <span class="tm-price">{price_html}</span></article>"""


USED = '<span class="tm-badge tm-badge--used">Used</span>'
SALE = (
    '<ins class="tm-price__now"><small>Rs</small>6,000</ins>'
    '<del class="tm-price__was"><small>Rs</small>7,500</del>'
)
TECHMATCHED_PAGE = f"""
{techmatched_card("Promoted PC", '<span class="tm-price__now">Rs 3,258,000</span>', heading="h3")}
{techmatched_card("Normal", '<span class="tm-price__now">Rs 37,500</span>')}
{techmatched_card("Sale", SALE, extra=USED)}
{techmatched_card("NoPrice", "", "Out of stock")}
<a href="https://m.test/product-category/gaming-mouse/page/6/">6</a>
"""


def test_techarc_listing():
    page = techarc.parse_listing(TECHARC_PAGE)
    assert page.last_page == 13
    found = [(p.name, p.price, p.old_price, p.in_stock) for p in page.products]
    assert found == [
        ("Normal", 2130, None, True),
        ("Sale", 4250, 5000, True),
        ("Range", 1000, None, True),
        ("NoPrice", None, None, False),
    ]


def test_techmatched_listing_skips_promoted_items():
    page = techmatched.parse_listing(TECHMATCHED_PAGE)
    assert page.last_page == 6
    found = [(p.name, p.price, p.old_price, p.in_stock, p.used) for p in page.products]
    assert found == [
        ("Normal", 37500, None, True, False),
        ("Sale", 6000, 7500, True, True),
        ("NoPrice", None, None, False, False),
    ]
    assert page.products[0].brand == "ASUS"


def test_page_addresses():
    assert techarc.page_path("/mouse/", 1) == "/mouse/?per_page=25"
    assert techarc.page_path("/mouse/", 2) == "/mouse/page/2/?per_page=25"
    assert techmatched.page_path("/m/", 1) == "/m/"
    assert techmatched.page_path("/m/", 3) == "/m/page/3/"


def product_page(**offer):
    data = {
        "@type": "Product",
        "name": "Redragon  M711 Cobra",
        "brand": {"name": "Redragon"},
        "offers": offer,
    }
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def test_junaidtech_product():
    html = product_page(price="4500.00", availability="https://schema.org/OutOfStock")
    product = junaidtech.parse_product(html, "u")
    assert (product.name, product.brand) == ("Redragon M711 Cobra", "Redragon")
    assert (product.price, product.in_stock) == (4500, False)


def test_junaidtech_missing_price_and_missing_product():
    product = junaidtech.parse_product(product_page(price="0.00"), "u")
    assert (product.price, product.in_stock) == (None, None)
    assert junaidtech.parse_product("<h1>Page moved</h1>", "u") is None


def test_junaidtech_sitemap():
    base = "https://j.test"
    links = [f"{base}/", f"{base}/product/redragon-m711-cobra", f"{base}/policies"]
    sitemap = "".join(f"<url><loc>{link}</loc></url>" for link in links)
    assert junaidtech.product_links(sitemap) == [links[1]]
    assert junaidtech.name_from_link(links[1]) == "redragon m711 cobra"


@pytest.mark.parametrize(
    ("text", "price"),
    [("₨ 2,130", 2130), ("Rs 1,250.00", 1250), ("", None), (None, None), ("Call us", None)],
)
def test_parse_price(text, price):
    assert parse_price(text) == price


@pytest.mark.parametrize("adapter", [techarc, techmatched])
def test_saved_real_pages(adapter):
    store = adapter.__name__.rsplit(".", 1)[-1]
    pages = sorted(SAVED_PAGES_DIR.glob(f"{store}_*.html"))
    if not pages:
        pytest.skip("saved store pages are kept off git")
    for path in pages:
        products = adapter.parse_listing(path.read_bytes()).products
        assert products, path.name
        assert all(p.name and p.url.startswith("https://") for p in products)
        assert sum(p.price is not None for p in products) >= len(products) / 2, path.name
