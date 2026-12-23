"""The search box: coordinates answer at once, with no service, and every hit says the zoom the map
flies to. A pair typed the wrong way round is read the other way when only that order lands in a
country the tool covers; the synthetic fixture's Mozambique is a box around the test site."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("search_data"))
    home: Path = tmp_path_factory.mktemp("search_home")
    return TestClient(create_app(profile="test", ctx=ctx, home=home))


@pytest.mark.parametrize(
    ("q", "lat", "lon"),
    [
        ("-23.3043, 34.9001", -23.3043, 34.9001),
        ("24°18'15.5\"S 34°54'0.4\"E", -(24 + 18 / 60 + 15.5 / 3600), 34 + 54 / 60 + 0.4 / 3600),
        ("34.9001, -23.3043", -23.3043, 34.9001),
    ],
)
def test_coordinates_fly_at_zoom_15_with_no_service(
    client: TestClient, q: str, lat: float, lon: float
) -> None:
    body = client.get("/api/search", params={"q": q}).json()
    [hit] = body["results"]
    assert hit["kind"] == "coordinates" and hit["zoom"] == 15
    assert hit["lat"] == pytest.approx(lat, abs=1e-6) and hit["lon"] == pytest.approx(lon, abs=1e-6)
    assert body["attribution"] is None


def test_a_swapped_pair_says_so(client: TestClient) -> None:
    [hit] = client.get("/api/search", params={"q": "134.9, -23.3"}).json()["results"]
    assert (hit["lat"], hit["lon"]) == (-23.3, 134.9)
    assert "outside plus or minus 90" in hit["note"]


def test_a_pair_that_lands_in_the_country_only_the_other_way_round_says_so(
    client: TestClient,
) -> None:
    [hit] = client.get("/api/search", params={"q": "34.9001, -23.3043"}).json()["results"]
    assert (hit["lat"], hit["lon"]) == (-23.3043, 34.9001)
    assert hit["note"] == (
        "read as longitude, latitude: as typed the point lies outside every country "
        "GISEle-L covers, and the other way round it lies in Mozambique"
    )
    assert hit["geojson"] == {"type": "Point", "coordinates": [34.9001, -23.3043]}
    # the right order, and a pair outside the country both ways, stay as typed
    [right] = client.get("/api/search", params={"q": "-23.3043, 34.9001"}).json()["results"]
    assert (right["lat"], right["lon"], right["note"]) == (-23.3043, 34.9001, None)
    [away] = client.get("/api/search", params={"q": "10.5, 7.4"}).json()["results"]
    assert (away["lat"], away["lon"], away["note"]) == (10.5, 7.4, None)


def test_places_and_addresses_carry_their_zoom(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.data import adapters

    hits = [
        {"name": "Fairview", "category": "place", "addresstype": "village", "place_rank": 19},
        {"name": "Rua 1", "category": "highway", "addresstype": "road", "place_rank": 26},
    ]
    monkeypatch.setattr(adapters.NOMINATIM, "search", lambda q, countrycodes="": hits)
    body = client.get("/api/search", params={"q": "Fairview"}).json()
    assert [(h["kind"], h["zoom"]) for h in body["results"]] == [("place", 14), ("address", 16)]
