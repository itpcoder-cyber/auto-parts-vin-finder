"""RockAuto aftermarket catalog provider."""

from typing import Optional
from urllib.parse import quote, urljoin

import httpx
from bs4 import BeautifulSoup

from categorizer import classify_category
from providers.base import CatalogGroup, DEFAULT_HEADERS, ProviderResult

ROCKAUTO_BASE = "https://www.rockauto.com"


def parse_rockauto_categories(html: str, base_url: str) -> list[CatalogGroup]:
    """Extract aftermarket part categories from a RockAuto vehicle catalog page."""
    soup = BeautifulSoup(html, "html.parser")
    groups: list[CatalogGroup] = []
    seen: set[str] = set()

    for link in soup.select("a.navlabellink, td.nlabel a"):
        text = " ".join(link.get_text(" ", strip=True).split())
        href = link.get("href", "").strip()
        if not text or not href:
            continue
        full_url = urljoin(base_url, href)
        if full_url in seen:
            continue
        seen.add(full_url)
        groups.append(
            CatalogGroup(
                name=text,
                source="rockauto",
                url=full_url,
                category=classify_category(text),
            )
        )
    return groups


async def search_rockauto(
    make: Optional[str],
    year: Optional[str],
    model: Optional[str],
    client: httpx.AsyncClient,
) -> ProviderResult:
    """Query RockAuto catalog tree when Make/Year/Model are available."""
    if not (make and year and model):
        return ProviderResult(source="rockauto", status="skipped")

    url = (
        f"{ROCKAUTO_BASE}/en/catalog/"
        f"{quote(make.lower())},{quote(year)},{quote(model.lower())}"
    )
    try:
        resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        groups = parse_rockauto_categories(resp.text, str(resp.url))
        if not groups:
            return ProviderResult(source="rockauto", status="no_match")
        return ProviderResult(source="rockauto", status="ok", groups=groups)
    except Exception as exc:
        return ProviderResult(source="rockauto", status="error", error=str(exc))
