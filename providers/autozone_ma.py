"""AutoZone.ma Moroccan auto parts store provider (MAD pricing)."""

import json
from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

from categorizer import classify_category
from providers.base import DEFAULT_HEADERS, PartEntry, ProviderResult

AUTOZONE_MA_BASE = "https://autozone.ma"


def parse_autozone_ma_results(html: str) -> list[PartEntry]:
    """Parse product listings from AutoZone.ma JSON-LD and HTML cards."""
    soup = BeautifulSoup(html, "lxml" if False else "html.parser")
    parts: list[PartEntry] = []
    seen_urls: set[str] = set()

    for card in soup.select(".card"):
        title_el = card.select_one("h2, h3, .title, .name, a[href*='/product/']")
        if not title_el:
            continue
        name = " ".join(title_el.get_text(" ", strip=True).split())
        if not name:
            continue
        link = title_el if title_el.name == "a" else card.select_one("a[href]")
        href = link.get("href", "") if link else ""
        full_url = urljoin(AUTOZONE_MA_BASE, href) if href else None
        if full_url and full_url in seen_urls:
            continue
        if full_url:
            seen_urls.add(full_url)
        price_el = card.select_one(".price, [class*='price']")
        parts.append(
            PartEntry(
                name=name,
                source="autozone_ma",
                price=" ".join(price_el.get_text(" ", strip=True).split()) if price_el else None,
                currency="MAD" if price_el else None,
                url=full_url,
                category=classify_category(name),
            )
        )

    if not parts:
        for script in soup.select("script[type='application/ld+json']"):
            try:
                data = json.loads(script.string or "{}")
            except Exception:
                continue
            graph = data.get("@graph") if isinstance(data, dict) else None
            if not isinstance(graph, list):
                continue
            for node in graph:
                if node.get("@type") != "ItemList":
                    continue
                for item in node.get("itemListElement", []):
                    name = (item.get("name") or "").strip()
                    url = item.get("url")
                    if not name or (url and url in seen_urls):
                        continue
                    if url:
                        seen_urls.add(url)
                    parts.append(
                        PartEntry(
                            name=name,
                            source="autozone_ma",
                            url=url,
                            category=classify_category(name),
                        )
                    )

    return parts


async def search_autozone_ma(query: str, client: httpx.AsyncClient) -> ProviderResult:
    """Search AutoZone.ma using a French or English part query."""
    if not query.strip():
        return ProviderResult(source="autozone_ma", status="skipped")
    url = f"{AUTOZONE_MA_BASE}/?q={quote_plus(query)}"
    try:
        resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        parts = parse_autozone_ma_results(resp.text)
        if not parts:
            return ProviderResult(source="autozone_ma", status="no_match")
        return ProviderResult(source="autozone_ma", status="ok", parts=parts)
    except Exception as exc:
        return ProviderResult(source="autozone_ma", status="error", error=str(exc))
