"""The CSV round trip and map detail, from synthetic stored records."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import household_exchange as ex
from gisele.api import households
from gisele.core import draws
from gisele.core.block3 import household_edits as edits
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.canonical import canonical_json
from gisele.data import layout
from tests.core.test_block3 import OFFER, _archetypes, _village
from tests.fixtures.golden import SITE, client_on, new_site


@pytest.fixture(autouse=True)
def upload_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """The upload is off before the release; these tests cover its validation, so they turn it on.
    `test_the_upload_is_off_before_the_release` checks the default."""
    monkeypatch.setattr(ex, "UPLOAD_OPEN", True)


@pytest.fixture(scope="module")
def stored() -> tuple[bytes, bytes, bytes]:
    village = _village(240)
    village.columns["lon"] = np.full(len(village), 35.0)
    village.columns["lat"] = np.full(len(village), -15.0)
    village.columns["class_rule"] = np.full(len(village), 'roof, "small"\nproxy', dtype=object)
    result = run_demand(
        DemandInputs(
            site_id="synthetic",
            aoi_hash="h",
            buildings=village,
            offer=OFFER,
            draws=3,
            archetypes=_archetypes(),
            bundles=("central", "high"),
        )
    )
    sink = io.BytesIO()
    pq.write_table(pa.table({k: v.tolist() for k, v in village.columns.items()}), sink)
    return households.write(result.households), sink.getvalue(), canonical_json(result)


def view(stored: tuple[bytes, bytes, bytes], **kwargs: Any) -> dict[str, Any]:
    params = kwargs.pop("params", {"bundles": ["central", "high"]})
    return ex.record(
        "r_csv",
        params,
        *stored,
        kwargs.pop("bundle", "central"),
        kwargs.pop("draw", None),
        kwargs.pop("year", 1),
        building_id=kwargs.pop("building_id", None),
    )


def csv_with(rows: list[dict[str, str]], columns: tuple[str, ...] = ex.COLUMNS) -> str:
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue()


def test_complete_export_quotes_coordinates_and_default_roundtrip(
    stored: tuple[bytes, bytes, bytes],
) -> None:
    v = view(stored)
    rows = list(csv.DictReader(io.StringIO(ex.export(v))))
    assert len(rows) > 200
    assert len(rows) == len(v["rows"])
    assert all(r["longitude"] == "35.0" and r["latitude"] == "-15.0" for r in rows)
    assert all(r["class_rule"] == 'roof, "small"\nproxy' for r in rows)
    assert all(r[ex.EDIT_COLUMN] == "" for r in rows)
    new, count = ex.validate(ex.export(v), v, {})
    assert count == 0 and new == {"assumptions": {}}
    assert (
        sum(float(r["demand_kwh_month"]) for r in rows)
        == households.totals(households.read(stored[0], "central", None, 1)[0])["demand_kwh_month"]
    )


@pytest.mark.parametrize("draw", [0, 1, 2])
@pytest.mark.parametrize("bundle", ["central", "high"])
def test_selected_draw_year_and_building_record_agree(
    stored: tuple[bytes, bytes, bytes],
    draw: int,
    bundle: str,
) -> None:
    v = view(stored, draw=draw, bundle=bundle, year=5)
    rows, info = households.read(stored[0], bundle, draw, 5)
    assert {r["household_id"] for r in v["rows"]} == {r["id"] for r in rows}
    assert v["draw"] == info["draw"] == draw
    bid = v["rows"][0]["building_id"]
    detail = ex.detail(v, bid)
    assert detail["households"] == [r for r in v["rows"] if r["building_id"] == bid]
    assert detail["demand"]["id"] == bid
    assert "not observed" in detail["reasons"]["appliances"]
    assert "connection decision" in detail["reasons"]["tier"]
    assert "growth and adoption" in detail["reasons"]["kwh"]
    assert all("summed by type" not in r["appliance_basis"] for r in detail["households"])
    assert all(r["year"] == 5 and r["bundle"] == bundle for r in detail["households"])


@pytest.mark.parametrize(
    "kind",
    [
        "unknown",
        "duplicate",
        "missing",
        "run",
        "coordinate",
        "attribute",
        "extra",
        "header",
        "nan",
        "infinity",
        "negative",
        "bad_number",
        "too_large",
    ],
)
def test_bad_uploads_are_rejected_atomically(stored: tuple[bytes, bytes, bytes], kind: str) -> None:
    v = view(stored)
    rows = list(csv.DictReader(io.StringIO(ex.export(v))))
    rows[0][ex.EDIT_COLUMN] = "25"  # a valid earlier row must never be partially applied
    if kind == "unknown":
        rows[-1]["household_id"] = "hh_0000000000000000"
    elif kind == "duplicate":
        rows.append(rows[-1])
    elif kind == "missing":
        rows = rows[:-1]
    elif kind == "run":
        rows[-1]["run_id"] = "another-run"
    elif kind == "coordinate":
        rows[-1]["longitude"] = "0"
    elif kind == "attribute":
        rows[-1]["type"] = "999 W"
    elif kind in ("nan", "infinity", "negative", "bad_number", "too_large"):
        rows[-1][ex.EDIT_COLUMN] = {
            "nan": "NaN",
            "infinity": "inf",
            "negative": "-1",
            "bad_number": "no",
            "too_large": "1e300",
        }[kind]
    text = csv_with(rows)
    if kind == "extra":
        text = text.replace("schema_version,", "schema_version,unexpected,", 1)
    if kind == "header":
        text = text.replace("schema_version,", "run_id,", 1)
    with pytest.raises(ValueError, match=r"row|CSV"):
        ex.validate(text, v, {})
    assert all(r[ex.EDIT_COLUMN] is None for r in v["rows"])


def test_edit_and_clear_preserve_other_inputs(stored: tuple[bytes, bytes, bytes]) -> None:
    params = {"pinned": {"b0003": True}, "assumptions": {"block3.plateau": 0.8}}
    v = view(stored, params=params)
    rows = list(csv.DictReader(io.StringIO(ex.export(v))))
    rows[0][ex.EDIT_COLUMN] = "0"
    rows[1][ex.EDIT_COLUMN] = "12.5"
    new, changed = ex.validate(csv_with(rows), v, params)
    assert changed == 2 and new["pinned"] == params["pinned"]
    assert new["assumptions"]["block3.plateau"] == 0.8
    assert new["assumptions"][edits.KEY]["tag"] == "U"
    assert edits.read(new["assumptions"])[rows[0]["household_id"]] == 0
    updated = view(stored, params=new)
    assert ex.validate(ex.export(updated), updated, new) == (new, 0)
    cleared = list(csv.DictReader(io.StringIO(ex.export(updated))))
    for row in cleared:
        row[ex.EDIT_COLUMN] = ""
    original, changed = ex.validate(csv_with(cleared), updated, new)
    assert changed == 2 and original == params


def test_unmatched_households_and_missing_coordinates_fail_closed(
    stored: tuple[bytes, bytes, bytes],
) -> None:
    data, twin, output = stored
    table = pq.read_table(pa.BufferReader(twin))
    for name in ("id", "lon"):
        values = ["unrelated"] * len(table) if name == "id" else [None] * len(table)
        changed = table.set_column(table.schema.get_field_index(name), name, pa.array(values))
        sink = io.BytesIO()
        pq.write_table(changed, sink)
        with pytest.raises(ValueError, match=r"building|coordinate"):
            view((data, sink.getvalue(), output))


def test_first_pass_and_placeholder_basis(stored: tuple[bytes, bytes, bytes]) -> None:
    from gisele.core.block3.income import KEY

    v = view(stored, params={"assumptions": {KEY: True}})
    assert ex.FIRST_PASS in v["basis"]
    assert "block 3" not in json.dumps(v["metadata"])
    output = json.loads(stored[2])
    output.pop("load_shapes", None)
    v = view((stored[0], stored[1], json.dumps(output).encode()))
    assert "placeholder" in v["rows"][0]["appliance_basis"]


def test_formula_escaping_leaves_numeric_coordinates(stored: tuple[bytes, bytes, bytes]) -> None:
    v = view(stored)
    v["rows"][0]["class_rule"] = '=HYPERLINK("example")'
    text = ex.export(v)
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["class_rule"].startswith("'=")
    assert row["latitude"] == "-15.0"
    assert ex.validate(text, v, {})[1] == 0


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("household-exchange")


@pytest.fixture(scope="module")
def client(root: Path, stored: tuple[bytes, bytes, bytes]) -> TestClient:
    client = client_on(root / "data", root / "home")
    sid = new_site(client)
    orch, _, registry = client.app.state.services()
    registry.create_run(
        "r_csv",
        sid,
        "csv-test",
        "test",
        "test",
        "test",
        7,
        {"bundles": ["central", "high"], "field_of": "r_original", "fresh": True},
        orch.runs.uri(layout.run_folder("r_csv")),
    )
    for block, file, data in (
        ("block3", households.FILE, stored[0]),
        ("block2", "buildings.parquet", stored[1]),
        ("block3", "output.json", stored[2]),
    ):
        orch.runs.put_bytes(layout.run_file("r_csv", block, file), data)
    return client


def test_routes_start_exactly_one_rerun_only_for_valid_edits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    orch, _, _ = client.app.state.services()
    start = Mock(return_value=("r_edited", False))
    monkeypatch.setattr(orch, "start_run", start)
    response = client.get("/api/runs/r_csv/households.csv")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    metadata = json.loads(response.headers[ex.METADATA_HEADER])
    assert metadata["override_unit"] == edits.UNIT
    assert metadata["override_max"] == edits.MAX_KWH_MONTH
    text = response.text

    def upload(text: str):
        return client.post(
            "/api/runs/r_csv/households/upload", files={"file": ("homes.csv", text, "text/csv")}
        )

    assert upload(text).json()["changed"] == 0
    start.assert_not_called()
    rows = list(csv.DictReader(io.StringIO(text)))
    bid = rows[0]["building_id"]
    detail = client.get(f"/api/runs/r_csv/buildings/{bid}")
    assert detail.status_code == 200 and detail.json()["households"]
    rows[0][ex.EDIT_COLUMN] = "24"
    result = upload(csv_with(rows))
    assert result.status_code == 200 and result.json()["run_id"] == "r_edited"
    assert result.json()["changed"] == 1
    start.assert_called_once()
    params = start.call_args.args[3]
    assert edits.read(params.assumptions)[rows[0]["household_id"]] == 24
    assert not params.fresh
    assert params.field_of is None
    rows.append(rows[0])
    assert upload(csv_with(rows)).status_code == 422
    start.assert_called_once()
    assert client.get("/api/runs/r_csv/households.csv").text == text
    assert client.get("/api/runs/missing/households.csv").status_code == 404
    assert client.get("/api/runs/r_csv/buildings/missing").status_code == 404
    assert client.get("/api/runs/r_csv/households.csv?year=0").status_code == 422
    assert client.get("/api/runs/r_csv/households.csv?draw=999").status_code == 422


BAD_EDITS = (
    ({"value": {"hh_0000000000000000": edits.MAX_KWH_MONTH + 1}}, "must not exceed 100000"),
    ([12.5], "must be an object"),
    ({"value": "12.5"}, "must be an object"),
    ({"value": {"hh_0000000000000000": -1}}, "finite non-negative number"),
    ({"value": {"b0003": 12.5}}, "invalid household id"),
)


def test_bad_household_edits_answer_422_and_start_no_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every route that takes one answers 422 with the reason; a good map is keyed and started."""
    orch, _, registry = client.app.state.services()
    sid = registry.get_run("r_csv")["site_id"]
    keyed: list[str] = []

    def start(site_id: str, aoi: Any, card: Any, params: Any, batch_id: Any = None) -> Any:
        keyed.append(orch.run_key(aoi, params, orch.catalogue_digest(aoi)))
        return "r_keyed", False

    monkeypatch.setattr(orch, "start_run", Mock(side_effect=start))

    def run(edit: Any) -> Any:
        body = {"site_id": sid, "params": {"assumptions": {edits.KEY: edit}}}
        return client.post("/api/runs", json=body)

    for edit, reason in BAD_EDITS:
        response = run(edit)
        assert response.status_code == 422, response.text
        assert reason in json.dumps(response.json()["detail"])
        site = client.post(
            "/api/sites",
            json={
                "geometry": shapely.geometry.mapping(SITE),
                "auto_run": False,
                "assumptions": {edits.KEY: edit},
            },
        )
        assert site.status_code == 422 and reason in json.dumps(site.json()["detail"])
    assert keyed == []
    good = run({"value": {"hh_0000000000000000": 12.5}, "tag": "U"})
    assert good.status_code == 200 and good.json()["run_id"] == "r_keyed"
    assert len(keyed) == 1


def test_assumptions_import_answers_422_for_a_stored_bad_household_edit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored map the check refuses (a record from before it) answers 422 with the reason, and a
    good one is keyed on its values."""
    orch, _, registry = client.app.state.services()
    sid = registry.get_run("r_csv")["site_id"]
    start = Mock(return_value=("r_imported", False))
    monkeypatch.setattr(orch, "start_run", start)
    good = {"value": {"hh_0000000000000000": 12.5}, "tag": "U", "source_run": "r_csv"}
    for name, edit in (("r_bad_edit", BAD_EDITS[0][0]), ("r_good_edit", good)):
        registry.create_run(
            name,
            sid,
            f"{name}-key",
            "test",
            "test",
            "test",
            7,
            {"assumptions": {edits.KEY: edit}},
            orch.runs.uri(layout.run_folder(name)),
        )
    text = "id,current\nblock3.plateau,0.7\n"
    bad = client.post("/api/runs/r_bad_edit/assumptions", json={"text": text})
    assert bad.status_code == 422, bad.text
    assert "must not exceed 100000" in bad.json()["detail"]
    start.assert_not_called()
    ok = client.post("/api/runs/r_good_edit/assumptions", json={"text": text})
    assert ok.status_code == 200, ok.text
    assert ok.json()["changed"] == ["block3.plateau"] and ok.json()["run_id"] == "r_imported"
    assert ok.json()["params"]["assumptions"][edits.KEY] == good
    start.assert_called_once()


def test_the_upload_is_off_before_the_release(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The household upload refuses in every view before the release, reads nothing and starts no
    run. The download stays as it is."""
    monkeypatch.setattr(ex, "UPLOAD_OPEN", False)
    orch, _, _ = client.app.state.services()
    start = Mock(return_value=("r_edited", False))
    monkeypatch.setattr(orch, "start_run", start)
    exported = client.get("/api/runs/r_csv/households.csv")
    assert exported.status_code == 200
    for mode in ("granular", "release"):
        monkeypatch.setenv("GISELE_VIEW", mode)
        refused = client.post(
            "/api/runs/r_csv/households/upload",
            files={"file": ("homes.csv", exported.text, "text/csv")},
        )
        assert refused.status_code == 403
        assert refused.json()["detail"] == ex.UPLOAD_OFF
    start.assert_not_called()


@pytest.mark.parametrize("mode", ["release", "unknown"])
def test_release_guard_covers_every_route(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setenv("GISELE_VIEW", mode)
    assert client.get("/api/runs/r_csv/households.csv").status_code == 403
    assert client.get("/api/runs/r_csv/buildings/b0003").status_code == 403
    assert (
        client.post(
            "/api/runs/r_csv/households/upload", files={"file": ("homes.csv", "")}
        ).status_code
        == 403
    )


def test_provenance_reaches_the_page_and_stays_in_the_saved_file(
    client: TestClient, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api.app import create_app
    from gisele.api.household_types import RAMP_SOURCE

    _, ctx, _ = client.app.state.services()
    monkeypatch.setenv("GISELE_CORS_ORIGINS", "https://pages.example")
    page = TestClient(create_app(profile="test", ctx=ctx, home=root / "home"))
    response = page.get(
        "/api/runs/r_csv/households.csv", headers={"Origin": "https://pages.example"}
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://pages.example"
    exposed = response.headers["access-control-expose-headers"].lower().split(",")
    assert ex.METADATA_HEADER.lower() in [h.strip() for h in exposed]
    assert json.loads(response.headers[ex.METADATA_HEADER])["appliance_source"] == RAMP_SOURCE

    start = Mock(return_value=("r_edited", False))
    monkeypatch.setattr(client.app.state.services()[0], "start_run", start)
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows and all(r["appliance_source"] == RAMP_SOURCE for r in rows)
    assert "CC BY 4.0" in RAMP_SOURCE and "10.5281/zenodo" in RAMP_SOURCE

    def upload(rows: list[dict[str, str]]) -> Any:
        body = csv_with(rows, tuple(rows[0]))
        return client.post(
            "/api/runs/r_csv/households/upload", files={"file": ("homes.csv", body, "text/csv")}
        )

    assert upload(rows).json()["changed"] == 0
    rows[0]["appliance_source"] = "unknown"
    refused = upload(rows)
    assert refused.status_code == 422 and "appliance_source is read-only" in refused.text
    dropped = [{k: v for k, v in r.items() if k != "appliance_source"} for r in rows]
    assert upload(dropped).status_code == 422
    start.assert_not_called()


def test_spreadsheet_roundtrip_keeps_identities_and_accepts_formatting(
    stored: tuple[bytes, bytes, bytes],
) -> None:
    v = view(stored)
    v["rows"][0]["building_served"] = True
    v["rows"][0]["class_rule"] = '=HYPERLINK("example")'
    rows = list(csv.DictReader(io.StringIO(ex.export(v))))
    for row, original in zip(rows, v["rows"], strict=True):
        for key in ex.COLUMNS:
            value = original[key]
            if key in ex.IDENTITY_COLUMNS:
                continue
            if isinstance(value, bool):
                row[key] = str(value).upper()
            elif isinstance(value, int | float):
                row[key] = f"{value:.15g}"
            elif row[key].startswith("'"):
                row[key] = row[key][1:]
    rows[0][ex.EDIT_COLUMN] = "37.25"
    result, changed = ex.validate(csv_with(rows), v, {})
    assert changed == 1 and edits.read(result["assumptions"])[rows[0]["household_id"]] == 37.25
    assert not ex.same_cell("35.0001", 35.0, "longitude")
    rows[0]["draw"] = f"{v['draw']}.0"
    with pytest.raises(ValueError, match="draw is read-only"):
        ex.validate(csv_with(rows), v, {})


def synthetic_records(ids: list[Any]) -> tuple[bytes, bytes, bytes]:
    """A stored one-draw fixture; the demand calculation is covered in the core tests."""
    count = len(ids)
    keys = draws.sub_keys(draws.keys([str(bid) for bid in ids]), np.zeros(count, dtype=np.int64))
    record = {
        "columns": {
            "draw": [0] * count,
            "id": [f"hh_{int(key):016x}" for key in keys],
            "type": [f"{(50, 100, 200, 500, 1000)[i % 5]} W" for i in range(count)],
            "connected": [True] * count,
            "profile": [0] * count,
        },
        "metadata": {
            "median_draw": 0,
            "draws": 1,
            "adoption": [1.0],
            "demand_kwh_month": [[12.0]],
            "bill_usd_month": [[1.68]],
            "tariff_usd_kwh": 0.14,
        },
    }
    buildings = pa.table(
        {
            "id": ids,
            "class": ["residential"] * count,
            "households": [1] * count,
            "lon": [35.0] * count,
            "lat": [-15.0] * count,
            "served": [False] * count,
            "class_rule": ["synthetic fixture"] * count,
            "area_m2": [100.0] * count,
        }
    )
    sink = io.BytesIO()
    pq.write_table(buildings, sink)
    output = {"bundles": {"central": {"buildings": [{"id": bid} for bid in ids]}}}
    return households.write({"central": record}), sink.getvalue(), json.dumps(output).encode()


def test_thirty_thousand_household_export_uploads(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = synthetic_records([f"large_{i}" for i in range(30_000)])
    orch, _, registry = client.app.state.services()
    registry.create_run(
        "r_large",
        registry.get_run("r_csv")["site_id"],
        "large-test",
        "test",
        "test",
        "test",
        7,
        {"bundles": ["central"]},
        orch.runs.uri(layout.run_folder("r_large")),
    )
    for block, name, data in (
        ("block3", households.FILE, stored[0]),
        ("block2", "buildings.parquet", stored[1]),
        ("block3", "output.json", stored[2]),
    ):
        orch.runs.put_bytes(layout.run_file("r_large", block, name), data)
    start = Mock(return_value=("r_large_edited", False))
    monkeypatch.setattr(orch, "start_run", start)
    response = client.get("/api/runs/r_large/households.csv")
    assert response.status_code == 200 and len(response.content) < ex.MAX_BYTES
    assert "record_basis" not in response.text.splitlines()[0]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 30_000
    rows[0][ex.EDIT_COLUMN] = "25"
    result = client.post(
        "/api/runs/r_large/households/upload",
        files={"file": ("large.csv", csv_with(rows), "text/csv")},
    )
    assert result.status_code == 200 and result.json()["changed"] == 1
    start.assert_called_once()


def test_building_click_only_expands_its_households_and_ignores_other_coordinates(
    stored: tuple[bytes, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    all_rows = view(stored)["rows"]
    bid = all_rows[0]["building_id"]
    table = pq.read_table(pa.BufferReader(stored[1]))
    coords = [35.0 if str(value) == str(bid) else None for value in table["id"].to_pylist()]
    table = table.set_column(table.schema.get_field_index("lon"), "lon", pa.array(coords))
    sink = io.BytesIO()
    pq.write_table(table, sink)
    locate = Mock(wraps=ex.household_locations)
    monkeypatch.setattr(ex, "household_locations", locate)
    selected = view((stored[0], sink.getvalue(), stored[2]), building_id=str(bid))
    assert len(locate.call_args.args[0]) == 1
    assert selected["rows"] == [row for row in all_rows if row["building_id"] == bid]
    assert ex.detail(selected, str(bid))["households"] == selected["rows"]


def test_integer_building_ids_are_addressed_as_strings() -> None:
    selected = view(synthetic_records([12, 13]), building_id="12")
    detail = ex.detail(selected, "12")
    assert detail["building"]["id"] == detail["demand"]["id"] == 12
    assert len(detail["households"]) == 1


def test_public_building_detail_has_no_household_slots(stored: tuple[bytes, bytes, bytes]) -> None:
    selected = view(stored, building_id="b0000")
    detail = ex.detail(selected, "b0000")
    assert detail["building"]["class"] == "public"
    assert detail["households"] == []


def test_assumptions_import_preserves_household_edits_and_unlisted_inputs() -> None:
    from gisele.api import assumptions as asm
    from gisele.api.runner import RunParams
    from gisele.data import adapters

    energy = {"value": {"hh_0000000000000000": 12.5}, "tag": "U", "source_run": "r_source"}
    base = RunParams(assumptions={edits.KEY: energy, "future.input": {"value": 7}})
    catalogue, _ = adapters.COST_CATALOGUE.text(None)
    rows = asm.table(base, catalogue, {}, "synthetic", OFFER)
    summary = next(row for row in rows if row["key"] == edits.KEY)
    assert summary["value"] == "edited households: 1" and not summary["editable"]
    for text in ("id,current\nblock3.plateau,0.8\n", asm.full_csv(rows)):
        updated, changed, errors = asm.apply_full(text, base, rows)
        assert not errors
        assert updated.assumptions[edits.KEY] == energy
        assert updated.assumptions["future.input"] == {"value": 7}
        assert edits.KEY not in changed
    bad = asm.full_csv(rows).replace("edited households: 1", "edited households: 99")
    assert any("not editable" in error for error in asm.apply_full(bad, base, rows)[2])


def test_household_cache_uses_values_and_keeps_provenance(client: TestClient) -> None:
    from gisele.api import graph_inputs
    from gisele.api.runner import RunParams, aoi_of

    orch, _, registry = client.app.state.services()
    aoi = aoi_of(registry.get_site(registry.get_run("r_csv")["site_id"]))
    catalogue = orch.catalogue_digest(aoi)

    def params(source: str, value: float = 12.5) -> RunParams:
        return RunParams(
            assumptions={
                edits.KEY: {
                    "value": {"hh_0000000000000000": value},
                    "source_run": source,
                    "unit": edits.UNIT,
                    "basis": source,
                }
            }
        )

    first, second, changed = params("first"), params("second"), params("third", 14)
    assert orch.run_key(aoi, first, catalogue) == orch.run_key(aoi, second, catalogue)
    assert orch.run_key(aoi, first, catalogue) != orch.run_key(aoi, changed, catalogue)

    def step_inputs(p: RunParams) -> dict[str, Any]:
        return graph_inputs.key_inputs(SimpleNamespace(params=p), ("edits.block3",))

    assert step_inputs(first) == step_inputs(second) != step_inputs(changed)
    assert first.assumptions[edits.KEY]["source_run"] == "first"
