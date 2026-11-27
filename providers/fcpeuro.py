"""FCP Euro European OEM/aftermarket parts provider."""

from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

from categorizer import classify_category
from providers.base import DEFAULT_HEADERS, PartEntry, ProviderResult

FCPEURO_BASE = "https://www.fcpeuro.com"


def parse_fcpeuro_results(html: str) -> list[PartEntry]:
    """Parse product listings from FCP Euro search HTML."""
    soup = BeautifulSoup(html, "html.parser")
    parts: list[PartEntry] = []

    for card in soup.select(".hit, .product-card, .grid-x .cell a.hit__name"):
        link = card if card.name == "a" else card.select_one("a.hit__name, a[href*='/products/']")
        if not link:
            continue
        name = " ".join(link.get_text(" ", strip=True).split())
        href = link.get("href", "")
        if not name:
            continue
        price_el = card.select_one(".hit__money, .price") if card.name != "a" else None
        sku_el = card.select_one(".hit__sku, .sku") if card.name != "a" else None
        parts.append(
            PartEntry(
                name=name,
                source="fcpeuro",
                oem_number=" ".join(sku_el.get_text(" ", strip=True).split()) if sku_el else None,
                price=" ".join(price_el.get_text(" ", strip=True).split()) if price_el else None,
                currency="USD" if price_el else None,
                url=urljoin(FCPEURO_BASE, href) if href else None,
                category=classify_category(name),
            )
        )
    return parts


async def search_fcpeuro(query: str, client: httpx.AsyncClient) -> ProviderResult:
    """Search FCP Euro by keyword or OEM part number."""
    if not query.strip():
        return ProviderResult(source="fcpeuro", status="skipped")
    url = f"{FCPEURO_BASE}/search?keywords={quote_plus(query)}"
    try:
        resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        parts = parse_fcpeuro_results(resp.text)
        if not parts:
            return ProviderResult(source="fcpeuro", status="no_match")
        return ProviderResult(source="fcpeuro", status="ok", parts=parts)
    except Exception as exc:
        return ProviderResult(source="fcpeuro", status="error", error=str(exc))
