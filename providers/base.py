"""Shared provider models and HTTP utilities."""

import os
from typing import Optional

from pydantic import BaseModel

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def get_request_timeout() -> float:
    """Return configured HTTP timeout in seconds, capped for ISLI 120s proxy safety."""
    try:
        val = float(os.environ.get("REQUEST_TIMEOUT", "20"))
        return min(max(val, 2.0), 30.0)
    except ValueError:
        return 20.0


class CatalogGroup(BaseModel):
    """Represents a navigable OEM or aftermarket part category/assembly."""

    name: str
    source: str
    url: Optional[str] = None
    category: Optional[str] = None


class PartEntry(BaseModel):
    """Represents a specific OEM or aftermarket part listing."""

    name: str
    source: str
    oem_number: Optional[str] = None
    brand: Optional[str] = None
    price: Optional[str] = None
    currency: Optional[str] = None
    quantity: Optional[str] = None
    notes: Optional[str] = None
    image_url: Optional[str] = None
    diagram_url: Optional[str] = None
    url: Optional[str] = None
    category: Optional[str] = None


class ProviderResult(BaseModel):
    """Standardized output from a single provider."""

    source: str
    status: str  # "ok", "no_match", "error", "skipped"
    groups: list[CatalogGroup] = []
    parts: list[PartEntry] = []
    error: Optional[str] = None
