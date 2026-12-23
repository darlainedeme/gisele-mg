"""Find sites' province picker lists only the country's own provinces where geoBoundaries' admin 1
is mirrored. The settlement atlas files a few settlements near a border under the country but names
the neighbour's regions for them (Mozambique's table holds 22 named for Malawi's "Central Region"
and "Southern Region"): such a province is left out of the picker, and its settlements stay in the
country-wide view."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import dre
from gisele.api import find_sites as fsa
from gisele.api.app import create_app
from gisele.data import boundaries as gb
from gisele.data import find_sites as fs
from gisele.data.adapters import MEMO
from tests.data.test_boundaries import _fc, _meta
from tests.data.test_find_sites import layers
from tests.fixtures import synthetic


def _all_off() -> dict[str, Any]:
    from gisele.core import screen as cs

    return {"screens": {k: {"on": False} for k in cs.SCREEN_BY_KEY}, "weights": {}}


def test_names_match_without_case_or_accents() -> None:
    t = pa.table(
        {
            "admin_cgaz_1": ["Zambézia", "Zambézia", "Southern Region", None],
            "admin_cgaz_2": ["Northfield", "Eastvale", "Southbank", None],
        }
    )
    loaded = fs.from_table(t)
    listed, left = fsa.province_lists(loaded, {"ZAMBEZIA", "Niassa"})
    assert [(r["name"], r["count"]) for r in listed] == [("Zambézia", 2)]
    assert left == [
        {"name": "Southern Region", "count": 1, "districts": [{"name": "Southbank", "count": 1}]}
    ]
    # without the country's own names, every province the table names is listed, as before
    assert [r["name"] for r in fsa.regions(loaded)] == ["Southern Region", "Zambézia"]
    assert fsa.province_lists(loaded, None)[1] == []


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    dre._INDEX.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("provinces_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("provinces_home"))
    )
    orch, data_ctx, _ = client.app.state.services()  # type: ignore[attr-defined]
    lay = layers()
    t = fs.assemble(lay, log=lambda _m: None)
    # the last settlement named for a neighbour's region and district, as the atlas names
    # Mozambique's border settlements
    a1 = t.column("admin_cgaz_1").to_pylist()
    a2 = t.column("admin_cgaz_2").to_pylist()
    a1[-1], a2[-1] = "Central Region", "Ntcheu"
    t = t.set_column(
        t.column_names.index("admin_cgaz_1"), "admin_cgaz_1", pa.array(a1, pa.string())
    )
    t = t.set_column(
        t.column_names.index("admin_cgaz_2"), "admin_cgaz_2", pa.array(a2, pa.string())
    )
    fs.write(orch.runs, "MOZ", t, fs.version_of(lay), lay.sources)
    return {"client": client, "public": data_ctx.public, "rows": t.num_rows, "a2": a2}


def _mirror(public: Any) -> None:
    """geoBoundaries' admin 1 for the country: Niassa and Zambézia, no neighbour's region."""
    box = shapely.box(30.0, -27.0, 41.0, -10.0)
    files = {
        "ADM1": _fc([("P1", "Niassa", box), ("P2", "Zambézia", box)]),
        "ADM2": _fc([("D1", "Lago", box)]),
        "ADM3": _fc([("S1", "Metangula", box)]),
    }

    def get_json(url: str) -> Any:
        return _meta(url.rstrip("/").rsplit("/", 1)[-1])

    def get_bytes(url: str) -> bytes:
        return files[url.rsplit("-", 1)[-1].removesuffix(".geojson")]

    gb.run(public, "MOZ", get_json, get_bytes)


def test_without_a_mirror_every_province_is_listed(env: dict[str, Any]) -> None:
    assert fsa.own_provinces(None, "MOZ") is None
    assert fsa.own_provinces(env["public"], "MOZ") is None
    body = env["client"].get("/api/find-sites/regions", params={"iso3": "MOZ"}).json()
    assert [p["name"] for p in body["provinces"]] == ["Central Region", "Niassa"]
    assert body["left_out"] == [] and body["provinces_from"] is None


def test_with_the_mirror_a_neighbours_region_is_left_out_of_the_picker(
    env: dict[str, Any],
) -> None:
    _mirror(env["public"])
    own = fsa.own_provinces(env["public"], "MOZ")
    assert own is not None and own[0] == frozenset({"Niassa", "Zambézia"})
    c = env["client"]
    body = c.get("/api/find-sites/regions", params={"iso3": "MOZ"}).json()
    assert [p["name"] for p in body["provinces"]] == ["Niassa"]
    assert body["provinces"][0]["count"] == sum(1 for d in env["a2"][:-1] if d)
    assert body["left_out"] == [{"name": "Central Region", "count": 1}]
    assert body["provinces_from"].startswith("geoBoundaries gbOpen admin 1, gbopen-")
    # the settlement named for the neighbour stays in the country-wide view
    every = c.post("/api/find-sites", json={"iso3": "MOZ", "settings": _all_off()}).json()
    assert every["region"]["count"] == env["rows"] and every["passed"] == env["rows"]
    assert "Central Region" in {r["admin1"] for r in every["rows"]}
    # and the national table is untouched: the province still answers if asked by name
    one = c.post(
        "/api/find-sites",
        json={"iso3": "MOZ", "admin1": "Central Region", "settings": _all_off()},
    ).json()
    assert one["region"]["count"] == 1
