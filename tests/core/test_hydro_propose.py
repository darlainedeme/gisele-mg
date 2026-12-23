"""The tool proposes a river reach, by the Study options switch `block5.hydro_propose`. With it on,
the reading ranks the reaches near the site, numbers them 1 to N and proposes the first. A proposed
reach that passes every test of the gate is handed to block 6 as an unconfirmed scheme, labelled
proposed, so it is sized beside the run and never becomes the run's sizing until the user confirms
it. One that doesn't says why in one plain sentence. Off, the reading is the default's, byte for
byte."""

from __future__ import annotations

import json

import numpy as np
import shapely

from gisele.core.block5 import hydro_reaches as hr
from tests.core.test_hydro_reaches import (
    FLAT,
    GOOD,
    NO_FLOW,
    OUTLINE,
    UTM,
    _line,
    _p,
    _reaches,
    _step_dem,
)

# a country that holds every reach of these tests: the border rule's own tests are below
EVERYWHERE = hr.Country(name="Mozambique", land_m=shapely.box(-1e8, -1e8, 1e8, 1e8))

# a second passing reach with less water: the same 30 m fall, a lowest month of 0.3 m3/s,
# 6.99 kW dry-season power on its guarded head against GOOD's 11.65
SMALLER = (4, _line(dy=0.0015), 0.6, 0.3, 2.0)


def _dump(reading: hr.ReachesReading) -> str:
    return json.dumps(reading.model_dump(mode="json"), sort_keys=True)


def test_off_the_reading_is_the_flips_byte_for_byte() -> None:
    rows = _reaches(GOOD, NO_FLOW, FLAT, SMALLER)
    off, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_propose=False))
    data = off.model_dump(mode="json")
    assert "proposal" not in data and all("rank" not in r for r in data["reaches"])
    assert off.schemes == []
    # On by default, the default reading is the switch on's, byte for byte
    default, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p())
    on, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_propose=True))
    assert _dump(default) == _dump(on) != _dump(off)


def test_the_order_passes_first_by_dry_power_then_not_evaluated_then_fails() -> None:
    reading, _ = hr.read_reaches(
        _reaches(FLAT, NO_FLOW, SMALLER, GOOD),
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True),
        country=EVERYWHERE,
    )
    order = [r.reach_id for r in reading.reaches]
    # the two that pass, the larger dry-season power first; then the one not evaluated;
    # then the one that fails
    assert order == [1, 4, 2, 3]
    assert [r.rank for r in reading.reaches] == [1, 2, 3, 4]
    good, smaller = reading.reaches[0], reading.reaches[1]
    assert good.cases[0].dry_kw > smaller.cases[0].dry_kw  # type: ignore[operator]


def test_a_passing_proposal_is_sized_beside_the_run_never_confirmed() -> None:
    reading, _ = hr.read_reaches(
        _reaches(GOOD, NO_FLOW, FLAT),
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True),
        country=EVERYWHERE,
    )
    prop = reading.proposal
    assert prop is not None and prop.reach_id == 1 and prop.rank == 1
    assert prop.status == "sized" and prop.needs == "confirmation"
    assert "sized beside the run" in prop.sentence and "Confirm it" in prop.sentence
    (scheme,) = reading.schemes
    assert scheme.reach_id == 1 and not scheme.confirmed and scheme.label == hr.PROPOSED
    # on the reach's own provisional flow, RiverATLAS's lowest month
    assert scheme.natural_source == "riveratlas_lowest_month"
    assert f"{scheme.rating_kw:,.1f} kW" in prop.sentence


def test_a_proposal_with_no_usable_flow_is_not_sized_and_asks_for_one() -> None:
    reading, _ = hr.read_reaches(
        _reaches(NO_FLOW, FLAT),
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True),
        country=EVERYWHERE,
    )
    prop = reading.proposal
    assert prop is not None and prop.reach_id == 2 and prop.status == "not_sized"
    assert prop.needs == "flow"
    assert "The river data gives no usable dry-season flow here" in prop.sentence
    assert reading.schemes == []


def test_a_proposal_too_far_says_so_in_kilometres() -> None:
    # GOOD's powerhouse sits about 1.3 km from the outline: a 1 km gate puts it past
    reading, _ = hr.read_reaches(
        _reaches(GOOD),
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True, hydro_gate_distance_m=1000.0),
        country=EVERYWHERE,
    )
    assert reading.reaches[0].gate["distance"] == "fail"
    prop = reading.proposal
    assert prop is not None and prop.status == "not_sized" and prop.needs == "other_reach"
    assert "km from the site, beyond the 1 km a scheme may be" in prop.sentence


def test_a_flat_proposal_names_the_fall_it_needs() -> None:
    reading, _ = hr.read_reaches(
        _reaches(FLAT), _step_dem(), OUTLINE, UTM, _p(hydro_propose=True), country=EVERYWHERE
    )
    prop = reading.proposal
    assert prop is not None and prop.status == "not_sized"
    # 10 m guarded over 0.90 retained, plus the 8 m guard: 19.111 m, printed to two decimals so a
    # fall of 19.05 m never reads as clearing a "19 m" need
    assert "below the 19.11 m a scheme needs here" in prop.sentence


def test_a_confirmed_reach_keeps_the_numbers_and_takes_no_proposal() -> None:
    reading, _ = hr.read_reaches(
        _reaches(GOOD, SMALLER),
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True, hydro_reach=4, hydro_natural_flow_m3s=1.0),
    )
    assert [r.rank for r in reading.reaches] == [1, 2]
    assert reading.proposal is None
    assert [(s.reach_id, s.confirmed) for s in reading.schemes] == [(4, True)]


def test_a_batch_never_proposes() -> None:
    reading, _ = hr.read_reaches(
        _reaches(GOOD),
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True),
        country=EVERYWHERE,
        batch=True,
    )
    assert reading.proposal is None and reading.schemes == []
    assert all(r.rank is None for r in reading.reaches)


def test_the_proposal_order_breaks_ties_on_the_lower_id() -> None:
    a = hr.Reach.model_validate(
        {
            **_reach_fields(),
            "reach_id": 9,
        }
    )
    b = a.model_copy(update={"reach_id": 7})
    assert [r.reach_id for r in hr.proposal_order([a, b], 0.2)] == [7, 9]


def _reach_fields() -> dict[str, object]:
    reading, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, _p())
    return reading.reaches[0].model_dump()


def test_the_sentences_carry_no_internal_names() -> None:
    texts = []
    cases = [
        ((GOOD,), {}),
        ((NO_FLOW,), {}),
        ((FLAT,), {}),
        ((GOOD,), {"hydro_gate_distance_m": 1000.0}),
    ]
    for rows, extra in cases:
        reading, _ = hr.read_reaches(
            _reaches(*rows),
            _step_dem(),
            OUTLINE,
            UTM,
            _p(hydro_propose=True, **extra),
            country=EVERYWHERE,
        )
        assert reading.proposal is not None
        texts.append(reading.proposal.sentence)
    for t in texts:
        assert "hydro_" not in t
    assert np.all([t.endswith(".") for t in texts])


def test_a_proposal_failing_the_flow_test_names_the_flow_not_the_power() -> None:
    fields = _reach_fields()
    reach = hr.Reach.model_validate(fields)
    cases = [c.model_copy(update={"residual_q95_m3s": 0.0049}) for c in reach.cases]
    reach = reach.model_copy(
        update={
            "outcome": "fails",
            "gate": {**reach.gate, "q95": "fail", "dry_kw": "pass"},
            "cases": cases,
        }
    )
    sentence, needs = hr._why_not(reach, _p(hydro_propose=True), cases[0].share)
    assert needs == "flow"
    assert "0.0049 m3/s" in sentence and "below the 0.005 m3/s a scheme needs" in sentence
    assert "kW" not in sentence
    # the power test failing alone still names the power
    power = reach.model_copy(update={"gate": {**reach.gate, "q95": "pass", "dry_kw": "fail"}})
    sentence, _ = hr._why_not(power, _p(hydro_propose=True), cases[0].share)
    assert "would make under 5 kW" in sentence


def test_a_proposal_outside_the_priced_range_is_not_sized(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The cost model prices 1 to 1,000 kWe. A passing reach whose rating falls outside it, at
    20 m and 50 m3/s 1,059.48 kW, is proposed but not sized, and hands block 6 no scheme."""
    real = hr._scheme

    def big(*a, **kw):  # type: ignore[no-untyped-def]
        s, why = real(*a, **kw)
        assert s is not None
        return s.model_copy(update={"rating_kw": 1059.48, "in_cost_range": False}), why

    monkeypatch.setattr(hr, "_scheme", big)
    reading, _ = hr.read_reaches(
        _reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(hydro_propose=True), country=EVERYWHERE
    )
    prop = reading.proposal
    assert prop is not None and prop.status == "not_sized" and prop.needs == "other_reach"
    assert "1,059.5 kW" in prop.sentence and "1 to 1,000 kWe" in prop.sentence
    assert reading.schemes == []


def test_a_proposal_says_confirming_submits_it_for_comparison() -> None:
    """Confirming a reach submits its scheme for comparison with the run's other options; it
    does not make it the run's sizing, which the complete cost decides."""
    reading, _ = hr.read_reaches(
        _reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(hydro_propose=True), country=EVERYWHERE
    )
    prop = reading.proposal
    assert prop is not None
    assert "submit it for comparison" in prop.sentence
    assert "run's sizing" not in prop.sentence
    text = hr.PARAMS["hydro_propose"].basis
    assert "until you confirm it" not in text and "for comparison" in text


# the border rule


def _ends(reading: hr.ReachesReading, rid: int) -> tuple[shapely.Point, shapely.Point]:
    from gisele.core.geometry import WGS84, project

    r = next(x for x in reading.reaches if x.reach_id == rid)
    assert r.intake is not None and r.powerhouse is not None
    return (
        project(shapely.Point(r.intake["lon"], r.intake["lat"]), WGS84, UTM),
        project(shapely.Point(r.powerhouse["lon"], r.powerhouse["lat"]), WGS84, UTM),
    )


def test_the_border_side_inside_at_500_m_beyond_and_unlocated() -> None:
    ends = (shapely.Point(0.0, 0.0), shapely.Point(1000.0, 0.0))
    land = shapely.box(-5000.0, -5000.0, 2000.0, 5000.0)
    assert hr.border_side(ends, hr.Country("Mozambique", land)) == ("inside", None)
    # the farther end exactly 500 m outside the land border: within the rule
    at = hr.Country("Mozambique", shapely.box(-5000.0, -5000.0, 500.0, 5000.0))
    side, note = hr.border_side(ends, at)
    assert side == "near" and note == "within 500 m of the border of Mozambique"
    beyond = hr.Country("Mozambique", shapely.box(-5000.0, -5000.0, 499.9, 5000.0))
    side, note = hr.border_side(ends, beyond)
    assert side == "across" and note is not None and "outside Mozambique" in note
    side, note = hr.border_side(None, at)
    assert (
        side == "unlocated"
        and note == "its intake or powerhouse is not located, so it is not proposed"
    )
    side, note = hr.border_side(ends, None)
    assert side == "no_boundary" and note is not None and "no reach is proposed" in note


def test_a_reach_across_the_border_is_listed_and_numbered_but_not_proposed() -> None:
    north = (5, _line(dy=0.012), 0.6, 0.3, 2.0)  # about 1.3 km north, less water than GOOD
    rows = _reaches(GOOD, north)
    first, _ = hr.read_reaches(
        rows, _step_dem(), OUTLINE, UTM, _p(hydro_propose=True), country=EVERYWHERE
    )
    assert first.proposal is not None and first.proposal.reach_id == 1
    # the country's land starts 800 m north of GOOD's two ends and holds the northern reach's
    good, upper = _ends(first, 1), _ends(first, 5)
    edge = max(p.y for p in good) + 800.0
    assert min(p.y for p in upper) > edge
    land = shapely.box(-1e8, edge, 1e8, 1e8)
    reading, _ = hr.read_reaches(
        rows,
        _step_dem(),
        OUTLINE,
        UTM,
        _p(hydro_propose=True),
        country=hr.Country("Mozambique", land),
    )
    # filtered before the ranking: the northern reach is reach 1 and proposed, GOOD keeps a
    # number after it, with its note
    assert [(r.reach_id, r.rank, r.border) for r in reading.reaches] == [
        (5, 1, "inside"),
        (1, 2, "across"),
    ]
    assert reading.proposal is not None and reading.proposal.reach_id == 5
    across = next(r for r in reading.reaches if r.reach_id == 1)
    assert (
        across.border_note is not None
        and "across the border, outside Mozambique" in across.border_note
    )
    assert [s.reach_id for s in reading.schemes] == [5]


def test_no_boundary_or_no_proposable_reach_proposes_nothing_and_says_why() -> None:
    rows = _reaches(GOOD, SMALLER)
    none, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_propose=True))
    assert none.proposal is None and none.schemes == []
    assert none.proposal_note is not None and "boundary is not available" in none.proposal_note
    # still listed and numbered
    assert [r.rank for r in none.reaches] == [1, 2]
    far = hr.Country("Mozambique", shapely.box(-1e8, -1e8, -1e7, -1e7))
    away, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_propose=True), country=far)
    assert away.proposal is None and away.schemes == []
    assert away.proposal_note == (
        "no reach is proposed: none has its intake and its powerhouse in Mozambique or within "
        "500 m of its border"
    )
    # off, the border rule reads nothing and writes nothing
    off, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_propose=False), country=far)
    data = off.model_dump(mode="json")
    assert "proposal_note" not in data and all("border" not in r for r in data["reaches"])


def test_a_confirmed_reach_across_the_border_keeps_its_sizing_and_says_so() -> None:
    far = hr.Country("Mozambique", shapely.box(-1e8, -1e8, -1e7, -1e7))
    p = _p(
        hydro_reach=1, hydro_head_m=36.3, hydro_natural_flow_m3s=2.2, hydro_design_flow_m3s=2.088
    )
    reading, _ = hr.read_reaches(_reaches(GOOD, FLAT), _step_dem(), OUTLINE, UTM, p, country=far)
    (s,) = reading.schemes
    assert s.confirmed and s.reach_id == 1
    assert s.border_note is not None
    assert "outside Mozambique" in s.border_note and hr.CONSENT in s.border_note
    # inside, no note, and the record keeps its bytes
    inside, _ = hr.read_reaches(
        _reaches(GOOD, FLAT), _step_dem(), OUTLINE, UTM, p, country=EVERYWHERE
    )
    assert "border_note" not in inside.schemes[0].model_dump(mode="json")
