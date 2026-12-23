from __future__ import annotations

import json
from pathlib import Path

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.community_facilities import answer
from gisele.core.types import AOI
from gisele.data.storage import NotFound


def test_facility_ratios_use_the_twin_population_and_mapped_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, _ = client.app.state.services()  # type: ignore[attr-defined]
    summary = {
        "persons": {"value": 101, "tag": "proxy", "sources": ["synthetic"]},
        "by_subtype": {"public/school": 2, "public/religious": 6},
    }

    def read(run_id: str, *path: str) -> bytes:
        assert run_id == "run-test"
        if path != ("block2", "output.json"):
            raise NotFound("missing facility layer")
        return json.dumps({"summary": summary}).encode()

    monkeypatch.setattr(orch, "read", read)
    url = "/api/runs/run-test/community/facilities"
    body = client.get(url).json()
    assert body["population"]["sources"] == ["synthetic"]
    assert body["facilities"]["school"]["people_per_facility"]["value"] == 50.5
    assert body["facilities"]["school"]["people_per_facility"]["unit"] == "people/school"
    assert body["facilities"]["health"]["mapped_facilities"]["value"] == 0
    assert body["facilities"]["health"]["people_per_facility"]["value"] is None
    # no saved layer: nothing was searched, so nothing says "none found"
    assert body["outside"]["status"] == "unavailable" and body["outside"]["searched"] is None
    assert set(body["outside"]["not_found"].values()) == {None}
    summary.pop("by_subtype")
    assert client.get(url).json()["facilities"]["health"]["mapped_facilities"]["value"] is None


def _aoi(buffer_m: float = 200) -> AOI:
    shape = shapely.box(33, -1, 33.01, -0.99)
    return AOI(
        geometry=shapely.geometry.mapping(shape),
        buffer_m=buffer_m,
        crs="EPSG:32736",
        iso3="MOZ",
        hash="test",
    )


def _feature(fid: str, lon: float, category: str, **props: object) -> dict:
    return {
        "geometry": {"type": "Point", "coordinates": [lon, -0.995]},
        "properties": {"id": fid, "category": category, "within_site": False, **props},
    }


def _layer() -> dict:
    return {
        "features": [
            _feature(
                "clinic",
                33.003,
                "health",
                within_site=True,
                source="official:misau",
                **{"class": "Centro de Saúde Rural I"},
            ),
            _feature("duplicate-poi", 33.003, "clinic", within_site=True),
            _feature("primary", 33.012, "school"),
            _feature(
                "secondary", 33.013, "school", source="official:ingd", **{"class": "secondary"}
            ),
            _feature("falsely-outside", 33.009, "hospital"),
            _feature("local-centre", 33.011, "clinic"),
            _feature("hospital", 33.014, "hospital"),
        ]
    }


def _block() -> dict:
    return {
        "summary": {"persons": {"value": 120}, "by_subtype": {}},
        "official": [
            {"kind": "health", "available": True, "source": "official:misau", "vintage": "2017"}
        ],
    }


def _check_outside(result: dict) -> None:
    assert result["facilities"]["clinic"]["people_per_facility"]["value"] == 120
    outside = result["outside"]
    assert outside["status"] == "available"
    assert outside["nearest"]["health"]["id"] == "local-centre"
    assert outside["nearest"]["school"]["id"] == "primary"
    assert outside["nearest_larger"]["health"]["id"] == "hospital"
    school = outside["nearest_larger"]["school"]
    assert school["level"] == "secondary" and school["source"]["edition"] == "held-edition"
    assert school["distance_km"] == pytest.approx(0.334, abs=0.002)
    # every kind was found, so none says "not found"; the ring searched is still given
    assert set(outside["not_found"].values()) == {None}
    assert set(outside["not_found_larger"].values()) == {None}
    assert outside["searched"]["mapped_places_m"] == 1000.0
    assert outside["searched"]["official_lists_m"] == 100.0


def test_saved_facility_levels_find_larger_destinations_outside_the_outline() -> None:
    _check_outside(answer(_block(), _layer(), _aoi(), {"ingd-schools": "held-edition"}))


def test_the_route_reads_the_saved_layer_the_outline_and_the_run_editions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The nearest-outside and larger-type answer through the route itself, from block 2's saved
    output and layer, the site's outline and the editions the run recorded: nothing is read from the
    run's engine."""
    import gisele.api.app as api

    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    files = {
        ("block2", "output.json"): json.dumps(_block()).encode(),
        ("block2", "layers", "facilities.json"): json.dumps(_layer()).encode(),
    }

    def read(run_id: str, *path: str) -> bytes:
        assert run_id == "run-test"
        if path not in files:
            raise NotFound("not saved")
        return files[path]

    monkeypatch.setattr(orch, "read", read)
    monkeypatch.setattr(registry, "get_run", lambda _: {"site_id": "site-test"})
    monkeypatch.setattr(registry, "get_site", lambda _: {"site_id": "site-test"})
    monkeypatch.setattr(
        registry,
        "get_datasets",
        lambda _: [{"dataset_id": "ingd-schools", "version": "held-edition"}],
    )
    monkeypatch.setattr(api, "aoi_of", lambda _: _aoi())
    response = client.get("/api/runs/run-test/community/facilities")
    assert response.status_code == 200, response.text
    _check_outside(response.json())


def test_an_empty_ring_says_what_was_searched() -> None:
    """Where the saved ring holds no facility outside the outline, the answer says how far block 2
    looked: the larger of the site's buffer and 1 km for mapped places, the run's own official match
    distance for the official lists."""
    inside_only = {"features": [f for f in _layer()["features"] if f["properties"]["within_site"]]}
    block = {**_block(), "parameters": {"official_match_m": {"value": 50.0, "unit": "m"}}}
    near = answer(block, inside_only, _aoi(), {})["outside"]
    assert near["status"] == "available"
    assert near["not_found"] == {
        "school": "No school found within 1 km of the outline.",
        "health": "No health facility found within 1 km of the outline.",
        "clinic": "No clinic found within 1 km of the outline.",
    }
    assert near["not_found_larger"]["health"] == "No hospital found within 1 km of the outline."
    assert near["searched"]["official_lists_m"] == 50.0
    # a site drawn with a wider buffer was searched that far
    wide = answer(block, inside_only, _aoi(1500), {})["outside"]
    assert wide["searched"]["mapped_places_m"] == 1500.0
    assert wide["not_found"]["school"] == "No school found within 1.5 km of the outline."
    # a found kind keeps its point and has no sentence; the others still say what was searched
    one = {"features": [*inside_only["features"], _feature("primary", 33.012, "school")]}
    mixed = answer(block, one, _aoi(), {})["outside"]
    assert mixed["nearest"]["school"]["id"] == "primary" and mixed["not_found"]["school"] is None
    assert mixed["not_found"]["health"] == "No health facility found within 1 km of the outline."
