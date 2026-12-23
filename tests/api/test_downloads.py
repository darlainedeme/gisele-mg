"""Tests of downloads."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import downloads as dl
from tests.fixtures import example, golden


def _recording() -> tuple[dict[str, tuple[float, float]], dict[str, Any]]:
    """The recorded example's building layer, each building at its footprint's centre, and its
    steps' outputs as the block route served them."""
    return {b["id"]: (b["lon"], b["lat"]) for b in example.buildings()}, example.steps()


def _strings(v: Any) -> set[str]:
    if isinstance(v, dict):
        return set().union(*(_strings(x) for x in v.values())) if v else set()
    if isinstance(v, list):
        return set().union(*(_strings(x) for x in v)) if v else set()
    return {v} if isinstance(v, str) else set()


def _coordinate_paths(v: Any, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    if isinstance(v, dict):
        for k, x in v.items():
            if k in dl.COORDS:
                out.append((*path, k))
            out += _coordinate_paths(x, (*path, k))
    elif isinstance(v, list):
        for x in v:
            out += _coordinate_paths(x, path)
    return out


def test_no_download_from_a_recording_holds_a_building_layer_id() -> None:
    where, outputs = _recording()
    assert len(where) > 250 and len(outputs) > 20
    leaked = {}
    for block, out in outputs.items():
        before = _strings(out) & set(where)
        after = _strings(dl.step_download(block, out, where)) & set(where)
        if after:
            leaked[block] = len(after)
        if before:
            assert not after, block
    assert leaked == {}
    held = {b for b, out in outputs.items() if _strings(out) & set(where)}
    assert {"block3", "block4"} <= held


def test_a_list_of_buildings_becomes_its_cells_with_every_total_kept() -> None:
    where, outputs = _recording()
    rows = outputs["block3"]["bundles"]["central"]["buildings"]
    got = dl.step_download("block3", outputs["block3"], where)["bundles"]["central"]["buildings"]
    assert got["cell_m"] == 100.0 and got["rows"] == len(rows)
    loose = got.get("without_position", {}).get("rows", 0)
    assert sum(c["rows"] for c in got["cells"]) + loose == len(rows)
    # every number is the sum of its rows, cell by cell and over the cells
    numbers = {k for r in rows for k, v in r.items() if dl._is_number(v)}
    assert numbers
    for k in numbers:
        total = sum(float(r[k]) for r in rows if dl._is_number(r.get(k)))
        cells = sum(float(c.get(k, 0.0)) for c in got["cells"])
        cells += float(got.get("without_position", {}).get(k, 0.0))
        assert cells == pytest.approx(total, rel=1e-9, abs=1e-6), k
    # each cell is a square of the fixed lattice, about 100 m on a side
    for c in got["cells"]:
        _w, s, _e, n = c["bounds"]
        assert (n - s) * 110_574.0 == pytest.approx(100.0, abs=0.2)
    assert "id" in got.get("left_out", [])


def test_only_the_site_s_own_coordinates_are_kept() -> None:
    where, outputs = _recording()
    for block, out in outputs.items():
        keep = dl.KEEP.get(block.split("@")[0], dl.keeps_none)
        left = _coordinate_paths(dl.step_download(block, out, where))
        assert all(keep(p) for p in left), (block, left[:3])


def test_a_lone_building_id_and_a_list_of_ids_are_dropped() -> None:
    where = {"b1": (35.0, -15.0), "b2": (35.0005, -15.0)}
    out = dl.step_download(
        "block4",
        {"anchor": {"building": "b1", "kwh": 3.0}, "ids": ["b1", "b2"], "names": ["shop"]},
        where,
    )
    assert out["anchor"] == {"kwh": 3.0}
    assert out["ids"] == {"buildings": 2} and out["names"] == ["shop"]
    assert out["download_rule"].startswith("households appear only as 100 m cells")


def test_a_household_id_names_its_building_too() -> None:
    """Alone it is dropped, a list of them is counted, and a list of households becomes cell totals,
    with no id left, so a future output that lists households cannot slip past."""
    import numpy as np

    from gisele.core import draws as keyed

    # the ids block 3 writes, from the keys demand.py derives from building ids
    keys = keyed.sub_keys(np.repeat(keyed.keys(np.array(["b1", "b2"])), 2), np.array([0, 1, 0, 1]))
    hh = [f"hh_{int(k):016x}" for k in keys]
    assert all(dl.HOUSEHOLD_ID.fullmatch(h) for h in hh)
    where = {"b1": (35.0, -15.0), "b2": (35.0005, -15.0)}
    out = dl.step_download(
        "block3",
        {
            "one": {"household": hh[0], "kwh_month": 12.0},
            "ids": hh,
            "households": [{"id": h, "connected": True, "kwh_month": 10.0} for h in hh],
            "not_an_id": "hh_short",
        },
        where,
    )
    assert out["one"] == {"kwh_month": 12.0}
    assert out["ids"] == {"buildings": 4}
    rows = out["households"]
    assert rows["rows"] == 4 and "id" not in json.dumps(rows["cells"])
    assert not set(hh) & _strings(out)
    assert out["not_an_id"] == "hh_short"
    assert out["download_version"] == 2


# ------------------------------------------------------------------ the route, on a run


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    root = tmp_path_factory.mktemp("downloads")
    client = golden.client_on(root / "data", root / "home")
    sid = golden.new_site(client)
    rid = golden.run(
        client,
        sid,
        {
            "bundles": ["central"],
            "draws": 16,
            "mode": "fixed_offer",
            "supply_engine": "preview_only",
        },
    )
    return client, rid


def test_block_3_s_and_block_7_s_downloads_hold_no_id_from_the_buildings_table(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # the release view (the release switch, `gisele.api.release`): the protections
    monkeypatch.setenv("GISELE_VIEW", "release")
    client, rid = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    table = pq.read_table(io.BytesIO(orch.read(rid, "block2", "buildings.parquet")))
    ids = {str(x) for x in table.column("id").to_pylist()}
    assert ids
    steps = {b["block"] for b in orch.registry.get_blocks(rid) if b["status"] in ("done", "cached")}
    names = sorted(s for s in steps if s.split("@")[0] in ("block3", "block7"))
    assert any(s.startswith("block3") for s in names)
    for name in names:
        raw = client.get(f"/api/runs/{rid}/blocks/{name}").json()
        res = client.get(f"/api/runs/{rid}/download/{name}")
        assert res.status_code == 200, name
        assert res.headers["content-disposition"] == f'attachment; filename="{rid}-{name}.json"'
        body = res.json()
        assert not _strings(body) & ids, name
        # the step's two versions come first, as the block route serves them
        assert list(body)[:2] == list(raw)[:2]
        assert body["download_rule"] == dl.RULE
    assert client.get(f"/api/runs/{rid}/download/block3").json()["bundles"]["central"]["buildings"][
        "rows"
    ] == len(client.get(f"/api/runs/{rid}/blocks/block3").json()["bundles"]["central"]["buildings"])


def test_a_run_without_its_buildings_table_serves_no_download(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_VIEW", "release")
    client, _ = run
    assert client.get("/api/runs/r_nowhere/download/block3").status_code == 404


@pytest.mark.parametrize("unset", [True, False])
def test_until_the_release_a_download_is_the_stored_output_one_row_per_building(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch, unset: bool
) -> None:
    """The granular view, the default until the release: a step's download is its stored output as
    the block route serves it, one row per building, its versions first and the view named."""
    if unset:
        monkeypatch.delenv("GISELE_VIEW", raising=False)
    else:
        monkeypatch.setenv("GISELE_VIEW", "granular")
    client, rid = run
    raw = client.get(f"/api/runs/{rid}/blocks/block3").json()
    res = client.get(f"/api/runs/{rid}/download/block3")
    assert res.status_code == 200
    assert res.headers["content-disposition"] == f'attachment; filename="{rid}-block3.json"'
    body = res.json()
    assert list(body)[:2] == list(raw)[:2]
    assert body.pop("download_view") == "granular"
    assert "download_rule" not in body
    # the demand step's squares for the heat map sit beside its rows
    squares = {b: v.pop("buildings_cells") for b, v in body["bundles"].items()}
    assert body == raw
    rows = body["bundles"]["central"]["buildings"]
    assert isinstance(rows, list) and len(rows) > 1
    central = squares["central"]
    assert central["rows"] == len(rows) and central["cells"]
    assert all(c["few_buildings"] is False for c in central["cells"])
    # every other step is served as stored, with no squares
    raw1 = client.get(f"/api/runs/{rid}/blocks/block1")
    got1 = client.get(f"/api/runs/{rid}/download/block1")
    assert raw1.status_code == got1.status_code == 200
    body1 = got1.json()
    assert body1.pop("download_view") == "granular"
    assert body1 == raw1.json()


def test_until_the_release_the_heat_map_s_squares_come_with_the_rows() -> None:
    """Tested on the recording, which was made in the release view."""
    where, outputs = _recording()
    stored = outputs["block3"]
    got = dl.granular("block3", stored, where)
    released = dl.step_download("block3", stored, where)
    for bundle, b in stored["bundles"].items():
        rows = b["buildings"]
        out = got["bundles"][bundle]
        # the rows as stored, one per building
        assert out["buildings"] == rows
        squares = out["buildings_cells"]
        cut = released["bundles"][bundle]["buildings"]
        # the release view's squares, cell for cell, none blanked
        assert [c["cell"] for c in squares["cells"]] == [c["cell"] for c in cut["cells"]]
        for a, c in zip(squares["cells"], cut["cells"], strict=True):
            assert a.pop("few_buildings") is False
            assert a == c
        assert squares["rows"] == len(rows) == cut["rows"]
        # every number of the rows is in the squares
        for k in ("kwh_day", "peak_kw"):
            if any(dl._is_number(r.get(k)) for r in rows):
                total = sum(float(r[k]) for r in rows if dl._is_number(r.get(k)))
                inside = sum(float(c.get(k, 0.0)) for c in squares["cells"])
                inside += float(squares.get("without_position", {}).get(k, 0.0))
                assert inside == pytest.approx(total, rel=1e-9, abs=1e-6), k
    # the rest of the output as stored
    assert {k: v for k, v in got.items() if k != "bundles"} == {
        k: v for k, v in stored.items() if k != "bundles"
    }
    # other steps, and buildings with no position, are served as stored
    assert dl.granular("block7", outputs.get("block7", {}), where) == outputs.get("block7", {})
    assert dl.granular("block3", stored, {}) == stored
