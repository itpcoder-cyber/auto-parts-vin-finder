"""MegaZip.net OEM catalog & pricing provider."""

from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

from categorizer import classify_category
from providers.base import CatalogGroup, DEFAULT_HEADERS, PartEntry, ProviderResult

MEGAZIP_BASE = "https://www.megazip.net"


def parse_megazip_search(html: str, page_url: str) -> tuple[list[CatalogGroup], list[PartEntry]]:
    """Parse vehicle/catalog matches and part listings from MegaZip search HTML."""
    soup = BeautifulSoup(html, "html.parser")
    groups: list[CatalogGroup] = []
    parts: list[PartEntry] = []

    for anchor in soup.select("a[href*='/zapchasti-dlya-avtomobilej/'], a[href*='/cars/'], a[href*='/oem/']"):
        href = anchor.get("href", "").strip()
        text = " ".join(anchor.get_text(" ", strip=True).split())
        if not href or not text:
            continue
        full_url = urljoin(MEGAZIP_BASE, href)
        if "/oem/" in href:
            parts.append(
                PartEntry(
                    name=text,
                    source="megazip",
                    url=full_url,
                    category=classify_category(text),
                )
            )
        else:
            groups.append(
                CatalogGroup(
                    name=text,
                    source="megazip",
                    url=full_url,
                    category=classify_category(text),
                )
            )

    return groups, parts


async def search_megazip(query: str, client: httpx.AsyncClient) -> ProviderResult:
    """Search MegaZip by VIN or part number."""
    url = f"{MEGAZIP_BASE}/search?q={quote_plus(query)}"
    try:
        resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        groups, parts = parse_megazip_search(resp.text, str(resp.url))
        if not groups and not parts:
            return ProviderResult(source="megazip", status="no_match")
        return ProviderResult(source="megazip", status="ok", groups=groups, parts=parts)
    except Exception as exc:
        return ProviderResult(source="megazip", status="error", error=str(exc))
