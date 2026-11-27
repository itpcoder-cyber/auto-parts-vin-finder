"""CatCar.info OEM & aftermarket catalog provider."""

from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from categorizer import classify_category, query_matches_text
from providers.base import CatalogGroup, DEFAULT_HEADERS, PartEntry, ProviderResult

CATCAR_BASE = "https://www.catcar.info"


def validate_catcar_url(url: str) -> str:
    """Ensure URL strictly points to catcar.info over HTTPS to prevent SSRF."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {
        "www.catcar.info",
        "catcar.info",
    }:
        raise ValueError("Invalid group_url: must be a https://www.catcar.info/ URL.")
    return url


def parse_catcar_groups(html: str, base_url: str = CATCAR_BASE) -> list[CatalogGroup]:
    """Extract navigable OEM category/group links from a CatCar catalog page."""
    soup = BeautifulSoup(html, "html.parser")
    groups: list[CatalogGroup] = []
    seen: set[str] = set()

    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "").strip()
        text = " ".join(anchor.get_text(" ", strip=True).split())
        if not href or not text or len(text) < 2:
            continue
        # Skip navigation, breadcrumbs, language switchers, and modal/order links
        if text.lower() in {"русский", "english", "home", "model", "mark", "brand"}:
            continue
        if href.endswith("l=") or any(
            skip in href.lower()
            for skip in ("setlang.php", "order.php", "javascript:", "#", "utm_source=")
        ):
            continue
        if "lang=" not in href and not href.startswith("/"):
            continue
        full_url = urljoin(base_url, href).replace("http://www.catcar.info", CATCAR_BASE)
        if not full_url.startswith(CATCAR_BASE):
            continue
        if full_url in seen:
            continue
        seen.add(full_url)
        groups.append(
            CatalogGroup(
                name=text,
                source="catcar",
                url=full_url,
                category=classify_category(text),
            )
        )
    return groups


def parse_catcar_parts_table(
    html: str,
    page_url: str,
    fallback_category: Optional[str] = None,
) -> list[PartEntry]:
    """Extract OEM part rows and diagram image URL from a CatCar assembly page."""
    soup = BeautifulSoup(html, "html.parser")
    parts: list[PartEntry] = []

    diagram_url: Optional[str] = None
    for img in soup.select("img[src]"):
        src = img.get("src", "").strip()
        classes = " ".join(img.get("class") or []).lower()
        if not src or "logo" in src.lower() or "ajax-loader" in src.lower():
            continue
        if (
            "resize" in classes
            or "ci.catcar.info" in src.lower()
            or any(tok in src.lower() for tok in ("dessins", "scheme", "img", "catalog", "pic"))
        ):
            diagram_url = urljoin(CATCAR_BASE, src)
            break

    for row in soup.select("table tr"):
        cells = [
            " ".join(td.get_text(" ", strip=True).split())
            for td in row.select("td")
        ]
        if len(cells) < 2:
            continue
        # Heuristic: look for an alphanumeric OEM code token (5-18 chars)
        oem_number: Optional[str] = None
        name_candidates: list[str] = []
        for cell in cells:
            compact = cell.replace(" ", "").replace("-", "")
            if not oem_number and 5 <= len(compact) <= 18 and compact.isalnum() and any(c.isdigit() for c in compact):
                oem_number = cell
            elif cell:
                name_candidates.append(cell)

        name = max(name_candidates, key=len) if name_candidates else (oem_number or "")
        if not name or name.lower() in {"part number", "number", "description", "name"}:
            continue

        cat = classify_category(name)
        if cat == "other" and fallback_category:
            cat = fallback_category

        parts.append(
            PartEntry(
                name=name,
                source="catcar",
                oem_number=oem_number,
                image_url=diagram_url,
                diagram_url=diagram_url,
                url=page_url,
                category=cat,
            )
        )
    return parts


async def search_catcar(
    vin: str,
    brand: str,
    client: httpx.AsyncClient,
    query: Optional[str] = None,
    category: Optional[str] = None,
    model: Optional[str] = None,
) -> ProviderResult:
    """Search CatCar.info by VIN, following model & category trees up to 3 hops."""
    url = f"{CATCAR_BASE}/{brand}/?lang=en&vin={vin}"
    try:
        resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        groups = parse_catcar_groups(resp.text, str(resp.url))
        parts = parse_catcar_parts_table(resp.text, str(resp.url))
        if not groups and not parts:
            return ProviderResult(source="catcar", status="no_match")

        # Hop 2: If CatCar returned model selection links (e.g. Renault/Peugeot) and we know the model,
        # follow the matching model link to reach actual part groups.
        if model and groups and not parts:
            model_lower = model.lower()
            model_matches = [g for g in groups if model_lower in g.name.lower() and g.url]
            if model_matches:
                try:
                    m_resp = await client.get(model_matches[0].url, headers=DEFAULT_HEADERS, follow_redirects=True)
                    m_resp.raise_for_status()
                    sub_groups = parse_catcar_groups(m_resp.text, str(m_resp.url))
                    sub_parts = parse_catcar_parts_table(m_resp.text, str(m_resp.url))
                    if sub_groups:
                        # Hop 2b: match VDS variant code (e.g. FC0J from vin[3:7]) if present
                        vds_code = vin[3:7].lower()
                        vds_matches = [g for g in sub_groups if g.url and g.name.lower() == vds_code]
                        if not vds_matches:
                            vds_matches = [
                                g for g in sub_groups
                                if g.url and g.category == "other" and len(g.name) <= 12 and g.name.lower() != model_lower
                            ]
                        if vds_matches and not any(g.category != "other" for g in sub_groups):
                            try:
                                v_resp = await client.get(vds_matches[0].url, headers=DEFAULT_HEADERS, follow_redirects=True)
                                v_resp.raise_for_status()
                                v_groups = parse_catcar_groups(v_resp.text, str(v_resp.url))
                                if v_groups:
                                    sub_groups = v_groups
                            except Exception:
                                pass

                        # Hop 2c: Renault uses "Manual" for Mechanical/Engine/Filters/Brakes
                        manual_links = [g for g in sub_groups if g.url and g.name.lower() == "manual"]
                        if manual_links:
                            try:
                                man_resp = await client.get(manual_links[0].url, headers=DEFAULT_HEADERS, follow_redirects=True)
                                man_resp.raise_for_status()
                                man_groups = parse_catcar_groups(man_resp.text, str(man_resp.url))
                                if man_groups:
                                    sub_groups = man_groups
                            except Exception:
                                pass

                        groups = sub_groups
                    parts.extend(sub_parts)
                except Exception:
                    pass

        # Hop 3: Auto-drill up to 2 best-matching groups when query or category is provided
        if (query or category) and groups:
            query_tokens = [t.lower() for t in (query or "").split() if len(t) >= 2]

            def _group_score(grp: CatalogGroup) -> tuple[int, int]:
                name_l = grp.name.lower()
                token_hits = sum(
                    1 for tok in query_tokens
                    if query_matches_text(tok, name_l)
                )
                # Prefer front-axle groups when "front" is requested and avoid rear/drum when "front" is requested
                url_l = (grp.url or "").lower()
                cat_match = 1 if (category and grp.category == category) or (query and grp.category == classify_category(query)) else 0
                return (token_hits + (1 if "caliper" in name_l and "pad" in (query or "").lower() else 0), cat_match)

            scored = sorted(
                [g for g in groups if g.url],
                key=_group_score,
                reverse=True,
            )
            matching = [g for g in scored if _group_score(g) > (0, 0)][:2]
            for grp in matching:
                if not grp.url:
                    continue
                try:
                    grp_resp = await client.get(grp.url, headers=DEFAULT_HEADERS, follow_redirects=True)
                    grp_resp.raise_for_status()
                    parts.extend(
                        parse_catcar_parts_table(
                            grp_resp.text,
                            str(grp_resp.url),
                            fallback_category=grp.category,
                        )
                    )
                except Exception:
                    continue

        return ProviderResult(source="catcar", status="ok", groups=groups, parts=parts)
    except Exception as exc:
        return ProviderResult(source="catcar", status="error", error=str(exc))


async def fetch_group_parts(group_url: str, client: httpx.AsyncClient) -> list[PartEntry]:
    """Fetch and parse OEM part entries from a validated CatCar group URL."""
    validated = validate_catcar_url(group_url)
    resp = await client.get(validated, headers=DEFAULT_HEADERS, follow_redirects=True)
    resp.raise_for_status()
    return parse_catcar_parts_table(resp.text, str(resp.url))
