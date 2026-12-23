"""A priced subtotal, an unconfirmed scheme, the D layout and a scheme whose delivered power is not
evaluated stay beside, and the affordability loop's passes hold the run's scheme without choosing
again, rechecking the rule."""

from __future__ import annotations

import pytest

from gisele.core.block6 import hydro_supply as hs
from gisele.core.block6 import supply as s6
from tests.core.test_hydro_sizing import _hydro, _inputs, _scheme, east, num

# the user's access entered as covered, so the default all-pressure-pipe bill is complete
COVERED = {"block6.hydro_access": "covered"}
# and a supplied layout: the run may hold a scheme at the outline on it
HOLDABLE = {
    **COVERED,
    "block6.hydro_layout": "supplied",
    "block6.hydro_penstock_m": 300.0,
    "block6.hydro_canal_m": 0.0,
}


@pytest.fixture(scope="module")
def off() -> s6.SupplyResult:
    return s6.run_supply(_inputs())


@pytest.fixture(scope="module")
def run() -> s6.SupplyResult:
    return s6.run_supply(
        _inputs(
            assumptions=HOLDABLE,
            hydro=_hydro(schemes=(_scheme(distance_m=0.0),), iso3="MOZ"),
        )
    )


def test_a_confirmed_complete_winner_is_the_run_s_sizing(
    off: s6.SupplyResult, run: s6.SupplyResult
) -> None:
    rec = run.hydro
    (c,) = rec["candidates"]
    assert c["complete"] and c["beats_no_hydro"] and c["eligible"]
    assert c["tie_line"]["state"] == "passed" and "provisional" not in c
    assert rec["run_sizing"] == c["reach_id"] == rec["chosen"]
    assert rec["basis"] == hs.RUN and rec["cost_basis"] == hs.COST_BASIS
    assert "run_sizing_note" not in rec and "chosen_provisional" not in rec
    # the verdict's total is the run as held, and the flag reads the plant the run sizes
    assert rec["totals"]["without_unconfirmed_npc_usd"] == pytest.approx(c["npc_usd"], abs=0.01)
    assert rec["licensing"] == hs.licensing_flag("MOZ", s6._plant_kw(run))
    # the run is held at the scheme's rating, the rest sized around it: the candidate's plant
    assert num(run.sizes["hydro_kw"]) == pytest.approx(20.0)
    for k in ("pv_kwp", "battery_kwh_usable", "battery_inverter_kw", "genset_kw"):
        assert num(run.sizes[k]) == pytest.approx(c["sizes"][k], abs=1e-3)
    assert run.sizes != off.sizes
    assert run.code_version == s6.HYDRO_OUTPUT_VERSION == "block6/41"
    # its column is the bill and the tie, so its complete cost is the candidate's to the cent
    complete = num(run.npc["total"]) + num(run.npc["lost_load_penalty"])
    assert complete == pytest.approx(c["npc_usd"], abs=0.02)
    held = rec["run"]
    assert held["column_npc_usd"] == pytest.approx(
        held["bill_npc_usd"] + held["tie_npc_usd"], abs=0.02
    )
    assert num(run.npc["hydro"]) == pytest.approx(held["column_npc_usd"], abs=0.02)
    assert held["bill_npc_usd"] == pytest.approx(c["bill"]["npc_usd"], abs=0.01)
    assert held["tie_npc_usd"] == pytest.approx(c["tie_npc_usd"], abs=0.01)
    # it is the full sizing: its sensitivities and its energy balance carry the scheme
    assert run.sensitivities
    assert num(run.energy_kwh["hydro_available"]) == pytest.approx(20.0 * 8760, rel=1e-6)
    assert num(run.npc["total"]) < num(off.npc["total"])


def test_what_block_8_reads_is_the_bill_line_by_line_and_the_tie(run: s6.SupplyResult) -> None:
    held = run.hydro["run"]
    (c,) = run.hydro["candidates"]
    assert held["reach_id"] == c["reach_id"] and held["basis"] == hs.RUN
    assert held["bill"]["lines"] == c["bill"]["lines"]
    assert not held["bill"]["priced_subtotal"] and held["bill"]["access"] == "covered"
    assert held["bill"]["layout"] == "supplied"
    # the powerhouse at the outline: a tie of nothing, priced at nothing
    assert held["tie_line"]["length_m"] == 0.0 and held["tie_npc_usd"] == 0.0
    assert held["tie_line"]["kind"] in ("LV", "MV")


def test_a_priced_subtotal_stays_beside_and_says_why(off: s6.SupplyResult) -> None:
    # the defaults leave the access unpriced: the bill is a priced subtotal
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(_scheme(),), iso3="MOZ")))
    rec = r.hydro
    (c,) = rec["candidates"]
    assert not c["complete"] and c["beats_no_hydro"] and not c["eligible"]
    # a subtotal is never chosen, held or totalled
    assert rec["chosen"] is None and rec["run_sizing"] is None
    assert rec["run_sizing_note"] == hs.SUBTOTAL_STAYS and rec["basis"] == hs.BESIDE
    assert "run" not in rec and "cost_basis" not in rec
    assert r.sizes == off.sizes and r.npc == off.npc
    # the verdict's total is no hydro's, the subtotal's cheaper figure beside on its row
    t = rec["totals"]
    assert t["without_unconfirmed_npc_usd"] == rec["no_hydro"]["npc_usd"]
    assert t["with_unconfirmed_npc_usd"] == rec["no_hydro"]["npc_usd"]
    assert c["npc_usd"] < t["without_unconfirmed_npc_usd"]
    assert rec["subtotals_beside"]["reach_ids"] == [c["reach_id"]]
    # the flag reads the plant the run sizes, no hydro; the candidate keeps its own
    assert rec["licensing"] == hs.licensing_flag("MOZ", s6._plant_kw(r))
    assert c["licensing"] is not None


def test_the_d_layout_stays_beside_the_run(off: s6.SupplyResult) -> None:
    # Reach and flow confirmed, access covered, the bill complete, but the layout is the D
    # all-pressure-pipe proxy: an eligible comparison, never the run
    r = s6.run_supply(
        _inputs(
            assumptions=COVERED,
            hydro=_hydro(schemes=(_scheme(distance_m=0.0),), iso3="MOZ"),
        )
    )
    rec = r.hydro
    (c,) = rec["candidates"]
    assert c["eligible"] and rec["chosen"] == c["reach_id"]
    assert rec["run_sizing"] is None and rec["run_sizing_note"] == hs.LAYOUT_STAYS
    assert rec["totals"]["without_unconfirmed_npc_usd"] == rec["no_hydro"]["npc_usd"]
    assert r.sizes == off.sizes and "hydro_kw" not in r.sizes


def test_a_scheme_away_from_the_power_house_sizes_the_run_on_what_arrives(
    off: s6.SupplyResult, run: s6.SupplyResult
) -> None:
    # E7: 400 m from the mini-grid power house, the tie is rated, its losses and transfer limit
    # evaluated, and the scheme sizes the run on the power that arrives, no longer a provisional
    # comparison beside it
    r = s6.run_supply(
        _inputs(
            assumptions=HOLDABLE,
            hydro=_hydro(schemes=(_scheme(powerhouse=east(400.0)),), iso3="MOZ"),
        )
    )
    rec = r.hydro
    (c,) = rec["candidates"]
    assert c["eligible"] and rec["run_sizing"] == c["reach_id"] == rec["chosen"]
    assert "run_sizing_note" not in rec and "chosen_provisional" not in rec
    tie = c["tie_line"]
    assert tie["state"] == "passed" and tie["kind"] == "LV"
    assert tie["length_m"] == pytest.approx(400.0, abs=0.1)
    d = tie["delivery"]
    assert d["send_limit_kw"] >= 20.0 and d["lost_kwh_year"] > 0
    # the plant sees what arrives: less than the same scheme on the bus, and costs more
    assert num(r.energy_kwh["hydro_available"]) == pytest.approx(d["received_kwh_year"], rel=1e-6)
    assert num(r.energy_kwh["hydro_available"]) < num(run.energy_kwh["hydro_available"])
    assert c["npc_usd"] > run.hydro["candidates"][0]["npc_usd"]
    assert num(r.sizes["hydro_kw"]) == pytest.approx(20.0)
    assert r.sizes != off.sizes


def test_a_failed_held_solve_sizes_no_hydro_and_the_totals_and_flag_follow(
    off: s6.SupplyResult, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = s6.run_supply

    def failing(inp: s6.SupplyInputs) -> s6.SupplyResult:
        out = real(inp)
        if inp.hydro_column is not None and not inp.lite:
            return out.model_copy(update={"status": "infeasible"})
        return out

    monkeypatch.setattr(s6, "run_supply", failing)
    r = real(
        _inputs(
            assumptions=HOLDABLE,
            hydro=_hydro(schemes=(_scheme(distance_m=0.0),), iso3="MOZ"),
        )
    )
    rec = r.hydro
    assert rec["run_sizing"] is None and "did not solve: infeasible" in rec["run_sizing_note"]
    assert rec["basis"] == hs.BESIDE and "run" not in rec and "cost_basis" not in rec
    assert "hydro_kw" not in r.sizes and r.sizes == off.sizes
    t = rec["totals"]
    assert t["without_unconfirmed_npc_usd"] == rec["no_hydro"]["npc_usd"]
    assert t["with_unconfirmed_npc_usd"] == rec["no_hydro"]["npc_usd"]
    assert rec["licensing"] == hs.licensing_flag("MOZ", s6._plant_kw(r))


def test_an_unconfirmed_scheme_never_sizes_the_run(off: s6.SupplyResult) -> None:
    r = s6.run_supply(
        _inputs(
            assumptions=COVERED,
            hydro=_hydro(schemes=(_scheme(confirmed=False),), iso3="MOZ"),
        )
    )
    rec = r.hydro
    assert rec["run_sizing"] is None and "run_sizing_note" not in rec
    assert r.sizes == off.sizes and "hydro_kw" not in r.sizes


def test_a_scheme_that_loses_to_no_hydro_leaves_the_run_alone(off: s6.SupplyResult) -> None:
    # a 5 kW scheme on a 2 km tie, priced at eight times the provisional curve: it costs
    # more than it saves. At the curve's own price it wins (B1 made the scheme cheaper than
    # the component bill priced it), so the price is raised here to test the rule, not it
    a = float(hs.PARAMS["hydro_curve_a"].value)
    r = s6.run_supply(
        _inputs(
            assumptions={**COVERED, "block6.hydro_curve_a": 8.0 * a},
            hydro=_hydro(
                schemes=(
                    _scheme(
                        rating_kw=5.0,
                        design_flow_m3s=5.0 / (9.81 * 40.0 * 0.54),
                        available_kw=(5.0,) * 365,
                        available_kw_looser=(5.0,) * 365,
                        powerhouse=east(2000.0),
                    ),
                ),
                iso3="MOZ",
            ),
        )
    )
    (c,) = r.hydro["candidates"]
    assert c["complete"] and not c["beats_no_hydro"]
    assert r.hydro["run_sizing"] is None and "run_sizing_note" not in r.hydro
    assert r.sizes == off.sizes


def test_the_passes_hold_the_run_s_scheme_without_choosing_again(run: s6.SupplyResult) -> None:
    held = s6.run_supply(
        _inputs(
            assumptions=HOLDABLE,
            lite=True,
            hydro=_hydro(schemes=(_scheme(distance_m=0.0),), iso3="MOZ", held=11300001),
        )
    )
    assert held.hydro["status"] == "held" and held.hydro["basis"] == hs.HELD
    assert held.hydro["run"]["bill"]["lines"] == run.hydro["run"]["bill"]["lines"]
    assert "candidates" not in held.hydro
    # on the same inputs the pass's plant is the run's
    for k in ("hydro_kw", "pv_kwp", "battery_kwh_usable", "genset_kw"):
        assert num(held.sizes[k]) == pytest.approx(num(run.sizes[k]), abs=1e-3)
    assert num(held.npc["total"]) == pytest.approx(num(run.npc["total"]), abs=0.02)
    assert not held.sensitivities


def test_a_pass_whose_scheme_is_gone_sizes_no_hydro_and_says_so(off: s6.SupplyResult) -> None:
    r = s6.run_supply(_inputs(lite=True, hydro=_hydro(schemes=(_scheme(),), iso3="MOZ", held=42)))
    assert r.hydro["status"] == "not_evaluated"
    assert "42" in r.hydro["reason"] and "no longer" in r.hydro["reason"]
    assert "hydro_kw" not in r.sizes
    lite = s6.run_supply(_inputs(lite=True))
    assert r.sizes == lite.sizes


@pytest.mark.parametrize(
    ("assumptions", "kw", "why"),
    [
        (COVERED, {"distance_m": 0.0}, "layout is not supplied"),
        (HOLDABLE, {"powerhouse": None}, "tie not evaluated"),
        ({**HOLDABLE, "block6.hydro_access": "not_priced"}, {"distance_m": 0.0}, "subtotal"),
        (HOLDABLE, {"distance_m": 0.0, "confirmed": False}, "unconfirmed"),
        (HOLDABLE, {"distance_m": 0.0, "available_kw": (20.0,) * 100}, "can't be read"),
    ],
)
def test_a_pass_rechecks_the_hold_rule(
    assumptions: dict[str, object], kw: dict[str, object], why: str
) -> None:
    # A pass holds the run's scheme only while the rule passes it
    r = s6.run_supply(
        _inputs(
            assumptions=assumptions,
            lite=True,
            hydro=_hydro(schemes=(_scheme(**kw),), iso3="MOZ", held=11300001),
        )
    )
    assert r.hydro["status"] == "not_evaluated" and why in r.hydro["reason"]
    assert "hydro_kw" not in r.sizes
