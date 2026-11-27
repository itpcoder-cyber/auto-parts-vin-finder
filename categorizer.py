"""Normalize, categorize, and deduplicate parts & OEM groups across providers."""

from typing import Optional

from providers.base import CatalogGroup, PartEntry

CANONICAL_CATEGORIES: tuple[str, ...] = (
    "engine",
    "braking",
    "suspension_steering",
    "filters_maintenance",
    "electrical_lighting",
    "transmission_clutch",
    "body_interior",
    "exhaust_emission",
    "other",
)

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "braking": (
        "brake", "braking", "pad", "disc", "rotor", "caliper", "abs", "handbrake",
        "frein", "plaquette", "disque",
    ),
    "filters_maintenance": (
        "filter", "oil filter", "air filter", "cabin", "fuel filter", "spark plug",
        "glow plug", "wiper", "belt", "serpentine", "filtre", "bougie", "balai",
    ),
    "engine": (
        "engine", "piston", "gasket", "cylinder", "timing", "camshaft", "crankshaft",
        "radiator", "cooling", "thermostat", "water pump", "turbo", "oil pump",
        "moteur", "joint", "distribution", "refroidissement",
    ),
    "suspension_steering": (
        "suspension", "shock", "strut", "spring", "control arm", "wishbone",
        "ball joint", "tie rod", "steering", "wheel bearing", "hub", "axle",
        "amortisseur", "direction", "roulement",
    ),
    "electrical_lighting": (
        "electrical", "alternator", "starter", "battery", "sensor", "ignition",
        "coil", "headlight", "taillight", "lamp", "bulb", "relay", "fuse", "switch",
        "alternateur", "demarreur", "capteur", "eclairage",
    ),
    "transmission_clutch": (
        "transmission", "clutch", "flywheel", "gearbox", "driveshaft", "cv joint",
        "differential", "embrayage", "boite", "cardan",
    ),
    "exhaust_emission": (
        "exhaust", "muffler", "catalytic", "dpf", "egr", "oxygen sensor", "lambda",
        "manifold", "echappement", "catalyseur",
    ),
    "body_interior": (
        "body", "bumper", "fender", "door", "mirror", "glass", "windshield",
        "seat", "trim", "interior", "dashboard", "lock", "handle", "hood", "trunk",
        "carrosserie", "pare-choc", "retroviseur",
    ),
}


FR_EN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "filter": ("filtre", "filters"),
    "filtre": ("filter", "filters"),
    "air": ("air",),
    "oil": ("huile",),
    "huile": ("oil",),
    "fuel": ("carburant", "gasoil", "diesel"),
    "carburant": ("fuel",),
    "cabin": ("habitacle",),
    "habitacle": ("cabin",),
    "brake": ("frein", "brakes", "freinage"),
    "brakes": ("frein", "brake", "freinage"),
    "frein": ("brake", "brakes"),
    "pad": ("plaquette", "pads", "plaquettes"),
    "pads": ("plaquette", "pad", "plaquettes"),
    "plaquette": ("pad", "pads"),
    "disc": ("disque", "discs", "rotor"),
    "disque": ("disc", "discs"),
    "shock": ("amortisseur", "strut"),
    "amortisseur": ("shock", "strut"),
    "clutch": ("embrayage",),
    "embrayage": ("clutch",),
    "belt": ("courroie",),
    "courroie": ("belt",),
    "alternator": ("alternateur",),
    "alternateur": ("alternator",),
    "starter": ("demarreur",),
    "demarreur": ("starter",),
    "spark": ("bougie",),
    "bougie": ("spark", "glow"),
    "wiper": ("balai", "essuie-glace"),
    "exhaust": ("echappement",),
    "echappement": ("exhaust",),
    "battery": ("batterie",),
    "batterie": ("battery",),
}


def expand_query_tokens(query: str) -> list[set[str]]:
    """Return a list of token-synonym sets for word-order-independent FR/EN matching."""
    tokens = [t.strip(".,;:-_/") for t in query.lower().split() if len(t.strip(".,;:-_/")) >= 2]
    expanded: list[set[str]] = []
    for tok in tokens:
        syns = {tok, *FR_EN_SYNONYMS.get(tok, ())}
        expanded.append(syns)
    return expanded


def query_matches_text(query: str, text: str) -> bool:
    """True when every query token (or its FR/EN synonym) appears in text."""
    text_lower = text.lower()
    token_groups = expand_query_tokens(query)
    if not token_groups:
        return True
    return all(any(syn in text_lower for syn in syns) for syns in token_groups)


def to_french_query(query: str) -> str:
    """Convert common English part terms to French for Moroccan stores."""
    words = query.lower().split()
    translated: list[str] = []
    for w in words:
        syns = FR_EN_SYNONYMS.get(w)
        translated.append(syns[0] if syns else w)
    return " ".join(translated)


def classify_category(text: str) -> str:
    """Map a raw group/part name into one of CANONICAL_CATEGORIES."""
    lower = text.lower()
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return category
    return "other"


def categorize_results(
    groups: list[CatalogGroup],
    parts: list[PartEntry],
    category_filter: Optional[str] = None,
    query: Optional[str] = None,
    limit_per_category: int = 10,
) -> dict[str, dict]:
    """Group OEM catalog groups and parts into canonical categories with deduplication."""
    buckets: dict[str, dict] = {}
    seen_groups: set[tuple[str, str, str]] = set()
    seen_parts: set[tuple[str, str, str]] = set()
    query_lower = query.strip().lower() if query else None

    def _ensure_bucket(cat: str) -> dict:
        if cat not in buckets:
            buckets[cat] = {"oem_groups": [], "parts": []}
        return buckets[cat]

    for grp in groups:
        cat = grp.category if grp.category in CANONICAL_CATEGORIES else classify_category(grp.name)
        if category_filter and cat != category_filter:
            continue
        if query_lower and not query_matches_text(query_lower, grp.name) and cat != classify_category(query_lower):
            continue
        key = (grp.source, grp.name.lower(), grp.url or "")
        if key in seen_groups:
            continue
        seen_groups.add(key)
        bucket = _ensure_bucket(cat)
        if len(bucket["oem_groups"]) < limit_per_category:
            bucket["oem_groups"].append(grp.model_dump(exclude_none=True))

    # Fallback: if query filtering hid all navigable catalog groups, return top groups so agents can drill down
    if query_lower and not buckets and groups:
        for grp in groups:
            cat = grp.category if grp.category in CANONICAL_CATEGORIES else classify_category(grp.name)
            if category_filter and cat != category_filter:
                continue
            key = (grp.source, grp.name.lower(), grp.url or "")
            if key in seen_groups:
                continue
            seen_groups.add(key)
            bucket = _ensure_bucket(cat)
            if len(bucket["oem_groups"]) < limit_per_category:
                bucket["oem_groups"].append(grp.model_dump(exclude_none=True))

    for part in parts:
        cat = part.category if part.category in CANONICAL_CATEGORIES else classify_category(part.name)
        if category_filter and cat != category_filter:
            continue
        key = (part.source, (part.oem_number or "").lower(), part.name.lower())
        if key in seen_parts:
            continue
        seen_parts.add(key)
        bucket = _ensure_bucket(cat)
        if len(bucket["parts"]) < limit_per_category:
            bucket["parts"].append(part.model_dump(exclude_none=True))

    return buckets
