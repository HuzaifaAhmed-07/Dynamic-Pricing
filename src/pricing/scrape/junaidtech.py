"""JunaidTech: sitemap links and product pages only, never its private API."""

import json
import re

from bs4 import BeautifulSoup

from pricing.scrape.parse import Product, parse_price

SITEMAP_PATH = "/sitemap.xml"


def product_links(sitemap: bytes | str) -> list[str]:
    """Return the product page addresses in the sitemap."""
    text = sitemap.decode("utf-8", "replace") if isinstance(sitemap, bytes) else sitemap
    links = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", text)
    return list(dict.fromkeys(link for link in links if "/product/" in link))


def name_from_link(link: str) -> str:
    """Turn ".../product/redragon-m711-cobra" into "redragon m711 cobra"."""
    return link.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")


def parse_product(html: bytes | str, url: str) -> Product | None:
    """Read the schema.org data in a product page. None if the page has no product."""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.get_text(), strict=False)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict) or data.get("@type") != "Product":
            continue
        offer = data.get("offers") or {}
        if isinstance(offer, list):
            offer = offer[0] if offer else {}
        availability = str(offer.get("availability", "")).rsplit("/", 1)[-1]
        return Product(
            name=" ".join(str(data["name"]).split()),
            url=url,
            price=parse_price(str(offer.get("price") or "")),
            in_stock={"InStock": True, "OutOfStock": False}.get(availability),
            brand=(data.get("brand") or {}).get("name") or None,
        )
    return None
