"""VIN validation, local WMI-to-brand routing, and NHTSA vPIC API decoding."""

import os
import re
from typing import Optional

import httpx
from pydantic import BaseModel

VIN_PATTERN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")

# WMI (first 3 chars, or 2-char prefix fallback) -> CatCar.info catalog slug
WMI_TO_CATCAR: dict[str, str] = {
    "VF1": "renault",
    "UU1": "renault",
    "VF3": "peugeot",
    "ZFA": "totalcatalog",
    "VF7": "citroen",
    "VR1": "citroen",
    "VR3": "peugeot",
    "VR7": "citroen",
    "WVW": "audivw",
    "WV1": "audivw",
    "WV2": "audivw",
    "WAU": "audivw",
    "WUA": "audivw",
    "VSS": "audivw",
    "TMB": "audivw",
    "WBA": "bmw",
    "WBS": "bmw",
    "WBY": "bmw",
    "WMW": "bmw",
    "WDB": "mercedes",
    "WDD": "mercedes",
    "WDC": "mercedes",
    "WDF": "mercedes",
    "WME": "mercedes",
    "W0L": "opel",
    "W0V": "opel",
    "WF0": "ford",
    "1FA": "ford",
    "1FB": "ford",
    "1FC": "ford",
    "1FD": "ford",
    "1FM": "ford",
    "1FT": "ford",
    "3FA": "ford",
    "JTD": "toyota",
    "JTE": "toyota",
    "JTH": "toyota",
    "JTJ": "toyota",
    "JTM": "toyota",
    "JTN": "toyota",
    "SB1": "toyota",
    "NMT": "toyota",
    "4T1": "toyota",
    "5TD": "toyota",
    "KMH": "hyundai",
    "KM8": "hyundai",
    "TMA": "hyundai",
    "KNA": "kia",
    "KND": "kia",
    "U5Y": "kia",
    "JN1": "nissan",
    "JN8": "nissan",
    "SJN": "nissan",
    "1N4": "nissan",
    "JHM": "honda",
    "SHH": "honda",
    "1HG": "honda",
    "2HG": "honda",
    "JMZ": "mazda",
    "JM1": "mazda",
    "JA3": "mitsubishi",
    "JA4": "mitsubishi",
    "JMB": "mitsubishi",
    "JF1": "subaru",
    "JF2": "subaru",
    "JS2": "suzuki",
    "JS3": "suzuki",
    "TSM": "suzuki",
    "YV1": "volvo",
    "YV4": "volvo",
    "SAJ": "jaguar",
    "1C3": "chrysler",
    "1C4": "chrysler",
    "2C3": "chrysler",
    "KPT": "ssangyong",
}

MAKE_TO_CATCAR: dict[str, str] = {
    "VOLKSWAGEN": "audivw",
    "VW": "audivw",
    "AUDI": "audivw",
    "SEAT": "audivw",
    "SKODA": "audivw",
    "BMW": "bmw",
    "MINI": "bmw",
    "ROLLS-ROYCE": "bmw",
    "MERCEDES-BENZ": "mercedes",
    "MERCEDES": "mercedes",
    "SMART": "mercedes",
    "RENAULT": "renault",
    "PEUGEOT": "peugeot",
    "CITROEN": "citroen",
    "OPEL": "opel",
    "VAUXHALL": "opel",
    "FORD": "ford",
    "TOYOTA": "toyota",
    "LEXUS": "toyota",
    "HYUNDAI": "hyundai",
    "KIA": "kia",
    "NISSAN": "nissan",
    "HONDA": "honda",
    "MAZDA": "mazda",
    "MITSUBISHI": "mitsubishi",
    "SUBARU": "subaru",
    "SUZUKI": "suzuki",
    "VOLVO": "volvo",
    "JAGUAR": "jaguar",
    "CHRYSLER": "chrysler",
    "DODGE": "chrysler",
    "JEEP": "chrysler",
    "DACIA": "renault",
    "ISUZU": "isuzu",
    "SSANGYONG": "ssangyong",
}

WMI_TO_MAKE: dict[str, str] = {
    "VF1": "Renault",
    "UU1": "Dacia",
    "VF3": "Peugeot",
    "VR3": "Peugeot",
    "VF7": "Citroen",
    "VR7": "Citroen",
    "VR1": "Citroen",
    "WVW": "Volkswagen",
    "WAU": "Audi",
    "VSS": "SEAT",
    "TMB": "Skoda",
    "WBA": "BMW",
    "WBS": "BMW",
    "WDB": "Mercedes-Benz",
    "WDD": "Mercedes-Benz",
    "W0L": "Opel",
    "ZFA": "Fiat",
    "WF0": "Ford",
    "KMH": "Hyundai",
    "KNA": "Kia",
}

# (WMI, VDS prefix) -> European/Moroccan model name
EU_VDS_MODELS: tuple[tuple[str, str, str], ...] = (
    ("VF1", "FC0J", "Kangoo"),
    ("VF1", "FC", "Kangoo"),
    ("VF1", "KC", "Kangoo"),
    ("VF1", "FW", "Kangoo"),
    ("VF1", "KW", "Kangoo"),
    ("VF1", "BR", "Clio"),
    ("VF1", "CR", "Clio"),
    ("VF1", "BH", "Clio"),
    ("VF1", "5R", "Clio"),
    ("VF1", "BZ", "Megane"),
    ("VF1", "KZ", "Megane"),
    ("VF1", "DZ", "Megane"),
    ("VF1", "2R", "Captur"),
    ("VF1", "HS", "Duster"),
    ("VF1", "H5", "Duster"),
    ("UU1", "HS", "Duster"),
    ("UU1", "SD", "Sandero"),
    ("UU1", "5S", "Sandero"),
    ("UU1", "JS", "Logan"),
    ("UU1", "LS", "Logan"),
    ("UU1", "DJ", "Dokker"),
)


def decode_eu_vds(vin: str) -> tuple[Optional[str], Optional[str]]:
    """Infer Make and Model from European/Moroccan WMI + VDS prefixes."""
    wmi = vin[:3]
    vds = vin[3:9]
    make = WMI_TO_MAKE.get(wmi)
    model: Optional[str] = None
    for prefix_wmi, vds_prefix, model_name in EU_VDS_MODELS:
        if wmi == prefix_wmi and vds.startswith(vds_prefix):
            model = model_name
            break
    return make, model


class VehicleSpecs(BaseModel):
    """Normalized vehicle metadata decoded from a VIN."""

    vin: str
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[str] = None
    engine: Optional[str] = None
    fuel_type: Optional[str] = None
    body_class: Optional[str] = None
    trim: Optional[str] = None
    catcar_brand: str = "totalcatalog"
    decode_source: str = "wmi"


def normalize_vin(vin: str) -> str:
    """Strip whitespace, uppercase, and validate a 17-character VIN."""
    cleaned = vin.strip().upper()
    if not VIN_PATTERN.match(cleaned):
        raise ValueError(
            "Invalid VIN format: must be 17 alphanumeric characters (excluding I, O, Q)."
        )
    return cleaned


def resolve_catcar_brand(vin: str, make: Optional[str] = None) -> str:
    """Resolve the best CatCar.info catalog slug from WMI or decoded make."""
    wmi = vin[:3]
    if wmi in WMI_TO_CATCAR:
        return WMI_TO_CATCAR[wmi]
    if make:
        normalized_make = make.strip().upper()
        if normalized_make in MAKE_TO_CATCAR:
            return MAKE_TO_CATCAR[normalized_make]
    return "totalcatalog"


def _clean_vpic_value(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    stripped = value.strip()
    if not stripped or stripped.lower() in {"not applicable", "null", "none"}:
        return None
    return stripped


async def decode_vin(vin: str, client: Optional[httpx.AsyncClient] = None) -> tuple[VehicleSpecs, str]:
    """Decode a VIN via NHTSA vPIC API with local WMI fallback.

    Returns (VehicleSpecs, status_string).
    """
    cleaned_vin = normalize_vin(vin)
    timeout = float(os.environ.get("REQUEST_TIMEOUT", "20"))
    url = f"https://vpic.nhtsa.dot.gov/api/vehicles/decodevinvalues/{cleaned_vin}?format=json"

    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(timeout=timeout)

    try:
        resp = await client.get(url)
        resp.raise_for_status()
        payload = resp.json()
        results = payload.get("Results") or []
        row = results[0] if results else {}

        eu_make, eu_model = decode_eu_vds(cleaned_vin)
        make = _clean_vpic_value(row.get("Make")) or eu_make
        model = _clean_vpic_value(row.get("Model")) or eu_model
        year = _clean_vpic_value(row.get("ModelYear"))
        disp = _clean_vpic_value(row.get("DisplacementL"))
        cyl = _clean_vpic_value(row.get("EngineCylinders"))
        engine_parts = [p for p in [f"{disp}L" if disp else None, f"{cyl}cyl" if cyl else None] if p]
        engine = " ".join(engine_parts) if engine_parts else _clean_vpic_value(row.get("EngineModel"))

        specs = VehicleSpecs(
            vin=cleaned_vin,
            make=make,
            model=model,
            year=year,
            engine=engine,
            fuel_type=_clean_vpic_value(row.get("FuelTypePrimary")),
            body_class=_clean_vpic_value(row.get("BodyClass")),
            trim=_clean_vpic_value(row.get("Trim")),
            catcar_brand=resolve_catcar_brand(cleaned_vin, make),
            decode_source="nhtsa_vpic" if _clean_vpic_value(row.get("Make")) else ("eu_vds" if make else "wmi"),
        )
        return specs, "ok" if make else "partial"
    except Exception:
        eu_make, eu_model = decode_eu_vds(cleaned_vin)
        specs = VehicleSpecs(
            vin=cleaned_vin,
            make=eu_make,
            model=eu_model,
            catcar_brand=resolve_catcar_brand(cleaned_vin, eu_make),
            decode_source="eu_vds" if eu_make else "wmi_fallback",
        )
        return specs, "fallback"
    finally:
        if owns_client:
            await client.aclose()
