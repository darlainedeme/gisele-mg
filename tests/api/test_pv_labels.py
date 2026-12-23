"""Tests of pv labels."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import pv_labels as pl
from gisele.api import pv_siting as job
from gisele.core.pv_siting import FROM_RUN, PLOT, SWITCH

# the strings the page's rules (packages/web/src/pvMark.ts) are tested on: each block's own
# words on a continuation and what a reader is shown instead
SHARED = Path(__file__).resolve().parents[2] / "packages/web/src/fixtures/pvMark.json"
USER_WORDS = ("by the user", "user placed", "user edit")


def _result(lon: float = 33.1, lat: float = -24.2) -> dict[str, Any]:
    return {
        "status": "complete",
        "chosen": "Pfirst",
        "candidates": [
            {
                "candidate_id": "Pfirst",
                "power_house": {"type": "Point", "coordinates": [lon, lat]},
                "fence_area_m2": 360.0,
                "fitted_kwp": 22.0,
                "cost": {
                    "site_works_usd": {
                        "fence": 2252.6,
                        "cropland_lease_pv": 0.0,
                        "access_track": 1425.05,
                        "earthworks": 331.37,
                    }
                },
            }
        ],
    }


def _continuation(**base: Any) -> Any:
    from gisele.api.runner import RunParams

    return job.continuation_params(
        RunParams(assumptions={SWITCH: True}, **base), _result(), "r_first", 8000.0
    )


def _block_words(cont: Any) -> dict[str, str]:
    """Each string the blocks write on a continuation, by the code that writes it."""
    from gisele.api.network_run import other_plots
    from gisele.api.runner import plot_access
    from gisele.core.block5.pick import PickInputs, pick_plot
    from gisele.core.block5.siting import PARAMS as P5
    from gisele.core.costs import apply_edits, parse_catalogue
    from gisele.core.params import resolve
    from gisele.data import adapters

    pick = pick_plot(
        PickInputs(
            site_id="s1",
            candidates=[],
            proposed_root={"lon": 0.0, "lat": 0.0, "source": "load centre"},
            load_centre={"lon": 0.0, "lat": 0.0},
            root_point=cont.root_point,
        )
    )
    m2 = resolve(P5, cont.for_block("block5"), "block5")["m2_per_kwp"]
    rows = parse_catalogue(adapters.COST_CATALOGUE.package_text())
    row = apply_edits(rows, cont.for_block("catalogue"))["civil_works"]
    state = SimpleNamespace(params=cont)
    return {
        "root_source": str(pick.root["source"]),
        "pick_note": str(pick.note),
        "m2_basis": m2.basis,
        "civil_note": str(row.edit_note),
        # block 8's unit cost note puts "a user edit; " before the row's (costing.unit_value)
        "civil_unit_note": f"a user edit; {row.as_value().note}",
        "access_note": str(plot_access({"chosen": None}, {})[1]),
        "not_weighed": other_plots(state, {}, 0.0, 0.0)[1],
    }


def test_the_blocks_still_word_the_moves_as_the_users() -> None:
    """The blocks' code is untouched: on a continuation they still write the user's words,
    which is why what a reader is shown reads the mark."""
    words = _block_words(_continuation())
    assert words["root_source"] == pl.MOVED
    assert words["pick_note"] == pl.POINT_NOTE
    assert words["access_note"] == pl.UNPRICED
    assert words["not_weighed"] == pl.NOT_WEIGHED
    for k in ("m2_basis", "civil_note", "civil_unit_note"):
        assert pl.WHAT_IF.search(words[k]), (k, words[k])


def test_every_user_word_reads_as_the_pv_sitings_on_a_continuation() -> None:
    words = _block_words(_continuation())
    shown = {k: pl.text(v) for k, v in words.items()}
    for k, v in shown.items():
        assert not any(w in v for w in USER_WORDS), (k, v)
    assert shown["root_source"] == "placed on the PV plot"
    # the catalogue's civil works plus the plot's site works
    civil = "the catalogue's civil works (USD 8,000) plus the site works of the PV plot (USD 1,756)"
    assert shown["civil_note"].startswith(civil + ", plot Pfirst of run r_first; default ")
    assert shown["civil_unit_note"].startswith(civil + ", plot Pfirst")
    assert shown["m2_basis"].startswith(
        "fitted fence of the PV plot over its kWp, plot Pfirst of run r_first; default "
    )
    assert "PV plot" in shown["access_note"] and "site works" in shown["access_note"]


def test_the_page_rules_are_tested_on_the_same_strings() -> None:
    """packages/web/src/fixtures/pvMark.json holds the blocks' words and the PV siting's:
    the API's rules give exactly its outputs, and pvMark.test.ts holds the page's to them."""
    cases = json.loads(SHARED.read_text())["cases"]
    words = _block_words(_continuation())
    assert {c["in"] for c in cases} >= set(words.values())
    for c in cases:
        assert pl.text(c["in"]) == c["out"], c


def test_outputs_read_the_mark_and_keep_their_numbers() -> None:
    cont = _continuation()
    words = _block_words(cont)
    pick = {
        "how": "placed_by_user",
        "root": {"lon": 33.1, "lat": -24.2, "source": words["root_source"], "tag": "user"},
        "note": words["pick_note"],
    }
    b8: dict[str, Any] = {
        "capex_lines": [
            {
                "line": "civil_works",
                "item": "Civil works on the plot",
                "unit_cost": {"value": 1756.42, "tag": "user", "note": words["civil_unit_note"]},
                "amount_usd": {"value": 1756.42, "tag": "user", "note": None},
            },
            {
                "line": "fencing",
                "item": "Fencing",
                "quantity": 82.38,
                "unit_cost": {"value": 25.0, "tag": "default", "note": "the global default"},
                "amount_usd": {"value": 2059.5, "tag": "default", "note": None},
            },
        ],
        "catalogue": [
            {
                "id": "civil_works",
                "central": 1756.42,
                "tag": "user",
                "resolved_from": "user edit",
                "note": words["civil_note"],
            }
        ],
        "notes": [f"access track not priced: {words['access_note']}"],
    }
    b5 = {"parameters": {"m2_per_kwp": {"value": 10.9, "tag": "user", "note": words["m2_basis"]}}}
    a = cont.assumptions
    got = {k: pl.output(v, a) for k, v in (("pick", pick), ("b8", b8), ("b5", b5))}
    text = json.dumps(got)
    assert not any(w in text for w in USER_WORDS), text
    assert got["pick"]["how"] == pl.HOW_PV and got["pick"]["root"]["tag"] == "proxy"
    assert got["pick"]["root"]["source"] == pl.PLACED
    civil, fence = got["b8"]["capex_lines"]
    assert civil["unit_cost"]["tag"] == civil["amount_usd"]["tag"] == "proxy"
    assert fence["item"] == "Fencing, from a square of the plot's area"
    assert fence["unit_cost"]["tag"] == "default"  # the fence's rate is the catalogue's
    assert got["b8"]["catalogue"][0]["resolved_from"] == "the PV siting"
    assert got["b5"]["parameters"]["m2_per_kwp"]["tag"] == "proxy"
    # the numbers are the stored ones, and a second pass changes nothing
    assert civil["amount_usd"]["value"] == 1756.42 and fence["quantity"] == 82.38
    assert pl.output(got["b8"], a) == got["b8"]
    # the originals are untouched
    assert b8["capex_lines"][1]["item"] == "Fencing" and pick["how"] == "placed_by_user"


def test_any_other_run_is_served_exactly_as_stored() -> None:
    """Off, or a run the user moved: the very objects, rows and reader given."""
    from gisele.api.runner import RunParams

    for a in ({}, {SWITCH: True}, RunParams(root_point=(1.0, 2.0)).assumptions):
        out = {"root": {"source": pl.MOVED, "tag": "user"}, "capex_lines": [{"line": "fencing"}]}
        assert pl.mark(a) is None
        assert pl.output(out, a) is out

        def read(name: str) -> dict[str, Any] | None:
            return None

        assert pl.reader(read, a) is read
        rows = [{"key": "catalogue.civil_works", "tag": "user", "note": "x"}]
        assert pl.rows(rows, a) == rows


def test_the_drawer_rows_of_the_two_edits() -> None:
    a = _continuation().assumptions
    words = _block_words(_continuation())
    rows = [
        {"key": "catalogue.civil_works", "tag": "user", "note": words["civil_note"] + "; item"},
        {"key": "block5.m2_per_kwp", "tag": "user", "note": words["m2_basis"]},
        {"key": "block3.wiring_usd", "tag": "user", "note": "entered by the user as a what-if"},
    ]
    got = pl.rows(rows, a)
    assert [r["tag"] for r in got] == ["proxy", "proxy", "user"]
    assert got[0]["note"].startswith(pl.CATALOGUE) and got[1]["note"].startswith(pl.FENCED)
    # a what-if the user made on a continuation stays the user's
    assert got[2] == rows[2]
    assert pl.mark(a) == ("r_first", "Pfirst") and a[FROM_RUN] == "r_first" and a[PLOT] == "Pfirst"


# --------------------------------------------------------------- through the app, end to end
@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    from gisele.api.app import create_app
    from gisele.data.adapters import MEMO
    from tests.fixtures import synthetic

    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("pvl_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("pvl_home"))
    return TestClient(app)


@pytest.mark.timeout(900)
def test_a_continuation_reads_as_the_pv_sitings_and_its_bytes_do_not_move(
    client: TestClient,
) -> None:
    """A continuation on the synthetic site: its stored outputs keep the blocks' words (no
    block's code or version moved), the Assumptions drawer and its CSV read the PV siting's,
    and the same run without the mark reads as before."""
    from tests.fixtures import synthetic
    from tests.fixtures.runs import wait_finished

    lon0, lat0 = synthetic.LON0, synthetic.LAT0
    site_poly = shapely.box(lon0 - 0.012, lat0 - 0.012, lon0 + 0.012, lat0 + 0.012)
    r = client.post(
        "/api/sites",
        json={
            "geometry": shapely.geometry.mapping(site_poly),
            "name": "village",
            "auto_run": False,
        },
    )
    assert r.status_code == 200, r.text
    site = str(r.json()["site"]["site_id"])
    from gisele.api.runner import RunParams

    cont = job.continuation_params(
        RunParams(assumptions={SWITCH: True}, mode="fixed_offer"),
        _result(lon0 + 0.002, lat0 + 0.002),
        "r_first",
        8000.0,
    )
    # the same moves with no mark: what a run the user moved reads like
    unmarked = cont.model_copy(
        update={
            "assumptions": {k: v for k, v in cont.assumptions.items() if k not in (FROM_RUN, PLOT)}
        }
    )
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    ids = []
    for p in (cont, unmarked):
        got = client.post("/api/runs", json={"site_id": site, "params": p.model_dump(mode="json")})
        assert got.status_code == 200, got.text
        ids.append(got.json()["run_id"])
        wait_finished(orch, ids[-1])
    on, off = ids
    # stored bytes: the blocks' own words on both, so nothing a block computes moved
    for rid in (on, off):
        pick = client.get(f"/api/runs/{rid}/blocks/block5_pick").json()
        assert pick["root"]["source"] == pl.MOVED and pick["how"] == "placed_by_user"
    on_rows = {x["key"]: x for x in client.get(f"/api/runs/{on}/assumptions").json()["rows"]}
    off_rows = {x["key"]: x for x in client.get(f"/api/runs/{off}/assumptions").json()["rows"]}
    for key, label in (("catalogue.civil_works", pl.CATALOGUE), ("block5.m2_per_kwp", pl.FENCED)):
        assert on_rows[key]["tag"] == "proxy" and on_rows[key]["note"].startswith(label)
        assert not any(w in on_rows[key]["note"] for w in USER_WORDS)
        assert on_rows[key]["value"] == off_rows[key]["value"]
        assert off_rows[key]["tag"] == "user" and "entered by the user" in off_rows[key]["note"]
    # the full CSV carries the tag (an import reads an edit by its value off the default)
    csv_rows = csv.DictReader(io.StringIO(client.get(f"/api/runs/{on}/assumptions.csv").text))
    assert next(x for x in csv_rows if x["id"] == "catalogue.civil_works")["tag"] == "proxy"
    # every step the pages relabel, read through the API's rules, carries no user word left
    for step in ("block5", "block5_pick", "block7_route", "grid_route", "block8"):
        got = client.get(f"/api/runs/{on}/blocks/{step}")
        if got.status_code != 200:
            continue
        shown = json.dumps(pl.output(got.json(), cont.assumptions))
        assert "moved by the user" not in shown and "a point the user placed" not in shown
        assert "entered by the user as a what-if (the PV" not in shown
