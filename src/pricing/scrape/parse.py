"""Shared pieces of the store adapters."""

import re
from dataclasses import dataclass, field

from bs4 import Tag


@dataclass(frozen=True)
class Product:
    """One product exactly as a store lists it. Each colour is its own product here."""

    name: str
    url: str
    price: int | None  # PKR; None when the store shows no price
    old_price: int | None = None
    in_stock: bool | None = None  # None when unknown
    brand: str | None = None
    used: bool = False


@dataclass(frozen=True)
class ListingPage:
    """The products on one listing page and the number of the last page."""

    products: list[Product] = field(default_factory=list)
    last_page: int = 1


def clean_text(tag: Tag | None) -> str:
    """Return the text of a tag with single spaces, or an empty string."""
    return " ".join(tag.get_text(" ").split()) if tag else ""


def parse_price(text: str | None) -> int | None:
    """Read the first amount in `text`: "₨ 2,130" gives 2130. Zero counts as no price."""
    match = re.search(r"\d[\d,]*(?:\.\d+)?", text or "")
    if not match:
        return None
    return round(float(match.group().replace(",", ""))) or None


def last_page_number(links: list[Tag]) -> int:
    """Find the highest /page/N/ among pagination links."""
    numbers = [re.search(r"/page/(\d+)", str(link.get("href", ""))) for link in links]
    return max((int(n.group(1)) for n in numbers if n), default=1)
