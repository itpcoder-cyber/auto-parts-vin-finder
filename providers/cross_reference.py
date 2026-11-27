"""Zero-API-key OEM-to-Aftermarket cross-reference provider using Brave Search HTML."""

import re
from typing import Optional
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from providers.base import DEFAULT_HEADERS, PartEntry, ProviderResult

BRAVE_SEARCH_URL = "https://search.brave.com/search"

AFTERMARKET_BRANDS: tuple[str, ...] = (
    "TRW",
    "VALEO",
    "BREMBO",
    "BOSCH",
    "FERODO",
    "ATE",
    "TEXTAR",
    "ZIMMERMANN",
    "PURFLUX",
    "MANN-FILTER",
    "MANN",
    "MAHLE",
    "KNECHT",
    "SKF",
    "LUK",
    "SACHS",
    "MONROE",
    "KYB",
    "FEBI BILSTEIN",
    "FEBI",
    "DELPHI",
    "RIDEX",
    "BENDIX",
    "MEYLE",
    "CORTECO",
    "BLUE PRINT",
    "HELLA",
)

_BRANDS_ALT = "|".join(re.escape(b) for b in AFTERMARKET_BRANDS)
# Matches: "TRW GDB1402", "TRW : GDB1402", "VALEO: 301726"
_FWD_PATTERN = re.compile(
    rf"\b({_BRANDS_ALT})\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/\.]{{3,13}})\b",
    re.IGNORECASE,
)
# Matches Autodoc-style reversed titles: "301726 VALEO Plaquettes de frein"
_REV_PATTERN = re.compile(
    rf"\b([A-Z0-9][A-Z0-9\-/\.]{{3,13}})\s+({_BRANDS_ALT})\b",
    re.IGNORECASE,
)


def _is_valid_part_code(code: str, oem_number: str) -> bool:
    """Filter out years, percentages, or the OEM number itself."""
    cleaned = code.strip(".,;:-/").upper()
    if len(cleaned) < 4 or len(cleaned) > 14:
        return False
    digit_count = sum(1 for c in cleaned if c.isdigit())
    if digit_count < 3:
        return False
    if cleaned == oem_number.upper():
        return False
    # Exclude 4-digit model years (1990-2030)
    if len(cleaned) == 4 and cleaned.isdigit() and 1980 <= int(cleaned) <= 2035:
        return False
    return True


def parse_brave_cross_references(
    html: str,
    oem_number: str,
    category: Optional[str] = None,
) -> list[PartEntry]:
    """Extract aftermarket (Brand, PartNumber) pairs from Brave Search HTML."""
    soup = BeautifulSoup(html, "html.parser")
    text_blocks: list[str] = []

    for el in soup.select(".snippet, .result-content, title, .title, .snippet-description"):
        txt = " ".join(el.get_text(" ", strip=True).split())
        if txt:
            text_blocks.append(txt)

    if not text_blocks:
        text_blocks.append(" ".join(soup.get_text(" ", strip=True).split()))

    parts: list[PartEntry] = []
    seen: set[tuple[str, str]] = set()

    for block in text_blocks:
        for match in _FWD_PATTERN.finditer(block):
            brand = match.group(1).upper()
            code = match.group(2).strip(".,;:-/").upper()
            if not _is_valid_part_code(code, oem_number):
                continue
            key = (brand, code)
            if key in seen:
                continue
            seen.add(key)
            parts.append(
                PartEntry(
                    name=f"{brand} {code}",
                    source="cross_reference",
                    brand=brand,
                    oem_number=oem_number,
                    notes=f"Aftermarket equivalent for OEM {oem_number}",
                    category=category,
                )
            )

        for match in _REV_PATTERN.finditer(block):
            code = match.group(1).strip(".,;:-/").upper()
            brand = match.group(2).upper()
            if not _is_valid_part_code(code, oem_number):
                continue
            key = (brand, code)
            if key in seen:
                continue
            seen.add(key)
            parts.append(
                PartEntry(
                    name=f"{brand} {code}",
                    source="cross_reference",
                    brand=brand,
                    oem_number=oem_number,
                    notes=f"Aftermarket equivalent for OEM {oem_number}",
                    category=category,
                )
            )

    return parts


async def search_cross_reference(
    oem_number: str,
    client: httpx.AsyncClient,
    category: Optional[str] = None,
) -> ProviderResult:
    """Resolve an OEM part number to aftermarket brand equivalents via Brave Search HTML."""
    cleaned = oem_number.strip()
    if not cleaned:
        return ProviderResult(source="cross_reference", status="skipped")

    q = f"{cleaned} TRW Valeo Bosch Brembo"
    urls = [
        f"{BRAVE_SEARCH_URL}?q={quote_plus(q)}",
        f"https://www.bing.com/search?q={quote_plus(q)}",
    ]
    last_err: Optional[str] = None
    saw_rate_limit = False
    for url in urls:
        try:
            resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
            if resp.status_code == 429:
                saw_rate_limit = True
                last_err = f"429 rate-limited on {url.split('/')[2]}"
                continue
            resp.raise_for_status()
            parts = parse_brave_cross_references(resp.text, cleaned, category=category)
            if parts:
                return ProviderResult(source="cross_reference", status="ok", parts=parts)
        except Exception as exc:
            if "429" in str(exc):
                saw_rate_limit = True
            last_err = str(exc)
            continue

    if saw_rate_limit:
        return ProviderResult(source="cross_reference", status="rate_limited", error=last_err)
    if last_err:
        return ProviderResult(source="cross_reference", status="error", error=last_err)
    return ProviderResult(source="cross_reference", status="no_match")
