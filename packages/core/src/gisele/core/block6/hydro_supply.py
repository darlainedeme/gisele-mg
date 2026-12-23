"""Hydro's costs and its column in the preview. Block 6 sizes block 5's schemes beside the run with
it (`supply.hydro_record`), behind block5.hydro_option.

**The bill is the desk model**, every centre USD 2025, tagged D and provisional. Since the cost
curve, these rates only split the curve's total between the lines:

| Component | Rate | Quantity, factor | Labour | O&M | Life |
|---|---|---|---|---|---|
| intake, forebay, tailrace | 8,000 a scheme | x terrain (1, or 2 difficult) | in | 0.5% | 35 y |
| canal | 100 a m at 0.25 m2 | x section / 0.25 x terrain | in | 0.5% | 35 y |
| powerhouse | 250 a m2 | max(12 m2, 0.5 m2 a kW) | + 12% | 0.5% | 35 y |
| turbine, generator, controls | 2,000 a kWe | the rating | + 12% | 2% | 15 y |
| penstock | 150 a m (150 mm, 10 bar) | x (d/150)^2 x max(1, bar/10) | in | 1% | 25 y |
| gravity headrace | 75 a m, installed (HDPE, about 150 mm) | the supplied metres | in | 1% | 25 y |
| local board | 500 a scheme | | + 12% | 2% | 10 y |
| new track | 19,088 a km, installed | an incremental spur only | in | 1% | 25 y |

The 12% installation labour is added once, to the three items priced before labour (a 10 kW case:
51,274.40 installed and 635.54 a year, which the tests reproduce). O&M is a share of each item's
installed cost. Naubise's high fail puts a half-bill case beside the centre.

- **Layout.** With the layout unresolved, the pressure pipe runs the head stretch's whole length
  with no canal: a runnable D all-pressure-pipe scenario labelled "layout unconfirmed". A supplied
  layout replaces it with the user's pressure pipe, canal and gravity headrace lengths. A canal or
  headrace never sits beside the full-stretch pipe.
- **Access.** Only an incremental new spur is priced, at the installed D rate, with no
  markup. Covered access (shared, existing, or in another package) prices nothing.
  Unresolved access reads "hydro access not priced", and the total is a priced subtotal.
- **Admissibility.** Non-finite or non-physical quantities and prices are refused before any
  arithmetic. A bore below 150 mm is priced at the 150 mm rate as a labelled D cost proxy, its
  actual bore kept for the hydraulics. A rating outside 1 to 1,000 kWe is refused. A refused bill
  has no NPC.
- **Markups by line.** Block 6's soft costs apply only to lines priced before them: never
  to the installed track.

**The column.** A scheme is one size column in the preview, held at its rating: its output each hour
is at most the day's available power, spilled where the load can't take it, with no firm credit. On
RiverATLAS's constant flow it is flat.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal

import numpy as np

from gisele.core.params import Param, param

HYDRO_COSTS = "the hydro cost model, a provisional installed cost estimate, USD 2025"
D = "a placeholder (D), provisional"
RANGE_KW: Final = (1.0, 1000.0)

# Each class is read at its geometric midpoint, its total the rate times that kWe.
G1_CLASSES: Final[tuple[tuple[str, float, float, str], ...]] = (
    ("10 kWe", 10.0, 10083.0, "earlier Indonesian programme means"),
    (
        "over 10 to under 20 kWe",
        math.sqrt(10.0 * 20.0),
        5595.0,
        "earlier Indonesian programme means",
    ),
    ("20 to 100 kWe", math.sqrt(20.0 * 100.0), 2818.0, "earlier Indonesian programme means"),
    (
        "over 100 to 1,000 kWe",
        math.sqrt(100.0 * 1000.0),
        8609.0,
        "the geometric midpoint of the IRENA small-hydro range (IEA-ETSAP/IRENA 2015, Table 2)",
    ),
)
# the method's test against eight published outturns, the tested range
G1_TESTED: Final = (0.38, 2.32)


def fit_curve(
    classes: Sequence[tuple[str, float, float, str]] = G1_CLASSES,
) -> tuple[float, float, float]:
    """The power law total = a x kWe^b through the classes' points, by least squares on log total
    against log kWe: (a, b, R squared in logs). The four classes give a = 6,026.2 and
    b = 1.0026 with R squared 0.88."""
    x = np.log([k for _, k, _, _ in classes])
    y = np.log([k * rate for _, k, rate, _ in classes])
    b, ln_a = np.polyfit(x, y, 1)
    fitted = ln_a + b * x
    r2 = 1.0 - float(((y - fitted) ** 2).sum()) / float(((y - y.mean()) ** 2).sum())
    return float(math.exp(ln_a)), float(b), r2


CURVE_A, CURVE_B, CURVE_R2 = fit_curve()
# the curve against each class's total, lowest and highest: 0.60 at 10 kWe, 2.16 at 20 to 100
CURVE_MISFIT: Final = (
    min(CURVE_A * k**CURVE_B / (k * r) for _, k, r, _ in G1_CLASSES),
    max(CURVE_A * k**CURVE_B / (k * r) for _, k, r, _ in G1_CLASSES),
)
CURVE_BASIS = (
    "a power law, cost = a x kWe^b, fitted by least squares on log total cost against log kWe "
    "through the capacity-only rates at the classes' geometric midpoints (10 "
    "kWe 10,083, over 10 to under 20 kWe 5,595, 20 to 100 kWe 2,818 USD/kWe from earlier "
    "Indonesian programme means; over 100 to 1,000 kWe 8,609 USD/kWe, the IRENA small-hydro "
    "range's geometric midpoint), USD 2025, the scheme's installed cost from intake to its "
    "terminals"
)
PIPE_MM: Final = (150.0, 1500.0)
PIPE_BAR_MAX: Final = 20.0
M_PER_BAR: Final = 10.2

Layout = Literal["all_pressure_pipe", "supplied"]
Access = Literal["not_priced", "covered", "spur"]
LAYOUT_LABELS: Final[dict[str, str]] = {
    "all_pressure_pipe": "layout unconfirmed: the D all-pressure-pipe scenario, the pressure "
    "pipe along the head stretch's whole length with no canal; a comparison on it is "
    "conditional",
    "supplied": "the supplied layout: the user's pressure pipe, canal and gravity headrace",
}
ACCESS_LABELS: Final[dict[str, str]] = {
    "not_priced": "hydro access not priced: the need, route or overlap is unresolved",
    "covered": "access covered: shared or existing access, or works in another package",
    "spur": "an incremental new spur at the installed D rate, its route and length supplied",
}

Item = Literal["intake", "canal", "headrace", "powerhouse", "turbine", "penstock", "board", "track"]
ITEMS: Final[tuple[Item, ...]] = (
    "intake",
    "canal",
    "headrace",
    "powerhouse",
    "turbine",
    "penstock",
    "board",
    "track",
)
# the items priced before labour, which take the installation labour once
BEFORE_LABOUR: Final = frozenset({"powerhouse", "turbine", "board"})
# the items block 6's soft costs never reach: the track's installed D rate already holds its
# construction, design and supervision
NO_MARKUP: Final = frozenset({"track"})
LABELS: Final[dict[Item, str]] = {
    "intake": "intake, forebay and tailrace",
    "canal": "canal",
    "headrace": "gravity headrace, ordinary low-pressure HDPE (the D reference class)",
    "powerhouse": "powerhouse",
    "turbine": "turbine, generator and controls",
    "penstock": "penstock, fittings and supports",
    "board": "local electrical board",
    "track": "new access track to the powerhouse, an incremental spur",
}

PARAMS: dict[str, Param] = {
    "hydro_intake_usd": param(8000.0, "USD", f"{HYDRO_COSTS}: intake, forebay and tailrace, {D}"),
    "hydro_canal_usd_m": param(100.0, "USD/m", f"{HYDRO_COSTS}: canal at 0.25 m2, {D}"),
    "hydro_canal_section_m2": param(0.25, "m2", f"{HYDRO_COSTS}: the reference section, {D}"),
    "hydro_layout": param(
        "all_pressure_pipe",
        None,
        "the conveyance layout: all_pressure_pipe, the D scenario labelled layout unconfirmed (the "
        "pressure pipe along the head stretch, no canal), or supplied, the user's own lengths "
        "below",
        choices=(
            ("all_pressure_pipe", "Layout unconfirmed: pressure pipe along the head stretch"),
            ("supplied", "Supplied layout: the lengths entered"),
        ),
    ),
    "hydro_penstock_m": param(
        0.0, "m", "the supplied layout's pressure pipe length; read only with the supplied layout"
    ),
    "hydro_canal_m": param(
        0.0, "m", "the supplied layout's canal length; read only with the supplied layout"
    ),
    "hydro_headrace_m": param(
        0.0,
        "m",
        "the supplied layout's gravity headrace length, priced at hydro_headrace_usd_m as its "
        "own asset, apart from the canal and the pressure pipe",
    ),
    "hydro_access": param(
        "not_priced",
        None,
        "the powerhouse's access: not_priced (the need, route or overlap unresolved), covered "
        "(shared or existing access, or in another package), or spur (an incremental new track, "
        "its length below)",
        choices=(
            ("not_priced", "Access not priced"),
            ("covered", "Access covered"),
            ("spur", "A new spur"),
        ),
    ),
    "hydro_access_m": param(
        0.0, "m", "the incremental new spur's length, net of existing and shared access"
    ),
    "hydro_powerhouse_usd_m2": param(250.0, "USD/m2", f"{HYDRO_COSTS}: the building, {D}"),
    "hydro_powerhouse_m2_kw": param(0.5, "m2/kW", f"{HYDRO_COSTS}: floor a kW, {D}"),
    "hydro_powerhouse_min_m2": param(12.0, "m2", f"{HYDRO_COSTS}: the smallest house, {D}"),
    "hydro_turbine_usd_kw": param(2000.0, "USD/kW", f"{HYDRO_COSTS}: turbine and controls, {D}"),
    "hydro_pipe_usd_m": param(150.0, "USD/m", f"{HYDRO_COSTS}: at 150 mm and 10 bar, {D}"),
    "hydro_headrace_usd_m": param(
        75.0,
        "USD/m",
        "an ordinary low-pressure HDPE gravity headrace of about "
        "150 mm nominal class, installed (pipe, ordinary joints and fittings, ordinary "
        "installation), half the steel pressure pipe's 150 a metre at the reference size; "
        "special crossings, major civil works or a larger bore need the user's own rate, and "
        f"0 leaves the headrace unpriced, {D}",
    ),
    "hydro_pipe_velocity_m_s": param(
        2.5, "m/s", "the penstock's design velocity: the middle of 2 to 3 m/s (D)"
    ),
    "hydro_surge_allowance": param(
        0.25,
        "share of the static head",
        "the surge allowance on the static head that gives the design pressure: a D desk "
        "centre, a screen between UNIDO's 10% minimum provision for "
        "the tail end and NCAT's 40% selection allowance; a site-specific transient check is "
        f"for construction, {D}",
    ),
    "hydro_board_usd": param(500.0, "USD", f"{HYDRO_COSTS}: the local board, {D}"),
    "hydro_track_usd_km": param(
        19088.0, "USD/km", f"{HYDRO_COSTS}: catalogue v9's installed track, {D}"
    ),
    "hydro_terrain_factor": param(
        1.0, None, f"{HYDRO_COSTS}: 1 ordinary ground, 2 difficult; no data for difficult (D)"
    ),
    "hydro_labour_share": param(0.12, None, f"{HYDRO_COSTS}: installation labour, once, {D}"),
    "hydro_bill_factor": param(
        1.0,
        None,
        "the whole bill's multiplier: 1 the centre, 0.5 the half-bill case beside it (Naubise's "
        "2.49x high fail)",
    ),
    # the curve's two coefficients, fitted in code from the class table, never typed in
    "hydro_curve_a": param(
        CURVE_A,
        "USD",
        f"the whole-scheme cost curve's coefficient a: {CURVE_BASIS}; {D}",
    ),
    "hydro_curve_b": param(
        CURVE_B,
        None,
        f"the whole-scheme cost curve's exponent b on the kWe priced: {CURVE_BASIS}; {D}",
    ),
}
# the price inputs that must be finite and not negative, and those that must be positive
PRICES: Final = (
    "hydro_intake_usd",
    "hydro_canal_usd_m",
    "hydro_powerhouse_usd_m2",
    "hydro_powerhouse_m2_kw",
    "hydro_powerhouse_min_m2",
    "hydro_turbine_usd_kw",
    "hydro_pipe_usd_m",
    "hydro_headrace_usd_m",
    "hydro_board_usd",
    "hydro_track_usd_km",
    "hydro_labour_share",
    "hydro_surge_allowance",
)
POSITIVE: Final = (
    "hydro_canal_section_m2",
    "hydro_pipe_velocity_m_s",
    "hydro_terrain_factor",
    "hydro_bill_factor",
    # a positive exponent keeps the total rising with size
    "hydro_curve_a",
    "hydro_curve_b",
)

OM_SHARE: Final[dict[Item, float]] = {
    "intake": 0.005,
    "canal": 0.005,
    "headrace": 0.01,
    "powerhouse": 0.005,
    "turbine": 0.02,
    "penstock": 0.01,
    "board": 0.02,
    "track": 0.01,
}
LIFE_YEARS: Final[dict[Item, float]] = {
    "intake": 35.0,
    "canal": 35.0,
    "headrace": 25.0,
    "powerhouse": 35.0,
    "turbine": 15.0,
    "penstock": 25.0,
    "board": 10.0,
    "track": 25.0,
}


@dataclass(frozen=True)
class Quantities:
    """One scheme's quantities. `penstock_m` is the pressure pipe: the head stretch's length in
    the all-pressure-pipe scenario, the user's in a supplied layout. `track_m` is an incremental
    new spur, read only with `access` "spur"."""

    rating_kw: float
    penstock_m: float
    design_flow_m3s: float
    gross_head_m: float
    canal_m: float = 0.0
    headrace_m: float = 0.0
    track_m: float = 0.0
    layout: Layout = "all_pressure_pipe"
    access: Access = "not_priced"


@dataclass(frozen=True)
class Line:
    item: Item
    label: str
    quantity: float
    unit: str
    rate_usd: float
    base_usd: float  # before labour
    labour_usd: float
    installed_usd: float
    om_usd_year: float
    life_years: float
    markup_eligible: bool = True
    note: str | None = None


@dataclass(frozen=True)
class Bill:
    """The scheme's bill, or the reason it is not evaluated (`lines` empty then). `unpriced`
    names the works the bill leaves out, so a total with any is a priced subtotal;
    `conditional` names what a comparison on it rests on (the unconfirmed layout); `proxies`
    the D cost proxies in it."""

    lines: tuple[Line, ...]
    installed_usd: float
    om_usd_year: float
    diameter_mm: float | None
    pressure_bar: float | None
    reason: str | None = None
    layout: str = "all_pressure_pipe"
    access: str = "not_priced"
    unpriced: tuple[str, ...] = field(default_factory=tuple)
    conditional: tuple[str, ...] = field(default_factory=tuple)
    proxies: tuple[str, ...] = field(default_factory=tuple)
    # the component bill's own installed total before its lines were scaled to the
    # curve's, the curve's total and the kWe it priced (None on a refused bill)
    component_usd: float | None = None
    curve_usd: float | None = None
    curve_kw: float | None = None

    @property
    def evaluated(self) -> bool:
        return self.reason is None

    @property
    def priced_subtotal(self) -> bool:
        return bool(self.unpriced)


def pipe(
    design_flow_m3s: float, gross_head_m: float, velocity_m_s: float, surge: float = 0.0
) -> tuple[float, float]:
    """The penstock's bore (mm) at the design velocity and its design pressure (bar): the
    gross head with the surge allowance, at 10.2 m a bar."""
    d_m = math.sqrt(4.0 * max(design_flow_m3s, 0.0) / (math.pi * velocity_m_s))
    return d_m * 1000.0, gross_head_m * (1.0 + surge) / M_PER_BAR


def _refused(q: Quantities, why: str, d_mm: float | None = None, bar: float | None = None) -> Bill:
    return Bill((), 0.0, 0.0, d_mm, bar, f"{why}: not evaluated", layout=q.layout, access=q.access)


def _inadmissible(q: Quantities, p: Mapping[str, Any]) -> str | None:
    """Why the quantities or prices can't be priced, before any arithmetic, or None."""

    def finite(x: Any) -> bool:
        try:
            return math.isfinite(float(x))
        except (TypeError, ValueError):
            return False

    for k in ("rating_kw", "design_flow_m3s", "gross_head_m"):
        v = getattr(q, k)
        if not finite(v) or float(v) <= 0:
            return f"{k} must be a finite positive number, not {v!r}"
    for k in ("penstock_m", "canal_m", "headrace_m", "track_m"):
        v = getattr(q, k)
        if not finite(v) or float(v) < 0:
            return f"{k} must be a finite length of 0 or more, not {v!r}"
    for k in PRICES:
        if not finite(p.get(k)) or float(p[k]) < 0:
            return f"{k} must be a finite price of 0 or more, not {p.get(k)!r}"
    for k in POSITIVE:
        if not finite(p.get(k)) or float(p[k]) <= 0:
            return f"{k} must be a finite positive number, not {p.get(k)!r}"
    if q.layout not in LAYOUT_LABELS:
        return f"the layout {q.layout!r} is not one of {sorted(LAYOUT_LABELS)}"
    if q.access not in ACCESS_LABELS:
        return f"the access {q.access!r} is not one of {sorted(ACCESS_LABELS)}"
    if q.layout == "all_pressure_pipe" and (q.canal_m > 0 or q.headrace_m > 0):
        return (
            "a canal or gravity headrace needs the supplied layout, with the pressure pipe's "
            "own length, never the full head stretch of pipe beside it"
        )
    if q.layout == "supplied" and q.penstock_m <= 0:
        return "the supplied layout needs the pressure pipe's length"
    if q.layout == "all_pressure_pipe" and q.penstock_m <= 0:
        return "the head stretch's length is unknown"
    if q.access == "spur" and q.track_m <= 0:
        return "a new spur needs its length"
    if q.access != "spur" and q.track_m > 0:
        return f"a track length is priced only for a new spur, not with access {q.access!r}"
    return None


def component_bill(q: Quantities, p: Mapping[str, Any]) -> Bill:
    """It shares out the curve's total (`bill`), never prices the scheme."""
    why = _inadmissible(q, p)
    if why is not None:
        return _refused(q, why)

    def v(k: str) -> float:
        return float(p[k])

    lo, hi = RANGE_KW
    d_mm, bar = pipe(
        q.design_flow_m3s, q.gross_head_m, v("hydro_pipe_velocity_m_s"), v("hydro_surge_allowance")
    )
    if not lo <= q.rating_kw <= hi:
        return _refused(
            q,
            f"a rating of {q.rating_kw:.1f} kW is outside the cost model's {lo:g} to {hi:g} kWe",
            d_mm,
            bar,
        )
    if d_mm > PIPE_MM[1] or bar > PIPE_BAR_MAX:
        return _refused(
            q,
            f"a penstock of {d_mm:.0f} mm at a design pressure of {bar:.1f} bar is outside the "
            f"pipe rule's {PIPE_MM[0]:g} to {PIPE_MM[1]:g} mm through {PIPE_BAR_MAX:g} bar",
            d_mm,
            bar,
        )
    proxies: list[str] = []
    if d_mm < PIPE_MM[0]:
        proxies.append(
            f"a {d_mm:.0f} mm bore priced at the {PIPE_MM[0]:g} mm rate, the actual bore kept for "
            "the hydraulics: a D cost proxy below the pipe rule's scope"
        )
    surge = v("hydro_surge_allowance")
    proxies.append(
        f"the design pressure, {bar:.1f} bar, is the scheme's gross head "
        + (f"with a {surge:.0%} surge allowance" if surge > 0 else "alone, with no surge allowance")
        + ": the gross head stands in for the greatest static head along the pressure pipe (D)"
    )
    conditional = [LAYOUT_LABELS["all_pressure_pipe"]] if q.layout == "all_pressure_pipe" else []
    unpriced: list[str] = []
    headrace_rate = v("hydro_headrace_usd_m")
    if q.headrace_m > 0 and headrace_rate == 0:
        unpriced.append(
            f"a {q.headrace_m:g} m gravity headrace: its rate set to 0, scope unresolved"
        )
    elif q.headrace_m > 0 and headrace_rate == float(PARAMS["hydro_headrace_usd_m"].value):
        conditional.append(
            f"the {q.headrace_m:g} m gravity headrace priced at the D reference class, an "
            f"ordinary low-pressure HDPE line of about 150 mm at USD {headrace_rate:g} a metre "
            "installed: special crossings, major civil works or a larger bore need the user's "
            "own rate"
        )
    elif q.headrace_m > 0:
        # a rate the user set for the supplied headrace's own scope: a matched override, not the
        # reference class, and nothing conditional on it
        proxies.append(
            f"the {q.headrace_m:g} m gravity headrace at the user's own USD {headrace_rate:g} a "
            "metre installed, for its supplied scope: a matched rate, not the D reference class"
        )
    if q.access == "not_priced":
        unpriced.append(ACCESS_LABELS["not_priced"])
    terrain = v("hydro_terrain_factor")
    priced_mm = max(d_mm, PIPE_MM[0])
    pipe_rate = v("hydro_pipe_usd_m") * (priced_mm / 150.0) ** 2 * max(1.0, bar / 10.0) * terrain
    house_m2 = max(v("hydro_powerhouse_min_m2"), v("hydro_powerhouse_m2_kw") * q.rating_kw)
    rows: list[tuple[Item, float, str, float]] = [
        ("intake", 1.0, "scheme", v("hydro_intake_usd") * terrain),
        (
            "canal",
            q.canal_m,
            "m",
            v("hydro_canal_usd_m") * v("hydro_canal_section_m2") / 0.25 * terrain,
        ),
        ("headrace", q.headrace_m, "m", headrace_rate * terrain),
        ("powerhouse", house_m2, "m2", v("hydro_powerhouse_usd_m2")),
        ("turbine", q.rating_kw, "kW", v("hydro_turbine_usd_kw")),
        ("penstock", q.penstock_m, "m", pipe_rate),
        ("board", 1.0, "scheme", v("hydro_board_usd")),
        ("track", q.track_m / 1000.0, "km", v("hydro_track_usd_km")),
    ]
    factor = v("hydro_bill_factor")
    labour = v("hydro_labour_share")
    lines: list[Line] = []
    for item, qty, unit, rate in rows:
        base = qty * rate * factor
        lab = base * labour if item in BEFORE_LABOUR else 0.0
        inst = base + lab
        lines.append(
            Line(
                item=item,
                label=LABELS[item],
                quantity=round(qty, 6),
                unit=unit,
                rate_usd=round(rate * factor, 6),
                base_usd=base,
                labour_usd=lab,
                installed_usd=inst,
                om_usd_year=inst * OM_SHARE[item],
                life_years=LIFE_YEARS[item],
                markup_eligible=item not in NO_MARKUP,
                note=ACCESS_LABELS[q.access] if item == "track" else None,
            )
        )
    return Bill(
        lines=tuple(lines),
        installed_usd=sum(x.installed_usd for x in lines),
        om_usd_year=sum(x.om_usd_year for x in lines),
        diameter_mm=d_mm,
        pressure_bar=bar,
        layout=q.layout,
        access=q.access,
        unpriced=tuple(unpriced),
        conditional=tuple(conditional),
        proxies=tuple(proxies),
    )


def bill(q: Quantities, p: Mapping[str, Any]) -> Bill:
    """The scheme's bill as block 6 prices it: the scheme from intake to its terminals costs the
    curve's total, a x kWe^b at the kWe the run prices (its rating), times the bill factor. The
    track, an incremental spur the user supplies, is outside the curve's scope and stays as priced
    (none by default). A refused component bill is refused here too, for the same reason."""
    comp = component_bill(q, p)
    if not comp.evaluated:
        return comp
    curve = float(p["hydro_curve_a"]) * q.rating_kw ** float(p["hydro_curve_b"])
    curve *= float(p["hydro_bill_factor"])
    component = sum(x.installed_usd for x in comp.lines if x.item != "track")
    if component <= 0:
        return _refused(
            q,
            "the component bill sums to nothing, so the curve's total has no lines to share",
            comp.diameter_mm,
            comp.pressure_bar,
        )
    k = curve / component

    def scaled(x: Line) -> Line:
        if x.item == "track":
            return x
        return replace(
            x,
            rate_usd=round(x.rate_usd * k, 6),
            base_usd=x.base_usd * k,
            labour_usd=x.labour_usd * k,
            installed_usd=x.installed_usd * k,
            om_usd_year=x.om_usd_year * k,
        )

    lines = tuple(scaled(x) for x in comp.lines)
    return replace(
        comp,
        lines=lines,
        installed_usd=sum(x.installed_usd for x in lines),
        om_usd_year=sum(x.om_usd_year for x in lines),
        component_usd=component,
        curve_usd=curve,
        curve_kw=q.rating_kw,
    )


def npc(
    b: Bill,
    rate: float,
    years: int,
    markup: float,
    replacement_factor: Any,
    annuity: Any,
) -> float:
    """The bill's net present cost: each item's installed cost, with block 6's markup (without
    its installation share, which the bill holds) on the lines priced before soft costs only,
    bought again at its life less the salvage of the last unit, and its O&M each year
    (`replacement_factor` and `annuity` are block 6's). A refused bill has none: it raises."""
    if not b.evaluated or not b.lines:
        raise ValueError(f"a refused bill has no NPC: {b.reason}")
    if not math.isfinite(markup) or markup <= 0:
        raise ValueError(f"the markup must be a finite positive number, not {markup!r}")
    af = annuity(rate, years)
    return float(
        sum(
            x.installed_usd
            * (markup if x.markup_eligible else 1.0)
            * replacement_factor(x.life_years, years, rate)
            + x.om_usd_year * af
            for x in b.lines
        )
    )


# how far a day's available power may sit outside 0 to the rating, as a share of the rating,
# and still be read as on the bound (a float's rounding); beyond it the scheme is malformed
AVAILABLE_TOLERANCE: Final = 1e-9


def hourly_profile(
    available_kw: Sequence[float], rating_kw: float, hours: int = 8760
) -> np.ndarray:
    """The scheme's output a kW of rating each hour: each day's available power held over its
    24 hours (a D approximation, never an observed hourly flow), over the rating.

    The case's clock is `hours`, whole days of 24: the sequence must hold exactly that many days
    (365 on the standard year, as block 5 writes it), every value finite and between 0 and the
    rating within `AVAILABLE_TOLERANCE` of the rating. Anything else raises ValueError, so the
    caller reads the scheme as not evaluated: a short sequence is never tiled, an empty one never
    read as no generation, and a value off its bounds never clipped."""
    if not math.isfinite(rating_kw) or rating_kw <= 0:
        raise ValueError(f"a rating of {rating_kw!r} kW has no profile")
    if hours <= 0 or hours % 24:
        raise ValueError(f"the case's clock of {hours} hours is not whole days")
    days = hours // 24
    a = np.asarray(available_kw, dtype=float)
    if a.ndim != 1 or a.size != days:
        raise ValueError(
            f"the daily availability holds {a.size} values, not the case's {days} days"
        )
    if not np.isfinite(a).all():
        raise ValueError("the daily availability holds a value that is not finite")
    tol = AVAILABLE_TOLERANCE * rating_kw
    if float(a.min()) < -tol or float(a.max()) > rating_kw + tol:
        raise ValueError(
            f"the daily availability runs from {float(a.min()):.6g} to {float(a.max()):.6g} kW, "
            f"outside 0 to the rating of {rating_kw:.6g} kW"
        )
    return np.repeat(np.clip(a, 0.0, rating_kw), 24) / rating_kw


# the parameters the output prints only with block 5's schemes handed in (the default's bytes else)
PARAM_KEYS: Final = frozenset(PARAMS)
# the cost curve, which the output prints only with a scheme to size, so a run with a hydro
# reading and no scheme keeps block6/40's bytes, as the version it prints says
CURVE_KEYS: Final = frozenset({"hydro_curve_a", "hydro_curve_b"})
# wind's tie-line parameters, which hydro's tie line reads too
TIE_KEYS: Final = frozenset(
    {
        "wind_tie_lv_max_m",
        "wind_tie_lv_row",
        "wind_tie_mv_row",
        "wind_tie_pole_m",
        "wind_tie_power_factor",
    }
)
BESIDE = (
    "a case beside the run's sizing, never its sizing: blocks 8 and 9, the headline and the "
    "verdict read the run without hydro (an unconfirmed scheme, a priced subtotal, or no scheme "
    "that beats no hydro)"
)
RUN = (
    "the run's sizing: the scheme the user confirmed, chosen on complete cost against no hydro "
    "with a complete bill, a supplied layout and a tie to the power house evaluated and passed, "
    "held at its "
    "rating while the rest of the plant is sized around it; blocks 8 and 9, the headline and "
    "the verdict read it"
)
HELD = (
    "the run's scheme held at its rating, the rest of the plant sized again around it: the "
    "affordability loop's passes never choose again, they hold what the run chose (D)"
)
SUBTOTAL_STAYS = (
    "a priced subtotal never becomes the run's sizing: the scheme stays beside the run until "
    "its unpriced works are priced (enter the access as covered or a spur, and a layout whose "
    "every length has a rate)"
)
UNCONFIRMED_STAYS = (
    "an unconfirmed scheme never sizes a run: a batch's schemes are beside it, labelled"
)
LAYOUT_STAYS = (
    "the scheme's layout is not supplied: reach and flow confirmation alone don't fix its "
    "pressure-pipe or gravity scope, so the D layout's comparison stays beside the run until "
    "the layout's lengths are entered"
)
TIE_NOT_EVALUATED = (
    "tie not evaluated: {why}, so no tie can be rated to the power house and the scheme is "
    "not sized"
)
TIE_LIMIT_FAILED = "tie limit failed: {why}, so it gets no dispatch credit and is not sized"
GATE_FAILED = (
    "delivered dry-power gate failure: {kw:,.2f} kW of dry-season power reaches the power house "
    "after the tie, under the {gate:g} kW a batch reach needs, so it is not admitted"
)
GATE_NOT_EVALUATED = (
    "delivered dry-power gate not evaluated: the dry-season power at the {share:g} share is not "
    "read for this scheme, and an unconfirmed scheme is admitted only on a computed result of at "
    "least {gate:g} kW at the power house, so it is not admitted"
)
GATE_REPORTED = (
    "{kw:,.2f} kW of dry-season power reaches the power house after the tie, under the {gate:g} "
    "kW a batch reach needs; a confirmed scheme is sized on the user's confirmation, as before "
    "the tie"
)
DRY_NOT_EVALUATED = (
    "not evaluated: a design take entered alone has no natural flow, so no dry-season power is "
    "read (abstraction limit not tested)"
)
DRY_BASIS = (
    "the gate's dry-season power at the terminals (the 95% exceedance on the guarded head) "
    "carried through the tie: the tie's transfer is the same each interval and rises with what "
    "is sent, so the 95% exceedance after the tie is the tie applied to the one before"
)
TIE_STAYS = "the tie to the power house is not evaluated or failed: {why}"
BUS_PROPOSED = "the proposed mini-grid power house, frozen as the receiving bus"
BUS_MOVED = (
    "the power house where the run moved it: the tie is rated and sized again to it, never "
    "inherited from the earlier root"
)
SIZED_EARLIER = "sized to the earlier root"
COST_BASIS = (
    "the choice is on block 6's basis, the bill at block 6's markup and the tie line's NPC; "
    "block 8 then prices the same lines with its own duty, VAT and soft costs, so a close "
    "comparison is provisional until both branches are fully costed"
)
UNCONFIRMED = "UNCONFIRMED"
SPILL = (
    "the hour's surplus is split between PV, wind and hydro in proportion to each one's output "
    "that hour (a D rule, as wind's: the LP dumps surplus through one inequality, so it does "
    "not say which source spilled)"
)
ACCESS_SENSITIVITY = (
    "a D sensitivity, outside the central access quantity: the powerhouse's straight distance "
    "to the outline taken as new track at the installed D rate, conditional on its being new "
    "construction, its whole charged length incremental; no overlap with existing access is "
    "known, so none is removed"
)
# the tie's basis, written for a reader; its references are in the methods record
TIE_BASIS = (
    "straight-line distance from the scheme's powerhouse to the mini-grid power house, the "
    "whole length including any stretch inside the outline: schematic, an estimate and not a "
    "routed design"
)
PROFILE_NOTE = (
    "each day's available power held over its 24 hours (D): RiverATLAS's lowest month gives one "
    "flat day all year"
)
SUBTOTAL_DIAGNOSTIC = (
    "a priced subtotal's comparison, a labelled diagnostic only: it leaves the unpriced works "
    "out, so it is never chosen and never in a total"
)
SAME_DESIGN_USER = "the user's design take is the design at both shares"
SAME_DESIGN_Q30 = (
    "the looser share's residual Q30 gives the same design take, so the replay is its own design"
)
NO_LOOSER_DESIGN = "block 5 handed no design of the looser share's own: not evaluated"


@dataclass(frozen=True)
class SchemeIn:
    """One of block 5's schemes as block 6 reads it (block 5's `Scheme`, from its output)."""

    reach_id: int
    confirmed: bool
    label: str
    rating_kw: float
    gross_head_m: float
    head_source: str
    design_flow_m3s: float
    design_source: str
    natural_source: str
    natural_label: str
    available_kw: tuple[float, ...]
    available_kw_looser: tuple[float, ...]
    share: float
    share_looser: float
    efficiency: float
    rating_kw_beside: Mapping[str, float]
    penstock_m: float | None
    distance_m: float | None
    in_cost_range: bool
    reason: str | None
    abstraction_tested: bool = True
    take_exceeds_allowance: bool = False
    abstraction_note: str | None = None
    # The handoff: the looser share's own design, and its shadow gate
    design_flow_looser_m3s: float | None = None
    rating_kw_looser: float | None = None
    available_kw_looser_design: tuple[float, ...] = ()
    shadow_outcome: str | None = None
    # E7: the powerhouse's point (lon, lat), where the tie starts, and the gate's dry-season
    # power at its terminals on the guarded head at the centre and looser shares (block5/23)
    powerhouse: tuple[float, float] | None = None
    gate_dry_kw: tuple[float | None, ...] = ()

    @classmethod
    def read(cls, s: Mapping[str, Any]) -> SchemeIn:
        def opt(k: str) -> float | None:
            v = s.get(k)
            return None if v is None else float(v)

        return cls(
            reach_id=int(s["reach_id"]),
            confirmed=bool(s.get("confirmed")),
            label=str(s.get("label") or ""),
            rating_kw=float(s["rating_kw"]),
            gross_head_m=float(s["gross_head_m"]),
            head_source=str(s.get("head_source") or ""),
            design_flow_m3s=float(s["design_flow_m3s"]),
            design_source=str(s.get("design_source") or ""),
            natural_source=str(s.get("natural_source") or ""),
            natural_label=str(s.get("natural_label") or ""),
            available_kw=tuple(float(x) for x in s.get("available_kw") or ()),
            available_kw_looser=tuple(float(x) for x in s.get("available_kw_looser") or ()),
            share=float(s.get("share") or 0.0),
            share_looser=float(s.get("share_looser") or 0.0),
            efficiency=float(s.get("efficiency") or 0.0),
            rating_kw_beside={
                str(k): float(v) for k, v in (s.get("rating_kw_beside") or {}).items()
            },
            penstock_m=opt("penstock_m"),
            distance_m=opt("distance_m"),
            in_cost_range=bool(s.get("in_cost_range")),
            reason=None if s.get("reason") is None else str(s.get("reason")),
            abstraction_tested=bool(s.get("abstraction_tested", True)),
            take_exceeds_allowance=bool(s.get("take_exceeds_allowance", False)),
            abstraction_note=None
            if s.get("abstraction_note") is None
            else str(s.get("abstraction_note")),
            design_flow_looser_m3s=opt("design_flow_looser_m3s"),
            rating_kw_looser=opt("rating_kw_looser"),
            available_kw_looser_design=tuple(
                float(x) for x in s.get("available_kw_looser_design") or ()
            ),
            shadow_outcome=None if s.get("shadow_outcome") is None else str(s["shadow_outcome"]),
            powerhouse=_lonlat(s.get("powerhouse")),
            gate_dry_kw=tuple(None if x is None else float(x) for x in s.get("gate_dry_kw") or ()),
        )


def _lonlat(v: Any) -> tuple[float, float] | None:
    """A point block 5 wrote as {"lon", "lat"}, or None."""
    if not isinstance(v, Mapping) or v.get("lon") is None or v.get("lat") is None:
        return None
    return float(v["lon"]), float(v["lat"])


EARTH_M = 6_371_008.8  # the mean Earth radius (IUGG)


def straight_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The great-circle distance (m) between two (lon, lat) points: a straight tie's length."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_M * math.asin(min(1.0, math.sqrt(h)))


@dataclass(frozen=True)
class Bus:
    """The mini-grid power house a scheme's tie runs to: block 5's proposed root,
    frozen as the receiving bus, or where the run moved the power house; `earlier` is block
    5's proposed root when the run moved it, so the page prints both lengths."""

    lon: float
    lat: float
    source: str
    moved: bool = False
    earlier: tuple[float, float] | None = None


def tie_length(s: SchemeIn, bus: Bus | None) -> float | str:
    """The tie's straight length from the scheme's powerhouse to the bus (m), or why there is
    none: the tie's essential length is missing, so the tie is not evaluated."""
    if bus is None:
        return "the mini-grid power house's point is not known"
    if s.powerhouse is None:
        return "the scheme's powerhouse has no location"
    return straight_m(s.powerhouse, (bus.lon, bus.lat))


@dataclass(frozen=True)
class HydroInputs:
    """Block 5's schemes as block 6 sizes them (`runner.hydro_inputs`), with the run's
    country for the licensing flag; `note` says why there are none where there are none."""

    schemes: tuple[SchemeIn, ...]
    iso3: str | None = None
    note: str | None = None
    # the reach the run's own sizing holds, read from the run's block 6 output by the
    # affordability loop's passes: they hold it at its rating and never choose again
    held: int | None = None
    # E7: the mini-grid power house the ties run to, and the dry-season power a batch reach
    # needs after the tie (block 5's `hydro_gate_dry_kw`)
    bus: Bus | None = None
    gate_dry_kw: float = 5.0


def quantities(
    s: SchemeIn, p: Mapping[str, Any], *, rating_kw: float | None = None, flow: float | None = None
) -> Quantities | str:
    """The quantities the model reads for one scheme, or why they can't be had. A confirmed scheme
    reads the user's layout and access; a batch's UNCONFIRMED scheme is the D all-pressure-pipe
    scenario with its access not priced. `rating_kw` and `flow` replace the scheme's own for the
    looser share's own design."""
    layout = str(p["hydro_layout"]) if s.confirmed else "all_pressure_pipe"
    access = str(p["hydro_access"]) if s.confirmed else "not_priced"
    if layout == "supplied":
        pipe_m, canal_m, headrace_m = (
            float(p["hydro_penstock_m"]),
            float(p["hydro_canal_m"]),
            float(p["hydro_headrace_m"]),
        )
    else:
        if s.penstock_m is None:
            return (
                "the head stretch's length is unknown (no fall read on the reach), so the "
                "all-pressure-pipe scenario has no pipe: enter the supplied layout"
            )
        pipe_m, canal_m, headrace_m = s.penstock_m, 0.0, 0.0
    return Quantities(
        rating_kw=s.rating_kw if rating_kw is None else rating_kw,
        penstock_m=pipe_m,
        design_flow_m3s=s.design_flow_m3s if flow is None else flow,
        gross_head_m=s.gross_head_m,
        canal_m=canal_m,
        headrace_m=headrace_m,
        track_m=float(p["hydro_access_m"]) if access == "spur" else 0.0,
        layout=layout,  # type: ignore[arg-type]
        access=access,  # type: ignore[arg-type]
    )


def bill_record(b: Bill, markup: float, npc_usd: float) -> dict[str, Any]:
    """The bill as the output prints it, line by line."""
    return {
        "lines": [
            {
                "item": x.item,
                "label": x.label,
                "quantity": x.quantity,
                "unit": x.unit,
                "rate_usd": round(x.rate_usd, 4),
                "base_usd": round(x.base_usd, 2),
                "labour_usd": round(x.labour_usd, 2),
                "installed_usd": round(x.installed_usd, 2),
                "om_usd_year": round(x.om_usd_year, 2),
                "life_years": x.life_years,
                "markup_eligible": x.markup_eligible,
                **({"note": x.note} if x.note else {}),
            }
            for x in b.lines
        ],
        "layout": b.layout,
        "layout_label": LAYOUT_LABELS.get(b.layout, b.layout),
        "access": b.access,
        "access_label": ACCESS_LABELS.get(b.access, b.access),
        "conditional": list(b.conditional),
        "unpriced": list(b.unpriced),
        "priced_subtotal": b.priced_subtotal,
        "proxies": list(b.proxies),
        "installed_usd": round(b.installed_usd, 2),
        "om_usd_year": round(b.om_usd_year, 2),
        "diameter_mm": None if b.diameter_mm is None else round(b.diameter_mm, 1),
        "pressure_bar": None if b.pressure_bar is None else round(b.pressure_bar, 2),
        "markup": round(markup, 6),
        "markup_basis": "block 6's soft-cost markup without its installation share, on the lines "
        "priced before soft costs only (never the installed track): the installed "
        "rates and the 12% already hold the installation (D)",
        "npc_usd": round(npc_usd, 2),
        "source": HYDRO_COSTS,
        "tag": "D",
        # the curve's total and the kWe it priced, the component bill's own total beside
        # it, and the label every hydro cost carries
        "curve": {
            "kw_priced": None if b.curve_kw is None else round(b.curve_kw, 4),
            "installed_usd": None if b.curve_usd is None else round(b.curve_usd, 2),
            "usd_per_kw": None
            if b.curve_usd is None or not b.curve_kw
            else round(b.curve_usd / b.curve_kw, 2),
            "component_usd": None if b.component_usd is None else round(b.component_usd, 2),
            "a": round(CURVE_A, 4),
            "b": round(CURVE_B, 6),
            "basis": CURVE_BASIS,
            "misfit": [round(CURVE_MISFIT[0], 2), round(CURVE_MISFIT[1], 2)],
            "tested": list(G1_TESTED),
        },
        "label": PROVISIONAL,
    }


# A flag, never a limit: the sizing and the dispatch never read it.
LICENSING_SOURCE = "the licensing screen by country, provisional"
OPERATING_MODE = "an isolated mini-grid supplying consumers (D: the mode every off-grid run sizes)"
CAPACITY_BASIS = (
    "the branch's installed generating capacity, AC: PV inverters, the scheme's rating and any "
    "genset, wind or biomass sized, the battery inverter left out (D, a reading of each country's "
    "basis)"
)
_SOURCES: Final[dict[str, str]] = {
    "MOZ": "Decree 93/2021, arts. 6 and 7; Diploma 68/2023, art. 6; Decree 31/2026, art. 3",
    "NGA": "NERC Mini-Grid Regulations 2026, sections 4 and 7 to 9",
    "UGA": "Electricity (Isolated Grid Systems) Regulations 2020, S.I. 138, regs. 2 to 4 and 6 "
    "to 8; Electricity Act Cap. 157, sections 51 and 123",
    "KEN": "Energy Act 2019, section 117; Gazette Notice 2089 of 2024, regs. 2 and 4 to 6",
    "RWA": "RURA, the simplified licensing framework for rural electrification, arts. 2 to 4, "
    "7 and 9",
}


def _band(iso3: str, kw: float) -> tuple[str, str, bool]:
    """(band, what it means, whether it is a review) for one country at `kw`."""
    if iso3 == "MOZ":
        if kw <= 150.0:
            return (
                "up to 150 kW",
                "concession and inspection; exempt from the establishment and operation licences",
                False,
            )
        if kw < 151.0 or 1000.0 < kw < 1001.0:
            return ("a fractional gap between bands", "licensing review", True)
        if kw <= 1000.0:
            return ("151 kW to 1 MW", "establishment and operation licences", False)
        if kw <= 10000.0:
            return ("1.001 to 10 MW", "establishment and operation licences", False)
        return ("above 10 MW", "licensing review: outside the off-grid regime", True)
    if iso3 == "NGA":
        if kw <= 100.0:
            return (
                "up to 100 kW",
                "licensing review: NERC registration or a permit; the 100 kW test is on "
                "distributed power, left open on installed capacity; check state jurisdiction",
                True,
            )
        if kw <= 5000.0:
            return ("100 kW to 5 MW", "NERC permit; check state jurisdiction", False)
        return ("above 5 MW", "licensing review: above the isolated 5 MW ceiling", True)
    if iso3 == "UGA":
        if kw <= 2000.0:
            return (
                "up to and including 2 MW",
                "apply for ERA's certificate of exemption (the generation, distribution and sale "
                "licences)",
                False,
            )
        return ("above 2 MW", "licence application to ERA", True)
    if iso3 == "KEN":
        return (
            "commercial isolated supply",
            "EPRA review: commercial isolated supply" + (" above 1 MW" if kw > 1000.0 else ""),
            True,
        )
    if iso3 == "RWA":
        if kw < 50.0:
            return ("below 50 kW", "RURA registration", False)
        if kw <= 1000.0:
            return (
                "50 to 1,000 kW",
                "RURA simplified licensing"
                + (
                    "; the portal's 50 to 100 kW entry leaves the route to check"
                    if kw <= 100
                    else ""
                ),
                kw <= 100.0,
            )
        return ("above 1 MW", "licensing review: RURA's standard licensing", True)
    return ("", "licensing review required: no screen for this jurisdiction", True)


def licensing_flag(iso3: str | None, capacity_kw: float | None) -> dict[str, Any]:
    """A missing input reads "licensing review required"."""
    code = (iso3 or "").upper()
    flag: dict[str, Any] = {
        "jurisdiction": code or None,
        "operating_mode": OPERATING_MODE,
        "capacity_basis": CAPACITY_BASIS,
        "capacity_kw": capacity_kw,
        "source": LICENSING_SOURCE,
        "note": "a flag, never a limit: the sizing and the dispatch never read it",
    }
    if not code or capacity_kw is None:
        return {
            **flag,
            "band": None,
            "flag": "licensing review required",
            "reason": "the country or the capacity is missing",
            "review": True,
        }
    band, reason, review = _band(code, float(capacity_kw))
    return {
        **flag,
        "band": band or None,
        "flag": "licensing review required" if review else reason,
        "reason": reason,
        "review": review,
        "law": _SOURCES.get(code),
    }


# wherever a hydro cost is shown, on Site and resource, Supply, Costs, the report and the zip,
# it says it is provisional, with the curve's misfit to the class rates and the tested range.
PROVISIONAL = (
    "Hydro's cost here is provisional: method under test against independent bills. It is a "
    f"curve through four class rates (cost = {CURVE_A:,.0f} x kWe^{CURVE_B:.4f}, USD 2025), "
    f"which lies {CURVE_MISFIT[0]:.2f} to {CURVE_MISFIT[1]:.2f} times those rates; the method "
    f"came out {G1_TESTED[0]:.2f} to {G1_TESTED[1]:.2f} times the built schemes it was tested "
    "against."
)
