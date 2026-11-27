"""Parallel multi-source aggregator for VIN and part-number searches."""

import asyncio
from typing import Optional

import httpx

from categorizer import categorize_results, classify_category, to_french_query
from providers.autozone_ma import search_autozone_ma
from providers.base import CatalogGroup, PartEntry, ProviderResult, get_request_timeout
from providers.catcar import search_catcar
from providers.cross_reference import search_cross_reference
from providers.fcpeuro import search_fcpeuro
from providers.megazip import search_megazip
from providers.rockauto import search_rockauto
from vin_decoder import decode_vin


def _build_aftermarket_query(
    query: Optional[str],
    category: Optional[str],
    make: Optional[str],
    model: Optional[str],
    year: Optional[str],
    catcar_brand: Optional[str] = None,
) -> Optional[str]:
    """Build a concise aftermarket search string when query or category is given."""
    base_term = query or (category.replace("_", " ") if category else None)
    if not base_term:
        return None
    resolved_make = make or (catcar_brand if catcar_brand and catcar_brand != "totalcatalog" else None)
    vehicle_bits = [b for b in (year, resolved_make, model) if b]
    if vehicle_bits:
        return f"{' '.join(vehicle_bits)} {base_term}"
    return base_term


def _collect_rate_limit_alerts(results: list[ProviderResult]) -> list[dict]:
    """Build structured warning alerts for any rate-limited provider."""
    alerts: list[dict] = []
    seen_sources: set[str] = set()
    for res in results:
        is_rl = res.status == "rate_limited" or (res.error and "429" in res.error)
        if not is_rl or res.source in seen_sources:
            continue
        seen_sources.add(res.source)
        alerts.append(
            {
                "level": "warning",
                "code": "RATE_LIMITED",
                "source": res.source,
                "message": (
                    f"Provider '{res.source}' was rate-limited (HTTP 429). "
                    "OEM numbers were still collected; retry shortly or cross-reference the OEM numbers directly."
                ),
            }
        )
    return alerts


async def find_parts_by_vin(
    vin: str,
    query: Optional[str] = None,
    category: Optional[str] = None,
    brand_override: Optional[str] = None,
    limit_per_category: int = 10,
) -> dict:
    """Decode a VIN and fan out across all accessible OEM & aftermarket sources."""
    timeout = get_request_timeout()
    async with httpx.AsyncClient(timeout=timeout) as client:
        # Stage 1: Decode VIN + query CatCar OEM catalog in parallel
        (specs, vpic_status), catcar_res = await asyncio.gather(
            decode_vin(vin, client=client),
            search_catcar(
                vin.strip().upper(),
                brand_override.strip().lower() if brand_override else "renault" if vin.strip().upper()[:3] in {"VF1", "UU1"} else "totalcatalog",
                client,
                query=query,
                category=category,
                model=None,
            ) if brand_override else asyncio.sleep(0, result=None),
        )
        brand = brand_override.strip().lower() if brand_override else specs.catcar_brand
        if catcar_res is None:
            catcar_res = await search_catcar(
                specs.vin, brand, client, query=query, category=category, model=specs.model
            )

        aftermarket_q = _build_aftermarket_query(
            query=query,
            category=category,
            make=specs.make,
            model=specs.model,
            year=specs.year,
            catcar_brand=brand,
        )

        # Pick 1 primary OEM number discovered in Stage 1 (skipping bolts/screws/calipers when searching pads)
        oem_candidates: list[str] = []
        q_l = (query or "").lower()
        for p in catcar_res.parts:
            if not p.oem_number:
                continue
            name_l = p.name.lower()
            if "pad" in q_l and any(skip in name_l for skip in ("calpr", "scrw", "bolt", "bleed", "service exchange")):
                continue
            if p.oem_number not in oem_candidates:
                oem_candidates.append(p.oem_number)
                break
        if not oem_candidates:
            for p in catcar_res.parts:
                if p.oem_number:
                    oem_candidates.append(p.oem_number)
                    break

        inferred_cat = category or (classify_category(query) if query else None)

        # Stage 2: Fan out across OEM cross-reference + aftermarket stores
        tasks = [
            search_megazip(specs.vin, client),
            search_rockauto(specs.make, specs.year, specs.model, client),
        ]
        for oem in oem_candidates:
            tasks.append(search_cross_reference(oem, client, category=inferred_cat))
        if aftermarket_q:
            fr_term = to_french_query(query or category.replace("_", " "))
            tasks.append(search_autozone_ma(fr_term, client))
            tasks.append(search_fcpeuro(aftermarket_q, client))

        stage2_results: list[ProviderResult] = await asyncio.gather(*tasks)

    results: list[ProviderResult] = [catcar_res, *stage2_results]
    all_groups: list[CatalogGroup] = []
    all_parts: list[PartEntry] = []
    sources_status: dict[str, str] = {"nhtsa_vpic": vpic_status}

    for res in results:
        prev = sources_status.get(res.source)
        cur = res.status if not res.error else f"error: {res.error}"
        if prev == "ok":
            sources_status[res.source] = "ok"
        else:
            sources_status[res.source] = cur
        all_groups.extend(res.groups)
        all_parts.extend(res.parts)

    if not oem_candidates:
        sources_status.setdefault("cross_reference", "skipped (no OEM number found in Stage 1)")
    if not aftermarket_q:
        sources_status.setdefault("autozone_ma", "skipped (provide query or category)")
        sources_status.setdefault("fcpeuro", "skipped (provide query or category)")

    categorized = categorize_results(
        groups=all_groups,
        parts=all_parts,
        category_filter=category,
        query=query,
        limit_per_category=max(1, min(limit_per_category, 50)),
    )

    aftermarket_equivalents: list[str] = []
    for p in all_parts:
        if p.source == "cross_reference" and p.name not in aftermarket_equivalents:
            aftermarket_equivalents.append(p.name)

    total_items = sum(
        len(bucket["oem_groups"]) + len(bucket["parts"])
        for bucket in categorized.values()
    )

    return {
        "vehicle": specs.model_dump(exclude_none=True),
        "aftermarket_equivalents": aftermarket_equivalents[:20],
        "categories": categorized,
        "total_categories": len(categorized),
        "total_items": total_items,
        "alerts": _collect_rate_limit_alerts(results),
        "sources_status": sources_status,
    }


async def search_by_part_number(part_number: str, limit: int = 15) -> dict:
    """Cross-reference an OEM or aftermarket part number across accessible stores."""
    cleaned = part_number.strip()
    if not cleaned:
        raise ValueError("part_number must not be empty.")

    timeout = get_request_timeout()
    async with httpx.AsyncClient(timeout=timeout) as client:
        results: list[ProviderResult] = await asyncio.gather(
            search_cross_reference(cleaned, client),
            search_autozone_ma(cleaned, client),
            search_megazip(cleaned, client),
            search_fcpeuro(cleaned, client),
        )

    parts: list[dict] = []
    sources_status: dict[str, str] = {}
    capped_limit = max(1, min(limit, 50))

    for res in results:
        sources_status[res.source] = res.status if not res.error else f"error: {res.error}"
        for part in res.parts:
            if len(parts) >= capped_limit:
                break
            parts.append(part.model_dump(exclude_none=True))

    return {
        "part_number": cleaned,
        "results": parts,
        "total_found": len(parts),
        "alerts": _collect_rate_limit_alerts(results),
        "sources_status": sources_status,
    }
