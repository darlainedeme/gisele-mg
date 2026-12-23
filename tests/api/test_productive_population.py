"""Stored yearly counts, loads, maps and a first-open read without recomputation."""

from __future__ import annotations

import io
import json
import math
from collections import defaultdict
from threading import Event
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import runner
from gisele.api.app import create_app
from gisele.api.productive_population import FILE, PREVIEW, SURFACE
from gisele.core import graph
from gisele.core.block4.population import SWITCH
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.golden import block, new_site, run

# an entered household-entrepreneur share, more than the synthetic site's shop-like places
ENTERED = 0.9


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    return TestClient(
        create_app(
            profile="test",
            ctx=synthetic.build(tmp_path_factory.mktemp("population_data")),
            home=tmp_path_factory.mktemp("population_home"),
            skip=tuple(
                n.id for n in graph.nodes() if n.id not in {"block1", "block2", "block3", "block4"}
            ),
        )
    )


@pytest.fixture(scope="module")
def runs(client: TestClient) -> dict[str, str]:
    site = new_site(client)
    base: dict[str, Any] = {"mode": "fixed_offer", "supply_engine": "preview_only"}
    return {
        name: run(client, site, {**base, "assumptions": edits})
        for name, edits in {
            "absent": {},
            "off": {SWITCH: False},
            "on": {SWITCH: True},
            # an entered share of the users, above the shop-like places' count, so the cap at those
            # places shows
            "entrepreneurs": {SWITCH: True, "block4.household_entrepreneur_share": ENTERED},
            "entrepreneurs_off": {SWITCH: True, "block4.household_entrepreneurs": False},
            "seasonal_finance": {
                SWITCH: True,
                "block4.lever2_share": 0.01,
                "block4.productive_seasonality": True,
                "ws03.appliance_finance": "paygo",
            },
            "income": {
                SWITCH: True,
                "block4.lever2_share": 0.1,
                "ws03.productive_income_feedback": True,
            },
        }.items()
    }


# The plan then keeps today's households and block 4 scales its yearly users and loads by the
# household index (`GROWTH_RULE`), so the tests whose subject this replaces read the runs below,
# growth off
GROWTH_OFF = {"block3.population_growth": 0}


@pytest.fixture(scope="module")
def without_growth(client: TestClient, runs: dict[str, str]) -> dict[str, str]:
    """The runs of `runs` named here again, with their own edits and population growth off."""
    orch = client.app.state.services()[0]
    base: dict[str, Any] = {"mode": "fixed_offer", "supply_engine": "preview_only"}
    out = {}
    for name in ("on", "entrepreneurs", "seasonal_finance"):
        row = orch.registry.get_run(runs[name])
        edits = {**row["params"]["assumptions"], **GROWTH_OFF}
        out[name] = run(client, row["site_id"], {**base, "assumptions": edits})
    return out


def read(client: TestClient, rid: str, name: str) -> bytes:
    return bytes(client.app.state.services()[0].read(rid, "block4", name))


def restored_state(client: TestClient, rid: str) -> Any:
    orch = client.app.state.services()[0]
    run_row = orch.registry.get_run(rid)
    row = orch.registry.get_site(run_row["site_id"])
    state = orch._state(
        rid,
        runner.aoi_of(row),
        runner.SiteCard.model_validate(row["site_card"]),
        runner.RunParams(**run_row["params"]),
        "",
    )
    for name in ("block1", "block2", "block3", "block4"):
        [(index, blobs)] = orch._read_folders([f"runs/{rid}/{name}"])
        state.results[name] = orch._output_of(index, blobs)
    return state


def test_on_is_the_default_and_explicit_off_is_the_preset_list(
    client: TestClient, runs: dict[str, str]
) -> None:
    # the population plan is on by default: a run without the switch is the run with it on, key and
    # all, and an explicit off keeps the preset list
    orch = client.app.state.services()[0]
    key = {m: orch.registry.get_run(runs[m])["run_key"] for m in ("absent", "on", "off")}
    assert key["absent"] == key["on"] != key["off"]
    assert SWITCH not in orch.registry.get_run(runs["absent"])["params"]["assumptions"]
    assert orch.registry.get_run(runs["off"])["params"]["assumptions"][SWITCH] is False
    for name in ("output.json", "load_8760.parquet", "business_cases.json"):
        assert read(client, runs["absent"], name) != read(client, runs["off"], name)
    assert "population_productive" not in block(client, runs["off"], "block4")["parameters"]
    on = block(client, runs["absent"], "block4")["parameters"]["population_productive"]
    assert on["value"] is True


@pytest.mark.parametrize("name", ["on", "entrepreneurs", "seasonal_finance"])
def test_one_count_and_energy_ledger_every_year(
    client: TestClient, without_growth: dict[str, str], name: str
) -> None:
    # growth off (GROWTH_OFF above): with growth, block 4's yearly users are the record's count
    # times the household index, two counts on purpose, where this test checks they are one
    rid = without_growth[name]
    b4 = block(client, rid, "block4")
    rec = json.loads(read(client, rid, FILE))
    cases = json.loads(read(client, rid, "business_cases.json"))
    table = pq.read_table(io.BytesIO(read(client, rid, "load_8760.parquet")))
    years, energy = table["year"].to_numpy(), table["productive_kw"].to_numpy()
    assert b4["parameters"]["household_entrepreneurs"]["value"] is True
    assert rec["rates"] == {"low": 5, "central": 8, "high": 15}
    # the parameter's default, which the page states as the reference range
    assert rec["reference_rates"] == rec["rates"]
    assert len(rec["sources"]) == 4 and "no study gives a share by size" in rec["note"]
    for row in b4["by_year"]:
        year = str(row["year"])
        counts = rec["by_year"][year]
        assert row["users"]["p50"] == counts["users"]
        # v2's machines stand beside the plan's total, every year
        assert counts["users"] == (
            counts["found"] + counts["candidates"] + counts["entrepreneurs"] + counts["machines"]
        )
        assert sum(row["year"] in r["years"] for r in rec["placements"]) == counts["candidates"]
        assert (
            sum(row["year"] in r["entrepreneur_years"] for r in rec["placements"])
            == counts["entrepreneurs"]
        )
        assert row["kwh"]["p50"] == pytest.approx(
            float(energy[years == row["year"]].sum()), rel=1e-6
        )
        assert sum(r["kwh"] for r in cases["kwh_by_activity"][year]) == pytest.approx(
            row["kwh"]["p50"]
        )
        assert any(r["kind"] == "entrepreneurs" for r in cases["kwh_by_activity"][year])
        assert sum(counts["kwh_by_class"].values()) == pytest.approx(row["kwh"]["p50"])
        assert len(counts["daily_by_class_kw"]["household_entrepreneurs"]) == 24
    assert sum(b4["users_by_type"].values()) == b4["by_year"][4]["users"]["p50"]
    for year, groups in b4["daily_by_activity_kw"].items():
        assert "household businesses" in groups
        assert np.sum(list(groups.values()), axis=0) == pytest.approx(
            b4["daily_profile_kw"][f"{year}_productive"], abs=2e-5
        )


def test_v2_machines_stay_beside_the_plan_as_with_item_12_off(
    client: TestClient, runs: dict[str, str]
) -> None:
    from gisele.api import productive_v2 as pv
    from gisele.api.productive_population import MACHINES_VERSION
    from gisele.api.productive_wiring import FOUND, MACHINES_RULING, v2_only
    from gisele.core.block4.v2.engine import V0_TO_V2

    on = block(client, runs["on"], "block4")
    off = block(client, runs["off"], "block4")
    rec = json.loads(read(client, runs["on"], FILE))
    cat = pv.tables(restored_state(client, runs["on"]).data.ctx)[0]
    kept = rec["machines"]
    assert kept["source"] == MACHINES_RULING and "not in its household total" in kept["note"]
    # the off run's candidates of the activities only v2 places, every one, load for load, but an
    # activity the study already has as a found business
    found_kinds = {V0_TO_V2.get(ld["type_id"], ld["type_id"]) for ld in on["loads"]
                   if ld["status"] in FOUND}  # fmt: skip
    off_machines = {
        ld["id"]: ld
        for ld in off["loads"]
        if ld["status"] == "candidate_v2"
        and v2_only(cat, ld["type_id"])
        and ld["type_id"] not in found_kinds
    }
    on_loads = {ld["id"]: ld for ld in on["loads"]}
    assert off_machines and sorted(kept["ids"]) == sorted(off_machines)
    assert all(on_loads[i] == off_machines[i] for i in kept["ids"])
    assert kept["count"] == len(off_machines) == sum(kept["by_activity"].values())
    # the off run's household-density candidates are not kept: the population plan places those
    # kinds
    plan_kinds = {r["activity_id"] for r in rec["placements"]}
    assert not any(v2_only(cat, a) for a in plan_kinds)
    # The check: no activity counted twice in the study, once on the population plan's side (its
    # household count and the found businesses in it) and once kept
    assert not (plan_kinds | found_kinds) & set(kept["by_activity"])
    # no business of the plan on a machine's building
    machine_buildings = {on_loads[i]["building_id"] for i in kept["ids"]}
    assert not machine_buildings & {r["building_id"] for r in rec["placements"]}
    # outside the household total: the plan's added users are its target less the found
    # businesses alone, and the machines count beside them every year
    found = sum(ld["status"] in FOUND for ld in on["loads"])
    for row in rec["by_year"].values():
        assert row["found"] == found and row["target"] == row["found"] + row["added"]
        assert row["machines"] == kept["count"]
        assert row["businesses"] == row["found"] + row["candidates"] + row["machines"]
    # the version a run with machines prints, on the output, the record and the surface
    surface = json.loads(read(client, runs["on"], SURFACE))
    from gisele.api.productive_population import PACKAGE_VERSION

    assert on["code_version"] == rec["code_version"] == surface["code_version"] == PACKAGE_VERSION
    assert MACHINES_VERSION == "productive-population/8"  # a run with the package off
    # the cases file counts both lists, and places nothing
    cases = json.loads(read(client, runs["on"], "business_cases.json"))
    in_run = {c["activity_id"]: c["in_run"]["candidate"] for c in cases["cases"]}
    for act, n in kept["by_activity"].items():
        assert in_run[act] == n
    assert cases["population_productive"]["machines"]["ids"] == kept["ids"]
    assert not any(
        k in r for r in cases["population_productive"]["placements"] for k in ("lon", "lat")
    )
    # the machines' energy is in the run's day, every year, as with the population plan off
    for year in ("1", "5"):
        groups = on["daily_by_activity_kw"][f"year{year}"]
        for act in kept["by_activity"]:
            assert sum(groups[f"candidate, {act}"]) > 0


def test_an_activity_found_in_the_study_is_not_kept_again(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from gisele.api import productive_v2, productive_wiring
    from gisele.core.block4.productive import ProductiveLoad
    from gisele.core.types import Tag

    def load(i: str, act: str, status: str) -> ProductiveLoad:
        return ProductiveLoad(id=i, type_id=act, type_name=act, status=status, building_id=i,
                              lon=0.0, lat=0.0, rated_kw=1.0, daily_kwh_year1=1.0,
                              three_phase=False, genset_probability=0.0,
                              litres_per_day_if_genset=0.0, revealed_wtp_usd_day_if_genset=0.0,
                              tag=Tag.DEFAULT, rule="test")  # fmt: skip

    cands = [load("v2:guest_house:0", "guest_house", "candidate_v2"),
             load("v2:hammer_mill:0", "hammer_mill", "candidate_v2"),
             load("v2:shop:0", "shop", "candidate_v2")]  # fmt: skip
    day = {a: np.full(24, 1.0) for a in ("guest_house", "hammer_mill", "shop")}
    info = {"day_kw": sum(day.values()), "by_activity": day, "spread": {}, "season": {}}
    monkeypatch.setattr(productive_wiring, "v2_candidates", lambda s, r: (cands, info, {}))
    cat = SimpleNamespace(params={("shop", "units_per_1000_households"): object()})
    monkeypatch.setattr(productive_v2, "tables", lambda ctx: (cat, None, None))
    result = SimpleNamespace(loads=[load("b1", "guest_house", "existing")])
    kept, kinfo = productive_wiring.kept_machines(
        SimpleNamespace(data=SimpleNamespace(ctx=None)), result
    )
    # the shop is the population plan's kind, the guest house a found one: only the mill is kept
    assert [ld.id for ld in kept] == ["v2:hammer_mill:0"]
    assert set(kinfo["by_activity"]) == {"hammer_mill"} and kinfo["day_kw"].sum() == 24.0


def test_placement_uses_surface_and_no_duplicate_activity_building(
    client: TestClient, runs: dict[str, str]
) -> None:
    rec = json.loads(read(client, runs["on"], FILE))
    surface = json.loads(read(client, runs["on"], SURFACE))
    seen = set()
    scores: dict[str, list[float]] = defaultdict(list)
    for row in rec["placements"]:
        assert row["score"] == surface["activities"][row["activity_id"]]["score"][row["cell"]] > 0
        key = row["activity_id"], row["building_id"]
        assert key not in seen
        seen.add(key)
        scores[row["activity_id"]].append(row["score"])
    assert len(surface["activities"]) >= 25
    assert len(seen) > 0
    assert len({r["building_id"] for r in rec["placements"]}) == len(seen)
    assert rec["by_year"]["1"]["users"] < rec["by_year"]["5"]["users"]
    assert all(s == sorted(s, reverse=True) for s in scores.values())


def test_entrepreneur_switch_reallocates_within_the_same_total(
    client: TestClient, runs: dict[str, str]
) -> None:
    on = json.loads(read(client, runs["entrepreneurs"], FILE))["by_year"]
    off = json.loads(read(client, runs["entrepreneurs_off"], FILE))["by_year"]
    for year in on:
        assert off[year]["users"] == on[year]["users"]
        assert off[year]["entrepreneurs"] == 0
        assert off[year]["candidates"] == on[year]["candidates"] + on[year]["entrepreneurs"]


def test_entrepreneurs_are_inside_the_total_with_their_note(
    client: TestClient, runs: dict[str, str]
) -> None:
    from gisele.core.block4.population import (
        CENSUS_HOME_SHOPS,
        ENTREPRENEURS_LINE,
        ENTREPRENEURS_NOTE,
        HOME_SHARE,
        RULING,
        SHOPS_LINE,
        SHOPS_RULING,
    )

    b4 = block(client, runs["on"], "block4")
    record = json.loads(read(client, runs["on"], FILE))
    ent = b4["parameters"]["household_entrepreneurs"]
    assert ent["value"] is True
    assert ent["note"] == f"{ENTREPRENEURS_NOTE} {record['entrepreneurs_cap']}".strip()
    assert {RULING, HOME_SHARE, CENSUS_HOME_SHOPS, SHOPS_RULING} <= set(ent["sources"])
    assert "inside the one population total" in ent["note"] and ENTREPRENEURS_LINE in ent["note"]
    # the note names the shop-like types, so the reading shows on the page
    assert SHOPS_LINE in ent["note"]
    used = b4["parameters"]["household_entrepreneur_share"]
    assert used["value"] == 0.5 and used["tag"] == "proxy"
    assert used["sources"] == [CENSUS_HOME_SHOPS, HOME_SHARE, SHOPS_RULING]
    rows = client.get(f"/api/runs/{runs['on']}/assumptions").json()["rows"]
    row = next(r for r in rows if r["key"] == "block4.household_entrepreneurs")
    assert row["value"] is True and ENTREPRENEURS_NOTE in row["note"]
    share = next(r for r in rows if r["key"] == "block4.household_entrepreneur_share")
    assert share["value"] == 0.5 and ENTREPRENEURS_LINE in share["note"]
    assert SHOPS_LINE in share["note"]
    assert next(r for r in rows if r["key"] == "block4.lever2_share")["value"] == 0
    default = record["by_year"]
    entered = json.loads(read(client, runs["entrepreneurs"], FILE))["by_year"]
    none = json.loads(read(client, runs["entrepreneurs_off"], FILE))["by_year"]
    for share_of_users, rows_ in ((0.5, default), (ENTERED, entered), (0.0, none)):
        for row in rows_.values():
            # half of all the users, found and added, from the shop-like places alone
            assert row["half"] == math.floor(share_of_users * row["target"] + 0.5)
            assert row["entrepreneurs"] == min(row["half"], row["shop_like"]), share_of_users
    assert any(row["entrepreneurs"] > 0 for row in default.values())
    for year, row in default.items():
        # the same total at every share, the entrepreneurs taking the shop-like places
        for other in (entered[year], none[year]):
            assert other["users"] == row["users"]
            assert other["candidates"] + other["entrepreneurs"] == (
                row["candidates"] + row["entrepreneurs"]
            )


def test_entrepreneurs_take_only_shop_like_places_and_machines_keep_theirs(
    client: TestClient, runs: dict[str, str]
) -> None:
    from gisele.core.block4.population import SHOP_LIKE

    none = json.loads(read(client, runs["entrepreneurs_off"], FILE))
    for name in ("on", "entrepreneurs"):
        rec = json.loads(read(client, runs[name], FILE))
        # the same places at every share: the entrepreneurs never cut the order short
        assert [r["id"] for r in rec["placements"]] == [r["id"] for r in none["placements"]]
        for place, without in zip(rec["placements"], none["placements"], strict=True):
            assert not set(place["years"]) & set(place["entrepreneur_years"])
            assert sorted(place["years"] + place["entrepreneur_years"]) == without["years"]
            if place["activity_id"] not in SHOP_LIKE:
                assert place["entrepreneur_years"] == []
                assert place["years"] == without["years"]
        assert any(r["activity_id"] not in SHOP_LIKE and r["years"] for r in rec["placements"])
        for row in rec["by_year"].values():
            homes = set(row["entrepreneur_ids"])
            assert len(homes) == row["entrepreneurs"]
            acts = {r["id"]: r["activity_id"] for r in rec["placements"]}
            assert {acts[uid] for uid in homes} <= SHOP_LIKE
            assert not homes & set(row["active_ids"])


def test_the_cap_at_the_shop_like_places_shows_on_the_values(
    client: TestClient, runs: dict[str, str]
) -> None:
    from gisele.core.block4.population import cap_note

    rid = runs["entrepreneurs"]
    rec = json.loads(read(client, rid, FILE))
    capped = {y: r for y, r in rec["by_year"].items() if r["entrepreneurs"] < r["half"]}
    assert capped and all(r["entrepreneurs"] == r["shop_like"] for r in capped.values())
    note = rec["entrepreneurs_cap"]
    assert note == cap_note(rec["by_year"]) and note.startswith("Capped at the shop-like places: ")
    for r in capped.values():
        assert f"{r['entrepreneurs']} of the half ({r['half']})" in note
    params = block(client, rid, "block4")["parameters"]
    for key in ("household_entrepreneurs", "household_entrepreneur_share"):
        assert params[key]["note"].endswith(note), key
    rows = client.get(f"/api/runs/{rid}/assumptions").json()["rows"]
    for key in ("block4.household_entrepreneurs", "block4.household_entrepreneur_share"):
        assert note in next(r for r in rows if r["key"] == key)["note"], key
    # no entrepreneurs, no cap
    off = json.loads(read(client, runs["entrepreneurs_off"], FILE))
    assert off["entrepreneurs_cap"] == ""


def test_counts_follow_block_3s_yearly_households_and_year_5_meets_the_target(
    client: TestClient, without_growth: dict[str, str]
) -> None:
    # growth off (GROWTH_OFF above): with growth, the plan keeps today's households on purpose
    # while block 3's households grow, so the rule this test checks is replaced by the scaling
    rec = json.loads(read(client, without_growth["on"], FILE))
    b3 = block(client, without_growth["on"], "block3")["bundles"][rec["bundle"]]["by_year"]
    first = float(b3[0]["households"])
    assert rec["target_year"] == 5
    for row in b3:
        expected = rec["households"] * float(row["households"]) / first
        assert rec["households_by_year"][str(row["year"])] == pytest.approx(expected)
    h5 = rec["households_by_year"]["5"]
    year5 = rec["by_year"]["5"]
    assert year5["target"] == max(math.floor(h5 * rec["rate"] / 100 + 0.5), year5["found"])
    for year, row in rec["by_year"].items():
        if int(year) >= 5:
            h = rec["households_by_year"][year]
            assert row["target"] == max(math.floor(h * rec["rate"] / 100 + 0.5), row["found"])


def test_first_open_reads_stored_evidence(
    client: TestClient, runs: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api import productive_v2, score_surface

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("opening a population run must read its stored productive evidence")

    monkeypatch.setattr(productive_v2, "compute", forbidden)
    monkeypatch.setattr(score_surface, "compute", forbidden)
    rid = runs["on"]
    before = read(client, rid, "output.json")
    response = client.get(f"/api/runs/{rid}/productive")
    assert response.status_code == 200 and response.json()["status"] == "ready"
    assert response.json()["v2"] == json.loads(read(client, rid, PREVIEW))
    assert response.json()["surface"] == json.loads(read(client, rid, SURFACE))
    assert client.get(f"/api/runs/{runs['off']}/productive").json()["status"] == "unavailable"
    assert client.get("/api/runs/missing/productive").status_code == 404
    response = client.post(f"/api/runs/{rid}/productive_v2", json={})
    assert response.status_code == 200
    assert response.json() == json.loads(read(client, rid, PREVIEW))
    response = client.post(f"/api/runs/{rid}/productive_surface", json={"activities": ["shop"]})
    assert response.status_code == 200 and set(response.json()["activities"]) == {"shop"}
    assert read(client, rid, "output.json") == before


def test_dropped_placements_stay_dropped_without_replacement(
    client: TestClient, runs: dict[str, str]
) -> None:
    state = restored_state(client, runs["on"])
    before = json.loads(read(client, runs["on"], FILE))
    drop = before["placements"][0]["id"]
    rid = run(
        client,
        state.card.site_id,
        {
            "mode": "fixed_offer",
            "supply_engine": "preview_only",
            "assumptions": {SWITCH: True, "block4.productive_dropped_placements": [drop]},
        },
    )
    after = json.loads(read(client, rid, FILE))
    dropped = after["placements"][0]
    assert not dropped["kept"] and dropped["years"] == dropped["entrepreneur_years"] == []
    # the years it was among the added places, a business or a home with a shop: the first place is
    # a shop, so at the half share it is a household entrepreneur's
    first = before["placements"][0]
    present = {str(y) for y in first["years"] + first["entrepreneur_years"]}
    assert present
    for y in before["by_year"]:
        gone = int(y in present)
        was, now = before["by_year"][y], after["by_year"][y]
        assert now["users"] == was["users"] - gone
        assert now["unplaced"] == was["unplaced"] + gone
        assert drop not in now["active_ids"] and drop not in now["entrepreneur_ids"]
        # the entrepreneurs still come from the kept shop-like places, up to the half
        assert now["entrepreneurs"] == min(now["half"], now["shop_like"])
    assert read(client, rid, SURFACE) == read(client, runs["on"], SURFACE)


def test_saved_reads_follow_the_income_feedback_demand_pass(
    client: TestClient, runs: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rid = runs["income"]
    orch = client.app.state.services()[0]
    record = json.loads(orch.read(rid, "block4_income", FILE))
    b4 = block(client, rid, "block4_income")
    cases = json.loads(orch.read(rid, "block4_income", "business_cases.json"))
    table = pq.read_table(io.BytesIO(orch.read(rid, "block4_income", "load_8760.parquet")))
    years, energy = table["year"].to_numpy(), table["productive_kw"].to_numpy()
    # Block 4's yearly users are the record's times the year's household index, v2's machines apart
    # (GROWTH_RULE)
    index = record["growth"]["by_year"]
    for row in b4["by_year"]:
        year = str(row["year"])
        counts = record["by_year"][year]
        machines = counts["machines"]
        users = (counts["users"] - machines) * index[year] + machines
        assert users == pytest.approx(row["users"]["p50"], abs=1e-9)
        assert sum(counts["kwh_by_class"].values()) == pytest.approx(row["kwh"]["p50"])
        assert sum(r["kwh"] for r in cases["kwh_by_activity"][year]) == pytest.approx(
            float(energy[years == row["year"]].sum()), rel=1e-6
        )

    original = orch.read
    reads: list[tuple[str, ...]] = []

    def traced(run_id: str, *parts: str) -> bytes:
        reads.append(parts)
        return bytes(original(run_id, *parts))

    monkeypatch.setattr(orch, "read", traced)
    saved = client.get(f"/api/runs/{rid}/productive").json()
    assert saved["status"] == "ready" and saved["by_year"] == record["by_year"]
    assert client.post(f"/api/runs/{rid}/productive_v2", json={}).json() == saved["v2"]
    assert client.post(f"/api/runs/{rid}/productive_surface", json={}).json() == saved["surface"]
    for name in (FILE, PREVIEW, SURFACE, "output.json"):
        assert ("block4_income", name) in reads
        assert ("block4", name) not in reads


@pytest.mark.parametrize("name", ["on", "entrepreneurs"])
def test_network_reads_design_year_and_final_year_businesses(
    client: TestClient, runs: dict[str, str], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from gisele.api import network_run

    state = restored_state(client, runs[name])
    ids = runner.twin_table(state).column("id").astype(str)
    record = json.loads(read(client, runs[name], FILE))
    horizons = []
    for year in (1, 3, 5):
        monkeypatch.setattr(network_run, "design_year_load", lambda s, y=year: (y, np.zeros(8760)))
        customers, info = network_run.customers(state, ids, horizon=True)
        row = record["by_year"][str(year)]
        assert (
            info["sets"]["productive_users"] == row["found"] + row["candidates"] + row["machines"]
        )
        horizons.append(customers.horizon_kw)
    for horizon in horizons[1:]:
        assert horizons[0] == pytest.approx(horizon)


def test_entered_rate_rekeys_counts_and_default_is_shown_in_assumptions(
    client: TestClient, runs: dict[str, str]
) -> None:
    state = restored_state(client, runs["on"])
    rid = run(
        client,
        state.card.site_id,
        {
            "mode": "fixed_offer",
            "supply_engine": "preview_only",
            "assumptions": {
                SWITCH: True,
                "block4.productive_users_per_100_households": {"low": 5, "central": 10, "high": 15},
            },
        },
    )
    record = json.loads(read(client, rid, FILE))
    assert record["rate"] == 10 and record["tag"] == "user"
    assert record["reference_rates"] == {"low": 5, "central": 8, "high": 15}
    # 41 from the population at the entered rate, and v2's 4 machines beside them, which the rate
    # does not move
    assert record["by_year"]["5"]["users"] == 41 + 4 == 41 + record["machines"]["count"]
    rows = client.get(f"/api/runs/{rid}/assumptions").json()
    row = next(r for r in rows["rows"] if r["key"] == "block4.household_entrepreneurs")
    assert row["value"] is True and row["default"] is True


def test_legacy_first_open_returns_pending_then_ready(
    client: TestClient, runs: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api import productive_preview_jobs, productive_v2

    release, started = Event(), Event()
    calls = []

    def cold(*args: Any, **kwargs: Any) -> dict:
        calls.append(1)
        started.set()
        assert release.wait(5)
        return {"existing": [], "candidates": []}

    monkeypatch.setattr(productive_v2, "compute", cold)
    rid = runs["off"]
    before = read(client, rid, "output.json")
    url = f"/api/runs/{rid}/productive_v2?async=true"
    try:
        response = client.post(url, json={})
        assert response.status_code == 202 and response.json()["status"] == "computing"
        assert started.wait(2)
        assert client.post(url, json={}).status_code == 202
        assert calls == [1]
        # the job's state is in the run's store, beside its steps
        orch = client.app.state.services()[0]
        assert orch.runs.list(f"runs/{rid}/{productive_preview_jobs.FOLDER}/")
        job = next(f for at, f in productive_preview_jobs._RUNNING.items() if f"/{rid}/" in at)
    finally:
        release.set()
    job.result(timeout=5)
    response = client.post(url, json={})
    assert response.status_code == 200 and response.json()["existing"] == []
    assert read(client, rid, "output.json") == before
