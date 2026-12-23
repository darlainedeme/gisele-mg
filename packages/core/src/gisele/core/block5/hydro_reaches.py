"""The river reaches near a site and the schemes block 6 may size, read with `block5.hydro_option`.

Every HydroRIVERS reach within the hydro reading's radius of the outline, with:

- HydroRIVERS' lines are traced on a 15-arc-second grid, about 460 m, so a line read pixel by pixel
  climbs the valley's sides: on the 19 batch sites the line's own pixels gave falls 2 to 15 times
  RiverATLAS's reach gradient, and up to 43 m in a kilometre on a river of 2,838 km2 (a placeholder,
  D). The line's own read is kept beside it. One reach at a time, so a head never spans a confluence
  and the flow it is paired with is that reach's own;
- **its flow** from the flow module (`hydro_flow`): RiverATLAS's lowest month repeated
  daily, or "not evaluated" with the reason, never dry and never the mean;
- **two abstraction cases**, the centre share (0.20) and the looser one (0.33), each with its
  residual Q30 and Q95 and the power they make;
- **the gate**, test by test: the guarded head at least 10 m, the residual Q95 at least 0.005 m3/s,
  the dry-season power on the guarded head at least 5 kW, the powerhouse at most 5,000 m from the
  outline. A missing input reads "not evaluated", never a failed test. Every pass is labelled
  UNCONFIRMED.

**Schemes** are what block 6 may size:

- in a single-site study, only the reach the user confirmed (`hydro_reach`), with the head, natural
  flow and design flow the user entered where given;
- in a batch, with `hydro_batch_sizing` on (off by default), every reach that passes each test of
the gate, labelled unconfirmed.

A scheme's rating is its design flow over its gross head at the efficiency and retained head, with
no cap in kW: the share limits what is taken each day instead, so the power available each day is
the rating or what the day's residual flow makes, whichever is smaller. A rating outside the cost
model's 1 to 1,000 kWe says so here and is refused by the sizing. Firm credit is zero.

Every setting is a placeholder (D) until the validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final, Literal

import numpy as np
import shapely
from pydantic import BaseModel, SerializerFunctionWrapHandler, model_serializer
from scipy import ndimage

from gisele.core.block5 import hydro_flow as hf
from gisele.core.block5.hydro import (
    _drawn_way,
    _profile,
    dem_missing,
    largest_fall,
    running_median,
)
from gisele.core.geometry import WGS84, project, project_xy
from gisele.core.params import Param, param
from gisele.core.types import Artefact, FeatureSet, RasterWindow, Tag

HYDRO_METHOD = "the hydro screening method"
D = "a placeholder (D) until it is validated"
LISTED: Final = 24  # the most reaches the reading lists; the counts cover them all
COST_RANGE_KW: Final = (1.0, 1000.0)  # The cost model
NOT_TESTED = (
    "abstraction limit not tested: the design take the user entered stands alone, with no natural "
    "flow beside it, so no share, reserve or flow chronology limits it and it has no firm credit"
)
SURVEY = "not evaluated, survey needed: only the valley-floor read crosses the admission fall"
SURVEY_NO_LINE = (
    "not evaluated, survey needed: the line's own pixels read no data, so the valley floor's read "
    "stands alone and a head pass can't rest on it"
)
NO_CONFIRMED_FLOW = (
    "no confirmed flow: enter a natural flow or a design take, or accept the RiverATLAS figure "
    "shown with its label (hydro_accept_proxy)"
)

PARAMS: dict[str, Param] = {
    "hydro_reach": param(
        0,
        None,
        "the reach the user confirmed for a scheme, by its HydroRIVERS ID; 0, the default, for "
        "none. A single-site input only: a confirmed reach sizes in a single-site study with a "
        "confirmed flow, and a batch ignores it",
    ),
    "hydro_accept_proxy": param(
        False,
        None,
        "the user accepts the RiverATLAS figure shown with its label as the confirmed scheme's "
        "natural flow. Without it, a confirmed reach sizes only with an entered natural flow or "
        "design take, and where RiverATLAS reads not evaluated only an entered flow will do",
    ),
    "hydro_head_m": param(
        0.0,
        "m",
        "the confirmed scheme's gross head the user entered; 0, the default, reads GLO-30's "
        "fall along the reach",
    ),
    "hydro_natural_flow_m3s": param(
        0.0,
        "m3/s",
        "the confirmed scheme's natural flow at the intake the user entered, held every day; "
        "0, the default, reads the flow source",
    ),
    "hydro_design_flow_m3s": param(
        0.0,
        "m3/s",
        "the confirmed scheme's turbine design flow the user entered; 0, the default, takes "
        "the residual Q30 at the centre share",
    ),
    "hydro_propose": param(
        True,
        None,
        "on, the default: the reading ranks the reaches near the site, numbers them 1 to N and "
        "proposes the first. A proposed reach that passes every test of the gate and whose "
        "rating the cost model prices is sized beside the run on its provisional flow, labelled "
        "proposed; confirming it submits it for comparison with the run's other supply options. "
        "One that doesn't says why in one sentence and asks for what it needs. Off, the "
        "reaches are listed as before and none is proposed",
    ),
    "hydro_batch_sizing": param(
        False,
        None,
        "in a batch, a reach that passes every test of the gate becomes a scheme, labelled "
        "unconfirmed; off by default",
    ),
    "hydro_share": param(
        hf.SHARE_CENTRE,
        None,
        "the share of each day's natural flow that may be taken, the centre case: 0.20 "
        f"(Richter et al. 2012), {D}",
    ),
    "hydro_share_looser": param(
        hf.SHARE_LOOSER,
        None,
        f"the looser case, reported beside the centre: 0.33, Thima as its basis, {D}",
    ),
    "hydro_reserve_fraction": param(
        hf.RESERVE_FRACTION,
        None,
        f"the environmental reserve, a share of each day's natural flow: 0.20, {HYDRO_METHOD}, {D}",
    ),
    "hydro_committed_m3s": param(
        hf.COMMITTED_M3S,
        "m3/s",
        f"other committed use, taken off once: 0, {HYDRO_METHOD}, {D}",
    ),
    "hydro_retained_head": param(
        hf.RETAINED_HEAD, None, f"the share of the gross fall kept as net head: 0.90, {D}"
    ),
    "hydro_efficiency": param(
        hf.EFFICIENCY,
        None,
        f"water to wire on net head: 0.60, with 0.44 and 0.67 printed beside, {HYDRO_METHOD}, {D}",
    ),
    "hydro_floor_m": param(
        60.0,
        "m",
        "a D screening diagnostic beside the line's own read: each sample takes the lowest "
        "GLO-30 cell within 60 m of it, since a line traced at 15 arc-seconds sits on the "
        "valley's sides in places. A batch admits on the smaller of the two "
        "falls, and a crossing of the admission fall on the floor alone reads not evaluated, "
        "survey needed; sizing reads the floor's "
        f"fall; 0 reads the line's own pixel, {D}",
    ),
    "hydro_guard_m": param(
        8.0, "m", f"the fall a batch takes off before it admits a reach: 8 m, {HYDRO_METHOD}, {D}"
    ),
    "hydro_gate_head_m": param(
        10.0, "m", f"the guarded head a reach needs: 10 m (a raw fall of 19.11 m), {D}"
    ),
    "hydro_gate_q95_m3s": param(
        0.005, "m3/s", f"the residual Q95 a reach needs at the centre share: 0.005 m3/s, {D}"
    ),
    "hydro_gate_dry_kw": param(
        5.0, "kW", f"the dry-season power a reach needs on its guarded head: 5 kW, {D}"
    ),
    "hydro_gate_distance_m": param(
        5000.0, "m", f"the furthest a reach's powerhouse may be from the outline: 5,000 m, {D}"
    ),
    "hydro_refuse_inconsistent": param(
        True,
        None,
        "a RiverATLAS row whose mean is below its highest month x 28/365.25 reads not evaluated",
    ),
}

Test = Literal["pass", "fail", "not_evaluated"]
ReachOutcome = Literal["admitted", "fails", "not_evaluated"]


class FlowRead(BaseModel):
    """A reach's flow as the flow module read it, without the daily values."""

    source: str
    outcome: str
    label: str
    reason: str | None
    lowest_month_m3s: float | None
    mean_m3s: float | None
    highest_month_m3s: float | None


class Case(BaseModel):
    """One abstraction case at a reach: residual Q30 and Q95 (m3/s) and their power (kW) on
    the gross fall."""

    share: float
    residual_q30_m3s: float
    residual_q95_m3s: float
    design_kw: float | None  # the residual Q30 over the gross fall
    dry_kw: float | None  # the residual Q95 over the gross fall


class Reach(BaseModel):
    """One HydroRIVERS reach in reach of the outline."""

    reach_id: int
    main_river: int
    order: int
    upland_km2: float
    distance_m: float  # the reach's line to the outline, 0 inside it
    length_m: float  # its part within the radius
    fall_m: float | None  # on the valley floor, rounded to 0.1 m; None with no elevations
    line_fall_m: float | None  # the same read on the line's own pixels, beside it
    over_m: float | None
    # lon, lat, elevation of the stretch's top and of its bottom; the line's own elevation is None
    # where its pixels read no data
    intake: dict[str, float | None] | None
    powerhouse: dict[str, float | None] | None
    powerhouse_distance_m: float | None
    atlas_gradient_m_per_km: float | None  # RiverATLAS's reach average, beside the fall
    # the fall per km over its stretch against RiverATLAS's gradient: far above 1, the
    # surface model and the river's own gradient disagree (a survey is needed either way)
    gradient_ratio: float | None
    flow: FlowRead
    cases: list[Case]
    guarded_head_m: float | None  # on the smaller of the two falls, the admission basis
    gate: dict[str, Test]
    outcome: ReachOutcome
    label: str
    head_note: str | None = None
    # The shadow gate: the same tests at the looser share, beside
    shadow_gate: dict[str, Test] = {}
    shadow_outcome: ReachOutcome | None = None
    tag: Tag = Tag.PROXY
    # the reach's number with `hydro_propose` on, 1 the proposed reach; absent while it is off
    rank: int | None = None
    # with `hydro_propose` on, where its ends lie against the site's country (`border_side`),
    # and why it is not proposable or that it is near; absent while it is off
    border: str | None = None
    border_note: str | None = None

    @model_serializer(mode="wrap")
    def _rank_only_when_ranked(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for key in ("rank", "border", "border_note"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class Scheme(BaseModel):
    """What block 6 may size: one reach at its rating, the power it can give each day at each share,
    and the quantities the cost model reads."""

    reach_id: int
    confirmed: bool
    label: str
    gross_head_m: float
    head_source: Literal["user", "glo30"]
    natural_source: Literal["user", "riveratlas_lowest_month", "none"]
    natural_label: str
    design_flow_m3s: float
    design_source: Literal["user", "residual_q30"]
    rating_kw: float
    # the rating at the efficiency sensitivities, 0.44 and 0.67, printed beside
    rating_kw_beside: dict[str, float]
    efficiency: float
    retained_head: float
    # the power available each day of the run's year, kW, at the centre share and the looser
    available_kw: list[float]
    available_kw_looser: list[float]
    share: float
    share_looser: float
    dry_kw: float  # the available power at the residual Q95, centre share
    # the head stretch's own length along the reach: the pressure pipe of the unconfirmed D
    # all-pressure-pipe scenario only, never a supplied design
    penstock_m: float | None
    intake: dict[str, float | None] | None
    powerhouse: dict[str, float | None] | None
    # the powerhouse to the outline in a straight line: the tie line's proxy length, never the
    # central new access
    distance_m: float | None
    in_cost_range: bool
    reason: str | None  # why the sizing will refuse it, when it will
    abstraction_tested: bool = True
    take_exceeds_allowance: bool = False
    abstraction_note: str | None = None
    design_flow_looser_m3s: float | None = None
    rating_kw_looser: float | None = None
    available_kw_looser_design: list[float] = []
    # the reach's gate at the looser share, for the sensitivity
    shadow_outcome: ReachOutcome | None = None
    firm_credit_kw: float = 0.0
    # E7: the dry-season power at the terminals on the guarded head, at the centre share then the
    # looser one, as the gate reads it on the scheme's own flow, unrounded; block 6 reads it after
    # the tie. None where not evaluated (a design take entered alone has no natural flow to read)
    gate_dry_kw: list[float | None] = []
    # E8 (the scheme drawn): the nearest mapped road to the powerhouse in a straight line, within
    # the plots' access search: its lon, lat and the straight distance, m. None, with the reason in
    # `access_road_note`, when no mapped road is within the search or the powerhouse has no
    # location. Drawn only: the bill's access stays the user's
    access_road: dict[str, float] | None = None
    access_road_note: str | None = None
    tag: Tag = Tag.DEFAULT
    # a confirmed reach across the border keeps its confirmation and its sizing; its panel and its
    # drawing carry the note and the consent it needs. Absent otherwise
    border_note: str | None = None

    @model_serializer(mode="wrap")
    def _border_only_when_across(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if data.get("border_note") is None:
            data.pop("border_note", None)
        return data


class Proposal(BaseModel):
    """The reach the reading proposes with `hydro_propose` on: the first by `proposal_order`.
    `sized`, it passed every test of the gate and its scheme is handed to block 6 beside the
    run, labelled proposed; `not_sized`, `sentence` says why in plain words and the page asks
    for its flow."""

    reach_id: int
    rank: int
    status: Literal["sized", "not_sized"]
    sentence: str
    needs: Literal["confirmation", "flow", "survey", "other_reach"]


class ReachesReading(BaseModel):
    """The reaches near the site, the gate's outcome and the schemes."""

    status: Literal["read", "no_reach", "not_evaluated"]
    reason: str | None
    radius_km: float
    reaches: list[Reach]
    counted: int
    admitted: int
    fails: int
    not_evaluated: int
    schemes: list[Scheme]
    confirmed_reach: int | None
    confirmed_note: str | None
    sources: list[str]
    note: str
    # the valley floor's actual search box, for the reader
    floor_search: dict[str, float] | None = None
    # with `hydro_propose` on and no reach confirmed: the proposed reach; absent while it is off
    proposal: Proposal | None = None
    # with `hydro_propose` on, why no reach is proposed (the border rule left none, or the
    # country's boundary is not available); absent otherwise
    proposal_note: str | None = None

    @model_serializer(mode="wrap")
    def _proposal_only_when_proposed(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for key in ("proposal", "proposal_note"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


def _test(ok: bool | None) -> Test:
    return "not_evaluated" if ok is None else ("pass" if ok else "fail")


def _outcome(gate: dict[str, Test]) -> ReachOutcome:
    vals = set(gate.values())
    if "fail" in vals:
        return "fails"
    if "not_evaluated" in vals:
        return "not_evaluated"
    return "admitted"


def _fall_on_reach(
    line_m: Any, disk: Any, win: RasterWindow | None, crs: str, step_m: float, k: int, path_m: float
) -> tuple[float, float, tuple[float, float, float], tuple[float, float, float]] | None:
    """The largest fall along the reach's part within the disk, in its own direction.9a reads a
    mapped stream."""
    if win is None:
        return None
    inside = line_m.intersection(disk)
    best = None
    for q in shapely.get_parts(inside):
        if q.geom_type != "LineString" or q.length <= 0:
            continue
        part = _drawn_way(q, line_m)
        s, x, y = _profile(part, step_m)
        lon, lat = project_xy(x, y, crs, win.crs) if win.crs != crs else (x, y)
        h = running_median(np.asarray(win.sample(np.asarray(lon), np.asarray(lat)), dtype=float), k)
        found = largest_fall(h, s, path_m)
        if found is None:
            continue
        drop, a, b = found
        if best is None or drop > best[0]:
            la, pa = project_xy(np.array([x[a], x[b]]), np.array([y[a], y[b]]), crs, WGS84)
            best = (
                drop,
                float(s[b] - s[a]),
                (float(la[0]), float(pa[0]), float(h[a])),
                (float(la[1]), float(pa[1]), float(h[b])),
            )
    return best


def _gate(
    q95_raw: list[float],
    i_share: int,
    guarded: float | None,
    head_test: Test,
    reach_d: float,
    thresholds: tuple[float, float, float],
    efficiency: float,
) -> dict[str, Test]:
    """The tests at one share, on unrounded values: the head test as read,
    the residual Q95, the dry-season power on the guarded head, and the powerhouse's distance."""
    gate_q95, gate_kw, gate_dist = thresholds
    q95 = q95_raw[i_share] if len(q95_raw) > i_share else None
    dry = (
        None
        if guarded is None or q95 is None
        else float(hf.power_kw(q95, guarded, efficiency, 1.0))
    )
    return {
        "head": head_test,
        "q95": _test(None if q95 is None else q95 >= gate_q95),
        "dry_kw": _test(None if dry is None else dry >= gate_kw),
        "distance": _test(reach_d <= gate_dist),
    }


# The reading proposes a reach (the option `hydro_propose`)
PROPOSED = (
    "PROPOSED, provisional: sized beside the run on RiverATLAS's lowest month until you confirm it"
)


# The border rule: a reach is proposable only when its intake and its powerhouse each lie in the
# site's country or within 500 m of its land border.
BORDER_M: Final = 500.0
BORDER_BASIS = (
    "a reach is proposed only when its intake and its powerhouse each lie in the site's country "
    "or within 500 m of its land border (D): a river that is the border counts as the site's "
    "own, and the margin absorbs the mapped border's own error"
)
CONSENT = (
    "a scheme across the border needs the neighbouring country's consent, which the tool does "
    "not model"
)
BorderSide = Literal["inside", "near", "across", "unlocated", "no_boundary"]


@dataclass(frozen=True)
class Country:
    """The site's country for the border rule: its name and its land polygon in the reading's
    metric CRS (Overture's division area of subtype country and class land)."""

    name: str
    land_m: shapely.Geometry


def border_side(
    ends_m: tuple[shapely.Point, shapely.Point] | None, country: Country | None
) -> tuple[BorderSide, str | None]:
    """Where a reach's intake and powerhouse (metric points, unrounded) lie against the site's
    country: inside it, within 500 m of its land border, across it, not located, or no
    boundary to read. The note says why a reach is not proposable, or that it is near."""
    if country is None:
        return "no_boundary", "the country's boundary is not available, so no reach is proposed"
    if ends_m is None:
        return "unlocated", "its intake or powerhouse is not located, so it is not proposed"
    d = max(float(shapely.distance(country.land_m, p)) for p in ends_m)
    if d <= 0.0:
        return "inside", None
    if d <= BORDER_M:
        return "near", f"within {BORDER_M:g} m of the border of {country.name}"
    return "across", f"across the border, outside {country.name}, so it is not proposed"


def _dry_kw_at(r: Reach, share: float) -> float:
    case = next((c for c in r.cases if abs(c.share - share) < 1e-12), None)
    return float(case.dry_kw or 0.0) if case is not None else 0.0


def _head_m(r: Reach) -> float:
    """The fall the order reads: the smaller of the floor's and the line's, as admission reads."""
    falls = [f for f in (r.fall_m, r.line_fall_m) if f is not None]
    return min(falls) if falls else -1.0


def _near_m(r: Reach) -> float:
    return r.powerhouse_distance_m if r.powerhouse_distance_m is not None else r.distance_m


def proposal_order(rows: list[Reach], share: float) -> list[Reach]:
    """The reaches in the order the tool proposes them: those that pass every test of the gate
    first, by dry-season power at the centre share, then head; then those not evaluated, by
    head, nearest first; then those that fail a test, by head, nearest first. A tie goes to the
    lower HydroRIVERS ID."""
    group = {"admitted": 0, "not_evaluated": 1, "fails": 2}

    def key(r: Reach) -> tuple[int, float, float, int]:
        if r.outcome == "admitted":
            return (0, -_dry_kw_at(r, share), -_head_m(r), r.reach_id)
        return (group[r.outcome], -_head_m(r), _near_m(r), r.reach_id)

    return sorted(rows, key=key)


Needs = Literal["confirmation", "flow", "survey", "other_reach"]


def _why_not(r: Reach, p: dict[str, Param], share: float) -> tuple[str, Needs]:
    """Why a proposed reach is not sized, in one plain sentence, and what it needs. The flow
    test and the power test are named apart: a reach can carry enough fall for the power
    and still leave too little flow to take."""
    gate = r.gate
    if r.flow.outcome != "evaluated" or gate.get("q95") == "not_evaluated":
        return (
            "The river data gives no usable dry-season flow here. Enter the flow at the intake "
            "to size it.",
            "flow",
        )
    if gate.get("head") == "not_evaluated":
        return (
            "The elevation data can't confirm the fall along it, so it needs a survey before "
            "it can be sized.",
            "survey",
        )
    if gate.get("head") == "fail":
        need = float(p["hydro_gate_head_m"].value) / float(p["hydro_retained_head"].value) + float(
            p["hydro_guard_m"].value
        )
        return (
            f"The fall along it reads {max(_head_m(r), 0.0):g} m, below the {need:.2f} m a "
            "scheme needs here.",
            "other_reach",
        )
    if gate.get("q95") == "fail":
        case = next((c for c in r.cases if abs(c.share - share) < 1e-12), None)
        took = f", {case.residual_q95_m3s:g} m3/s," if case is not None else ""
        return (
            f"The flow it could take in the dry season{took} is below the "
            f"{float(p['hydro_gate_q95_m3s'].value):g} m3/s a scheme needs. Enter a measured "
            "flow if you have one.",
            "flow",
        )
    if gate.get("dry_kw") == "fail":
        return (
            f"Its dry-season flow would make under {float(p['hydro_gate_dry_kw'].value):g} kW. "
            "Enter a measured flow if you have one.",
            "flow",
        )
    if gate.get("distance") == "fail":
        return (
            f"Its powerhouse would be {_near_m(r) / 1000:.1f} km from the site, beyond the "
            f"{float(p['hydro_gate_distance_m'].value) / 1000:g} km a scheme may be.",
            "other_reach",
        )
    return ("It doesn't pass every test of the screening.", "other_reach")


def _propose(
    top: Reach,
    q: np.ndarray | None,
    raw_fall: float | None,
    *,
    penstock_m: float | None,
    distance_m: float | None,
    p: dict[str, Param],
    pv: dict[str, Any],
    guarded_head_m: float | None = None,
) -> tuple[Proposal, Scheme | None]:
    """The first reach of `proposal_order` as a proposal: sized beside the run when it passes
    every test of the gate, its scheme labelled proposed and never confirmed, so block 6 keeps
    it beside the run until the user confirms it."""
    if top.outcome == "admitted":
        s, why = _scheme(
            top,
            q,
            raw_fall,
            penstock_m=penstock_m,
            distance_m=distance_m,
            confirmed=False,
            p=p,
            pv=pv,
            guarded_head_m=guarded_head_m,
        )
        if s is not None and not s.in_cost_range:
            lo, hi = COST_RANGE_KW
            return (
                Proposal(
                    reach_id=top.reach_id,
                    rank=1,
                    status="not_sized",
                    sentence=(
                        f"Reach 1 is proposed, not sized: its rating, {s.rating_kw:,.1f} kW, is "
                        f"outside the {lo:,.0f} to {hi:,.0f} kWe the cost model prices."
                    ),
                    needs="other_reach",
                ),
                None,
            )
        if s is not None:
            return (
                Proposal(
                    reach_id=top.reach_id,
                    rank=1,
                    status="sized",
                    sentence=(
                        f"Reach 1 is proposed and sized beside the run, at {s.rating_kw:,.1f} "
                        "kW on the river data's driest month, a provisional flow. Confirm it, "
                        "or enter a measured flow, to submit it for comparison with the run's "
                        "other supply options."
                    ),
                    needs="confirmation",
                ),
                s.model_copy(update={"label": PROPOSED}),
            )
        return (
            Proposal(
                reach_id=top.reach_id,
                rank=1,
                status="not_sized",
                sentence=f"Reach 1 is proposed but can't be sized: {why}.",
                needs="flow",
            ),
            None,
        )
    sentence, needs = _why_not(top, p, float(pv["share"]))
    return (
        Proposal(
            reach_id=top.reach_id,
            rank=1,
            status="not_sized",
            sentence=f"Reach 1 is proposed, not sized. {sentence}",
            needs=needs,
        ),
        None,
    )


def _floor_cells(win: RasterWindow, floor_m: float) -> tuple[int, int, float, float]:
    a, _, _, _, e, f = win.transform
    lat = f + e * win.data.shape[-2] / 2.0
    dx = abs(a) * 111320.0 * max(np.cos(np.radians(lat)), 1e-6)
    dy = abs(e) * 110574.0
    return int(np.ceil(floor_m / dx)), int(np.ceil(floor_m / dy)), dx, dy


def floor_search(win: RasterWindow | None, floor_m: float) -> dict[str, float] | None:
    """The floor's actual search box: whole cells either side, their half-widths in metres and
    the furthest a picked cell can lie from the sample (the box's corner)."""
    if win is None or floor_m <= 0:
        return None
    rx, ry, dx, dy = _floor_cells(win, floor_m)
    return {
        "floor_m": floor_m,
        "cells_x": rx,
        "cells_y": ry,
        "half_x_m": round(rx * dx, 1),
        "half_y_m": round(ry * dy, 1),
        "furthest_m": round(float(np.hypot(rx * dx, ry * dy)), 1),
    }


def floor_window(win: RasterWindow, floor_m: float) -> RasterWindow:
    """The window with each cell set to the lowest cell within `floor_m` of it (a box of
    whole cells, so up to `floor_search`'s furthest_m away on the diagonal), so a sample off
    the channel reads the valley floor; NaN stays NaN only where the whole box is NaN."""
    if floor_m <= 0:
        return win
    rx, ry, _, _ = _floor_cells(win, floor_m)
    z = np.asarray(win.data, dtype=float)
    if win.nodata is not None and not np.isnan(win.nodata):
        z = np.where(z == win.nodata, np.nan, z)
    filled = np.where(np.isfinite(z), z, np.inf)
    low = ndimage.minimum_filter(filled, size=(2 * ry + 1, 2 * rx + 1), mode="nearest")
    low = np.where(np.isfinite(low), low, np.nan)
    return RasterWindow(data=low, transform=win.transform, crs=win.crs, nodata=None)


def _point(p: tuple[float, float, float], win: RasterWindow | None) -> dict[str, float | None]:
    """An endpoint on the reach's own line: its coordinates, the line's own GLO-30 elevation there,
    and, apart, the smoothed elevation the fall read (the floor's picked low cells, or the line's
    where the floor is off); the picked cells lie off the line."""
    z_line = None
    if win is not None:
        x, y = np.asarray([p[0]]), np.asarray([p[1]])
        if win.crs != WGS84:
            x, y = project_xy(x, y, WGS84, win.crs)
        z = float(np.asarray(win.sample(np.asarray(x), np.asarray(y)), dtype=float)[0])
        z_line = round(z, 1) if np.isfinite(z) else None
    return {
        "lon": round(p[0], 6),
        "lat": round(p[1], 6),
        "z_line_m": z_line,
        "z_read_m": round(p[2], 1),
    }


def _daily_available(
    q: np.ndarray, rating_kw: float, head_m: float, share: float, pv: dict[str, Any]
) -> np.ndarray:
    r = hf.residual(q, share, pv["reserve"], pv["committed"])
    kw = np.asarray(hf.power_kw(r, head_m, pv["efficiency"], pv["retained"]), dtype=float)
    out: np.ndarray = np.minimum(kw, rating_kw)
    return out


def _scheme(
    row: Reach,
    q: np.ndarray | None,
    raw_fall: float | None,
    *,
    penstock_m: float | None,
    distance_m: float | None,
    confirmed: bool,
    p: dict[str, Param],
    pv: dict[str, Any],
    guarded_head_m: float | None = None,
) -> tuple[Scheme | None, str | None]:
    """A scheme at a reach, or why there can be none. `guarded_head_m` is the reach's
    unrounded admission head, the gate's."""
    user_head = float(p["hydro_head_m"].value) if confirmed else 0.0
    user_flow = float(p["hydro_natural_flow_m3s"].value) if confirmed else 0.0
    user_design = float(p["hydro_design_flow_m3s"].value) if confirmed else 0.0
    accepted = bool(p["hydro_accept_proxy"].value) if confirmed else False
    if confirmed and user_flow <= 0 and user_design <= 0:
        # A confirmed reach alone does not size
        if not accepted:
            return None, NO_CONFIRMED_FLOW
        if q is None:
            return None, (
                "the RiverATLAS figure can't be accepted: it reads not evaluated "
                f"({row.flow.reason or 'no flow'}), so only an entered flow will do"
            )
    head_src: Literal["user", "glo30"]
    nat_src: Literal["user", "riveratlas_lowest_month", "none"]
    design_src: Literal["user", "residual_q30"]
    if user_head > 0:
        head, head_src = user_head, "user"
    elif raw_fall is not None and raw_fall > 0:
        # the unrounded fall: only displayed numbers are rounded
        head, head_src = raw_fall, "glo30"
    else:
        return None, "no head: GLO-30 reads no fall along the reach and none was entered"
    if user_flow > 0:
        q = np.full(hf.DAYS, user_flow)
        nat_src, nat_label = "user", "the natural flow the user entered, held every day"
    elif accepted and q is not None:
        # an accepted RiverATLAS figure is an explicit natural-flow choice: a design take beside it
        # is held to its allowance and flagged, never design-only
        nat_src, nat_label = "riveratlas_lowest_month", f"accepted by the user: {row.flow.label}"
    elif user_design > 0:
        # a design take entered alone: a confirmed design input, out of the natural-flow gate, with
        # no flow chronology or firm credit
        q = None
        nat_src, nat_label = "none", NOT_TESTED
    elif q is not None:
        nat_src, nat_label = "riveratlas_lowest_month", row.flow.label
        if confirmed:
            nat_label = f"accepted by the user: {nat_label}"
    else:
        return None, f"no flow: {row.flow.reason or 'the flow source is not evaluated'}"
    tested, exceeds, note = True, False, None
    design_l: float | None = None
    if q is None:
        design, design_src = user_design, "user"
        rating = float(hf.power_kw(design, head, pv["efficiency"], pv["retained"]))
        avail = looser = np.full(hf.DAYS, rating)
        dry = rating
        tested, note = False, NOT_TESTED
        design_l = design
    else:
        centre = hf.residual(q, pv["share"], pv["reserve"], pv["committed"])
        if user_design > 0:
            design, design_src = user_design, "user"
            over = int((design > centre + 1e-12).sum())
            if over:
                exceeds = True
                note = (
                    f"the design take, {design:g} m3/s, exceeds the allowed abstraction at the "
                    f"{pv['share']:g} share ({float(centre.min()):.4g} m3/s at its lowest) on "
                    f"{over} of {len(centre)} days: output is held to the allowance"
                )
        else:
            design, design_src = hf.exceeded(centre, 30.0), "residual_q30"
        # The handoff: the looser share's own design (its residual Q30), or the user's
        loose = hf.residual(q, pv["share_looser"], pv["reserve"], pv["committed"])
        design_l = design if design_src == "user" else hf.exceeded(loose, 30.0)
        rating = float(hf.power_kw(design, head, pv["efficiency"], pv["retained"]))
        avail = _daily_available(q, rating, head, pv["share"], pv)
        looser = _daily_available(q, rating, head, pv["share_looser"], pv)
        dry = float(
            min(
                rating,
                float(
                    hf.power_kw(hf.exceeded(centre, 95.0), head, pv["efficiency"], pv["retained"])
                ),
            )
        )
    beside = {
        f"{e:g}": float(hf.power_kw(design, head, e, pv["retained"]))
        for e in (hf.EFFICIENCY_LOW, hf.EFFICIENCY_HIGH)
    }
    rating_l = float(hf.power_kw(design_l, head, pv["efficiency"], pv["retained"]))
    avail_l = (
        np.full(hf.DAYS, rating_l)
        if q is None
        else _daily_available(q, rating_l, head, pv["share_looser"], pv)
    )
    # E7: the gate's dry-season power on the scheme's own flow and the guarded head (a user's
    # head guarded as the reach's fall is), held to the rating the turbine can make
    gate_dry: list[float | None] = [None, None]
    if q is not None:
        guarded = (
            hf.guarded_head_m(user_head, float(p["hydro_guard_m"].value), pv["retained"])
            if user_head > 0
            else guarded_head_m
        )
        if guarded is not None:
            gate_dry = [
                min(
                    rating,
                    float(
                        hf.power_kw(
                            hf.exceeded(hf.residual(q, s, pv["reserve"], pv["committed"]), 95.0),
                            guarded,
                            pv["efficiency"],
                            1.0,
                        )
                    ),
                )
                for s in (pv["share"], pv["share_looser"])
            ]
    lo, hi = COST_RANGE_KW
    in_range = lo <= rating <= hi
    reason = (
        None
        if in_range
        else f"a rating of {rating:.1f} kW is outside the hydro cost model's {lo:g} to "
        f"{hi:g} kWe, so the sizing refuses it (not evaluated)"
    )
    return (
        Scheme(
            reach_id=row.reach_id,
            confirmed=confirmed,
            label="confirmed by the user" if confirmed else "UNCONFIRMED",
            # full precision: block 6 sizes on these; only the page rounds
            gross_head_m=float(head),
            head_source=head_src,
            natural_source=nat_src,
            natural_label=nat_label,
            design_flow_m3s=float(design),
            design_source=design_src,
            rating_kw=rating,
            rating_kw_beside=beside,
            efficiency=pv["efficiency"],
            retained_head=pv["retained"],
            available_kw=[float(x) for x in avail],
            available_kw_looser=[float(x) for x in looser],
            share=pv["share"],
            share_looser=pv["share_looser"],
            dry_kw=float(dry),
            penstock_m=penstock_m,
            intake=row.intake,
            powerhouse=row.powerhouse,
            distance_m=distance_m,
            in_cost_range=in_range,
            reason=reason,
            abstraction_tested=tested,
            take_exceeds_allowance=exceeds,
            abstraction_note=note,
            design_flow_looser_m3s=None if design_l is None else float(design_l),
            rating_kw_looser=rating_l,
            available_kw_looser_design=[float(x) for x in avail_l],
            shadow_outcome=row.shadow_outcome,
            gate_dry_kw=gate_dry,
            tag=Tag.USER
            if (head_src == "user" or nat_src == "user" or design_src == "user")
            else Tag.DEFAULT,
        ),
        None,
    )


COVERAGE_INCOMPLETE = "mapped road coverage near this power house is incomplete"


def _covered(here: shapely.Point, radius_m: float, coverage_m: shapely.Geometry) -> bool:
    """Whether the roads read cover every point within `radius_m` of `here`: then no road
    nearer than that radius was left unread."""
    return (
        bool(shapely.contains(coverage_m, here))
        and float(shapely.distance(here, shapely.boundary(coverage_m))) >= radius_m
    )


def nearest_road(
    powerhouse: dict[str, float | None] | None,
    roads_m: np.ndarray,
    crs: str,
    cap_m: float,
    coverage_m: shapely.Geometry | None,
) -> tuple[dict[str, float] | None, str | None]:
    """E8: the nearest point of a mapped road (`roads_m`, line strings in the metric `crs`) to
    the powerhouse, and its straight distance in metres, or None and why: no location, no mapped
    road within `cap_m`, or the roads read (`coverage_m`, the area they were read in, in `crs`)
    don't reach far enough around the powerhouse to know. Unknown coverage reads incomplete."""
    lon = None if powerhouse is None else powerhouse.get("lon")
    lat = None if powerhouse is None else powerhouse.get("lat")
    if lon is None or lat is None:
        return None, "the powerhouse has no location, so no access road is drawn"
    if coverage_m is None:
        return None, COVERAGE_INCOMPLETE
    within = f"no mapped road within {cap_m / 1000:g} km of the powerhouse"
    here = project(shapely.Point(lon, lat), WGS84, crs)
    if not len(roads_m):
        return None, within if _covered(here, cap_m, coverage_m) else COVERAGE_INCOMPLETE
    d = shapely.distance(here, roads_m)
    i = int(np.argmin(d))
    if not np.isfinite(d[i]) or float(d[i]) > cap_m:
        return None, within if _covered(here, cap_m, coverage_m) else COVERAGE_INCOMPLETE
    if not _covered(here, float(d[i]), coverage_m):
        # a road the box left out could be nearer: none is drawn until coverage is known
        return None, COVERAGE_INCOMPLETE
    end = project(shapely.Point(shapely.shortest_line(here, roads_m[i]).coords[1]), crs, WGS84)
    road = {"lon": round(end.x, 6), "lat": round(end.y, 6), "distance_m": round(float(d[i]), 1)}
    return road, None


def with_access_roads(
    reading: ReachesReading,
    roads_m: np.ndarray,
    crs: str,
    cap_m: float,
    coverage_m: shapely.Geometry | None,
) -> ReachesReading:
    """Each scheme with its nearest mapped road, drawn on the map beside the bill."""
    if not reading.schemes:
        return reading
    schemes = []
    for s in reading.schemes:
        road, note = nearest_road(s.powerhouse, roads_m, crs, cap_m, coverage_m)
        schemes.append(s.model_copy(update={"access_road": road, "access_road_note": note}))
    return reading.model_copy(update={"schemes": schemes})


def read_reaches(
    reaches: Artefact[FeatureSet | None] | None,
    dem: Artefact[RasterWindow] | None,
    outline: shapely.Geometry,
    crs: str,
    p: dict[str, Param],
    *,
    batch: bool = False,
    country: Country | None = None,
) -> tuple[ReachesReading, list[str]]:
    """The reaches within the hydro reading's radius of the outline (in the metric `crs`),
    each with its fall, flow, cases and gate, and the schemes block 6 may size. `country`, the
    site's land polygon in `crs`, is what the border rule reads."""
    warnings: list[str] = []
    radius_m = float(p["hydro_radius_km"].value) * 1000.0
    path_m = float(p["hydro_path_m"].value)
    step_m = float(p["hydro_sample_m"].value)
    k = max(1, round(float(p["hydro_median_m"].value) / step_m))
    k = k if k % 2 == 1 else k + 1
    pv = {
        "share": float(p["hydro_share"].value),
        "share_looser": float(p["hydro_share_looser"].value),
        "reserve": float(p["hydro_reserve_fraction"].value),
        "committed": float(p["hydro_committed_m3s"].value),
        "retained": float(p["hydro_retained_head"].value),
        "efficiency": float(p["hydro_efficiency"].value),
    }
    guard = float(p["hydro_guard_m"].value)
    gate_head = float(p["hydro_gate_head_m"].value)
    gate_q95 = float(p["hydro_gate_q95_m3s"].value)
    gate_kw = float(p["hydro_gate_dry_kw"].value)
    gate_dist = float(p["hydro_gate_distance_m"].value)
    refuse = bool(p["hydro_refuse_inconsistent"].value)
    confirmed_id = int(p["hydro_reach"].value or 0) or None
    outline_m = project(outline, WGS84, crs)
    disk = outline_m.buffer(radius_m)
    no_dem = dem_missing(dem)
    win = dem.payload if dem is not None and no_dem is None else None
    floor = None if win is None else floor_window(win, float(p["hydro_floor_m"].value))
    sources = [*([] if reaches is None else reaches.sources), *([] if dem is None else dem.sources)]
    radius = f"{radius_m / 1000:g} km"

    def empty(status: Literal["no_reach", "not_evaluated"], reason: str | None) -> ReachesReading:
        if status == "not_evaluated":
            warnings.append(f"the hydro reaches are not evaluated: {reason}")
        return ReachesReading(
            status=status,
            reason=reason,
            radius_km=radius_m / 1000.0,
            reaches=[],
            counted=0,
            admitted=0,
            fails=0,
            not_evaluated=0,
            schemes=[],
            confirmed_reach=confirmed_id,
            confirmed_note=None
            if confirmed_id is None
            else "the confirmed reach can't be sized: no reach was read",
            sources=sources,
            note=f"no HydroRIVERS reach within {radius} of the outline"
            if status == "no_reach"
            else f"not evaluated: {reason}",
        )

    if reaches is None or not reaches.available or reaches.payload is None:
        missing = (
            reaches.note if reaches is not None else None
        ) or "the river tables were not read"
        return empty("not_evaluated", missing), warnings
    fs = reaches.payload
    cols = fs.columns
    rows: list[Reach] = []
    daily: dict[int, np.ndarray | None] = {}
    raw_falls: dict[int, float | None] = {}
    raw_over: dict[int, float | None] = {}
    raw_house: dict[int, float | None] = {}
    raw_guarded: dict[int, float | None] = {}
    # the intake and the powerhouse, unrounded, in `crs`: the border rule reads them
    raw_ends: dict[int, tuple[shapely.Point, shapely.Point] | None] = {}
    for i in range(len(fs)):
        g = fs.geometry[i]
        if g is None:
            continue
        gm = project(g, WGS84, crs)
        if not gm.intersects(disk):
            continue
        rid = int(cols["HYRIV_ID"][i])
        series = hf.riveratlas_series(
            rid,
            float(cols["dis_m3_pyr"][i]),
            float(cols["dis_m3_pmn"][i]),
            float(cols["dis_m3_pmx"][i]),
            refuse_inconsistent=refuse,
        )
        q = None if series.q_m3s is None else np.asarray(series.q_m3s, dtype=float)
        daily[rid] = q
        best = _fall_on_reach(gm, disk, floor, crs, step_m, k, path_m)
        on_line = (
            _fall_on_reach(gm, disk, win, crs, step_m, k, path_m) if floor is not win else best
        )
        raw = None if best is None else max(best[0], 0.0)
        raw_line = None if on_line is None else max(on_line[0], 0.0)
        raw_falls[rid] = raw
        raw_over[rid] = None if best is None else float(best[1])
        fall = None if raw is None else round(raw, 1)
        intake = None if best is None else _point(best[2], win)
        house = None if best is None else _point(best[3], win)
        house_d = (
            None
            if best is None
            else float(
                project(shapely.Point(best[3][0], best[3][1]), WGS84, crs).distance(outline_m)
            )
        )
        raw_house[rid] = house_d
        raw_ends[rid] = (
            None
            if best is None
            else (
                project(shapely.Point(best[2][0], best[2][1]), WGS84, crs),
                project(shapely.Point(best[3][0], best[3][1]), WGS84, crs),
            )
        )
        cases: list[Case] = []
        q95_raw: list[float] = []  # the gate reads these, unrounded
        for share in (pv["share"], pv["share_looser"]):
            if q is None:
                continue
            r = hf.residual(q, share, pv["reserve"], pv["committed"])
            q30, q95 = hf.exceeded(r, 30.0), hf.exceeded(r, 95.0)
            q95_raw.append(float(q95))
            cases.append(
                Case(
                    share=share,
                    residual_q30_m3s=round(q30, 6),
                    residual_q95_m3s=round(q95, 6),
                    design_kw=None
                    if raw is None
                    else round(float(hf.power_kw(q30, raw, pv["efficiency"], pv["retained"])), 3),
                    dry_kw=None
                    if raw is None
                    else round(float(hf.power_kw(q95, raw, pv["efficiency"], pv["retained"])), 3),
                )
            )
        # admission reads the smaller of the two falls; a crossing on the floor alone is not
        # evaluated, survey needed
        falls = [f for f in (raw, raw_line) if f is not None]
        admit_fall = min(falls) if falls else None
        guarded = (
            None if admit_fall is None else hf.guarded_head_m(admit_fall, guard, pv["retained"])
        )
        raw_guarded[rid] = guarded
        floor_guard = None if raw is None else hf.guarded_head_m(raw, guard, pv["retained"])
        head_test = _test(None if guarded is None else guarded >= gate_head)
        head_note = None
        if head_test == "fail" and floor_guard is not None and floor_guard >= gate_head:
            head_test, head_note = "not_evaluated", SURVEY
        elif head_test == "pass" and floor is not win and raw_line is None:
            # the floor's read alone, the line's own pixels no data: never a pass
            head_test, head_note = "not_evaluated", SURVEY_NO_LINE
        distance_raw = float(gm.distance(outline_m))
        reach_d = house_d if house_d is not None else distance_raw

        thresholds = (gate_q95, gate_kw, gate_dist)
        gate = _gate(q95_raw, 0, guarded, head_test, reach_d, thresholds, pv["efficiency"])
        outcome = _outcome(gate)
        shadow = _gate(q95_raw, 1, guarded, head_test, reach_d, thresholds, pv["efficiency"])
        distance = round(distance_raw, 1)
        grad = cols.get("sgr_dk_rav")
        gval = None if grad is None else float(grad[i])
        atlas = None if gval is None or not np.isfinite(gval) else gval / 10.0
        ratio = (
            None
            if raw is None or best is None or best[1] <= 0 or not atlas
            else round(raw / (best[1] / 1000.0) / atlas, 2)
        )
        rows.append(
            Reach(
                reach_id=rid,
                main_river=int(cols["MAIN_RIV"][i]),
                order=int(cols["ORD_STRA"][i]),
                upland_km2=round(float(cols["UPLAND_SKM"][i]), 1),
                distance_m=distance,
                length_m=round(float(gm.intersection(disk).length), 1),
                fall_m=fall,
                line_fall_m=None if on_line is None else round(max(on_line[0], 0.0), 1),
                over_m=None if best is None else round(best[1], 1),
                intake=intake,
                powerhouse=house,
                powerhouse_distance_m=None if house_d is None else round(house_d, 1),
                atlas_gradient_m_per_km=None if atlas is None else round(atlas, 1),
                gradient_ratio=ratio,
                flow=FlowRead(
                    source=series.source,
                    outcome=series.outcome,
                    label=series.label,
                    reason=series.reason,
                    lowest_month_m3s=series.inputs["dis_m3_pmn"],
                    mean_m3s=series.inputs["dis_m3_pyr"],
                    highest_month_m3s=series.inputs["dis_m3_pmx"],
                ),
                cases=cases,
                guarded_head_m=None if guarded is None else round(guarded, 2),
                gate=gate,
                outcome=outcome,
                label="UNCONFIRMED" if outcome == "admitted" else outcome.replace("_", " "),
                head_note=head_note,
                shadow_gate=shadow,
                shadow_outcome=_outcome(shadow),
            )
        )
    if not rows:
        return empty("no_reach", None), warnings
    if no_dem is not None:
        warnings.append(f"the hydro reaches have no DEM elevation ({no_dem}): no fall is read")
    order = {"admitted": 0, "not_evaluated": 1, "fails": 2}
    rows.sort(
        key=lambda r: (
            order[r.outcome],
            -(r.cases[0].dry_kw or 0.0) if r.cases else 0.0,
            -r.upland_km2,
            r.reach_id,
        )
    )
    # the proposal's order and numbers, a single site only (`hydro_propose`, on by default)
    propose = "hydro_propose" in p and bool(p["hydro_propose"].value) and not batch
    proposable: list[Reach] = []
    proposal_note: str | None = None
    if propose:
        # the border rule filters before the ranking: the proposable reaches first, in the
        # proposal's order, then every other reach, listed and numbered with its note
        sides = {r.reach_id: border_side(raw_ends.get(r.reach_id), country) for r in rows}
        ok = [r for r in rows if sides[r.reach_id][0] in ("inside", "near")]
        rest = [r for r in rows if sides[r.reach_id][0] not in ("inside", "near")]
        rows = [
            r.model_copy(
                update={
                    "rank": i + 1,
                    "border": sides[r.reach_id][0],
                    "border_note": sides[r.reach_id][1],
                }
            )
            for i, r in enumerate(
                [*proposal_order(ok, pv["share"]), *proposal_order(rest, pv["share"])]
            )
        ]
        proposable = rows[: len(ok)]
        if not proposable:
            proposal_note = (
                sides[rows[0].reach_id][1]
                if country is None
                else f"no reach is proposed: none has its intake and its powerhouse in "
                f"{country.name} or within {BORDER_M:g} m of its border"
            )
    schemes: list[Scheme] = []
    note_confirmed: str | None = None
    if confirmed_id is not None and batch:
        # a single-site input only
        note_confirmed = (
            f"the confirmed reach {confirmed_id} is a single-site input: a batch ignores it"
        )
    elif confirmed_id is not None:
        hit = next((r for r in rows if r.reach_id == confirmed_id), None)
        if hit is None:
            note_confirmed = (
                f"the confirmed reach {confirmed_id} is not within {radius} of the outline, "
                "so no scheme is sized"
            )
            warnings.append(note_confirmed)
        else:
            s, why = _scheme(
                hit,
                daily.get(hit.reach_id),
                raw_falls.get(hit.reach_id),
                penstock_m=raw_over.get(hit.reach_id),
                distance_m=raw_house.get(hit.reach_id),
                guarded_head_m=raw_guarded.get(hit.reach_id),
                confirmed=True,
                p=p,
                pv=pv,
            )
            if s is None:
                note_confirmed = f"the confirmed reach {confirmed_id} can't be sized: {why}"
                warnings.append(note_confirmed)
            else:
                side, _ = border_side(raw_ends.get(hit.reach_id), country)
                if side == "across" and country is not None:
                    s = s.model_copy(
                        update={
                            "border_note": f"its intake or powerhouse lies across the border, "
                            f"outside {country.name}: {CONSENT}"
                        }
                    )
                schemes.append(s)
    if batch and bool(p["hydro_batch_sizing"].value):
        for row in rows:
            if row.outcome != "admitted":
                continue
            unconfirmed, _ = _scheme(
                row,
                daily.get(row.reach_id),
                raw_falls.get(row.reach_id),
                penstock_m=raw_over.get(row.reach_id),
                distance_m=raw_house.get(row.reach_id),
                guarded_head_m=raw_guarded.get(row.reach_id),
                confirmed=False,
                p=p,
                pv=pv,
            )
            if unconfirmed is not None:
                schemes.append(unconfirmed)
    proposal: Proposal | None = None
    if propose and confirmed_id is None and proposable:
        top = proposable[0]
        proposal, proposed = _propose(
            top,
            daily.get(top.reach_id),
            raw_falls.get(top.reach_id),
            penstock_m=raw_over.get(top.reach_id),
            distance_m=raw_house.get(top.reach_id),
            p=p,
            pv=pv,
            guarded_head_m=raw_guarded.get(top.reach_id),
        )
        if proposed is not None:
            schemes.append(proposed)
    n_adm = sum(r.outcome == "admitted" for r in rows)
    n_fail = sum(r.outcome == "fails" for r in rows)
    n_ne = sum(r.outcome == "not_evaluated" for r in rows)
    return (
        ReachesReading(
            status="read",
            reason=None,
            radius_km=radius_m / 1000.0,
            reaches=rows[:LISTED],
            counted=len(rows),
            admitted=n_adm,
            fails=n_fail,
            not_evaluated=n_ne,
            schemes=schemes,
            confirmed_reach=confirmed_id,
            confirmed_note=note_confirmed,
            sources=sources,
            floor_search=floor_search(win, float(p["hydro_floor_m"].value)),
            proposal=proposal,
            proposal_note=proposal_note if confirmed_id is None else None,
            note=(
                f"{len(rows)} HydroRIVERS reach(es) within {radius}: {n_adm} pass every test "
                f"of the gate (UNCONFIRMED), {n_fail} fail one, {n_ne} not evaluated. Flow is "
                "RiverATLAS's lowest month repeated daily, a provisional proxy; firm credit is "
                "zero"
            ),
        ),
        warnings,
    )
