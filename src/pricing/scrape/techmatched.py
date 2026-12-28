"""TechMatched (WooCommerce, own theme) listing pages."""

from bs4 import BeautifulSoup

from pricing.scrape.parse import ListingPage, Product, clean_text, last_page_number, parse_price


def page_path(category_path: str, page: int) -> str:
    """12 products per page, fixed by the store."""
    return f"{category_path}page/{page}/" if page > 1 else category_path


def parse_listing(html: bytes | str) -> ListingPage:
    """Read products from one category page."""
    soup = BeautifulSoup(html, "html.parser")
    products = []
    for card in soup.select(".tm-product-card"):
        # Real results use <h2>. Promoted items from other categories use <h3>.
        link = card.select_one("h2.tm-product-card__title a[href]")
        if link is None:
            continue
        badge = clean_text(card.select_one(".tm-product-card__badges-row")).lower()
        in_stock = None
        if "out of stock" in badge or "sold out" in badge:
            in_stock = False
        elif "in stock" in badge or "left" in badge:
            in_stock = True
        products.append(
            Product(
                name=clean_text(link),
                url=str(link["href"]),
                price=parse_price(clean_text(card.select_one(".tm-price__now"))),
                old_price=parse_price(clean_text(card.select_one(".tm-price del, .tm-price__was"))),
                in_stock=in_stock,
                used=card.select_one(".tm-badge--used") is not None,
                brand=clean_text(card.select_one(".tm-code")) or None,
            )
        )
    pages = soup.select("a[href*='/page/']")
    return ListingPage(products, last_page_number(pages))
