"""Each scheme is held at its rating against no hydro on complete cost with its tie line and the
bill, the half-bill and looser cases beside it, the licensing flag, and nothing of any of it with
the switch off."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block6 import hydro_supply as hs
from gisele.core.block6 import supply as s6
from gisele.core.costs import parse_catalogue
from gisele.core.finance import discount_rate
from gisele.core.params import resolve, values
from gisele.core.types import Tag, Value

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = parse_catalogue(
    (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
)
FIXTURE = ROOT / "tests/fixtures/typical_year_supply.parquet"
DIESEL = Value(value=1.82, unit="USD/l", tag=Tag.PROXY)


def num(v: Value) -> float:
    assert isinstance(v.value, (int, float))
    return float(v.value)


def _inputs(**kw: object) -> s6.SupplyInputs:
    t = pq.read_table(FIXTURE)
    base = {
        "resolution": "representative",
        "site_id": "village",
        "load_by_year": {6: t["load_kw"].to_numpy().astype(np.float64)},
        "pv_per_kwp": t["pv_kw_per_kwp"].to_numpy().astype(np.float64),
        "catalogue": CATALOGUE,
        "diesel_usd_l": DIESEL,
        "discount_rate": discount_rate("investor"),
    }
    base.update(kw)
    return s6.SupplyInputs(**base)


# E7: the mini-grid power house a scheme's tie runs to; a scheme's powerhouse sits on it (a
# same-bus tie, no length and no loss) unless a test moves it with `east`
BUS = hs.Bus(lon=35.0, lat=-15.0, source="block 5's first plot")


def east(m: float) -> tuple[float, float]:
    """A point `m` metres due east of the bus."""
    return (BUS.lon + math.degrees(m / (hs.EARTH_M * math.cos(math.radians(BUS.lat)))), BUS.lat)


def _hydro(**kw: object) -> hs.HydroInputs:
    return hs.HydroInputs(**{"bus": BUS, **kw})  # type: ignore[arg-type]


def _scheme(**kw: object) -> hs.SchemeIn:
    base: dict[str, object] = {
        "reach_id": 11300001,
        "confirmed": True,
        "label": "the reach the user confirmed",
        "rating_kw": 20.0,
        "gross_head_m": 40.0,
        "head_source": "user",
        "design_flow_m3s": 20.0 / (9.81 * 40.0 * 0.54),
        "design_source": "user",
        "natural_source": "user",
        "natural_label": "the user's flow",
        "available_kw": (20.0,) * 365,
        "available_kw_looser": (20.0,) * 365,
        "share": 0.20,
        "share_looser": 0.33,
        "efficiency": 0.60,
        "rating_kw_beside": {"0.44": 14.67, "0.67": 22.33},
        "penstock_m": 300.0,
        "distance_m": 400.0,
        "in_cost_range": True,
        "reason": None,
        "powerhouse": (BUS.lon, BUS.lat),
    }
    base.update(kw)
    return hs.SchemeIn(**base)  # type: ignore[arg-type]


P = values(resolve(s6.PARAMS, None, "block6"))


@pytest.fixture(scope="module")
def off() -> s6.SupplyResult:
    return s6.run_supply(_inputs())


@pytest.fixture(scope="module")
def flat() -> s6.SupplyResult:
    # E7: the scheme's powerhouse 400 m from the mini-grid power house
    return s6.run_supply(
        _inputs(hydro=_hydro(schemes=(_scheme(powerhouse=east(400.0)),), iso3="MOZ"))
    )


def test_the_switch_off_prints_nothing_of_hydro(off: s6.SupplyResult) -> None:
    dumped = off.model_dump(mode="json")
    assert "hydro" not in dumped
    assert not any(k in dumped["parameters"] for k in hs.PARAM_KEYS)
    assert not any(k in dumped["parameters"] for k in hs.TIE_KEYS)
    assert off.code_version == s6.OFF_OUTPUT_VERSION == "block6/37"
    assert "hydro_kw" not in off.sizes and "hydro_available" not in off.energy_kwh


def test_the_run_beside_is_the_run_itself(off: s6.SupplyResult, flat: s6.SupplyResult) -> None:
    # a priced subtotal stays beside the run: its sizes, energy and NPC are the run without
    # hydro (the defaults leave the access unpriced)
    assert flat.sizes == off.sizes
    assert flat.npc == off.npc
    assert flat.energy_kwh == off.energy_kwh
    # a run with a scheme to size prints B1's version (E7's before); every other run keeps
    # its own
    assert flat.code_version == s6.HYDRO_OUTPUT_VERSION == "block6/41"
    assert set(hs.PARAM_KEYS) <= set(flat.parameters)
    assert set(hs.TIE_KEYS) <= set(flat.parameters)


def test_a_held_scheme_is_its_rating_and_its_cost_is_bill_plus_tie(flat: s6.SupplyResult) -> None:
    rec = flat.hydro
    assert rec["status"] == "computed" and rec["basis"] == hs.BESIDE
    (c,) = rec["candidates"]
    assert c["status"] == "computed" and c["confirmed"]
    assert c["sizes"]["hydro_kw"] == pytest.approx(20.0)
    # a flat 20 kW all year at the terminals: 175,200 kWh sent, and what the plant sees is what
    # arrives at the power house after the tie's losses, used plus spilled the same
    e = c["energy_kwh"]
    d = c["tie_line"]["delivery"]
    assert d["sent_kwh_year"] == pytest.approx(20.0 * 8760, rel=1e-6)
    assert 0 < d["lost_kwh_year"] < 0.1 * d["sent_kwh_year"]
    assert e["hydro_available"] == pytest.approx(d["received_kwh_year"], rel=1e-6)
    assert e["hydro_used"] + e["hydro_spilled"] == pytest.approx(e["hydro_available"], abs=0.01)
    # the candidate's complete cost is the plant around it plus its tie line
    assert c["npc_usd"] == pytest.approx(c["plant_npc_usd"] + c["tie_npc_usd"], abs=0.02)
    # the bill's markup is block 6's without its installation share, never on the track
    markup = s6.prices(CATALOGUE, P).markup - CATALOGUE["installation_labour"].value() / 100
    assert c["bill"]["markup"] == pytest.approx(markup, abs=1e-6)
    track = next(x for x in c["bill"]["lines"] if x["item"] == "track")
    assert not track["markup_eligible"]
    # the half-bill takes half the bill and half the dedicated tie off, with no re-solve
    assert c["half_bill"]["npc_usd"] == pytest.approx(
        c["npc_usd"] - 0.5 * (c["bill"]["npc_usd"] + c["tie_npc_usd"]), abs=0.02
    )
    # the choice reads complete cost against no hydro, on a complete bill only
    beats = c["npc_usd"] < rec["no_hydro"]["npc_usd"] - 1e-6
    assert c["beats_no_hydro"] is beats
    assert c["eligible"] is (beats and c["complete"])
    assert rec["chosen"] == (c["reach_id"] if c["eligible"] else None)
    assert c["tie_line"]["length_m"] == pytest.approx(400.0, abs=0.1)
    # the tie runs from the scheme's powerhouse to the mini-grid power house, never wind's
    # windiest cell, rated under the shared rule: no interim approximation is left
    assert c["tie_line"]["basis"] == hs.TIE_BASIS and "windiest" not in c["tie_line"]["basis"]
    assert "local board" in c["tie_line"]["endpoint"]
    assert "approximation" not in c["tie_line"] and c["tie_line"]["state"] == "passed"
    assert c["tie_line"]["bus"]["note"] == hs.BUS_PROPOSED
    # 400 m from the power house: the tie evaluated, nothing left provisional
    assert "provisional" not in c and "provisional_note" not in c


def test_the_defaults_are_the_unconfirmed_layout_and_access_not_priced(
    flat: s6.SupplyResult,
) -> None:
    # The D all-pressure-pipe scenario, access unresolved
    (c,) = flat.hydro["candidates"]
    bill = c["bill"]
    assert bill["layout"] == "all_pressure_pipe" and "layout unconfirmed" in bill["layout_label"]
    assert bill["conditional"] and bill["priced_subtotal"]
    assert any("hydro access not priced" in u for u in bill["unpriced"])
    track = next(x for x in bill["lines"] if x["item"] == "track")
    assert track["quantity"] == 0.0 and track["installed_usd"] == 0.0
    assert not c["complete"] and "favours hydro" in c["comparison_note"]
    # a subtotal is a labelled diagnostic, never chosen nor in a total
    assert not c["eligible"] and c["diagnostic"] == hs.SUBTOTAL_DIAGNOSTIC
    assert flat.hydro["chosen"] is None and flat.hydro["chosen_label"] == "no hydro"
    assert flat.hydro["subtotals_beside"]["reach_ids"] == [c["reach_id"]]
    t = flat.hydro["totals"]
    assert t["with_unconfirmed_npc_usd"] == t["without_unconfirmed_npc_usd"]
    assert t["with_unconfirmed_npc_usd"] == flat.hydro["no_hydro"]["npc_usd"]
    # the replay and the half bill carry the same bill's scope
    assert not c["looser"]["replay"]["complete"] and not c["looser"]["replay"]["eligible"]
    assert c["looser"]["replay"]["conditional"] == bill["conditional"]
    assert not c["half_bill"]["complete"] and not c["half_bill"]["eligible"]
    # the tie's straight length as new track is a sensitivity beside, never the centre
    acc = c["access_sensitivity"]
    assert acc["status"] == "computed" and acc["track_m"] == pytest.approx(400.0)
    # priced as track, the access sensitivity's own bill is complete
    assert acc["complete"] and acc["eligible"] is acc["beats_no_hydro"]
    assert "whole charged length incremental" in acc["note"]
    # 0.4 km at the installed 19,088 a km, no markup, bought again at its 25 years with 1% O&M
    rate, af = num(discount_rate("investor")), s6.annuity(num(discount_rate("investor")), 20)
    installed = 0.4 * 19_088.0
    want = installed * s6.replacement_factor(25.0, 20, rate) + 0.01 * installed * af
    assert acc["track_npc_usd"] == pytest.approx(want, abs=0.02)
    assert acc["npc_usd"] == pytest.approx(c["npc_usd"] + acc["track_npc_usd"], abs=0.02)


def test_a_supplied_layout_and_a_spur_are_priced_as_entered() -> None:
    assumptions = {
        "block6.hydro_layout": "supplied",
        "block6.hydro_penstock_m": 120.0,
        "block6.hydro_canal_m": 300.0,
        "block6.hydro_access": "spur",
        "block6.hydro_access_m": 250.0,
    }
    r = s6.run_supply(
        _inputs(assumptions=assumptions, hydro=_hydro(schemes=(_scheme(),), iso3="MOZ"))
    )
    (c,) = r.hydro["candidates"]
    by = {x["item"]: x for x in c["bill"]["lines"]}
    assert by["penstock"]["quantity"] == 120.0 and by["canal"]["quantity"] == 300.0
    assert by["track"]["quantity"] == pytest.approx(0.25)
    assert c["bill"]["layout"] == "supplied" and not c["bill"]["conditional"]
    assert c["complete"] and c["access_sensitivity"]["status"] == "priced"
    # a complete bill that beats no hydro is the one the record chooses
    assert c["eligible"] is c["beats_no_hydro"] and "diagnostic" not in c
    assert r.hydro["chosen"] == (c["reach_id"] if c["eligible"] else None)
    assert "subtotals_beside" not in r.hydro
    # a batch's UNCONFIRMED scheme never reads the user's layout or access
    u = s6.run_supply(
        _inputs(
            assumptions=assumptions,
            hydro=_hydro(schemes=(_scheme(confirmed=False, gate_dry_kw=(20.0, 20.0)),), iso3="MOZ"),
        )
    )
    assert u.hydro["candidates"][0]["bill"]["layout"] == "all_pressure_pipe"


def test_no_hydro_is_the_run_sized_again(off: s6.SupplyResult, flat: s6.SupplyResult) -> None:
    lite = s6.run_supply(_inputs(lite=True))
    assert flat.hydro["no_hydro"]["npc_usd"] == pytest.approx(
        num(lite.npc["total"]) + num(lite.npc["lost_load_penalty"]), abs=0.01
    )


def test_the_bill_s_npc_is_bill_at_block_6s_factors(flat: s6.SupplyResult) -> None:
    (c,) = flat.hydro["candidates"]
    s = _scheme()
    q = hs.quantities(s, P)
    assert isinstance(q, hs.Quantities)
    b = hs.bill(q, P)
    rate = num(discount_rate("investor"))
    want = hs.npc(b, rate, 20, c["bill"]["markup"], s6.replacement_factor, s6.annuity)
    assert c["bill"]["npc_usd"] == pytest.approx(want, abs=0.01)
    assert c["bill"]["installed_usd"] == pytest.approx(b.installed_usd, abs=0.01)


def test_the_looser_share_replays_the_design_and_re_designs_beside() -> None:
    # a user's design take: the same design at both shares, replayed at the looser share
    s = _scheme(available_kw=(10.0,) * 365, available_kw_looser=(16.5,) * 365)
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(s,), iso3="MOZ")))
    (c,) = r.hydro["candidates"]
    assert c["energy_kwh"]["hydro_available"] == pytest.approx(10.0 * 8760, rel=1e-6)
    replay = c["looser"]["replay"]
    assert replay["energy_kwh"]["hydro_available"] == pytest.approx(16.5 * 8760, rel=1e-6)
    assert c["looser"]["share"] == 0.33 and replay["solve_s"] >= 0
    assert c["looser"]["own_design"] == {"status": "same_design", "note": hs.SAME_DESIGN_USER}
    # an inferred design: the looser share's own residual Q30, its own rating and bill
    q = 0.0377
    inferred = _scheme(
        design_source="residual_q30",
        design_flow_looser_m3s=q * 1.65,
        rating_kw_looser=33.0,
        available_kw_looser_design=(33.0,) * 365,
    )
    r2 = s6.run_supply(_inputs(hydro=_hydro(schemes=(inferred,), iso3="MOZ")))
    own = r2.hydro["candidates"][0]["looser"]["own_design"]
    assert own["status"] == "computed" and own["rating_kw"] == pytest.approx(33.0)
    assert own["energy_kwh"]["hydro_available"] == pytest.approx(33.0 * 8760, rel=1e-6)
    assert own["bill_npc_usd"] > r2.hydro["candidates"][0]["bill"]["npc_usd"]
    # its own bill's scope, carried on the re-design too
    assert own["complete"] is False and own["eligible"] is False
    assert own["diagnostic"] == hs.SUBTOTAL_DIAGNOSTIC and "favours hydro" in own["comparison_note"]
    assert own["conditional"]


def test_an_inferred_design_whose_q30_binds_at_both_shares_is_the_same_design() -> None:
    # Equal Q30 at 0.20 and 0.33 is a same-design outcome, not a take
    s = _scheme(
        design_source="residual_q30",
        design_flow_looser_m3s=20.0 / (9.81 * 40.0 * 0.54),
        rating_kw_looser=20.0,
        available_kw_looser_design=(20.0,) * 365,
    )
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(s,), iso3="MOZ")))
    own = r.hydro["candidates"][0]["looser"]["own_design"]
    assert own == {"status": "same_design", "note": hs.SAME_DESIGN_Q30}
    # an inferred design with no looser-share design from block 5 is not evaluated, never same
    bare = s6.run_supply(
        _inputs(hydro=_hydro(schemes=(_scheme(design_source="residual_q30"),), iso3="MOZ"))
    )
    own = bare.hydro["candidates"][0]["looser"]["own_design"]
    assert own == {"status": "not_evaluated", "reason": hs.NO_LOOSER_DESIGN}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("available_kw", (20.0,) * 300),
        ("available_kw", (25.0,) * 365),
        ("available_kw", (float("nan"),) * 365),
        ("available_kw", ()),
    ],
)
def test_a_refused_centre_profile_reads_that_scheme_not_evaluated(
    field: str, value: tuple[float, ...]
) -> None:
    # A malformed availability is never tiled or clipped; the scheme reads not evaluated and the
    # other schemes and the record stand
    bad = _scheme(reach_id=1, **{field: value})
    good = _scheme(reach_id=2)
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(bad, good), iso3="MOZ")))
    assert r.hydro["status"] == "computed"
    one, two = r.hydro["candidates"]
    assert one["status"] == "not_evaluated" and "can't be read" in one["reason"]
    assert two["status"] == "computed"


def test_a_refused_looser_profile_keeps_the_centre() -> None:
    # The 33% replay is beside; its failure never suppresses the 20%
    s = _scheme(available_kw_looser=(20.0,) * 100)
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(s,), iso3="MOZ")))
    (c,) = r.hydro["candidates"]
    assert c["status"] == "computed" and c["sizes"]["hydro_kw"] == pytest.approx(20.0)
    replay = c["looser"]["replay"]
    assert replay["status"] == "not_evaluated" and "can't be read" in replay["reason"]
    assert "npc_usd" not in replay
    # and a refused re-design profile is the re-design's alone
    s2 = _scheme(
        design_source="residual_q30",
        design_flow_looser_m3s=0.0377 * 1.65,
        rating_kw_looser=33.0,
        available_kw_looser_design=(40.0,) * 365,
    )
    r2 = s6.run_supply(_inputs(hydro=_hydro(schemes=(s2,), iso3="MOZ")))
    (c2,) = r2.hydro["candidates"]
    assert c2["status"] == "computed" and c2["looser"]["replay"]["status"] == "computed"
    own = c2["looser"]["own_design"]
    assert own["status"] == "not_evaluated" and "can't be read" in own["reason"]


def test_a_same_bus_tie_is_the_identity() -> None:
    # E7: a powerhouse on the mini-grid power house's bus sends what it makes, no length, no loss,
    # no cost, and nothing reads provisional any more
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(_scheme(),), iso3="MOZ")))
    (c,) = r.hydro["candidates"]
    assert c["status"] == "computed" and "provisional" not in c
    assert "provisional_note" not in c and c["tie_npc_usd"] == 0.0
    d = c["tie_line"]["delivery"]
    assert c["tie_line"]["length_m"] == 0.0 and d["lost_kwh_year"] == 0.0
    assert d["received_kwh_year"] == d["sent_kwh_year"] == pytest.approx(20.0 * 8760)
    assert c["energy_kwh"]["hydro_available"] == pytest.approx(20.0 * 8760, rel=1e-6)


def test_a_scheme_through_block_6_gives_125_35_and_206_82_kw() -> None:
    # a driest month of 2.2 m3/s at 36.3 m, efficiency 0.8: rated 594.8 kW with no cap, 125.35 kW
    # available at 20%, 206.82 at 33%
    s = _scheme(
        reach_id=11316000,
        rating_kw=594.8,
        gross_head_m=36.3,
        design_flow_m3s=2.088,
        efficiency=0.8,
        available_kw=(125.35,) * 365,
        available_kw_looser=(206.82,) * 365,
        penstock_m=300.0,
        distance_m=2000.0,
    )
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(s,), iso3="MOZ")))
    (c,) = r.hydro["candidates"]
    assert c["status"] == "computed"
    assert c["sizes"]["hydro_kw"] == pytest.approx(594.8)
    assert c["energy_kwh"]["hydro_available"] == pytest.approx(125.35 * 8760, rel=1e-6)
    looser = c["looser"]["replay"]["energy_kwh"]["hydro_available"]
    assert looser == pytest.approx(206.82 * 8760, rel=1e-6)
    # the design flow's 1,031 mm bore at 3.6 bar, inside the pipe rule
    assert c["bill"]["diameter_mm"] == pytest.approx(1031.1, abs=1.0)
    assert c["licensing"]["jurisdiction"] == "MOZ"


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        ({"in_cost_range": False, "reason": "a rating of 1154.0 kW is outside"}, "outside"),
        ({"penstock_m": None}, "head stretch"),
        ({"design_flow_m3s": 6.0, "rating_kw": 500.0}, "pipe rule"),
    ],
)
def test_a_scheme_the_cost_model_refuses_reads_not_evaluated(
    kw: dict[str, object], why: str
) -> None:
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(_scheme(**kw),), iso3="MOZ")))
    (c,) = r.hydro["candidates"]
    assert c["status"] == "not_evaluated" and why in c["reason"]
    assert r.hydro["chosen"] is None and r.hydro["chosen_label"] == "no hydro"


def test_a_batch_s_schemes_are_unconfirmed_and_the_totals_read_both() -> None:
    # unconfirmed, each admitted on its computed dry-season power at the power house
    a = _scheme(reach_id=1, confirmed=False, label="passes every test", gate_dry_kw=(20.0, 20.0))
    b = _scheme(
        reach_id=2,
        confirmed=False,
        label="passes every test",
        rating_kw=10.0,
        available_kw=(10.0,) * 365,
        available_kw_looser=(10.0,) * 365,
        gate_dry_kw=(10.0, 10.0),
    )
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(a, b), iso3="MOZ")))
    rows = r.hydro["candidates"]
    assert [c["label"] for c in rows] == ["UNCONFIRMED: passes every test"] * 2
    t = r.hydro["totals"]
    # nothing confirmed: the total the verdict reads is no hydro's
    assert t["without_unconfirmed_npc_usd"] == r.hydro["no_hydro"]["npc_usd"]
    winners = [c["npc_usd"] for c in rows if c["eligible"]]
    assert t["with_unconfirmed_npc_usd"] == pytest.approx(
        min([*winners, r.hydro["no_hydro"]["npc_usd"]])
    )
    assert "_npc_raw" not in rows[0] and "_npc_raw" not in rows[1]


def test_the_choice_ranks_unrounded_and_reads_only_eligible_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two complete designs a fraction of a cent apart rank on the unrounded NPC; a cheaper subtotal
    # is never chosen nor totalled
    rows = {
        1: {"npc": 1_000.004, "complete": True, "confirmed": True},
        2: {"npc": 1_000.001, "complete": True, "confirmed": False},
        3: {"npc": 900.0, "complete": False, "confirmed": True},
    }

    def fake(inp, p, pr, money, scheme, off_npc):  # type: ignore[no-untyped-def]
        x = rows[scheme.reach_id]
        return {
            "reach_id": scheme.reach_id,
            "confirmed": x["confirmed"],
            "label": "x",
            "status": "computed",
            "npc_usd": round(x["npc"], 2),
            "_npc_raw": x["npc"],
            "complete": x["complete"],
            "beats_no_hydro": x["npc"] < off_npc,
        }

    monkeypatch.setattr(s6, "hydro_candidate", fake)
    schemes = tuple(_scheme(reach_id=k) for k in rows)
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=schemes, iso3="MOZ")))
    rec = r.hydro
    assert rec["chosen"] == 2
    assert rec["subtotals_beside"]["reach_ids"] == [3]
    assert rec["totals"]["with_unconfirmed_npc_usd"] == 1_000.0
    # the verdict's total is the run as held; reach 1 is eligible but carries no supplied
    # layout, so the run holds none and the total is no hydro's
    assert rec["run_sizing"] is None and rec["run_sizing_beside"] == 1
    assert rec["totals"]["without_unconfirmed_npc_usd"] == rec["no_hydro"]["npc_usd"]
    assert all("_npc_raw" not in c for c in rec["candidates"])


def test_no_scheme_says_why_and_still_flags_licensing() -> None:
    r = s6.run_supply(_inputs(hydro=_hydro(schemes=(), iso3="UGA", note="no reach")))
    assert r.hydro["status"] == "no_scheme" and r.hydro["note"] == "no reach"
    assert r.hydro["licensing"]["jurisdiction"] == "UGA"


def test_the_affordability_passes_leave_the_schemes_to_the_final_sizing() -> None:
    r = s6.run_supply(_inputs(lite=True, hydro=_hydro(schemes=(_scheme(),))))
    assert r.hydro["status"] == "not_computed"


@pytest.mark.parametrize(
    ("iso3", "kw", "review", "reason"),
    [
        ("MOZ", 150.0, False, "concession and inspection"),
        ("MOZ", 150.5, True, "licensing review"),
        ("MOZ", 600.0, False, "establishment and operation licences"),
        ("NGA", 80.0, True, "distributed power"),
        ("NGA", 400.0, False, "NERC permit"),
        ("UGA", 2000.0, False, "certificate of exemption"),
        ("UGA", 2500.0, True, "licence application"),
        ("KEN", 50.0, True, "EPRA review"),
        ("RWA", 40.0, False, "registration"),
        ("RWA", 80.0, True, "simplified licensing"),
        ("RWA", 400.0, False, "simplified licensing"),
        ("TZA", 50.0, True, "no screen"),
        (None, 50.0, True, "missing"),
        ("MOZ", None, True, "missing"),
    ],
)
def test_flag_by_band(iso3: str | None, kw: float | None, review: bool, reason: str) -> None:
    f = hs.licensing_flag(iso3, kw)
    assert f["review"] is review and reason in f["reason"]
    assert f["capacity_kw"] == kw and f["note"].startswith("a flag, never a limit")


def test_the_scheme_reader_reads_block_5s_output() -> None:
    raw = {
        "reach_id": 11329877,
        "confirmed": False,
        "label": "UNCONFIRMED",
        "gross_head_m": 30.0,
        "head_source": "glo30",
        "natural_source": "riveratlas_lowest_month",
        "natural_label": "RiverATLAS",
        "design_flow_m3s": 0.1,
        "design_source": "residual_q30",
        "rating_kw": 15.9,
        "rating_kw_beside": {"0.44": 11.6, "0.67": 17.7},
        "efficiency": 0.6,
        "retained_head": 0.9,
        "available_kw": [15.9] * 365,
        "available_kw_looser": [15.9] * 365,
        "share": 0.2,
        "share_looser": 0.33,
        "dry_kw": 15.9,
        "penstock_m": 990.0,
        "intake": None,
        "powerhouse": None,
        "distance_m": 1200.0,
        "in_cost_range": True,
        "reason": None,
        "firm_credit_kw": 0.0,
        "abstraction_tested": False,
        "take_exceeds_allowance": False,
        "abstraction_note": "abstraction limit not tested",
        "design_flow_looser_m3s": 0.165,
        "rating_kw_looser": 26.2,
        "available_kw_looser_design": [26.2] * 365,
        "shadow_outcome": "admitted",
        "tag": "default",
    }
    s = hs.SchemeIn.read(raw)
    assert s.reach_id == 11329877 and s.penstock_m == 990.0 and len(s.available_kw) == 365
    assert not s.abstraction_tested and s.shadow_outcome == "admitted"
    assert s.rating_kw_looser == 26.2 and len(s.available_kw_looser_design) == 365
    assert replace(s, confirmed=True).confirmed
