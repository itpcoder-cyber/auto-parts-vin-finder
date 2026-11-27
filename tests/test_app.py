"""Unit and API contract tests for auto-parts-vin-finder."""

import time
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from fastapi.testclient import TestClient

import main
from categorizer import categorize_results, classify_category, query_matches_text, to_french_query
from providers.autozone_ma import parse_autozone_ma_results
from providers.base import CatalogGroup, PartEntry, ProviderResult
from providers.catcar import parse_catcar_groups, parse_catcar_parts_table, validate_catcar_url
from providers.cross_reference import parse_brave_cross_references
from vin_decoder import VehicleSpecs, decode_eu_vds, normalize_vin, resolve_catcar_brand

TEST_SECRET = "unit-test-secret-key-32-bytes-long!"


def _make_token(secret: str = TEST_SECRET, exp_offset: int = 300) -> str:
    payload = {"sub": "isli-core", "exp": int(time.time()) + exp_offset}
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    return TestClient(main.app)


def test_health_and_manifest(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    manifest = client.get("/.well-known/isli-manifest")
    assert manifest.status_code == 200
    body = manifest.json()
    assert body["isli_version"] == "2.0"
    assert body["id"] == "auto-parts-vin-finder"
    assert {t["name"] for t in body["tools"]} == {
        "find_parts_by_vin",
        "search_by_part_number",
        "get_catalog_group_parts",
    }


def test_jwt_enforcement(client):
    resp_missing = client.post("/find-parts-by-vin", json={"vin": "VF1RFB00X56789012"})
    assert resp_missing.status_code == 422

    resp_bad = client.post(
        "/find-parts-by-vin",
        headers={"X-Internal-Auth": "invalid.jwt.token"},
        json={"vin": "VF1RFB00X56789012"},
    )
    assert resp_bad.status_code == 401

    expired = _make_token(exp_offset=-60)
    resp_exp = client.post(
        "/find-parts-by-vin",
        headers={"X-Internal-Auth": expired},
        json={"vin": "VF1RFB00X56789012"},
    )
    assert resp_exp.status_code == 401


def test_vin_validation_and_wmi_routing():
    assert normalize_vin(" vf1rfb00x56789012 ") == "VF1RFB00X56789012"
    assert resolve_catcar_brand("VF1RFB00X56789012") == "renault"
    assert resolve_catcar_brand("UU1HSD12345678901") == "renault"
    assert resolve_catcar_brand("WBA3A5C50CF256987") == "bmw"
    assert resolve_catcar_brand("99999999999999999", make="Toyota") == "toyota"
    assert decode_eu_vds("VF1FC0JBFMA824582") == ("Renault", "Kangoo")
    assert decode_eu_vds("UU1SD000000000000") == ("Dacia", "Sandero")

    with pytest.raises(ValueError):
        normalize_vin("INVALID_VIN")
    with pytest.raises(ValueError):
        normalize_vin("VF1RFB00I56789012")  # Contains forbidden 'I'


def test_categorizer_and_deduplication():
    assert classify_category("Front Brake Pads Set") == "braking"
    assert classify_category("Oil Filter Element") == "filters_maintenance"
    assert classify_category("Miscellaneous Fastener Kit") == "other"
    assert query_matches_text("FILTER AIR", "Air filter")
    assert query_matches_text("FILTER AIR", "Filtre à air")
    assert to_french_query("FILTER AIR") == "filtre air"

    groups = [
        CatalogGroup(name="Braking System", source="catcar", url="https://www.catcar.info/bmw/?lang=en&g=1"),
        CatalogGroup(name="Braking System", source="catcar", url="https://www.catcar.info/bmw/?lang=en&g=1"),
        CatalogGroup(name="Engine Cooling", source="catcar", url="https://www.catcar.info/bmw/?lang=en&g=2"),
    ]
    parts = [
        PartEntry(name="Front Brake Pads", source="spareto", oem_number="34116799166", price="42.50", currency="EUR"),
        PartEntry(name="Front Brake Pads", source="spareto", oem_number="34116799166", price="42.50", currency="EUR"),
    ]
    categorized = categorize_results(groups, parts, category_filter="braking")
    assert list(categorized.keys()) == ["braking"]
    assert len(categorized["braking"]["oem_groups"]) == 1
    assert len(categorized["braking"]["parts"]) == 1


def test_catcar_parsers_and_ssrf_guard():
    sample_html = """
    <html><body>
      <a href="/bmw/?lang=en&l=abc">Brake discs and pads</a>
      <a href="/setlang.php?lang=RU">RU</a>
    </body></html>
    """
    groups = parse_catcar_groups(sample_html)
    assert len(groups) == 1
    assert groups[0].category == "braking"

    table_html = """
    <html><body>
      <img src="/schemes/bmw_brake.png" />
      <table>
        <tr><td>34116799166</td><td>Repair kit, brake pads</td></tr>
      </table>
    </body></html>
    """
    parts = parse_catcar_parts_table(table_html, "https://www.catcar.info/bmw/?lang=en&l=abc")
    assert len(parts) == 1
    assert parts[0].oem_number == "34116799166"
    assert parts[0].image_url == "https://www.catcar.info/schemes/bmw_brake.png"
    assert parts[0].diagram_url == "https://www.catcar.info/schemes/bmw_brake.png"

    with pytest.raises(ValueError):
        validate_catcar_url("http://169.254.169.254/latest/meta-data/")


def test_find_parts_by_vin_endpoint_mocked(client):
    token = _make_token()
    mock_specs = VehicleSpecs(
        vin="WBA3A5C50CF256987",
        make="BMW",
        model="328i",
        year="2012",
        catcar_brand="bmw",
        decode_source="nhtsa_vpic",
    )

    with (
        patch("aggregator.decode_vin", new=AsyncMock(return_value=(mock_specs, "ok"))),
        patch(
            "aggregator.search_catcar",
            new=AsyncMock(
                return_value=ProviderResult(
                    source="catcar",
                    status="ok",
                    groups=[CatalogGroup(name="Brakes", source="catcar", url="https://www.catcar.info/bmw/?lang=en&g=1")],
                    parts=[PartEntry(name="Brake Pad Set", source="catcar", oem_number="34116850568")],
                )
            ),
        ),
        patch("aggregator.search_megazip", new=AsyncMock(return_value=ProviderResult(source="megazip", status="no_match"))),
        patch("aggregator.search_rockauto", new=AsyncMock(return_value=ProviderResult(source="rockauto", status="no_match"))),
        patch(
            "aggregator.search_autozone_ma",
            new=AsyncMock(
                return_value=ProviderResult(
                    source="autozone_ma",
                    status="ok",
                    parts=[PartEntry(name="Plaquette de frein", source="autozone_ma", price="280", currency="MAD")],
                )
            ),
        ),
        patch("aggregator.search_fcpeuro", new=AsyncMock(return_value=ProviderResult(source="fcpeuro", status="no_match"))),
        patch(
            "aggregator.search_cross_reference",
            new=AsyncMock(
                return_value=ProviderResult(
                    source="cross_reference",
                    status="ok",
                    parts=[PartEntry(name="TRW GDB1402", source="cross_reference", brand="TRW", oem_number="34116850568")],
                )
            ),
        ),
    ):
        resp = client.post(
            "/find-parts-by-vin",
            headers={"X-Internal-Auth": token},
            json={"vin": "WBA3A5C50CF256987", "query": "brake"},
        )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "success"
    data = payload["data"]
    assert data["vehicle"]["make"] == "BMW"
    assert "braking" in data["categories"]
    assert data["sources_status"]["catcar"] == "ok"
    assert data["sources_status"]["autozone_ma"] == "ok"


def test_autozone_ma_jsonld_parser():
    html = """
    <html><head>
    <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"ItemList","itemListElement":[{"name":"FILTRE A AIR KANGOO","url":"https://autozone.ma/product/filtre-air-1"}]}]}</script>
    </head><body></body></html>
    """
    parts = parse_autozone_ma_results(html)
    assert len(parts) == 1
    assert parts[0].source == "autozone_ma"
    assert parts[0].category == "filters_maintenance"


def test_brave_cross_reference_parser():
    html = """
    <div class="snippet">TRW : GDB1402 · VALEO : 301726 · ZIMMERMANN 23972.180.1</div>
    <div class="snippet">301726 VALEO Plaquettes de frein</div>
    """
    parts = parse_brave_cross_references(html, "7701208142", category="braking")
    names = [p.name for p in parts]
    assert "TRW GDB1402" in names
    assert "VALEO 301726" in names
    assert all(p.oem_number == "7701208142" for p in parts)


def test_get_catalog_group_parts_ssrf_rejected(client):
    token = _make_token()
    resp = client.post(
        "/get-catalog-group-parts",
        headers={"X-Internal-Auth": token},
        json={"group_url": "https://evil.example.com/internal"},
    )
    assert resp.status_code == 422


def test_rate_limit_alert_surfaced(client):
    token = _make_token()
    mock_specs = VehicleSpecs(
        vin="VF1FC0JBFMA824582",
        make="Renault",
        model="Kangoo",
        year="2021",
        catcar_brand="renault",
        decode_source="eu_vds",
    )

    with (
        patch("aggregator.decode_vin", new=AsyncMock(return_value=(mock_specs, "ok"))),
        patch(
            "aggregator.search_catcar",
            new=AsyncMock(
                return_value=ProviderResult(
                    source="catcar",
                    status="ok",
                    parts=[PartEntry(name="Air filter", source="catcar", oem_number="8200459849")],
                )
            ),
        ),
        patch("aggregator.search_megazip", new=AsyncMock(return_value=ProviderResult(source="megazip", status="no_match"))),
        patch("aggregator.search_rockauto", new=AsyncMock(return_value=ProviderResult(source="rockauto", status="ok"))),
        patch("aggregator.search_autozone_ma", new=AsyncMock(return_value=ProviderResult(source="autozone_ma", status="no_match"))),
        patch("aggregator.search_fcpeuro", new=AsyncMock(return_value=ProviderResult(source="fcpeuro", status="no_match"))),
        patch(
            "aggregator.search_cross_reference",
            new=AsyncMock(
                return_value=ProviderResult(
                    source="cross_reference",
                    status="rate_limited",
                    error="429 rate-limited on search.brave.com",
                )
            ),
        ),
    ):
        resp = client.post(
            "/find-parts-by-vin",
            headers={"X-Internal-Auth": token},
            json={"vin": "VF1FC0JBFMA824582", "query": "FILTER AIR"},
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data["alerts"]) == 1
    assert data["alerts"][0]["code"] == "RATE_LIMITED"
    assert data["alerts"][0]["source"] == "cross_reference"
