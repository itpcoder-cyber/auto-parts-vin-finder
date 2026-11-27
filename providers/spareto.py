"""Spareto.com European aftermarket parts & pricing provider."""

from typing import Optional
from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

from categorizer import classify_category
from providers.base import DEFAULT_HEADERS, PartEntry, ProviderResult

SPARETO_BASE = "https://spareto.com"


def parse_spareto_results(html: str) -> list[PartEntry]:
    """Parse aftermarket product cards from Spareto search HTML."""
    soup = BeautifulSoup(html, "html.parser")
    parts: list[PartEntry] = []

    for card in soup.select(".product-card, .product-item, article.product, [data-product-id]"):
        title_el = card.select_one("a[href*='/products/'], .product-title, h2, h3")
        if not title_el:
            continue
        name = " ".join(title_el.get_text(" ", strip=True).split())
        href = title_el.get("href", "") if title_el.name == "a" else ""
        if not href:
            link = card.select_one("a[href]")
            href = link.get("href", "") if link else ""
        price_el = card.select_one(".price, .product-price, [class*='price']")
        brand_el = card.select_one(".brand, .manufacturer, [class*='brand']")
        parts.append(
            PartEntry(
                name=name,
                source="spareto",
                brand=" ".join(brand_el.get_text(" ", strip=True).split()) if brand_el else None,
                price=" ".join(price_el.get_text(" ", strip=True).split()) if price_el else None,
                currency="EUR" if price_el else None,
                url=urljoin(SPARETO_BASE, href) if href else None,
                category=classify_category(name),
            )
        )
    return parts


async def search_spareto(query: str, client: httpx.AsyncClient) -> ProviderResult:
    """Search Spareto by keyword or OEM part number."""
    if not query.strip():
        return ProviderResult(source="spareto", status="skipped")
    url = f"{SPARETO_BASE}/products?keywords={quote_plus(query)}"
    try:
        resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        parts = parse_spareto_results(resp.text)
        if not parts:
            return ProviderResult(source="spareto", status="no_match")
        return ProviderResult(source="spareto", status="ok", parts=parts)
    except Exception as exc:
        return ProviderResult(source="spareto", status="error", error=str(exc))
