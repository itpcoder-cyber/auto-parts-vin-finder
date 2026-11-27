"""ISLI AI v2.0 HTTP microservice for Multi-Source VIN Auto Parts Finder."""

import os
from pathlib import Path
from typing import Optional

import httpx
import jwt
import yaml
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from aggregator import find_parts_by_vin, search_by_part_number
from providers.base import get_request_timeout
from providers.catcar import fetch_group_parts

MANIFEST_PATH = Path(__file__).parent / "isli-skill.yaml"
with MANIFEST_PATH.open("r", encoding="utf-8") as fh:
    MANIFEST = yaml.safe_load(fh)

app = FastAPI(
    title=MANIFEST.get("name", "Multi-Source VIN Auto Parts Finder"),
    version=MANIFEST.get("version", "1.0.0"),
)


class VinSearchRequest(BaseModel):
    vin: str = Field(..., description="17-character Vehicle Identification Number.")
    query: Optional[str] = Field(None, description="Optional part keyword or name.")
    category: Optional[str] = Field(None, description="Optional canonical category filter.")
    brand_override: Optional[str] = Field(None, description="Optional CatCar brand slug.")
    limit_per_category: int = Field(10, ge=1, le=50)


class PartNumberSearchRequest(BaseModel):
    part_number: str = Field(..., description="OEM or aftermarket part number.")
    limit: int = Field(15, ge=1, le=50)


class CatalogGroupRequest(BaseModel):
    group_url: str = Field(..., description="CatCar.info group/assembly URL.")


def verify_jwt(x_internal_auth: str = Header(...)) -> dict:
    """Verify ISLI Core internal HS256 JWT passed via X-Internal-Auth."""
    secret = os.environ.get("JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=500, detail="JWT_SECRET environment variable not set")

    try:
        return jwt.decode(x_internal_auth, secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc


@app.get("/health")
def health_check() -> dict:
    """ISLI USR health probe."""
    return {"status": "ok"}


@app.get("/.well-known/isli-manifest")
def get_manifest() -> dict:
    """Return the skill manifest as JSON."""
    return MANIFEST


@app.post("/find-parts-by-vin")
async def api_find_parts_by_vin(
    request: VinSearchRequest,
    _token: dict = Depends(verify_jwt),
) -> dict:
    """Decode VIN and search all accessible OEM & aftermarket sources in parallel."""
    try:
        data = await find_parts_by_vin(
            vin=request.vin,
            query=request.query,
            category=request.category,
            brand_override=request.brand_override,
            limit_per_category=request.limit_per_category,
        )
        return {"status": "success", "data": data}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/search-by-part-number")
async def api_search_by_part_number(
    request: PartNumberSearchRequest,
    _token: dict = Depends(verify_jwt),
) -> dict:
    """Search aftermarket equivalents & pricing by OEM/aftermarket part number."""
    try:
        data = await search_by_part_number(
            part_number=request.part_number,
            limit=request.limit,
        )
        return {"status": "success", "data": data}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/get-catalog-group-parts")
async def api_get_catalog_group_parts(
    request: CatalogGroupRequest,
    _token: dict = Depends(verify_jwt),
) -> dict:
    """Drill into a specific CatCar.info assembly/group URL for OEM part rows."""
    try:
        async with httpx.AsyncClient(timeout=get_request_timeout()) as client:
            parts = await fetch_group_parts(request.group_url, client)
        return {
            "status": "success",
            "data": {
                "group_url": request.group_url,
                "parts": [p.model_dump(exclude_none=True) for p in parts],
                "total_found": len(parts),
            },
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
