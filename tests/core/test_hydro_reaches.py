"""Each HydroRIVERS reach in the radius gets its fall on the DEM, RiverATLAS's lowest month as its
flow (or not evaluated), two abstraction cases and the gate test by test. Only a confirmed reach
becomes a scheme in a single-site study, and in a batch, with `hydro_batch_sizing` on, the reaches
that pass every test."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
import shapely

from gisele.api.sitedata import SiteData
from gisele.core.block5 import hydro_reaches as hr
from gisele.core.block5 import siting
from gisele.core.params import resolve
from gisele.core.types import Artefact, FeatureSet, Mode, Provenance, RasterWindow, Status, Tag
from tests.core.test_block5 import _inputs, data  # noqa: F401  (the module's fixture)
from tests.fixtures.sources import SOURCES_OFF

LON0, LAT0 = 35.0, -15.0
UTM = "EPSG:32736"
CELL = 0.0003  # about 32 m


def _p(**edits: object) -> dict[str, object]:
    return resolve(siting.PARAMS, {f"block5.{k}": v for k, v in edits.items()}, "block5")


def _prov(ds: str) -> Provenance:
    return Provenance(
        dataset_id=ds,
        version="test",
        mode=Mode.MIRROR,
        tag=Tag.PROXY,
        licence="test",
        attribution="test",
        uri=f"memory://{ds}",
        retrieved_at="2026-11-06T00:00:00Z",
    )


def _step_dem(drop: float = 30.0) -> Artefact[RasterWindow]:
    """Flat at 100 + `drop` m west of LON0 and at 100 m east: a reach drawn east across it
    falls exactly `drop` m."""
    n = 400
    lon0, lat_top = LON0 - n / 2 * CELL, LAT0 + n / 2 * CELL
    z = np.full((n, n), 100.0)
    z[:, : n // 2] = 100.0 + drop
    win = RasterWindow(data=z, transform=(CELL, 0.0, lon0, 0.0, -CELL, lat_top), crs="EPSG:4326")
    return Artefact(payload=win, provenance=(_prov("copernicus-glo30"),))


def _line(dy: float = 0.0, x0: float = -0.01, x1: float = 0.01) -> shapely.LineString:
    return shapely.LineString([(LON0 + x0, LAT0 + dy), (LON0 + x1, LAT0 + dy)])


def _reaches(
    *rows: tuple[int, shapely.Geometry, float, float, float],
) -> Artefact[FeatureSet | None]:
    """Reaches as the river tables reader hands them: id, line, mean, lowest and highest month."""
    n = len(rows)
    fs = FeatureSet(
        geometry=np.asarray([g for _, g, *_ in rows], dtype=object),
        columns={
            "HYRIV_ID": np.asarray([r[0] for r in rows], dtype=np.int64),
            "NEXT_DOWN": np.zeros(n, dtype=np.int64),
            "MAIN_RIV": np.asarray([r[0] for r in rows], dtype=np.int64),
            "LENGTH_KM": np.full(n, 2.0),
            "UPLAND_SKM": np.asarray([100.0 + r[0] for r in rows]),
            "ORD_STRA": np.full(n, 3, dtype=np.int16),
            "DIS_AV_CMS": np.asarray([r[2] for r in rows]),
            "dis_m3_pyr": np.asarray([r[2] for r in rows]),
            "dis_m3_pmn": np.asarray([r[3] for r in rows]),
            "dis_m3_pmx": np.asarray([r[4] for r in rows]),
            "sgr_dk_rav": np.full(n, 150.0),
        },
    )
    return Artefact(payload=fs, provenance=(_prov("hydrorivers"), _prov("riveratlas")))


OUTLINE = shapely.box(LON0 + 0.012, LAT0 - 0.002, LON0 + 0.016, LAT0 + 0.002)
GOOD = (1, _line(), 1.0, 0.5, 3.0)  # 30 m fall, 0.5 m3/s lowest month
NO_FLOW = (2, _line(dy=0.003), 0.4, 0.0, 2.0)  # a zero lowest month
FLAT = (3, _line(dy=-0.003, x0=0.002, x1=0.02), 1.0, 0.5, 3.0)  # east of the step: no fall


def test_each_reach_gets_its_fall_flow_cases_and_gate() -> None:
    reading, _ = hr.read_reaches(_reaches(GOOD, NO_FLOW, FLAT), _step_dem(), OUTLINE, UTM, _p())
    assert reading.status == "read" and reading.counted == 3
    by = {r.reach_id: r for r in reading.reaches}
    good = by[1]
    assert good.fall_m == pytest.approx(30.0, abs=0.1)
    assert good.flow.outcome == "evaluated" and good.flow.lowest_month_m3s == 0.5
    centre, looser = good.cases
    assert (centre.share, looser.share) == (0.20, 0.33)
    assert centre.residual_q30_m3s == centre.residual_q95_m3s == pytest.approx(0.1)
    # on the gross fall at 0.90 x 0.60
    assert centre.design_kw == pytest.approx(9.81 * 0.1 * 30.0 * 0.54, abs=0.01)
    # admission: (30 - 8) x 0.90 = 19.8 m; dry power on it 9.81 x 0.1 x 19.8 x 0.60 = 11.65 kW
    assert good.guarded_head_m == pytest.approx(19.8, abs=0.01)
    assert good.gate == {"head": "pass", "q95": "pass", "dry_kw": "pass", "distance": "pass"}
    assert good.outcome == "admitted" and good.label == "UNCONFIRMED"
    # a zero lowest month is not evaluated, never a failed test
    nf = by[2]
    assert nf.flow.outcome == "not_evaluated" and nf.cases == []
    assert nf.gate["head"] == "pass" and nf.gate["q95"] == nf.gate["dry_kw"] == "not_evaluated"
    assert nf.outcome == "not_evaluated"
    # no fall is a supported fail of the head test
    flat = by[3]
    assert flat.fall_m == 0.0 and flat.gate["head"] == "fail" and flat.outcome == "fails"
    assert (reading.admitted, reading.not_evaluated, reading.fails) == (1, 1, 1)
    # admitted first
    assert reading.reaches[0].reach_id == 1
    # a single-site study with nothing confirmed sizes nothing
    assert reading.schemes == [] and reading.confirmed_reach is None


def test_a_known_answer_through_a_confirmed_scheme_with_no_cap() -> None:
    # The case: 2.2 m3/s at 36.3 m, efficiency 0.8 on that head, gives 125.35 kW at 20% and 206.82
    # kW at 33%; a design flow of 2.088 m3/s rates about 595 kW, and no cap refuses it
    p = _p(
        hydro_reach=1,
        hydro_head_m=36.3,
        hydro_natural_flow_m3s=2.2,
        hydro_design_flow_m3s=2.088,
        hydro_efficiency=0.8,
        hydro_retained_head=1.0,
    )
    reading, warnings = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, p)
    assert not warnings
    (s,) = reading.schemes
    assert s.confirmed and s.label == "confirmed by the user" and s.tag == Tag.USER
    assert (s.head_source, s.natural_source, s.design_source) == ("user", "user", "user")
    assert s.rating_kw == pytest.approx(9.81 * 2.088 * 36.3 * 0.8, abs=0.01)
    assert 590 < s.rating_kw < 600 and s.in_cost_range and s.reason is None
    assert len(s.available_kw) == 365
    assert all(x == pytest.approx(125.35, abs=0.005) for x in s.available_kw)
    assert all(x == pytest.approx(206.82, abs=0.005) for x in s.available_kw_looser)
    assert s.dry_kw == pytest.approx(125.35, abs=0.005) and s.firm_credit_kw == 0.0
    assert set(s.rating_kw_beside) == {"0.44", "0.67"}


def test_a_confirmed_reach_alone_does_not_size_until_its_flow_is_confirmed() -> None:
    # The user enters a natural flow or a design take, or explicitly accepts the RiverATLAS figure
    # shown with its label
    alone, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(hydro_reach=1))
    assert alone.schemes == [] and hr.NO_CONFIRMED_FLOW in (alone.confirmed_note or "")
    reading, _ = hr.read_reaches(
        _reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(hydro_reach=1, hydro_accept_proxy=True)
    )
    (s,) = reading.schemes
    assert (s.head_source, s.natural_source, s.design_source) == (
        "glo30",
        "riveratlas_lowest_month",
        "residual_q30",
    )
    assert s.natural_label.startswith("accepted by the user: Provisional hydro flow.")
    assert s.gross_head_m == pytest.approx(30.0, abs=0.1) and s.design_flow_m3s == pytest.approx(
        0.1
    )
    # full precision for block 6: the rating is the power at the unrounded design and head
    assert s.rating_kw == float(hr.hf.power_kw(s.design_flow_m3s, s.gross_head_m, 0.60, 0.90))
    # flat at its design power on a constant series
    assert all(x == pytest.approx(s.rating_kw) for x in s.available_kw)
    assert s.penstock_m is not None and 0 < s.penstock_m <= 1000.0
    # The handoff: the looser share's own design, its residual Q30 at 0.33
    assert s.design_flow_looser_m3s == pytest.approx(0.165)
    assert s.rating_kw_looser == pytest.approx(9.81 * 0.165 * s.gross_head_m * 0.54)
    assert all(x == pytest.approx(s.rating_kw_looser) for x in s.available_kw_looser_design)
    assert s.shadow_outcome == "admitted"


def test_a_rating_outside_the_cost_models_range_is_marked_for_refusal() -> None:
    # 9.81 x 6.0 m3/s x 36.3 m x 0.54 = 1,154 kW
    p = _p(hydro_reach=1, hydro_head_m=36.3, hydro_natural_flow_m3s=40.0, hydro_design_flow_m3s=6.0)
    reading, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, p)
    (s,) = reading.schemes
    assert s.rating_kw > 1000 and not s.in_cost_range
    assert s.reason is not None and "1 to 1000 kWe" in s.reason


def test_a_confirmed_reach_with_no_flow_or_out_of_reach_sizes_nothing_and_says_why() -> None:
    reading, warnings = hr.read_reaches(
        _reaches(NO_FLOW), _step_dem(), OUTLINE, UTM, _p(hydro_reach=2)
    )
    assert reading.schemes == [] and hr.NO_CONFIRMED_FLOW in (reading.confirmed_note or "")
    assert warnings
    # where RiverATLAS reads not evaluated, accepting it is not enough: only an entered flow
    accepted, _ = hr.read_reaches(
        _reaches(NO_FLOW), _step_dem(), OUTLINE, UTM, _p(hydro_reach=2, hydro_accept_proxy=True)
    )
    assert accepted.schemes == [] and "only an entered flow" in (accepted.confirmed_note or "")
    far, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(hydro_reach=99))
    assert far.schemes == [] and "not within" in (far.confirmed_note or "")
    # a user flow sizes a reach whose source reads not evaluated
    user, _ = hr.read_reaches(
        _reaches(NO_FLOW), _step_dem(), OUTLINE, UTM, _p(hydro_reach=2, hydro_natural_flow_m3s=2.2)
    )
    assert len(user.schemes) == 1 and user.schemes[0].natural_source == "user"


def test_only_a_batch_with_its_switch_on_sizes_the_reaches_that_pass() -> None:
    rows = _reaches(GOOD, NO_FLOW, FLAT)
    off, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(), batch=True)
    assert off.schemes == []
    single, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_batch_sizing=True))
    assert single.schemes == []
    on, _ = hr.read_reaches(
        rows, _step_dem(), OUTLINE, UTM, _p(hydro_batch_sizing=True), batch=True
    )
    assert [s.reach_id for s in on.schemes] == [1]
    assert not on.schemes[0].confirmed and on.schemes[0].label == "UNCONFIRMED"
    # a confirmed reach is a single-site input: a batch ignores it, switch on or off
    for sizing in (False, True):
        b, _ = hr.read_reaches(
            rows,
            _step_dem(),
            OUTLINE,
            UTM,
            _p(hydro_reach=1, hydro_natural_flow_m3s=2.2, hydro_batch_sizing=sizing),
            batch=True,
        )
        assert not any(x.confirmed for x in b.schemes)
        assert "a batch ignores it" in (b.confirmed_note or "")


def test_missing_tables_or_dem_read_not_evaluated_never_no_reach() -> None:
    missing = Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note="no cut")
    reading, warnings = hr.read_reaches(missing, _step_dem(), OUTLINE, UTM, _p())
    assert reading.status == "not_evaluated" and reading.reason == "no cut" and warnings
    none, _ = hr.read_reaches(None, _step_dem(), OUTLINE, UTM, _p())
    assert none.status == "not_evaluated"
    away = (5, shapely.LineString([(LON0 + 0.5, LAT0), (LON0 + 0.6, LAT0)]), 1.0, 0.5, 3.0)
    empty, _ = hr.read_reaches(_reaches(away), _step_dem(), OUTLINE, UTM, _p())
    assert empty.status == "no_reach" and empty.reaches == []
    no_dem, w = hr.read_reaches(_reaches(GOOD), None, OUTLINE, UTM, _p())
    (r,) = no_dem.reaches
    assert r.fall_m is None and r.gate["head"] == "not_evaluated" and w


def test_block_5_reads_the_reaches_only_with_the_switch_on(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    assert off.hydro_reaches is None and "hydro_reaches" not in off.model_dump(mode="json")
    assert not any(k in off.parameters for k in hr.PARAMS)
    on = siting.run_siting(
        _inputs(
            data,
            assumptions={"block5.hydro_option": True},
            water_hydro=data.get("water").payload,
            dem_hydro=data.get("dem"),
        )
    )
    assert on.hydro_reaches is not None and on.hydro_reaches.status == "not_evaluated"
    # the proposal's switch is on by default, so it is recorded with the reading's
    assert set(hr.PARAMS) <= set(on.parameters)
    # and it stays out while it is off, so the output is the default's
    no_propose = siting.run_siting(
        _inputs(
            data,
            assumptions={"block5.hydro_option": True, "block5.hydro_propose": False},
            water_hydro=data.get("water").payload,
            dem_hydro=data.get("dem"),
        )
    )
    assert set(hr.PARAMS) - {"hydro_propose"} <= set(no_propose.parameters)
    assert "hydro_propose" not in no_propose.parameters


def _valley_dem() -> Artefact[RasterWindow]:
    """A valley along LAT0 falling east at 5 m a km, its sides rising 0.5 m a metre."""
    n = 400
    lon0, lat_top = LON0 - n / 2 * CELL, LAT0 + n / 2 * CELL
    cols, rows = np.arange(n), np.arange(n)
    east_m = (cols + 0.5 - n / 2) * CELL * 111_320.0 * np.cos(np.radians(LAT0))
    north_m = (n / 2 - rows - 0.5) * CELL * 110_574.0
    z = 100.0 - 0.005 * east_m[None, :] + 0.5 * np.abs(north_m)[:, None]
    win = RasterWindow(data=z, transform=(CELL, 0.0, lon0, 0.0, -CELL, lat_top), crs="EPSG:4326")
    return Artefact(payload=win, provenance=(_prov("copernicus-glo30"),))


def test_a_line_on_the_valley_side_reads_the_floor_with_its_own_read_beside() -> None:
    # a 15-arc-second line wanders onto the valley side and back, about 50 m off the axis
    pts = [(LON0 - 0.01 + 0.0015 * i, LAT0 + (0.00045 if i % 2 else 0.0)) for i in range(15)]
    zig = (7, shapely.LineString(pts), 1.0, 0.5, 3.0)
    reading, _ = hr.read_reaches(_reaches(zig), _valley_dem(), OUTLINE, UTM, _p())
    (r,) = reading.reaches
    assert r.line_fall_m is not None and r.fall_m is not None
    # the floor reads about the valley's 5 m a km over the stretch; the line's own pixels add
    # the climbs onto the side
    assert r.fall_m == pytest.approx(5.0 * (r.over_m or 0) / 1000.0, abs=2.0)
    assert r.line_fall_m > r.fall_m + 15.0
    line_only, _ = hr.read_reaches(
        _reaches(zig), _valley_dem(), OUTLINE, UTM, _p(hydro_floor_m=0.0)
    )
    assert line_only.reaches[0].fall_m == r.line_fall_m


def test_a_design_take_alone_sizes_at_its_rating_with_the_abstraction_limit_not_tested() -> None:
    # A take with no natural flow beside it is a confirmed design input, out
    # of the natural-flow gate; it sizes even where the flow source reads not evaluated, and the
    # source never limits it where it reads a flow
    take = {"hydro_head_m": 36.3, "hydro_design_flow_m3s": 2.088, "hydro_efficiency": 0.8}
    for rows, reach in ((_reaches(NO_FLOW), 2), (_reaches(GOOD), 1)):
        reading, _ = hr.read_reaches(rows, _step_dem(), OUTLINE, UTM, _p(hydro_reach=reach, **take))
        (s,) = reading.schemes
        assert s.natural_source == "none" and s.design_source == "user"
        assert not s.abstraction_tested and not s.take_exceeds_allowance
        assert "abstraction limit not tested" in (s.abstraction_note or "")
        assert all(x == pytest.approx(s.rating_kw) for x in s.available_kw)
        assert s.available_kw_looser == s.available_kw and s.firm_credit_kw == 0.0


def test_a_take_above_the_allowed_share_is_held_to_it_and_flagged() -> None:
    # 2.088 m3/s against 20% of 2.2 (0.44 m3/s) is held to 125.35 kW and flagged;
    # 0.3 m3/s, inside the share, is not
    def scheme(design: float) -> hr.Scheme:
        p = _p(
            hydro_reach=1,
            hydro_head_m=36.3,
            hydro_natural_flow_m3s=2.2,
            hydro_design_flow_m3s=design,
            hydro_efficiency=0.8,
            hydro_retained_head=1.0,
        )
        reading, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, p)
        (s,) = reading.schemes
        return s

    over = scheme(2.088)
    assert over.abstraction_tested and over.take_exceeds_allowance
    assert "exceeds the allowed abstraction" in (over.abstraction_note or "")
    assert "on 365 of 365 days" in (over.abstraction_note or "")
    inside = scheme(0.3)
    assert not inside.take_exceeds_allowance and inside.abstraction_note is None


def test_an_accepted_proxy_with_a_design_take_keeps_the_proxy_and_holds_the_take() -> None:
    # Accepting the RiverATLAS figure is an explicit natural-flow choice, so a design take beside it
    # is held to the allowance and flagged, never design-only; the lowest month 0.5 m3/s allows 20%
    # of it, 0.1 m3/s, and 0.3 m3/s exceeds it every day
    take = {"hydro_reach": 1, "hydro_design_flow_m3s": 0.3}
    reading, _ = hr.read_reaches(
        _reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(hydro_accept_proxy=True, **take)
    )
    (s,) = reading.schemes
    assert s.natural_source == "riveratlas_lowest_month" and s.design_source == "user"
    assert (s.natural_label or "").startswith("accepted by the user")
    assert s.abstraction_tested and s.take_exceeds_allowance
    assert "exceeds the allowed abstraction" in (s.abstraction_note or "")
    assert "on 365 of 365 days" in (s.abstraction_note or "")
    # dispatch held to the 0.1 m3/s allowance, below the 0.3 m3/s take's rating
    assert max(s.available_kw) < s.rating_kw
    assert max(s.available_kw) == pytest.approx(s.rating_kw / 3.0, rel=1e-6)
    # without the acceptance the same take is design-only, its abstraction limit not tested
    alone, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, _p(**take))
    (d,) = alone.schemes
    assert d.natural_source == "none" and not d.abstraction_tested


def test_a_pair_holds_the_take_to_the_accepted_allowance() -> None:
    # Accept a 2.2 m3/s proxy and enter 2.088 m3/s; the centre allowance is 0.44 m3/s, so the output
    # is 125.35 kW and the take is flagged, never run at 2.088
    reach = (9, _line(), 5.0, 2.2, 10.0)
    p = _p(
        hydro_reach=9,
        hydro_accept_proxy=True,
        hydro_design_flow_m3s=2.088,
        hydro_head_m=36.3,
        hydro_efficiency=0.8,
        hydro_retained_head=1.0,
    )
    reading, _ = hr.read_reaches(_reaches(reach), _step_dem(), OUTLINE, UTM, p)
    (s,) = reading.schemes
    assert s.natural_source == "riveratlas_lowest_month" and s.take_exceeds_allowance
    assert max(s.available_kw) == pytest.approx(9.81 * 0.44 * 36.3 * 0.8, abs=0.01)
    assert max(s.available_kw) == pytest.approx(125.35, abs=0.01)


def test_a_floor_pass_over_centreline_nodata_reads_survey_needed() -> None:
    # The line's own pixels read no data where the floor's search box still finds cells; the floor's
    # 30 m alone never passes the head, and the endpoints keep the line's missing elevation as None
    # rather than failing the reading
    dem = _step_dem()
    z = dem.payload.data.copy()
    z[198:202, :] = np.nan
    holed = Artefact(payload=replace(dem.payload, data=z), provenance=dem.provenance)
    reading, _ = hr.read_reaches(_reaches(GOOD), holed, OUTLINE, UTM, _p())
    (r,) = reading.reaches
    assert r.fall_m == pytest.approx(30.0, abs=0.1) and r.line_fall_m is None
    assert r.gate["head"] == "not_evaluated" and r.head_note == hr.SURVEY_NO_LINE
    assert r.outcome == "not_evaluated"
    assert r.intake is not None and r.intake["z_line_m"] is None
    assert r.intake["z_read_m"] == pytest.approx(130.0)
    # with both reads present the same 30 m step passes, as before
    whole, _ = hr.read_reaches(_reaches(GOOD), dem, OUTLINE, UTM, _p())
    assert whole.reaches[0].gate["head"] == "pass"


def test_the_gate_compares_unrounded_values() -> None:
    # A residual Q95 of 0.0049996 m3/s rounds to 0.005 but fails the 0.005 m3/s test; at a 200 m
    # fall its dry power on the guarded head still clears 5 kW
    q95 = 0.0049996
    low = (8, _line(), 0.1, q95 / 0.20, 0.2)
    reading, _ = hr.read_reaches(_reaches(low), _step_dem(200.0), OUTLINE, UTM, _p())
    (r,) = reading.reaches
    assert r.cases[0].residual_q95_m3s == pytest.approx(0.005, abs=1e-9)  # the display rounds
    assert r.gate["q95"] == "fail" and r.gate["dry_kw"] == "pass" and r.outcome == "fails"


def _neighbour_dem() -> Artefact[RasterWindow]:
    """A plane falling east at 15 m a km along LAT0, with a deeper channel about 50 m north of
    it that falls 8 m a km more: the floor's search box reaches it, the line doesn't."""
    n = 400
    lon0, lat_top = LON0 - n / 2 * CELL, LAT0 + n / 2 * CELL
    cols = np.arange(n)
    east_m = (cols + 0.5 - n / 2) * CELL * 111_320.0 * np.cos(np.radians(LAT0))
    z = np.repeat((100.0 - 0.015 * east_m)[None, :], n, axis=0)
    z[197:199, :] -= 5.0 + 0.008 * (east_m - east_m.min())[None, :]
    win = RasterWindow(data=z, transform=(CELL, 0.0, lon0, 0.0, -CELL, lat_top), crs="EPSG:4326")
    return Artefact(payload=win, provenance=(_prov("copernicus-glo30"),))


def test_a_head_pass_on_the_floor_alone_reads_survey_needed() -> None:
    # The floor's raised fall comes from where the search lands, so admission never gains from it
    reading, _ = hr.read_reaches(_reaches(GOOD), _neighbour_dem(), OUTLINE, UTM, _p())
    (r,) = reading.reaches
    assert r.line_fall_m is not None and r.fall_m is not None
    assert r.line_fall_m < 19.11 <= r.fall_m  # the line fails the head, the floor alone passes
    assert r.gate["head"] == "not_evaluated" and r.head_note == hr.SURVEY
    assert r.outcome != "admitted"
    # the guarded head is the smaller fall's
    assert r.guarded_head_m == pytest.approx((r.line_fall_m - 8.0) * 0.90, abs=0.1)
    # with the floor off, the line's own read fails the head test outright
    line_only, _ = hr.read_reaches(
        _reaches(GOOD), _neighbour_dem(), OUTLINE, UTM, _p(hydro_floor_m=0.0)
    )
    assert line_only.reaches[0].gate["head"] == "fail"
    assert line_only.floor_search is None


def test_the_floor_s_search_box_and_both_endpoint_elevations_are_printed() -> None:
    reading, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, _p())
    box = reading.floor_search
    assert box is not None and box["cells_x"] == 2 and box["cells_y"] == 2
    # a 60 m setting searches up to the box's corner, about 92 m away on the diagonal
    assert box["half_x_m"] > 60.0 and box["furthest_m"] > 85.0
    (r,) = reading.reaches
    assert r.intake is not None and set(r.intake) == {"lon", "lat", "z_line_m", "z_read_m"}
    # the shadow gate reads the same tests at the looser share
    assert set(r.shadow_gate) == set(r.gate) and r.shadow_outcome == "admitted"
