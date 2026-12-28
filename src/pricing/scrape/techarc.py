"""Techarc (WooCommerce, Woodmart theme) listing pages."""

from bs4 import BeautifulSoup

from pricing.scrape.parse import ListingPage, Product, clean_text, last_page_number, parse_price


def page_path(category_path: str, page: int) -> str:
    """25 products per page, to make fewer requests."""
    number = f"page/{page}/" if page > 1 else ""
    return f"{category_path}{number}?per_page=25"


def parse_listing(html: bytes | str) -> ListingPage:
    """Read products from one category page."""
    soup = BeautifulSoup(html, "html.parser")
    products = []
    for card in soup.select(".type-product.product-grid-item"):
        link = card.select_one(".wd-entities-title a[href]")
        if link is None:
            continue
        # On sale, <ins> is the current price and <del> the old one.
        now = card.select_one(".price ins") or card.select_one(".price")
        classes = card.get("class", [])
        # The tag is hidden in the page source, not shown to shoppers.
        in_stock = False if "outofstock" in classes else True if "instock" in classes else None
        products.append(
            Product(
                name=clean_text(link),
                url=str(link["href"]),
                price=parse_price(clean_text(now)),
                old_price=parse_price(clean_text(card.select_one(".price del"))),
                in_stock=in_stock,
            )
        )
    return ListingPage(products, last_page_number(soup.select("a.page-numbers[href]")))
