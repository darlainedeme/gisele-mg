"""Hydro's tie method. The tie runs from the scheme's powerhouse to the mini-grid power house, rated
on the scheme's rating under the shared rule; the plant sees `receive = max(0, min(terminal, limit)
- losses)`; the dry gate reads after the tie; a refused tie or gate costs no solve; one ledger
charges each asset once; the line drawn is the line billed; a moved power house rates the tie
again."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import numpy as np
import pytest

from gisele.core.block6 import hydro_supply as hs
from gisele.core.block6 import supply as s6
from gisele.core.block6 import tie as tl
from gisele.core.block6 import wind_supply as ws
from gisele.core.block7.catalogue import ABC
from tests.core.test_block8_hydro import _amount
from tests.core.test_block8_hydro import _hydro as costed
from tests.core.test_hydro_sizing import BUS, CATALOGUE, P, _hydro, _inputs, _scheme, east

PR = s6.prices(CATALOGUE, P)
MONEY = s6.Money(rate=0.10, years=20, diesel_usd_l=1.82, peak_kw=40.0)
RULES = ws.tie_rules(P)
# These tests are about the tie's bill, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}
# a lossless tie that carries 1 kW, and one whose conductor loses 0.2 kW at 5 kW sent
ONE_KW = {
    "send_limit_kw": 1.0,
    "binding": "ampacity",
    "r_ohm": 0.0,
    "volts": 400.0,
    "power_factor": 0.9,
}
R_02 = 0.2 * 1000.0 * 400.0**2 / (5000.0 / 0.9) ** 2
LOSSY = {
    "send_limit_kw": 100.0,
    "binding": "ampacity",
    "r_ohm": R_02,
    "volts": 400.0,
    "power_factor": 0.9,
}


def _tie(
    powerhouse: tuple[float, float], bus: hs.Bus = BUS, rating: float = 20.0, **kw: object
) -> s6.Tied | s6.Refused:
    scheme = _scheme(powerhouse=powerhouse, rating_kw=rating, **kw)
    inp = _inputs(hydro=_hydro(schemes=(scheme,), bus=bus))
    return s6.scheme_tie(inp, P, PR, MONEY, scheme, rating, scheme.available_kw)


def test_a_same_bus_tie_delivers_what_the_terminals_send() -> None:
    t = _tie((BUS.lon, BUS.lat))
    assert isinstance(t, s6.Tied)
    assert t.record["length_m"] == 0.0 and t.electrics["r_ohm"] == 0.0 and t.npc == 0.0
    d = tl.deliver([20.0, 7.5, 0.0], t.electrics)
    assert d["status"] == tl.PASSED and np.array_equal(d["receive"], [20.0, 7.5, 0.0])


def test_a_remote_lv_tie_loses_its_conductor_s_s_squared_r_over_v_squared() -> None:
    t = _tie(east(400.0))
    assert isinstance(t, s6.Tied)
    rec, e = t.record, t.electrics
    assert rec["kind"] == "LV" and rec["length_m"] == pytest.approx(400.0, abs=0.1)
    c = next(x for x in ABC if x.name == rec["conductor"])
    r = c.r_ohm_km * rec["length_m"] / 1000.0
    assert e["r_ohm"] == pytest.approx(r, rel=1e-6)
    loss = (20_000.0 / 0.9) ** 2 * r / 400.0**2 / 1000.0
    assert tl.loss_kw(20.0, e) == pytest.approx(loss, rel=1e-9)
    # the plant sees what arrives: 20 kW less the loss at 20 kW, every day of a flat year
    assert t.receive[0] == pytest.approx(20.0 - loss, rel=1e-9) and len(t.receive) == 365
    d = rec["delivery"]
    assert d["sent_kwh_year"] == pytest.approx(20.0 * 8760, rel=1e-9)
    assert d["lost_kwh_year"] == pytest.approx(loss * 8760, abs=0.1)
    assert d["rating_delivered_kw"] == pytest.approx(20.0 - loss, abs=1e-3)
    # rated on the scheme's rating, every limit at or above it, the binding one named
    assert e["send_limit_kw"] >= 20.0 and e["binding"] in e["limits_kw"]


def test_a_mandatory_duty_over_the_limit_fails_and_only_a_declared_cap_delivers() -> None:
    # The fixture: 2 kW on a 1 kW lossless tie
    failed = tl.deliver([2.0, 2.0], ONE_KW)
    assert failed["status"] == tl.LIMIT_FAILED and "receive" not in failed
    assert (failed["required_kw"], failed["supported_kw"], failed["binding"]) == (
        2.0,
        1.0,
        "ampacity",
    )
    capped = tl.deliver([2.0, 0.5], ONE_KW, cap_kw=1.0)
    assert capped["status"] == tl.PASSED and np.array_equal(capped["receive"], [1.0, 0.5])
    # a cap above what the tie carries is still a duty the tie fails
    assert tl.deliver([2.0], ONE_KW, cap_kw=1.5)["status"] == tl.LIMIT_FAILED


def test_the_dry_gate_reads_after_the_tie() -> None:
    # The gate fixture: 5 kW before the tie, 0.2 kW lost, 4.8 kW fails a 5 kW gate
    assert tl.loss_kw(5.0, LOSSY) == pytest.approx(0.2, rel=1e-12)
    batch = _scheme(confirmed=False, gate_dry_kw=(5.0, 7.0))
    rec, fails = s6.delivered_dry(batch, LOSSY, 5.0)
    assert fails and rec["centre"]["delivered_kw"] == pytest.approx(4.8)
    assert rec["centre"]["terminals_kw"] == 5.0 and rec["centre"]["passes"] is False
    assert rec["outcome"] == hs.GATE_FAILED.format(kw=4.8, gate=5.0)
    # the guarded 33% output is a sensitivity beside it, through the same tie
    assert rec["looser"]["delivered_kw"] == pytest.approx(7.0 - tl.loss_kw(7.0, LOSSY), abs=1e-3)
    assert rec["looser"]["share"] == 0.33 and rec["looser"]["role"] == "a sensitivity"
    # a confirmed scheme reports the shortfall and is sized on the user's confirmation
    rec_c, fails_c = s6.delivered_dry(dataclasses.replace(batch, confirmed=True), LOSSY, 5.0)
    assert fails_c and rec_c["outcome"] == hs.GATE_REPORTED.format(kw=4.8, gate=5.0)
    passes, ok = s6.delivered_dry(_scheme(gate_dry_kw=(5.3, 7.0)), LOSSY, 5.0)
    assert not ok and passes["centre"]["passes"] and "outcome" not in passes


def test_a_design_only_scheme_has_a_delivered_rating_and_no_dry_power() -> None:
    s = _scheme(natural_source="none", gate_dry_kw=(None, None), powerhouse=east(400.0))
    inp = _inputs(hydro=_hydro(schemes=(s,)))
    costs = s6.scheme_costs(inp, P, PR, MONEY, s)
    assert not isinstance(costs, s6.Refused)
    *_, tied, dry = costs
    assert 0 < tied.record["delivery"]["rating_delivered_kw"] < 20.0
    for share in ("centre", "looser"):
        assert (
            dry[share]["status"] == "not_evaluated" and dry[share]["note"] == hs.DRY_NOT_EVALUATED
        )


def _no_solve(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("a refused tie or gate must cost no solve")

    monkeypatch.setattr(s6, "run_supply", boom)


@pytest.mark.parametrize(
    ("kw", "bus", "status", "why"),
    [
        ({"powerhouse": None}, BUS, "tie_not_evaluated", "powerhouse has no location"),
        ({}, None, "tie_not_evaluated", "power house's point is not known"),
        ({"confirmed": False, "gate_dry_kw": (4.0, 6.0)}, BUS, "gate_failed", "gate failure"),
    ],
)
def test_a_refused_tie_or_gate_is_not_sized_and_costs_no_solve(
    monkeypatch: pytest.MonkeyPatch,
    kw: dict[str, object],
    bus: hs.Bus | None,
    status: str,
    why: str,
) -> None:
    s = _scheme(**kw)
    inp = _inputs(hydro=hs.HydroInputs(schemes=(s,), bus=bus))
    _no_solve(monkeypatch)
    c = s6.hydro_candidate(inp, P, PR, MONEY, s, 1e9)
    assert c["status"] == status and why in c["reason"] and "sizes" not in c


def test_a_duty_no_tie_carries_is_tie_limit_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    def none_carries(*a: Any, **k: Any) -> Any:
        raise ValueError("no MV conductor carries 999.0 A over 4000 m")

    monkeypatch.setattr(s6.tl, "rated_tie", none_carries)
    s = _scheme(powerhouse=east(4000.0))
    inp = _inputs(hydro=_hydro(schemes=(s,)))
    _no_solve(monkeypatch)
    c = s6.hydro_candidate(inp, P, PR, MONEY, s, 1e9)
    assert c["status"] == "tie_limit_failed" and "no MV conductor carries" in c["reason"]


def test_an_mv_tie_bills_each_asset_once() -> None:
    t = _tie(east(1500.0))
    assert isinstance(t, s6.Tied)
    tie = t.record
    assert tie["kind"] == "MV" and tie["transformers"] == 2
    r = costed(tie=tie, asset_ageing=NO_AGEING)
    lines = [x.line for x in r.capex_lines]
    # each asset once: the line, the two end units at block 6's price each, and the scheme's
    # local board in the bill only, never in the tie; nothing of block 7's network or root
    assert len(lines) == len(set(lines))
    assert _amount(r, "hydro_tie_transformers") == pytest.approx(2 * tie["transformer_usd_each"])
    assert lines.count("hydro_board") == 1
    tie_lines = [x for x in lines if x.startswith("hydro_tie_")]
    assert not any("board" in x for x in tie_lines)
    # block 8's tie lines add to block 6's tie capex, before soft costs and tax
    assert sum(_amount(r, x) for x in tie_lines) == pytest.approx(tie["capex_usd"], abs=0.02)


def test_the_line_drawn_is_the_line_billed() -> None:
    for m in (0.0, 400.0, 1500.0):
        t = _tie(east(m))
        assert isinstance(t, s6.Tied)
        rec = t.record
        a = (rec["powerhouse"]["lon"], rec["powerhouse"]["lat"])
        b = (rec["bus"]["lon"], rec["bus"]["lat"])
        drawn = hs.straight_m(a, b)
        assert drawn == pytest.approx(rec["length_m"], abs=0.2)
        if m == 0.0:
            continue
        r = costed(tie=rec, asset_ageing=NO_AGEING)
        line = next(x for x in r.capex_lines if x.line in ("hydro_tie_cable", "hydro_tie_mv_line"))
        billed = float(line.quantity) * (1.0 if line.line == "hydro_tie_cable" else 1000.0)
        assert billed == pytest.approx(rec["length_m"], abs=1e-6)


def test_a_moved_power_house_rates_the_tie_again_and_prints_both_lengths() -> None:
    here = t0 = _tie(east(400.0))
    moved = hs.Bus(
        lon=east(900.0)[0], lat=BUS.lat, source="plot 2", moved=True, earlier=(BUS.lon, BUS.lat)
    )
    t1 = _tie(east(400.0), bus=moved)
    assert isinstance(here, s6.Tied) and isinstance(t1, s6.Tied)
    # the tie is rated to the moved bus, never inherited: a new length, losses and price
    assert t1.record["length_m"] == pytest.approx(500.0, abs=0.2)
    assert t1.record["length_earlier_root_m"] == pytest.approx(t0.record["length_m"], abs=0.2)
    assert t1.record["bus"]["note"] == hs.BUS_MOVED
    assert t1.record["delivery"]["lost_kwh_year"] != t0.record["delivery"]["lost_kwh_year"]
    assert "length_earlier_root_m" not in t0.record


def test_straight_m_is_the_great_circle() -> None:
    # one degree of latitude is about 111.2 km on the mean sphere
    assert hs.straight_m((0.0, 0.0), (0.0, 1.0)) == pytest.approx(
        hs.EARTH_M * math.radians(1.0), rel=1e-12
    )


def test_the_loss_and_limit_texts_print_the_rules_applied() -> None:
    """The loss text printed 0.90 whatever power factor the tie applied, and the limit text 5%
    and 80% whatever margin and loading."""
    rules = dataclasses.replace(RULES, power_factor=0.85, drop_max=0.04, loading=0.75)
    tie = tl.rated_tie(400.0, 20.0, CATALOGUE, rules, basis="b")
    e = tl.electrics(tie, rules)
    assert "the 0.85 power factor" in e["loss_basis"]
    assert "0.90" not in e["loss_basis"]
    assert "the 4% voltage-drop margin" in e["limit_basis"]
    assert "the 75% loading allowance" in e["limit_basis"]
    # the default rules print what they printed, byte for byte
    d = tl.electrics(tl.rated_tie(400.0, 20.0, CATALOGUE, RULES, basis="b"), RULES)
    assert "at the 0.90 power factor (D)" in d["loss_basis"]
    assert "the 5% voltage-drop margin" in d["limit_basis"]
    assert "the 80% loading allowance" in d["limit_basis"]
    assert tl.electrics({"kind": "none"}, rules)["loss_basis"] == e["loss_basis"]


def test_a_scheme_with_no_powerhouse_point_says_so_without_naming_a_block() -> None:
    s = dataclasses.replace(_scheme(), powerhouse=None)
    why = hs.tie_length(s, BUS)
    assert isinstance(why, str)
    assert why == "the scheme's powerhouse has no location"
    assert "block" not in why
    assert "block" not in hs.BUS_PROPOSED


def test_block_8_s_tie_line_ends_at_the_power_house() -> None:
    from gisele.core.block8 import costing as c8

    assert "power house" in c8.HYDRO_TIE_BASIS
    assert "outline" not in c8.HYDRO_TIE_BASIS
    assert "block 6" not in c8.HYDRO_TIE_BASIS


def test_the_detailed_engine_s_hydro_note_names_no_block() -> None:
    from gisele.core.block6 import mgpy_bridge as mb

    assert "block" not in mb.HYDRO_NOTE
    assert mb.HYDRO_NOTE.startswith("the quick sizing holds the scheme at its rating")


def test_an_unconfirmed_scheme_with_no_dry_evidence_is_not_admitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With both dry shares missing, `delivered_dry` read "not evaluated" and did not fail, so
    an unconfirmed scheme reached the solve. It now needs a computed, passing result at the
    centre share; "not evaluated" stays apart from "failed"."""
    for gate in ((None, None), (None, 7.0)):
        s = _scheme(confirmed=False, gate_dry_kw=gate, powerhouse=east(400.0))
        inp = _inputs(hydro=_hydro(schemes=(s,)))
        c = s6.scheme_costs(inp, P, PR, MONEY, s)
        assert isinstance(c, s6.Refused), gate
        assert c.status == "gate_not_evaluated" and c.status != "gate_failed"
        assert "not evaluated" in c.reason and "not admitted" in c.reason
        _no_solve(monkeypatch)
        cand = s6.hydro_candidate(inp, P, PR, MONEY, s, 1e9)
        assert cand["status"] == "gate_not_evaluated" and "sizes" not in cand
        monkeypatch.undo()
    # a confirmed scheme may still report its dry power not assessed, with no firm credit
    s = _scheme(confirmed=True, gate_dry_kw=(None, None), powerhouse=east(400.0))
    c = s6.scheme_costs(_inputs(hydro=_hydro(schemes=(s,))), P, PR, MONEY, s)
    assert not isinstance(c, s6.Refused)
    assert c[-1]["centre"]["status"] == "not_evaluated"


def test_a_rejection_keeps_both_delivered_rows_and_the_looser_pass_is_a_sensitivity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal kept only its sentence; the record now keeps both rows with their basis, and the
    looser pass admits nothing."""
    assert 6.0 - tl.loss_kw(6.0, LOSSY) == pytest.approx(5.712, abs=1e-9)
    s = _scheme(confirmed=False, gate_dry_kw=(5.0, 6.0))
    monkeypatch.setattr(
        s6, "scheme_tie", lambda *a, **k: s6.Tied({"length_m": 0.0}, 0.0, LOSSY, (5.0,) * 365)
    )
    inp = _inputs(hydro=_hydro(schemes=(s,)))
    c = s6.scheme_costs(inp, P, PR, MONEY, s)
    assert isinstance(c, s6.Refused) and c.status == "gate_failed"
    assert c.dry is not None
    centre, looser = c.dry["centre"], c.dry["looser"]
    assert centre["delivered_kw"] == pytest.approx(4.8) and centre["passes"] is False
    assert looser["delivered_kw"] == pytest.approx(5.712) and looser["passes"] is True
    assert looser["role"] == "a sensitivity" and looser["admits"] is False
    assert c.dry["basis"] == hs.DRY_BASIS
    cand = s6.hydro_candidate(inp, P, PR, MONEY, s, 1e9)
    assert cand["status"] == "gate_failed" and cand["dry"] == c.dry and "sizes" not in cand


def _drop_edge_m(kw: float, conductor: str) -> float:
    """The length at which `conductor` drops exactly the margin carrying `kw` at 400 V."""
    c = next(x for x in ABC if x.name == conductor)
    amps = tl.current_a(kw / RULES.power_factor, RULES.lv_v)
    return 1000.0 * RULES.drop_max / tl.drop_share(c, amps, 1000.0, RULES.lv_v, RULES.power_factor)


def test_the_limit_and_the_bill_read_the_unrounded_length() -> None:
    """The selector checked the full length and stored it rounded to 0.1 m, and the limit and
    block 8 read the rounded figure: a cable that just passed selection could fail its duty,
    and block 8's tie lines differed from block 6's by cents. Display rounds; nothing else."""
    edge = _drop_edge_m(20.0, "ABC 4x35")
    assert 436.0 < edge < 437.0
    m = math.floor(edge * 100) / 100.0  # 436.47 m: selected, a hair under the edge
    tie = tl.rated_tie(m, 20.0, CATALOGUE, RULES, basis="b")
    assert tie["conductor"] == "ABC 4x35" and tie["length_m"] == round(m, 1)
    assert tie["length_exact_m"] == m
    e = tl.electrics(tie, RULES)
    assert e["send_limit_kw"] >= 20.0
    assert tl.deliver([20.0], e)["status"] == tl.PASSED
    # block 8 bills the length block 6 priced, to the cent, at fractional metres
    for metres in (436.47, 1234.56, 1500.04):
        t = _tie(east(metres))
        assert isinstance(t, s6.Tied)
        r = costed(tie=t.record, asset_ageing=NO_AGEING)
        tie_lines = [x.line for x in r.capex_lines if x.line.startswith("hydro_tie_")]
        assert sum(_amount(r, x) for x in tie_lines) == pytest.approx(
            t.record["capex_usd"], abs=0.005
        )


@pytest.mark.parametrize(
    ("duty_kw", "kva", "small"), [(6.0, 10, True), (10.0, 16, True), (15.0, 25, False)]
)
def test_small_end_units_are_installed_packages(duty_kw: float, kva: int, small: bool) -> None:
    """The 10 and 16 kVA three-phase units are priced installed on their own rows. The tie
    classed them as hardware and block 8 gave them the generic transformer row, so both added
    the installation rate on top. A larger unit is priced per kVA plus its fixed cost, hardware."""
    from gisele.core.block7.catalogue import tx_row
    from gisele.core.block7.pricing import cost_of

    tie = tl.rated_tie(1500.0, duty_kw, CATALOGUE, RULES, basis="b")
    assert tie["kind"] == "MV" and tie["transformer_kva"] == kva
    costs = {k: float(v.value("central")) for k, v in CATALOGUE.items() if hasattr(v, "value")}
    row = tx_row(kva)
    assert (row is not None) is small
    ends = 2 * tie["transformer_usd_each"]
    line = tie["capex_usd"] - ends
    package = row in (tie.get("installed_package_rows") or ())
    assert package is small
    assert row not in (tie.get("installed_total_rows") or ())  # not a sourced printed total
    if small:
        assert tie["transformer_usd_each"] == pytest.approx(cost_of(costs, str(row)))
        assert row in tie["rows"] and "transformer" not in tie["rows"]
        assert tie["installed_package_usd"] == pytest.approx(ends)
        # block 6's markup without its installation share on the units, the full one on the line
        assert s6.tie_capex(tie, 1.2, 1.08) == pytest.approx(1.2 * line + 1.08 * ends, abs=0.01)
    else:
        assert "transformer" in tie["rows"] and tie["installed_package_usd"] == 0.0
        assert s6.tie_capex(tie, 1.2, 1.08) == pytest.approx(1.2 * tie["capex_usd"], abs=0.01)
    # the rated tie as block 6 prices it passes the installed markup
    inp = _inputs(hydro=_hydro(schemes=(_scheme(),)))
    priced, _ = s6.priced_rated_tie(1500.0, duty_kw, inp, P, PR, MONEY)
    im = s6.installed_markup(CATALOGUE, PR)
    assert priced["block6_capex_usd"] == pytest.approx(
        round(PR.markup * priced["hardware_usd"] + im * priced["installed_package_usd"], 2),
        abs=0.01,
    )
    # block 8: the units on their installed row, no installation share on them, and the tie
    # lines still add to block 6's capex
    from gisele.core.block8 import costing as c8
    from tests.core.test_block8 import _typical_site
    from tests.core.test_block8_hydro import LINES

    base = _typical_site()
    q = dataclasses.replace(base.quantities, hydro_bill=LINES, hydro_tie=tie, hydro_label="x")
    units = next(
        x for x in c8._hydro_lines(q, base.catalogue) if x.line == "hydro_tie_transformers"
    )
    assert units.installed is small
    r = costed(tie=tie, asset_ageing=NO_AGEING)
    tie_lines = [x.line for x in r.capex_lines if x.line.startswith("hydro_tie_")]
    assert sum(_amount(r, x) for x in tie_lines) == pytest.approx(tie["capex_usd"], abs=0.005)
