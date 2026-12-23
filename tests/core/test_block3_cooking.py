"""Electric cooking as one selected case, behind block3.ecooking (off by default). Off, nothing of
it appears: the default's bytes. On, the connected households block 3 decides take part at q a, each
adds one case's daily energy over the template, and the connection decision does not see it (a
frozen cohort)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core import household_size as hsz
from gisele.core.block3 import cooking
from gisele.core.block3 import model as m
from gisele.core.block3 import profiles as prof
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.canonical import canonical_json
from gisele.core.types import Tag
from tests.core.test_block3 import OFFER, _archetypes, _village

PERSONS_H = 3.926
ON = {"block3.ecooking": True, "block3.ecooking_takeup_preset": "appliance_finance"}


def _persons(value: float = PERSONS_H) -> hsz.PersonsPerHousehold:
    return hsz.PersonsPerHousehold(
        value=value,
        tag=Tag.MEASURED,
        switch="census",
        basis="census",
        level="district",
        area="Chigubo",
        residence_basis="rural",
        requested_residence="rural",
        source="test",
    )


def _run(assumptions: dict[str, Any] | None = None, persons: float | None = PERSONS_H) -> Any:
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(n=80),
            offer=OFFER,
            draws=40,
            archetypes=_archetypes(),
            assumptions=assumptions,
            persons_per_household=_persons(persons) if persons is not None else None,
        )
    )


@pytest.fixture(scope="module")
def off() -> Any:
    return _run()


@pytest.fixture(scope="module")
def on() -> Any:
    return _run(ON)


def _dump(x: Any) -> dict[str, Any]:
    out: dict[str, Any] = x.model_dump(mode="json")
    return out


def test_the_switch_ships_off_with_its_case_and_no_take_up() -> None:
    assert m.PARAMS["ecooking"].value is False
    case = m.PARAMS["ecooking_case"]
    assert case.value == "epc_stacking"
    assert [c[0] for c in case.choices] == list(cooking.CASES)
    assert m.PARAMS["ecooking_takeup_preset"].value == "none"
    assert m.PARAMS["ecooking_takeup"].value == 0.0
    assert "placeholder (D)" in m.PARAMS["ecooking_eligible_share"].basis
    for k in ("epc_kwh_person_day", "full_electric_kwh_day", "partial_use_kwh_day", "device_kw"):
        assert m.PARAMS[f"ecooking_{k}"].tag == Tag.PROXY
    keys = set(cooking.PARAM_KEYS) | set(cooking.ALLOWANCE_KEYS)
    assert keys == {k for k in m.PARAMS if k.startswith("ecooking")}


def test_off_is_mains_bytes(off: Any) -> None:
    """Unset, written out as off, or off with cooking's own inputs edited: the output
    carries neither a record nor a parameter, and the series no cooking."""
    named = _run({"block3.ecooking": False})
    inputs_only = _run({**ON, "block3.ecooking": False, "block3.ecooking_case": "menu_events"})
    assert canonical_json(off) == canonical_json(named) == canonical_json(inputs_only)
    dumped = _dump(off)
    assert "ecooking" not in dumped
    assert all("ecooking" not in b for b in dumped["bundles"].values())
    assert not (set(cooking.PARAM_KEYS) | set(cooking.ALLOWANCE_KEYS)) & set(dumped["parameters"])
    assert all("cooking" not in s for s in off.series.values())


def test_the_record_names_the_case_its_rule_and_its_flags(on: Any) -> None:
    rec = _dump(on)["ecooking"]
    assert rec["status"] == "computed" and rec["case"] == "epc_stacking"
    # H x 0.155, so 0.60853 kWh a participant-day at this district's H
    assert rec["kwh_participant_day"]["value"] == pytest.approx(0.60853, abs=1e-6)
    assert rec["kwh_participant_day"]["tag"] == "proxy"
    assert rec["takeup"]["value"] == 0.25 and "not a forecast" in rec["takeup"]["note"]
    assert rec["eligible_share"]["value"] == 1.0
    assert "unresolved" in rec["overlap"] and "B + C_new" in rec["overlap"]
    assert "frozen cohort" in rec["frozen_cohort"]
    # the offer's levels top out at 500 W against the EPC's 1 kW: said, never assessed
    assert rec["device"]["top_service_level_w"] == 500.0
    assert rec["device"]["capability"].startswith("not assessed")
    assert "1000 W" in rec["device"]["capability"]
    assert sum(rec["template"]["shares"]) == pytest.approx(1.0)
    assert all(b["tag"] == "reference" for b in rec["benchmarks"])
    params = _dump(on)["parameters"]
    assert params["ecooking"]["value"] is True
    assert params["ecooking_takeup_preset"]["value"] == "appliance_finance"
    assert any("electric cooking is on" in w for w in on.warnings)


def test_the_cohort_is_frozen(off: Any, on: Any) -> None:
    """Who connects, at which level, the kWh per connection, ARPU and the households' kWh
    quantiles are the baseline's: cooking does not enter the decision."""
    for name in off.bundles:
        a, b = _dump(off)["bundles"][name], _dump(on)["bundles"][name]
        for k in (
            "connected_households",
            "connection_share",
            "kwh_per_connection_month",
            "arpu_usd_month",
            "household_kwh_month",
            "level_shares",
            "buildings",
        ):
            assert a[k] == b[k], k
        for q in ("p10", "p50", "p90", "public"):
            assert np.array_equal(off.series[name][q], on.series[name][q])
        assert np.array_equal(off.draws[name]["connected"], on.draws[name]["connected"])


def test_the_energy_is_participants_times_the_case_on_the_template(off: Any, on: Any) -> None:
    e = PERSONS_H * 0.155
    for name, s in on.series.items():
        for q in ("p10", "p50", "p90"):
            c = np.asarray(s["cooking"][q])
            assert c.shape == (prof.HOURS,)
            # one participant-day's energy times a count, on the 24-hour template
            x = float(c[:24].sum())
            assert np.allclose(c, x * cooking.year_shape(), rtol=0, atol=1e-12)
            # the count is a whole number of connected households times q a = 0.25
            households = x / e / 0.25
            assert households == pytest.approx(round(households), abs=1e-9)
        # each year's residential energy rises by the year's participants times e x 365,
        # the participants following the connections' ramp
        added = on.draws[name]["residential_kwh"] - off.draws[name]["residential_kwh"]
        expected = off.draws[name]["connected"] * 0.25 * e * 365.0
        assert np.allclose(added, expected, rtol=1e-12, atol=1e-9)
        rec = _dump(on)["bundles"][name]["ecooking"]
        assert rec["kwh_day"]["unit"] == "kWh/day"
        assert rec["evening_kwh_day"]["value"] == pytest.approx(0.5 * rec["kwh_day"]["value"])
        assert rec["busiest_hour_kw"]["value"] == pytest.approx(0.125 * rec["kwh_day"]["value"])
        assert rec["bill_usd_month"]["value"] == pytest.approx(e * 365 / 12 * 0.14, abs=1e-6)
        assert "energy charge only" in rec["bill_usd_month"]["note"]


def test_the_daily_profile_adds_the_template(off: Any, on: Any) -> None:
    for name in off.bundles:
        a = np.asarray(_dump(off)["bundles"][name]["daily_profile_kw"]["year1_p50"])
        b = np.asarray(_dump(on)["bundles"][name]["daily_profile_kw"]["year1_p50"])
        diff = b - a
        # cooking only where the template has energy, in its proportions
        assert np.all(diff[cooking.SHARES == 0] == pytest.approx(0.0, abs=1e-5))
        assert diff[18] == pytest.approx(diff[11] * 0.125 / 0.075, rel=1e-3)
        assert diff[18] > 0


def test_menu_events_and_a_missing_h_read_not_evaluated(off: Any) -> None:
    for case, persons in (("menu_events", PERSONS_H), ("epc_stacking", None)):
        run = _run({**ON, "block3.ecooking_case": case}, persons=persons)
        rec = _dump(run)["ecooking"]
        assert rec["status"] == "not_evaluated" and rec["reason"]
        assert "kwh_participant_day" not in rec
        assert all("cooking" not in s for s in run.series.values())
        assert all("ecooking" not in b for b in _dump(run)["bundles"].values())
        if persons is not None:
            # not evaluated is never zero: the load is the baseline's, said so
            for name in off.bundles:
                assert np.array_equal(
                    off.draws[name]["residential_kwh"], run.draws[name]["residential_kwh"]
                )
        assert any("not evaluated" in w for w in run.warnings)


def test_no_take_up_entered_gives_no_participant() -> None:
    run = _run({"block3.ecooking": True})
    rec = _dump(run)["ecooking"]
    assert rec["status"] == "computed" and rec["takeup"]["value"] == 0.0
    assert "no share entered" in rec["takeup"]["note"]
    for b in _dump(run)["bundles"].values():
        assert b["ecooking"]["participants"]["value"] == 0.0
    user = _dump(_run({"block3.ecooking": True, "block3.ecooking_takeup": 0.1}))["ecooking"]
    assert user["takeup"]["value"] == 0.1 and user["takeup"]["tag"] == "user"


def test_one_case_replaces_another_never_summed() -> None:
    full = _dump(_run({**ON, "block3.ecooking_case": "full_electric_mixed"}))["ecooking"]
    part = _dump(_run({**ON, "block3.ecooking_case": "measured_partial_use"}))["ecooking"]
    assert full["kwh_participant_day"]["value"] == 1.6
    assert part["kwh_participant_day"]["value"] == 0.3235


def test_a_case_beyond_the_device_in_its_busiest_hour_is_not_evaluated() -> None:
    big = {**ON, "block3.ecooking_case": "full_electric_mixed"}
    rec = _dump(_run({**big, "block3.ecooking_full_electric_kwh_day": 10.0}))["ecooking"]
    assert rec["status"] == "not_evaluated" and "1 kW" in rec["reason"]
    with pytest.raises(ValueError, match="between 0 and 1"):
        _run({"block3.ecooking": True, "block3.ecooking_takeup": 1.5})


# The known answers, section 5 -------------------------------------------------------


def test_cohort_and_scaling() -> None:
    """Connected 8 already eligible, participation 0.25, 1 kWh a participant-day: 2
    participants and 2 kWh. H = 4 at 0.2 gives 0.8, the same as a household-day 0.8; one
    case, never both."""
    n = cooking.participants(8.0, 0.5, 0.25, eligible_applied=True)
    assert float(n) == 2.0 and float(n) * 1.0 == 2.0
    assert float(cooking.participants(8.0, 0.5, 0.25)) == 1.0  # q applied once, here
    p = {
        "ecooking_epc_kwh_person_day": 0.2,
        "ecooking_full_electric_kwh_day": 0.8,
        "ecooking_partial_use_kwh_day": 0.4,
    }
    stacking = cooking.case_energy("epc_stacking", 4.0, p)
    household_day = cooking.case_energy("full_electric_mixed", 4.0, p)
    assert stacking.kwh_day == pytest.approx(0.8) and household_day.kwh_day == 0.8


def test_input_electricity_is_metered() -> None:
    """Metered 0.4 stays 0.4: no generic efficiency divides an input-meter kWh (there is no
    efficiency parameter to apply). Menu events are not built in this slice."""
    p = {"ecooking_partial_use_kwh_day": 0.4}
    assert cooking.case_energy("measured_partial_use", None, p).kwh_day == 0.4
    assert not any("efficiency" in k for k in m.PARAMS if k.startswith("ecooking"))


def test_signed_replacement() -> None:
    """B = [2, 2], old = [1, 0], new = [0, 1] in 1 h bins: target [1, 3], delta [-1, 1],
    total 4. Unknown old, baseline 2 and increment 1: additional 3, net unknown."""
    target, delta = cooking.replace(np.array([2.0, 2.0]), np.array([1.0, 0.0]), np.array([0, 1.0]))
    assert target.tolist() == [1.0, 3.0] and delta is not None and delta.tolist() == [-1.0, 1.0]
    assert float(target.sum()) == 4.0
    extra, unknown = cooking.replace(np.array([2.0]), None, np.array([1.0]))
    assert extra.tolist() == [3.0] and unknown is None
    with pytest.raises(ValueError, match="within its baseline"):
        cooking.replace(np.array([1.0]), np.array([1.5]), np.array([0.0]))


def test_an_hour_beyond_the_device_is_rejected() -> None:
    """0.5 kWh in 15 minutes under 1 kW rejects; 0.25 kWh fits."""
    assert not cooking.fits(0.5, 1.0, 0.25)
    assert cooking.fits(0.25, 1.0, 0.25)


def test_calendar() -> None:
    """1 kWh a day repeated over 365 or 366 days gives 365 or 366."""
    assert float(cooking.year_shape(365).sum()) == pytest.approx(365.0)
    assert float(cooking.year_shape(366).sum()) == pytest.approx(366.0)


def test_the_template() -> None:
    s = cooking.SHARES
    assert s.shape == (24,) and float(s.sum()) == pytest.approx(1.0)
    assert float(s[5:9].sum()) == pytest.approx(0.2)
    assert float(s[10:14].sum()) == pytest.approx(0.3)
    assert float(s[17:21].sum()) == pytest.approx(0.5)
    assert set(np.round(s[s > 0], 4).tolist()) == {0.05, 0.075, 0.125}


def test_a_negative_or_non_finite_case_energy_is_not_evaluated_never_a_negative_load(
    off: Any,
) -> None:
    for case, key in (
        ("full_electric_mixed", "block3.ecooking_full_electric_kwh_day"),
        ("measured_partial_use", "block3.ecooking_partial_use_kwh_day"),
        ("epc_stacking", "block3.ecooking_epc_kwh_person_day"),
    ):
        run = _dump(_run({**ON, "block3.ecooking_case": case, key: -1.0}))
        rec = run["ecooking"]
        assert rec["status"] == "not_evaluated", case
        assert "finite and not negative" in rec["reason"]
        assert "kwh_participant_day" not in rec
        # no cooking reaches the bundles or the residential energy
        for b in run["bundles"].values():
            assert "ecooking" not in b
    p = {
        "ecooking_full_electric_kwh_day": float("nan"),
        "ecooking_partial_use_kwh_day": float("inf"),
        "ecooking_epc_kwh_person_day": float("-inf"),
    }
    for case in ("full_electric_mixed", "measured_partial_use", "epc_stacking"):
        c = cooking.case_energy(case, PERSONS_H, p)
        assert c.kwh_day is None and c.reason and "not evaluated" in c.reason
    # a household size that is not finite gives no stacking case
    assert (
        cooking.case_energy(
            "epc_stacking", float("nan"), {"ecooking_epc_kwh_person_day": 0.155}
        ).kwh_day
        is None
    )


def test_zero_cooking_energy_is_valid_and_adds_nothing() -> None:
    c = cooking.case_energy("full_electric_mixed", None, {"ecooking_full_electric_kwh_day": 0.0})
    assert c.kwh_day == 0.0 and c.reason is None
    run = _dump(
        _run(
            {
                **ON,
                "block3.ecooking_case": "full_electric_mixed",
                "block3.ecooking_full_electric_kwh_day": 0.0,
            }
        )
    )
    assert run["ecooking"]["status"] == "computed"
    assert run["ecooking"]["kwh_participant_day"]["value"] == 0.0


def test_a_device_without_a_positive_input_power_is_not_evaluated() -> None:
    rec = _dump(_run({**ON, "block3.ecooking_device_kw": 0.0}))["ecooking"]
    assert rec["status"] == "not_evaluated"
    assert "device's input power must be finite and above zero" in rec["reason"]
    assert rec["device"]["input_kw"]["value"] is None
    assert rec["device"]["capability"].startswith("not assessed")


def test_edited_inputs_keep_their_own_tag_and_basis_in_the_record() -> None:
    # A user's 0.6 kWh a day, 0.8 kW and q 0.3 read U, never P or D
    what_if = {
        **ON,
        "block3.ecooking_case": "full_electric_mixed",
        "block3.ecooking_full_electric_kwh_day": 0.6,
        "block3.ecooking_device_kw": 0.8,
        "block3.ecooking_eligible_share": 0.3,
    }
    rec = _dump(_run(what_if))["ecooking"]
    assert rec["kwh_participant_day"]["tag"] == "user"
    assert "entered by the user as a what-if" in rec["kwh_participant_day"]["note"]
    assert rec["device"]["input_kw"]["tag"] == "user"
    assert rec["device"]["input_kw"]["value"] == 0.8
    assert rec["eligible_share"]["tag"] == "user"
    assert rec["eligible_share"]["note"].startswith("30% of the connected households eligible")
    assert "every connected household eligible" not in rec["eligible_share"]["note"].split(";")[0]
    # a measured override reads M with its note
    measured = {
        **ON,
        "block3.ecooking_case": "full_electric_mixed",
        "block3.ecooking_full_electric_kwh_day": {
            "value": 0.6,
            "measured": True,
            "note": "a site survey",
        },
    }
    rec = _dump(_run(measured))["ecooking"]
    assert rec["kwh_participant_day"]["tag"] == "measured"
    assert "a site survey" in rec["kwh_participant_day"]["note"]
    # the defaults keep P for the case and the device, D for q
    rec = _dump(_run(ON))["ecooking"]
    assert rec["kwh_participant_day"]["tag"] == "proxy"
    assert rec["device"]["input_kw"]["tag"] == "proxy"
    assert rec["eligible_share"]["tag"] == "default"


def test_the_record_says_the_stored_rows_are_baseline_selected_draws(on: Any) -> None:
    # The P10, P50 and P90 totals are the baseline's draws with their own cooking
    assert "baseline-selected" in _dump(on)["ecooking"]["draws"]
    # The rank example, by hand: baseline [1, 2, 3], participants [5, 1, 2], 1 kWh each
    base, part = np.array([1.0, 2.0, 3.0]), np.array([5.0, 1.0, 2.0])
    total = base + part
    assert total[int(np.argsort(base)[1])] == 3.0 and float(np.median(total)) == 5.0


def test_the_offer_s_top_level_carries_the_offer_s_provenance(on: Any) -> None:
    # The comparison's 500 W is the default menu's, tagged D with its basis
    top = _dump(on)["ecooking"]["device"]["top_service_level"]
    assert top["value"] == 500.0 and top["unit"] == "W"
    assert top["tag"] == "default"
    assert "default menu" in top["note"]
    assert _dump(on)["ecooking"]["device"]["top_service_level_w"] == 500.0
