"""The Demand fixes, on the synthetic site.

1. Instalments carry the fee and the household's wiring: the household pays the upfront share at
connection and the rest in equal months; the operator fronts the rest (the financing gap) and
carries it at block 9's rate. With 0 months, the default, nothing changes. 2. The
household-entrepreneur rule (block 4's lever 2) is a switch, off by default: on, block 4's new
micro-businesses come back on top of the businesses found.

The defaults reproduce today's numbers exactly, every figure to the cent:
`golden/demand_defaults.json` holds them, written with GISELE_WRITE_GOLDEN=1. First from the
default's code (a3c8bba) before this change, then re-baselined after block 4's fix that ranks the
found businesses' median draw on their own kWh (f361b0b): a switch that is off must move no number,
and lever 2's shares must not reach the defaults, which this golden proves. Then once more after
block 9's cost-reflective tariff became a bisection to a fixed width, which moved the subsidies by
cents. Block 6 serving block 3's 10% safety margin is a switch off by default, so the defaults, and
this golden, are as they were before it.

On any other machine (CI's runners, a laptop) the two solved subsidies may differ by at most
half a cent per connection, and nothing else may differ at all."""

from __future__ import annotations

import json
import os
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import step_versions as sv
from tests.fixtures.golden import GOLDEN, LENSES, as_text, client_on, figures, new_site
from tests.fixtures.golden import block as _block
from tests.fixtures.golden import run as _run


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return client_on(tmp_path_factory.mktemp("demand_data"), tmp_path_factory.mktemp("demand_home"))


@pytest.fixture(scope="module")
def site(client: TestClient) -> str:
    return new_site(client)


def _annual(client: TestClient, run_id: str, lens: str) -> dict[str, list[float]]:
    """Block 9's annual table for the lens, the columns the Business page charts."""
    r = client.get(f"/api/runs/{run_id}/blocks/block9@{lens}/table/annual")
    assert r.status_code == 200, r.text
    out: dict[str, list[float]] = r.json()["data"]
    return out


# the subsidies the cost-reflective tariff's solve sets, and how far another machine may put them:
# half a cent per connection. Both are reported to the cent, so the subsidy in all is held to half a
# cent times the connections it is divided by, plus the cent the two sides' rounding can add, and
# the figure per connection to the one cent two values half a cent apart can print apart
SOLVED_PER_CONNECTION = "subsidy_pv_per_connection_usd"
SOLVED_TOTAL = "subsidy_pv_usd"
OTHER_MACHINE_USD_PER_CONNECTION = 0.005
CENT = 0.01
ON_THE_IMAGE = os.environ.get("GISELE_GOLDEN_IMAGE") == "1"


def _close(name: str, got: Any, want: Any, connections: Any) -> bool:
    if (
        ON_THE_IMAGE
        or got is None
        or want is None
        or name not in (SOLVED_PER_CONNECTION, SOLVED_TOTAL)
    ):
        return bool(got == want)
    if name == SOLVED_PER_CONNECTION:
        return abs(float(got) - float(want)) <= CENT + 1e-9
    n = float(connections or 0.0)
    return abs(float(got) - float(want)) <= OTHER_MACHINE_USD_PER_CONNECTION * n + CENT + 1e-9


def test_the_defaults_reproduce_todays_numbers_exactly(client: TestClient, site: str) -> None:
    got = figures(client, _run(client, site, {}))
    if os.environ.get("GISELE_WRITE_GOLDEN"):
        GOLDEN.write_text(as_text(got))
    want = json.loads(GOLDEN.read_text())
    assert got.keys() == want.keys()
    for key, value in want.items():
        if not isinstance(value, dict):
            assert got[key] == value, key
            continue
        assert got[key].keys() == value.keys(), key
        for name, v in value.items():
            n = value.get("connections_year5")
            assert _close(name, got[key][name], v, n), f"{key}.{name}: {got[key][name]} != {v}"


def test_rate_scenarios_off_is_exact_and_on_reruns_only_block9_finance(
    client: TestClient, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse the headline's design, never re-enter the plant sizing chain; the offer's design is
    rescored beside it and reproduces block 9's own offer figures."""
    from gisele.core.block9 import cashflow as cf
    from gisele.core.block9.rate_scenarios import BASIS_FILE, OFFER_FILE, read_basis
    from gisele.data import layout

    baseline = _run(client, site, {})
    before = figures(client, baseline)
    off_edits = {"ws10.rate_scenarios_enabled": False}
    off = _run(client, site, {"assumptions": off_edits})
    assert as_text(figures(client, off)) == as_text(before)
    # The stored golden remains the reference, including the machine-specific solve
    # allowance enforced by the existing golden test above. Off itself is byte-exact.
    golden = json.loads(GOLDEN.read_text())
    for key, value in golden.items():
        if not isinstance(value, dict):
            assert before[key] == value
        else:
            for name, v in value.items():
                assert _close(name, before[key][name], v, value.get("connections_year5"))
    for lens in LENSES:
        for name in ("block9", "affordability"):
            assert _block(client, baseline, f"{name}@{lens}") == _block(
                client, off, f"{name}@{lens}"
            )
        assert _annual(client, baseline, lens) == _annual(client, off, lens)
        # the served answer names the step's two versions first; the stored output is the switch's
        # off record alone
        rates = _block(client, off, f"block9_rates@{lens}")
        assert rates.pop(sv.STEP).startswith("block9_rates/")
        assert rates.pop(sv.FORMAT) is None  # the step prints no format version
        assert rates == {"status": "off"}

    orch = client.app.state.services()[0]
    computed: list[str] = []
    for spec in orch.specs.values():
        original = spec.run

        def record(state: Any, run: Any = original, name: str = spec.name) -> Any:
            computed.append(name)
            return run(state)

        monkeypatch.setattr(spec, "run", record)
    on_edits = {"ws10.rate_scenarios_enabled": True}
    on = _run(client, site, {"assumptions": on_edits})
    assert computed == ["block9_rates", "block9_rates"]
    assert as_text(figures(client, on)) == as_text(before)
    # the four rates; a country rate the user enters would add a row
    ids = ["planner", "flat", "investor", "stress"]
    for lens in LENSES:
        scenarios = _block(client, on, f"block9_rates@{lens}")
        assert [r["id"] for r in scenarios["rows"]] == ids
        assert [r["id"] for r in scenarios["offer"]["rows"]] == ids
        aff = _block(client, on, f"affordability@{lens}")
        headline = aff["at_affordable"]
        assert round(scenarios["tariff_usd_kwh"], 5) == headline["tariff_usd_kwh"]
        assert round(scenarios["offer"]["tariff_usd_kwh"], 5) == aff["at_offer"]["tariff_usd_kwh"]
        for name, point in ((BASIS_FILE, headline), (OFFER_FILE, aff["at_offer"])):
            basis = orch.runs.get_bytes(layout.run_file(on, f"affordability@{lens}", name))
            tariff, demand, case = read_basis(basis)
            solved = cf.solve_tariff(tariff, demand, case)
            sub = cf.subsidy(tariff, demand, case, solved["tariff_usd_kwh"])
            assert round(sub["pv_per_connection_usd"], 2) == point["subsidy_pv_per_connection_usd"]
        # at the lens's own rates the offer's design gives block 9's headline project NPV
        b9 = _block(client, on, f"block9@{lens}")["metrics"]["headline"]
        npv = cf.evaluate(tariff, demand, case)[1].npv_lens_usd
        assert round(npv, 2) == b9["npv_lens_usd"]


def test_the_cost_covering_design_is_stored_where_price_and_uptake_meet(
    client: TestClient, site: str
) -> None:
    """affordability/27: where the loop meets, the step stores the design at the point it reports
    beside the affordable one, and that design gives back the point's tariff and the grant per
    connection as stored; where they never meet, it stores none. Every other file and the output
    keep their bytes (the golden above)."""
    from gisele.api.affordability import COST_COVERING_FILE
    from gisele.core.block9 import cashflow as cf
    from gisele.core.block9.rate_scenarios import BASIS_FILE, read_basis
    from gisele.data import layout

    run_id = _run(client, site, {})
    orch = client.app.state.services()[0]
    for lens in LENSES:
        aff = _block(client, run_id, f"affordability@{lens}")
        step = f"affordability@{lens}"
        names = {k.rsplit("/", 1)[-1] for k in orch.runs.list(layout.run_file(run_id, step, ""))}
        assert BASIS_FILE in names
        if aff["status"] != "fixed_point":
            assert COST_COVERING_FILE not in names, lens
            continue
        fixed = aff["fixed_point"]
        tariff, demand, case = read_basis(
            orch.runs.get_bytes(layout.run_file(run_id, step, COST_COVERING_FILE))
        )
        # the point prints its tariff to five places, rounded from the pass's own figure
        assert abs(tariff.household - fixed["tariff_usd_kwh"]) <= 1.1e-5, lens
        grant = cf.gap_split(tariff, demand, case).grant_per_connection_usd
        if fixed.get("grant_per_connection_usd") is None:
            assert grant is None, lens
        else:
            assert grant is not None and abs(grant - fixed["grant_per_connection_usd"]) <= 0.011


def test_twelve_instalment_months_carry_the_fee_and_wiring_through_the_run(
    client: TestClient, site: str
) -> None:
    """The connection payment through a run: block 3's offer says what the household pays at
    connection and each month, which adds up to the fee and its wiring, and block 9's annual table
    carries the gap the operator fronts, the cost of carrying it at the lens's rate and the
    defaults, inside EBITDA."""
    offer = {"tariff_usd_per_kwh": 0.2, "connection_fee_usd": 10.0, "instalment_months": 12}
    run_id = _run(client, site, {"offer": offer})
    o = _block(client, run_id, "block3")["offer"]
    price = o["connection_fee_usd"]["value"] + o["wiring_household_usd"]["value"]
    assert o["upfront_share"]["value"] == pytest.approx(0.2)
    paid = o["upfront_usd"]["value"] + 12 * o["monthly_payment_usd"]["value"]
    assert paid == pytest.approx(price, abs=0.06)  # each payment rounded to the cent
    for lens in LENSES:
        annual = _annual(client, run_id, lens)
        gap = sum(annual["instalment_gap_real_usd"])
        financing = sum(annual["instalment_financing_real_usd"])
        defaults = sum(annual["instalment_defaults_real_usd"])
        assert gap > 0 and financing > 0 and defaults > 0
        assert financing + defaults < gap
    # without instalments the household pays at connection and nothing is fronted
    plain = _run(client, site, {"offer": {**offer, "instalment_months": 0}})
    o0 = _block(client, plain, "block3")["offer"]
    assert o0["upfront_share"]["value"] == 1.0 and o0["monthly_payment_usd"]["value"] == 0.0
    assert o0["upfront_usd"]["value"] == pytest.approx(price, abs=0.01)
    annual0 = _annual(client, plain, "investor")
    assert not any(annual0["instalment_gap_real_usd"])


# ------------------------------------------------- 2. the household-entrepreneur switch

ENT = "block4.household_entrepreneurs"
# lever 2's tests read the preset list: the population plan off
POP = "block4.population_productive"
SHARE = "block4.lever2_share"


def _p50s(b4: dict[str, Any], key: str) -> list[float]:
    return [float(y[key]["p50"]) for y in b4["by_year"]]


def test_the_entrepreneur_switch_is_off_by_default(client: TestClient, site: str) -> None:
    """Off, its own default, with the population plan off: the run sizes the businesses found and
    v2's candidates only, as before the switch, and block 4 says the rule is off."""
    from gisele.core.block4.population import SWITCH as POPULATION

    b4 = _block(client, _run(client, site, {"assumptions": {POPULATION: False}}), "block4")
    assert b4["parameters"]["household_entrepreneurs"]["value"] is False
    assert b4["parameters"]["household_entrepreneurs"]["tag"] == "default"
    assert set(_p50s(b4, "new_entrepreneurs")) == {0.0}
    assert "new_entrepreneurs" not in b4["users_by_type"]
    default = _block(client, _run(client, site, {}), "block4")
    assert default["parameters"]["household_entrepreneurs"]["value"] is True
    assert default["parameters"]["population_productive"]["value"] is True


def test_on_alone_counts_no_new_business_the_named_default(client: TestClient, site: str) -> None:
    """No preset share. The switch on, with no share entered, runs the named default scenario, "No
    additional businesses": 0% of connected households, tagged default, so the run's users and load
    are those of the switch off."""
    from gisele.core.block4 import productive as prod

    off = _block(client, _run(client, site, {"assumptions": {POP: False}}), "block4")
    on = _block(client, _run(client, site, {"assumptions": {POP: False, ENT: True}}), "block4")
    share = on["parameters"]["central.lever2_share"]
    assert share["value"] == 0.0 and share["tag"] == "default"
    assert share["note"].startswith(prod.LEVER2_SCENARIO)
    assert prod.LEVER2_NOTE not in share["note"]
    assert set(_p50s(on, "new_entrepreneurs")) == {0.0}
    assert _p50s(on, "users") == _p50s(off, "users")
    assert on["kwh_year"] == off["kwh_year"]


def test_on_the_new_micro_businesses_come_back_on_top(client: TestClient, site: str) -> None:
    """On, with a share the user enters: block 4's lever 2, by year, on top of the businesses
    the run sizes; the same new micro-businesses block 4 counts on its own (v2 off) at that
    share, with their load, as households already connected. The share is the user's, and
    carries the note that no study at rural mini-grid sites supports a positive one."""
    from gisele.core.block4 import productive as prod

    off = _block(client, _run(client, site, {"assumptions": {POP: False}}), "block4")
    on_id = _run(client, site, {"assumptions": {POP: False, ENT: True, SHARE: 0.05}})
    on = _block(client, on_id, "block4")
    own = _block(
        client, _run(client, site, {"productive_v2": "off", "assumptions": {SHARE: 0.05}}), "block4"
    )
    assert on["parameters"]["household_entrepreneurs"]["value"] is True
    assert on["parameters"]["household_entrepreneurs"]["tag"] == "user"
    share = on["parameters"]["central.lever2_share"]
    assert share["value"] == 0.05 and share["tag"] == "user"
    assert share["note"].endswith(prod.LEVER2_NOTE)
    ent = _p50s(on, "new_entrepreneurs")
    assert ent == _p50s(own, "new_entrepreneurs")
    assert all(x > 0 for x in ent)
    # each band is stored rounded, so the sum holds to the rounding
    assert [u - e for u, e in zip(_p50s(on, "users"), ent, strict=True)] == pytest.approx(
        _p50s(off, "users"), abs=1e-6
    )
    assert on["loads"] == off["loads"]
    assert on["users_by_type"]["new_entrepreneurs"] == own["users_by_type"]["new_entrepreneurs"]
    assert all(a > b for a, b in zip(_p50s(on, "kwh"), _p50s(off, "kwh"), strict=True))
    assert on["kwh_year"]["value"] > off["kwh_year"]["value"]
    # their hourly day reaches the 8760 the supply is sized on
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    import io

    import pyarrow.parquet as pq

    def productive_kw(rid: str) -> float:
        t = pq.read_table(io.BytesIO(orch.read(rid, "block4", "load_8760.parquet")))
        return float(sum(t.column("productive_kw").to_pylist()))

    assert productive_kw(on_id) > productive_kw(_run(client, site, {"assumptions": {POP: False}}))
    # block 4 on its own counts no new business at the default share either
    own0 = _block(client, _run(client, site, {"productive_v2": "off"}), "block4")
    assert set(_p50s(own0, "new_entrepreneurs")) == {0.0}


def test_the_switch_adds_to_found_only_and_not_to_none(client: TestClient, site: str) -> None:
    found = _block(client, _run(client, site, {"productive_v2": "found_only"}), "block4")
    both = _block(
        client,
        _run(
            client,
            site,
            {"productive_v2": "found_only", "assumptions": {ENT: True, SHARE: 0.05}},
        ),
        "block4",
    )
    ent = _p50s(both, "new_entrepreneurs")
    assert all(x > 0 for x in ent)
    assert [u - e for u, e in zip(_p50s(both, "users"), ent, strict=True)] == pytest.approx(
        _p50s(found, "users"), abs=1e-6
    )
    none = _block(
        client,
        _run(client, site, {"productive_v2": "none", "assumptions": {ENT: True, SHARE: 0.05}}),
        "block4",
    )
    assert none["loads"] == [] and set(_p50s(none, "users")) == {0.0}
    assert set(_p50s(none, "new_entrepreneurs")) == {0.0}


@pytest.mark.parametrize(("bundle", "realised"), [("low", 0), ("high", 2)])
def test_block4_runs_on_a_run_of_one_bundle_alone(
    client: TestClient, site: str, bundle: str, realised: int
) -> None:
    run_id = _run(client, site, {"bundles": [bundle]})
    b4 = _block(client, run_id, "block4")
    assert b4["scenario"] == bundle
    assert b4["parameters"][f"{bundle}.candidates_realised"]["value"] == realised
    assert b4["parameters"][f"{bundle}.lever2_share"]["value"] == 0.0
    assert "central.lever2_share" not in b4["parameters"]
    assert set(_block(client, run_id, "block3")["bundles"]) == {bundle}


def test_block4_is_central_and_block6_serves_the_margin_only_with_its_switch_on(
    client: TestClient, site: str
) -> None:
    """Off, a default run, both lenses serve the meters' load and block 7's losses, the margin's
    line reads 0 and the parameters carry the switch off, tagged default. On, block 6 serves block
    3's 10% on top of the meters' load, on its own line, on both lenses."""
    run_id = _run(client, site, {})
    b4 = _block(client, run_id, "block4")
    assert b4["scenario"] == "central" and "central.lever2_share" in b4["parameters"]
    for lens in LENSES:
        b6 = _block(client, run_id, f"block6@{lens}")
        e = b6["energy_kwh"]
        assert e["safety_margin"]["value"] == 0.0
        assert "safety_margin" not in b6["parameters"]
        switch = b6["parameters"]["serve_safety_margin"]
        assert switch["value"] is False and switch["tag"] == "default"
        assert "safety margin" not in e["load"]["note"]
    on_id = _run(client, site, {"assumptions": {"block6.serve_safety_margin": True}})
    for lens in LENSES:
        b6 = _block(client, on_id, f"block6@{lens}")
        e = b6["energy_kwh"]
        assert e["safety_margin"]["value"] == pytest.approx(
            0.1 * e["load_at_meters"]["value"], rel=1e-3
        )
        assert b6["parameters"]["safety_margin"]["value"] == 0.1
        assert b6["parameters"]["serve_safety_margin"]["tag"] == "user"
        assert "safety margin" in e["load"]["note"]


# ------------------------------------------------- 3. the power floor


def test_block3s_profile_file_carries_the_households_part_beside_the_totals() -> None:
    """Block 3's hourly file keeps the P10, P50 and P90 site totals and, beside them, the P50 year's
    households' part alone, which block 6's power floor lifts by block 3's coincidence factor: the
    P50 total less it is the public buildings' year."""
    from types import SimpleNamespace

    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    from gisele.api.runner import _profile_8760

    hours = np.arange(8760)
    res = 1.0 + (hours % 24 == 19)
    public = np.full(8760, 0.25)
    result = SimpleNamespace(
        bundles={"central": None},
        series={
            "central": {
                "p10": 0.5 * res,
                "p50": res,
                "p90": 2.0 * res,
                "public": public,
                "factor": np.array([0.6, 1.0]),
            }
        },
    )
    t = pq.read_table(pa.BufferReader(_profile_8760(result)))
    assert t.column_names == [
        "bundle",
        "year",
        "hour",
        "p50_kw",
        "p10_kw",
        "p90_kw",
        "p50_residential_kw",
    ]
    year = t["year"].to_numpy()
    total = t["p50_kw"].to_numpy().astype(np.float64)
    part = t["p50_residential_kw"].to_numpy().astype(np.float64)
    for y, f in ((1, 0.6), (2, 1.0)):
        assert part[year == y] == pytest.approx(res * f, rel=1e-6)
        assert total[year == y] - part[year == y] == pytest.approx(public, abs=1e-6)


def night_set(text: str) -> set[int]:
    """The hours of the day block 6 names as the floor's window (`supply.window_text`):
    "18:00 to 06:00", or each hour named, or every hour."""
    if text.startswith("every hour"):
        return set(range(24))
    if " to " in text:
        start, stop = (int(t[:2]) for t in text.split(" to "))
        return {(start + i) % 24 for i in range((stop - start) % 24 or 24)}
    return {int(t[:2]) for t in text.split(", ")}


def test_block6_carries_block3s_coincidence_in_its_power_floor_on_by_default(
    client: TestClient, site: str
) -> None:
    """On a default run each lens's block 6 reports the power floor with its parts: block 3's
    coincidence factor at the households connected in the design year after the cost cap, the hourly
    peak of what the supply serves, and the floor, which the battery inverter-charger and the
    generators carry. Off in Study options (`block6.power_floor`), the floor is the same and not
    imposed: where it does not bind the sizing is the default run's, and where it binds the sizing
    falls short of it by the shortfall reported."""
    from gisele.core.block3.profiles import coincidence

    run_id = _run(client, site, {})
    off_id = _run(client, site, {"assumptions": {"block6.power_floor": False}})
    b3 = _block(client, run_id, "block3")["bundles"]["central"]
    connected = {int(r["year"]): float(r["connected"]["p50"]) for r in b3["by_year"]}
    for lens in LENSES:
        on6 = _block(client, run_id, f"block6@{lens}")
        off6 = _block(client, off_id, f"block6@{lens}")
        pf, po = on6["power_floor"], off6["power_floor"]
        assert pf["imposed"]["value"] is True and pf["imposed"]["tag"] == "default"
        assert on6["parameters"]["power_floor"]["value"] is True
        hh = float(pf["households"]["value"])
        assert 0 < hh <= connected[int(on6["design_year"])] + 0.05
        # block 3's factor at those households is reported beside the floor; with the coincidence
        # uplift off, the default, the floor's own factor is 1
        b3c = float(pf["block3_coincidence_factor"]["value"])
        lo, hi = coincidence(int(hh) + 1), coincidence(max(int(hh) - 1, 1))
        assert lo - 1e-6 <= b3c <= hi + 1e-6
        assert pf["coincidence_uplift"]["value"] is False
        assert float(pf["coincidence_factor"]["value"]) == 1.0
        assert pf["coincidence_factor"]["tag"] == "default"
        assert pf["coincidence_factor"]["sources"] == ["block 3 (central bundle, P50)"]
        floor, peak = float(pf["floor_kw"]["value"]), float(pf["hourly_peak_kw"]["value"])
        # the floor is the design year's peak over the night hours, those of the day with zero PV
        # all year, and the hourly peak is over every hour: with the coincidence uplift off, the
        # default, the floor is at most the peak, at a night hour
        assert floor <= peak + 1e-3
        assert int(pf["floor_hour"]["value"]) % 24 in night_set(pf["night_hours"]["value"])
        sizes = on6["sizes"]
        firm = sizes["battery_inverter_kw"]["value"] + sizes["genset_kw"]["value"]
        assert firm >= floor - 2e-3 and pf["shortfall_kw"]["value"] == 0.0
        assert pf["firm_kw"]["value"] == pytest.approx(firm, abs=2e-3)
        assert set(pf["by_year"]) == {str(y) for y in range(1, 21)}
        assert pf["by_year"][str(on6["design_year"])] == floor
        # off: the same floor, not imposed
        assert po["imposed"]["value"] is False
        assert off6["parameters"]["power_floor"]["tag"] == "user"
        assert po["floor_kw"] == pf["floor_kw"] and po["households"] == pf["households"]
        off_firm = (
            off6["sizes"]["battery_inverter_kw"]["value"] + off6["sizes"]["genset_kw"]["value"]
        )
        if pf["binds"]["value"]:
            assert po["binds"]["value"] is True
            assert off_firm < floor
            assert po["shortfall_kw"]["value"] == pytest.approx(floor - off_firm, abs=2e-3)
        else:
            assert on6["sizes"] == off6["sizes"] and on6["npc"] == off6["npc"]
            assert po["shortfall_kw"]["value"] == 0.0
