"""Its continuous kW is a fractional-mix diagnostic, the result costed, with a rounded procurement
allowance of the mix's largest class beside it, at most the cap allows and never counted. Known
answers: The cap case, two-class profile with a cut-out and a tiny known optimum matched by both
engines; one agreement threshold for wind, the parity test's 15%."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from gisele.core.block5.wind import power_curve
from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import supply as s6
from gisele.core.block6 import wind_supply as ws
from gisele.core.block6.supply import Money, annuity, prices, replacement_factor
from gisele.core.params import resolve, values
from tests.core.test_mgpy import _village

HOURS = np.arange(8760)
# test_mgpy's small reduced year, its steps left to each test
SMALL_DAYS = {"mgpy.representative_days": 4, "mgpy.reduced_year_days": 8}
# windy at night, when the sun is down: a 35% factor
NIGHT_WIND = np.clip(0.35 + 0.3 * np.cos(2 * np.pi * (HOURS % 24) / 24), 0.0, 1.0)


def _mix(profile: np.ndarray = NIGHT_WIND, max_kw: float = 100.0) -> mb.WindMix:
    return mb.WindMix(
        profile=profile,
        usd_kw=3500.0,
        om_share=0.02,
        life_years=20.0,
        max_kw=max_kw,
        largest_class="20 kW",
        largest_rated_kw=20.0,
        classes=(("5 kW", 5.0, 4.0), ("20 kW", 20.0, 16.0)),
    )


def _windy(years: int = 2, **kw: object) -> mb.MgpyInputs:
    return dataclasses.replace(_village(years), wind=_mix(**kw))  # type: ignore[arg-type]


def test_no_wind_builds_the_payload_before_the_new_sources() -> None:
    pl, _, used, _ = mb.payload(_village())
    p = pl["params"]
    assert p["RES_Sources"] == 1 and p["RES_Nominal_Capacity"] == {1: 1000.0}
    assert set(pl["res"]) == {"1,1"} and set(pl["check"]["res"]) == {"1,1"}
    assert "wind_max_units" not in pl and "wind_usd_kw" not in used


def test_wind_is_the_second_source_in_micro_gridspys_units() -> None:
    inp = _windy()
    pl, _, used, notes = mb.payload(inp)
    p = pl["params"]
    m = prices(inp.catalogue, inp.block6).markup
    assert p["RES_Sources"] == 2
    assert p["RES_Names"] == {1: "Solar PV", 2: "Wind"}
    assert p["RES_Nominal_Capacity"][2] == 1000.0  # a unit is 1 kW of nameplate
    assert p["RES_Specific_Investment_Cost"][2] == pytest.approx(m * 3500.0 / 1000.0)
    # the O&M share sits on installed capex, so MicroGridsPy, whose O&M multiplies its marked-up
    # investment cost, is handed the share times installed over marked-up capex
    installed = s6.installed_share(inp.catalogue)
    assert p["RES_Specific_OM_Cost"][2] == pytest.approx(0.02 * installed / m)
    assert used["om_wind_share"] == 0.02 and p["RES_Lifetime"][2] == 20
    assert used["wind_usd_kw"] == pytest.approx(m * 3500.0, abs=1e-3)
    assert pl["wind_max_units"] == 100.0
    assert len(pl["res"]["1,2"]) == p["Periods"]
    assert pl["check"]["res"]["1,2"] == pytest.approx((NIGHT_WIND * 1000.0).tolist())
    assert any("one mix" in n for n in notes)


def test_the_reduced_year_clusters_on_the_wind_too() -> None:
    calm = NIGHT_WIND.copy()
    calm[24 * 100 : 24 * 130] = 0.0
    a = mb.payload(_village())[0]["days"]["picked"]
    b = mb.payload(dataclasses.replace(_village(), wind=_mix(calm)))[0]["days"]["picked"]
    assert a != b


def test_a_windy_village_sizes_wind_within_its_cap_and_reads_back() -> None:
    result, _ = mb.run_mgpy(_windy())
    assert result.status == "computed", result.message
    assert result.code_version == mb.WIND_OUTPUT_VERSION == "mgpy/29"
    kw = float(result.sizes["wind_kw"].value or 0.0)
    assert 0.0 < kw <= 100.0 + 1e-6
    assert all(r["wind_kw"] <= 100.0 + 1e-6 for r in result.sizes_by_step)
    fy = result.final_year
    assert fy["wind_kwh"] > 0
    assert fy["pv_curtailed_kwh"] + fy["wind_curtailed_kwh"] == pytest.approx(
        fy["curtailed_kwh"], abs=0.2
    )
    assert all("wind_used_kwh" in m for m in result.monthly_energy_kwh)
    assert "wind_used" in result.first_week
    # MicroGridsPy's own investment, O&M and salvage rebuilt with wind among them
    for key, (rebuilt, reported) in result.costed["checks"].items():
        assert rebuilt == pytest.approx(reported, abs=0.05), key
    assert result.costed["parts"]["wind"] > 0
    rows = {r["quantity"]: r for r in result.agreement["rows"]}
    # this preview has no wind figure to test against: shown, not tested
    assert rows["Wind, kW"]["threshold"] is None
    assert result.wind["carried"] is True and result.wind["allowance"]["counted"] is False


def _npc_kw(inp: mb.MgpyInputs, r: float = 0.08, n: int = 20) -> float:
    """Block 6's NPC a kW of wind, by hand: the marked-up package bought again at its life, and its
    O&M share on the installed capex, the hardware with its installation labour."""
    capex = prices(inp.catalogue, inp.block6).markup * 3500.0
    om = 3500.0 * s6.installed_share(inp.catalogue) * 0.02
    return capex * replacement_factor(20.0, n, r) + om * annuity(r, n)


def test_the_allowance_is_whole_turbines_of_the_largest_class_never_counted() -> None:
    """MicroGridsPy's kW is a fractional-mix diagnostic, the result; beside it a rounded
    procurement allowance of whole turbines of the mix's largest class, never counted. 37.3 kW
    of 20 kW turbines is two units, 40 kW, 2.7 kW more; 40 kW stays two; zero gives zero."""
    inp = _windy(years=20)
    w = mb.wind_allowance(inp, 37.3, 0.08, 20, npc_usd=1_000_000.0)
    assert w["label"] == "a fractional-mix diagnostic with a rounded procurement allowance"
    assert w["carried"] is True and w["mgpy_kw"] == 37.3
    a = w["allowance"]
    assert a["status"] == "feasible" and a["counted"] is False
    assert a["turbines"] == 2 and a["kw"] == 40.0 and a["turbines_max"] == 5
    assert a["extra_kw"] == pytest.approx(2.7, abs=1e-9)
    assert a["extra_npc_usd"] == pytest.approx(2.7 * _npc_kw(inp), abs=0.01)
    assert a["share_of_npc"] == pytest.approx(2.7 * _npc_kw(inp) / 1e6, abs=1e-4)
    assert "never added to the run's net present cost" in w["note"]
    assert mb.wind_allowance(inp, 40.0, 0.08, 20)["allowance"]["turbines"] == 2
    none = mb.wind_allowance(inp, 0.0, 0.08, 20)["allowance"]
    assert (none["status"], none["turbines"], none["kw"], none["extra_npc_usd"]) == (
        "none",
        0,
        0.0,
        0.0,
    )


def test_the_allowance_never_passes_the_cap() -> None:
    """A 20 kW class, a 90 kW cap and an 85 kW result: five turbines would be 100 kW, past the cap,
    and the four it allows 80 kW, short of the 85: infeasible, with its reason and no equipment."""
    capped = dataclasses.replace(_village(20), wind=_mix(max_kw=90.0))
    a = mb.wind_allowance(capped, 85.0, 0.08, 20)["allowance"]
    assert a["status"] == "infeasible" and a["counted"] is False
    assert (a["turbines_needed"], a["turbines_max"]) == (5, 4)
    assert a["turbines"] is None and a["kw"] is None and a["extra_npc_usd"] is None
    assert a["reason"] == (
        "5 turbines of the 20 kW class (100 kW) would pass the 90 kW cap, and the 4 it allows "
        "(80 kW) fall short of the 85 kW sized"
    )
    at_four = mb.wind_allowance(capped, 80.0, 0.08, 20)["allowance"]
    assert (at_four["status"], at_four["turbines"], at_four["kw"]) == ("feasible", 4, 80.0)
    big = dataclasses.replace(
        _village(20),
        wind=dataclasses.replace(_mix(), largest_class="50 kW", largest_rated_kw=50.0),
    )
    lead = mb.wind_allowance(big, 51.75, 0.08, 20)["allowance"]
    assert (lead["status"], lead["turbines"], lead["kw"]) == ("feasible", 2, 100.0)
    assert lead["extra_kw"] == pytest.approx(48.25)
    assert lead["extra_npc_usd"] == pytest.approx(48.25 * _npc_kw(big), abs=0.01)
    thirty = dataclasses.replace(
        _village(20),
        wind=dataclasses.replace(_mix(), largest_class="30 kW", largest_rated_kw=30.0),
    )
    odd = mb.wind_allowance(thirty, 100.0, 0.08, 20)["allowance"]
    assert (odd["status"], odd["turbines_needed"], odd["turbines_max"]) == ("infeasible", 4, 3)
    for kw in np.linspace(0.0, 90.0, 37):
        got = mb.wind_allowance(capped, float(kw), 0.08, 20)["allowance"]
        assert got["kw"] is None or got["kw"] <= 90.0 + 1e-9, kw


def test_block_6s_shape_prices_the_continuous_kw_and_keeps_both_records() -> None:
    result, _ = mb.run_mgpy(_windy())
    assert result.status == "computed", result.message
    record = {"default": {"kw": 16.0, "classes": []}, "optimistic": {"status": "none"}}
    out = mb.as_block6(result, _windy(), design_year=2, wind_record=record)
    w = result.wind
    kw = float(result.sizes["wind_kw"].value or 0.0)
    assert out["sizes"]["wind_kw"]["value"] == pytest.approx(kw) == pytest.approx(w["mgpy_kw"])
    assert "never counted" in out["sizes"]["wind_kw"]["note"]
    assert out["wind"] == record and out["wind_mgpy"] == w
    # the NPC is the continuous kW's: the allowance is beside it, not in it
    assert out["npc"]["wind"]["value"] == pytest.approx(result.costed["parts"]["wind"], abs=0.01)
    assert out["unit_costs"]["wind_om_share"]["value"] == 0.02
    assert out["unit_costs"]["wind_life_years"]["value"] == 20.0
    assert "wind_used" in out["monthly_mix_kwh"]
    assert out["energy_kwh"]["wind_available"]["value"] > 0
    # without a record of block 6's (the MicroGridsPy engine, which never carries wind) no `wind`
    assert "wind" not in mb.as_block6(result, _windy(), design_year=2)


def test_no_wind_keeps_the_versions_before_the_new_sources() -> None:
    result, _ = mb.run_mgpy(_village())
    assert result.code_version == "mgpy/29"
    dumped = result.model_dump(mode="json")
    assert "wind" not in dumped
    assert "wind_kw" not in result.sizes
    out = mb.as_block6(result, _village(), design_year=2)
    assert "wind_kw" not in out["sizes"] and "unit_costs" not in out and "wind" not in out
    assert "wind_mgpy" not in out
    assert [r["quantity"] for r in result.agreement["rows"]][-1] == "Generator, kW"


@pytest.mark.filterwarnings("ignore::UserWarning", "ignore::RuntimeWarning")
def test_parity_with_the_preview_on_the_hand_built_wind_site() -> None:
    """The design's section 5 for 10.11, with step 3's whole machines: on the hand-built wind site
    the preview buys whole 5 kW machines (at a test price low enough that it builds some) and
    MicroGridsPy holds that choice, so wind agrees exactly and the other sizes stay within the
    preview-against-MicroGridsPy tolerances (NPC 10%, PV 15%, battery 20%). One year of an
    evening-peak load, no growth, a 35% night-leaning wind."""
    village = _village(years=1)
    load = village.load_by_year[1]
    cls = ws.WindClass("5 kW", 5.0, 18.0, 6.0, float(NIGHT_WIND.mean()), NIGHT_WIND)
    supply = s6.run_supply(
        s6.SupplyInputs(
            site_id="village",
            load_by_year={1: load},
            pv_per_kwp=village.pv_per_kwp,
            catalogue=village.catalogue,
            diesel_usd_l=village.diesel_usd_l,
            discount_rate=village.discount_rate,
            project_years=20,
            resolution="full",
            lite=True,
            # whole units off, as the village is (block6/26 turned them on by default)
            assumptions={
                "block6.wind_price_small_usd_kw": 1500.0,
                "block6.genset_units": False,
            },
            wind=ws.WindInputs(
                default=ws.WindCase("plot", "at the plot", 0.0, (cls,)), optimistic=None
            ),
        )
    )
    sz = supply.sizes
    preview = {
        "pv_kwp": float(sz["pv_kwp"].value or 0.0),
        "battery_kwh": float(sz["battery_kwh_usable"].value or 0.0),
        "genset_kw": float(sz["genset_kw"].value or 0.0),
        "wind_kw": float(sz["wind_kw"].value or 0.0),
        "npc_usd": float(supply.npc["total"].value or 0.0),
    }
    assert preview["wind_kw"] > 0
    units = supply.wind["default"]["units"]
    assert units * 5.0 == preview["wind_kw"]
    mix = mb.WindMix(
        profile=NIGHT_WIND,
        usd_kw=1500.0,
        om_share=0.02,
        life_years=20.0,
        max_kw=100.0,
        largest_class="5 kW",
        largest_rated_kw=5.0,
        classes=(("5 kW", 5.0, preview["wind_kw"]),),
        held_kw=preview["wind_kw"],
        units=units,
        price_installed=True,
    )
    inp = dataclasses.replace(
        village,
        project_years=20,
        load_by_year=dict.fromkeys(range(1, 21), load),
        preview=preview,
        wind=mix,
        assumptions={"mgpy.step_duration_years": 20},
    )
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    rows = {r["quantity"]: r for r in result.agreement["rows"]}
    # one threshold: the table tests wind at the parity test's 15%
    wind = rows["Wind, kW"]
    assert wind["threshold"] == mb.AGREEMENT["wind_kw"] == 0.15
    # MicroGridsPy takes block 6's choice: the same machines, held
    assert float(result.sizes["wind_kw"].value or 0.0) == pytest.approx(preview["wind_kw"])
    assert wind["within"] is True and abs(wind["difference"]) <= 1e-6, wind
    assert result.wind["label"] == "the preview's machines, held"
    assert result.wind["units"] == units
    assert result.code_version == mb.WIND_OUTPUT_VERSION == "mgpy/29"
    assert result.agreement["within"] is True, rows


def test_the_wind_line_costs_what_block_6_costs_a_kw() -> None:
    """One accounting with wind: a one-step MicroGridsPy sizing with 30 kW of wind, re-costed,
    equals block 6's NPC a kW of wind times 30, bought again at its life with its O&M a share of
    installed capex, as the preview's wind column prices it."""
    # This test is one accounting at fixed lives, not ageing, so it names ageing off
    inp = dataclasses.replace(_windy(years=20), asset_ageing={"ws05.asset_ageing_enabled": False})
    pr = prices(inp.catalogue, inp.block6)
    r, n = 0.08, 20
    params, used, _ = mb.mgpy_parameters(inp, values(resolve(mb.PARAMS, {}, "mgpy")), pr, 8.0)
    main = {
        "discount_rate": r,
        "years_steps": [[y, 1] for y in range(1, n + 1)],
        "steps": [1],
        "pv_units": {1: 0.0},
        "battery_wh": {1: 0.0},
        "genset_w": {1: 0.0},
        "wind_units": {1: 30.0},
        "fuel": 0.0,
        "lost_load": 0.0,
        "npc": 0.0,
        "investment": 0.0,
        "om": 0.0,
        "salvage": 0.0,
    }
    cc = mb.costed(inp, main, params, used, {"rating_kw": 0.0}, 0.0, 0.0, 1.0)
    p = {"wind_life_years": 20.0, "wind_om_share": 0.02}
    cat = dict(inp.catalogue)
    cat["wind_small"] = dataclasses.replace(
        cat["wind_small"], low=3500.0, central=3500.0, high=3500.0
    )
    per_kw = s6.wind_npc_per_kw(cat, p, pr, Money(rate=r, years=n, diesel_usd_l=1.0, peak_kw=8.0))
    assert cc["parts"]["wind"] == pytest.approx(30.0 * per_kw, rel=1e-6)
    assert cc["lives"]["wind_years"] == 20.0


def test_one_threshold_reads_a_gap_past_15_percent_as_differ() -> None:
    """MicroGridsPy's 51.75 kW against the preview's 61.5 kW (the record's fixture at USD 4,500 a
    kW) is -15.85%: it differs; at -14.6% it agrees."""
    preview = {"npc_usd": 100.0, "pv_kwp": 10.0, "battery_kwh": 10.0, "genset_kw": 2.0}
    same = {"npc_usd": 100.0, "pv_kwp": 10.0, "battery_kwh": 10.0, "genset_kw": 2.0}
    past = mb.agreement({**preview, "wind_kw": 61.5}, {**same, "wind_kw": 51.75})
    row = past["rows"][-1]
    assert row["quantity"] == "Wind, kW" and row["difference"] == -0.1585
    assert row["threshold"] == 0.15 and row["within"] is False
    assert past["within"] is False
    assert past["statement"].startswith("MicroGridsPy and the preview LP differ beyond")
    assert "and wind within 15%, the parity test's" in past["rule"]
    near = mb.agreement({**preview, "wind_kw": 61.5}, {**same, "wind_kw": 52.5})
    assert near["rows"][-1]["within"] is True and near["within"] is True
    off = mb.agreement(preview, same)
    assert [r["quantity"] for r in off["rows"]][-1] == "Generator, kW"
    assert off["rule"] == (
        "NPC within 10%, PV within 15%, battery within 20% of the preview LP at the same inputs"
        ", MicroGridsPy's NPC costed as block 6 costs the preview's; the generator "
        "is shown, not tested"
    )
    # the switch on with no wind sized: the preview's 0 kW adds no row
    assert mb.agreement({**preview, "wind_kw": 0.0}, same) == off


def test_two_class_mix_with_a_cut_out() -> None:
    """The 5 kW class on its 18 m tower and the 20 kW class on 24 m see different speeds; in the
    storm hour the taller hub passes the 25 m/s cut-out and shuts down while the shorter still turns
    at rated output, so the mix makes only the small class's share that hour. The mix MicroGridsPy
    is handed is the kW-weighted mean, hour by hour, and its largest class is the 20 kW one."""
    u18 = np.array([2.0, 7.0, 12.0, 24.0, 30.0])  # calm, part load, rated, storm, past both
    u24 = np.array([2.5, 8.0, 13.0, 26.0, 33.0])
    p5 = power_curve(u18, 3.0, 11.0, 25.0) * 0.9
    p20 = power_curve(u24, 3.0, 11.0, 25.0) * 0.9
    assert p5[3] == pytest.approx(0.9) and p20[3] == 0.0  # the storm hour: one cut out
    reps = 8760 // 5 + 1
    a = ws.WindClass("5 kW", 5.0, 18.0, 6.0, 0.3, np.tile(p5, reps)[:8760])
    b = ws.WindClass("20 kW", 20.0, 24.0, 6.5, 0.3, np.tile(p20, reps)[:8760])
    mix = mb.mix_classes(
        (a, b),
        {"5 kW": 10.0, "20 kW": 30.0},
        usd_kw=3500.0,
        om_share=0.02,
        life_years=20.0,
        max_kw=100.0,
    )
    assert mix is not None
    assert (mix.largest_class, mix.largest_rated_kw) == ("20 kW", 20.0)
    assert mix.classes == (("5 kW", 5.0, 10.0), ("20 kW", 20.0, 30.0))
    want = (10.0 * p5 + 30.0 * p20) / 40.0
    assert mix.profile[:5] == pytest.approx(want, abs=1e-12)
    assert mix.profile[0] == 0.0 and mix.profile[4] == 0.0  # calm, and past both cut-outs
    assert mix.profile[3] == pytest.approx(0.9 * 10.0 / 40.0)  # the storm hour: the 5 kW alone
    assert mix.profile[2] == pytest.approx(0.9)  # both at rated
    # MicroGridsPy is handed that mix, hour by hour, in W per kW of nameplate
    pl = mb.payload(dataclasses.replace(_village(), wind=mix))[0]
    assert pl["check"]["res"]["1,2"][:5] == pytest.approx((want * 1000.0).tolist(), abs=1e-9)
    # a class sized nothing is left out, and nothing sized is no mix
    one = mb.mix_classes(
        (a, b),
        {"5 kW": 10.0, "20 kW": 0.0},
        usd_kw=3500.0,
        om_share=0.02,
        life_years=20.0,
        max_kw=100.0,
    )
    assert one is not None and one.largest_class == "5 kW"
    assert mb.mix_classes((a, b), {}, usd_kw=1.0, om_share=0.0, life_years=1.0, max_kw=1.0) is None


@pytest.mark.filterwarnings("ignore::UserWarning", "ignore::RuntimeWarning")
def test_a_tiny_known_optimum_matched_by_both_engines() -> None:
    """One 20 kW machine makes 10 kW every hour, so it serves the load alone, and at a test price of
    USD 300 a kW installed it beats diesel; none of anything else is bought. Both engines size it
    (the preview with its power floor off, which MicroGridsPy checks and does not impose): both NPCs
    are 20 kW at block 6's NPC a kW of the class, and the agreement table's NPC and wind rows read
    0."""
    village = _village(years=1)
    load = np.full(8760, 2.0)
    dark = np.zeros(8760)
    half = np.full(8760, 0.5)
    cls = ws.WindClass("20 kW", 20.0, 24.0, 6.0, 0.5, half)
    supply = s6.run_supply(
        s6.SupplyInputs(
            site_id="tiny",
            load_by_year={1: load},
            pv_per_kwp=dark,
            catalogue=village.catalogue,
            diesel_usd_l=village.diesel_usd_l,
            discount_rate=village.discount_rate,
            project_years=20,
            resolution="full",
            lite=True,
            assumptions={"block6.power_floor": False, "block6.wind_price_small_usd_kw": 300.0},
            wind=ws.WindInputs(
                default=ws.WindCase("plot", "at the plot", 0.0, (cls,)), optimistic=None
            ),
        )
    )
    sz = supply.sizes
    pr = prices(village.catalogue, village.block6)
    p6 = {
        "wind_life_years": 20.0,
        "wind_om_share": 0.02,
        "wind_price_small_usd_kw": 300.0,
        "wind_price_large_usd_kw": 8001.39,
        "wind_price_small_max_kw": 20.0,
    }
    price, per_kw = s6.class_price(
        village.catalogue, p6, pr, Money(rate=0.08, years=20, diesel_usd_l=1.5, peak_kw=2.0), 20.0
    )
    assert price == 300.0
    assert supply.wind["default"]["units"] == 1
    assert float(sz["wind_kw"].value or 0.0) == 20.0
    for k in ("pv_kwp", "battery_kwh_usable", "genset_kw"):
        assert float(sz[k].value or 0.0) == pytest.approx(0.0, abs=1e-6), k
    assert float(supply.npc["total"].value or 0.0) == pytest.approx(20.0 * per_kw, rel=1e-6)
    preview = {
        "pv_kwp": 0.0,
        "battery_kwh": 0.0,
        "genset_kw": 0.0,
        "wind_kw": 20.0,
        "npc_usd": float(supply.npc["total"].value or 0.0),
    }
    mix = mb.mix_classes(
        (cls,),
        {"20 kW": 20.0},
        usd_kw=300.0,
        om_share=0.02,
        life_years=20.0,
        max_kw=100.0,
    )
    assert mix is not None
    mix = dataclasses.replace(mix, held_kw=20.0, units=1, price_installed=True)
    inp = dataclasses.replace(
        village,
        project_years=20,
        load_by_year=dict.fromkeys(range(1, 21), load),
        pv_per_kwp=dark,
        preview=preview,
        wind=mix,
        assumptions={**SMALL_DAYS, "mgpy.step_duration_years": 20},
    )
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    assert float(result.sizes["wind_kw"].value or 0.0) == pytest.approx(20.0, abs=1e-6)
    for k in ("pv_kwp", "battery_kwh_usable", "genset_kw"):
        assert abs(float(result.sizes[k].value or 0.0)) == pytest.approx(0.0, abs=1e-4), k
    assert result.costed["npc_usd"] == pytest.approx(20.0 * per_kw, rel=1e-4)
    rows = {r["quantity"]: r for r in result.agreement["rows"]}
    assert rows["Net present cost, USD"]["difference"] == pytest.approx(0.0, abs=1e-4)
    assert rows["Wind, kW"]["difference"] == pytest.approx(0.0, abs=1e-6)
    assert rows["Wind, kW"]["within"] is True
    assert result.wind["held_kw"] == 20.0 and "allowance" not in result.wind
    out = mb.as_block6(result, inp, design_year=1)
    assert out["npc"]["total"]["value"] == pytest.approx(20.0 * per_kw, rel=1e-4)


def test_a_verdicts_wind_not_carried_is_named() -> None:
    """With 12 kW at the verdict and none at the offer there is no mix: MicroGridsPy re-costs on PV
    alone, and says so, a named note, a wind record and a row in the agreement table, MicroGridsPy's
    0 kW against the preview's 12, which differs."""
    dropped = mb.WindDropped(verdict_wind_kw=12.0, offer_wind_kw=0.0)
    inp = dataclasses.replace(
        _village(),
        preview={**(_village().preview or {}), "wind_kw": 12.0},
        wind_dropped=dropped,
    )
    pl, _, _, notes = mb.payload(inp)
    assert pl["params"]["RES_Sources"] == 1 and set(pl["res"]) == {"1,1"}  # PV alone
    assert dropped.note() in notes
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    assert result.code_version == "mgpy/29"
    assert dropped.note() in result.notes
    assert result.wind == {
        "carried": False,
        "label": "the verdict's wind, not carried",
        "verdict_wind_kw": 12.0,
        "offer_wind_kw": 0.0,
        "note": dropped.note(),
    }
    assert dropped.note().startswith(
        "the verdict's pass sized 12 kW of wind, but the offer's block 6, whose classes the mix "
        "is weighted by, sized 0 kW and no class to mix: MicroGridsPy re-costs the verdict's "
        "point on PV alone"
    )
    row = {r["quantity"]: r for r in result.agreement["rows"]}["Wind, kW"]
    assert (row["preview"], row["mgpy"], row["difference"]) == (12.0, 0.0, -1.0)
    assert row["within"] is False and result.agreement["within"] is False
    out = mb.as_block6(result, inp, design_year=2)
    assert "wind_kw" not in out["sizes"] and "unit_costs" not in out
    assert out["wind_mgpy"] == result.wind and "wind_used" not in out["monthly_mix_kwh"]


def test_witness_the_bridge_and_block_6_charge_the_same_om() -> None:
    """Block 6 charges 100 x 1.12 x 0.02 = 2.24 a year; the bridge charged 1.2 x 100 x 0.02 = 2.4.
    On the installed base it charges 2.24 too."""
    cat = _village(1).catalogue
    assert s6.installed_share(cat) == pytest.approx(1.12)  # catalogue v9's 12% labour
    share = mb.om_on_capex(0.02, cat, 1.2)
    assert 1.2 * 100.0 * share == pytest.approx(100.0 * 1.12 * 0.02)
    assert 1.2 * 100.0 * share == pytest.approx(2.24)
    # with no markup to undo, the share is the share
    assert mb.om_on_capex(0.02, cat, 0.0) == 0.02
