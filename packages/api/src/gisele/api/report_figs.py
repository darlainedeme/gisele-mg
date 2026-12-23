"""Report v2's figures: charts as SVG, dense maps as PNG at 200 dpi, one palette.

Every figure is drawn from the stored run and the tool's own layers (Overture buildings,
roads and water, the grid lines, the network, the polygon): no third-party tiles, so no
licence or network dependency. Every map carries a scale bar, a north arrow and the data
attribution. The palette steps in lightness as well as hue, so the figures read in
greyscale.
"""

from __future__ import annotations

import base64
import io
import logging
import math
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.figure import Figure
from matplotlib.legend_handler import HandlerBase
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import MaxNLocator

log = logging.getLogger(__name__)

# lightness steps: dark blue 30, orange 72, green 55, light blue 82, dark red 38, grey 80
INK = "#2a2420"
C_DARK = "#1b4f72"
C_ORANGE = "#e69f00"
C_GREEN = "#009e73"
C_LIGHT = "#9ecae1"
C_RED = "#a63603"
C_GREY = "#bdbdbd"
C_SAND = "#e8dcc8"
PALETTE = (C_DARK, C_ORANGE, C_GREEN, C_LIGHT, C_RED, C_GREY)

# the buildings on the report's two maps in the words and colours of the app's Demand and Network
# maps (`homesteads.tsx` in the web app): one classification, and one colour per meaning across the
# two maps and the app's
HOUSEHOLD = "households, by their chance of connecting"
INSTITUTION = "an institution (a public building)"
PRODUCTIVE = "a productive user that holds no household"
MEMBER = "another building of a homestead (the meter is in its main building)"
NOT_HOME = "not a home"
DROPPED = "a homestead the census calibration leaves without a household"
INSTITUTION_PART = "another building of an institution (its meter is at the main building)"
SERVED = "already served, left out of the customers"
NO_HOUSEHOLD = "a residential building the household rule gives no household"
CONNECTED = "connected, a service drop in the design"
MEMBER_CONNECTED = "another building of a connected homestead"
# no tariff in the legend, the caption names it
NOT_TAKING_UP = "a household not connecting, its homestead's other buildings with it"
BEYOND = (
    "a building beyond reach or over the connection cost cap, "
    "its homestead's other buildings with it"
)
CUSTOMER_STYLE: dict[str, tuple[str, str]] = {
    INSTITUTION: ("#cc79a7", "#cc79a7"),
    PRODUCTIVE: ("#e69f00", "#e69f00"),
}
OTHER_STYLE: dict[str, tuple[str, str]] = {
    MEMBER: ("#e6dccd", "#e6dccd"),
    NOT_HOME: ("#969696", "#969696"),
    DROPPED: ("#ffffff", "#6e6e6e"),
    INSTITUTION_PART: ("#e6c8da", "#e6c8da"),
    SERVED: ("#bee1cd", "#bee1cd"),
    NO_HOUSEHOLD: ("#cdcde1", "#cdcde1"),
}
REACH_STYLE: dict[str, tuple[str, str]] = {
    CONNECTED: ("#463e38", "#463e38"),
    MEMBER_CONNECTED: ("#78695f", "#78695f"),
    NOT_TAKING_UP: ("#f0e442", "#f0e442"),
    BEYOND: ("#d55e00", "#d55e00"),
}
# the entries a map shows even at zero, as the app's legends do
ALWAYS = (MEMBER, NOT_HOME)
# the chance of connecting from sand (unlikely) to blue (likely), the app's `ramp`
RAMP = ((205, 176, 138), (0, 114, 178))
DROP_LINE = "#8a7d71"
# the LV lines in the first of the app's feeder colours, which no other entry of either map takes
# (`FEEDER` in the web's networkColours.ts)
LV_LINE = "#4018f8"


def ramp(t: float) -> str:
    """The chance of connecting's colour, rounded as the app rounds it."""
    x = min(max(float(t), 0.0), 1.0)
    lo, hi = RAMP
    return "#{:02x}{:02x}{:02x}".format(
        *(math.floor(a + (b - a) * x + 0.5) for a, b in zip(lo, hi, strict=True))
    )


WATER = "#c6dbef"
ROAD = "#8c8c8c"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 8,
        "axes.edgecolor": "#6b6b6b",
        "axes.labelcolor": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": "#4a4a4a",
        "ytick.color": "#4a4a4a",
        "axes.titlesize": 9,
        "legend.frameon": False,
        "legend.fontsize": 7,
        "svg.fonttype": "path",
    }
)


def svg(fig: Figure) -> str:
    buf = io.StringIO()
    fig.savefig(buf, format="svg", bbox_inches="tight")
    plt.close(fig)
    text = buf.getvalue()
    return text[text.index("<svg") :]


def png(fig: Figure, dpi: int = 200) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f'<img alt="" src="data:image/png;base64,{b64}"/>'


def thousands(x: float, _pos: Any = None) -> str:
    return f"{x:,.0f}"


def auto_ticks(x: float, _pos: Any = None) -> str:
    return f"{x:,.0f}" if abs(x) >= 10 or float(x).is_integer() else f"{x:,.2f}".rstrip("0")


# ------------------------------------------------------------------ map furniture


def _nice(m: float) -> float:
    e = 10 ** math.floor(math.log10(m))
    for f in (1, 2, 5, 10):
        if f * e >= m:
            return float(f * e)
    return float(10 * e)


def furnish(ax: Any, lat: float, attribution: str) -> None:
    """A scale bar, a north arrow and the attribution on a lon-lat map."""
    ax.set_aspect(1.0 / math.cos(math.radians(lat)))
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    width_m = (x1 - x0) * 111_320.0 * math.cos(math.radians(lat))
    bar_m = _nice(width_m / 5.0)
    bar_deg = bar_m / (111_320.0 * math.cos(math.radians(lat)))
    bx, by = x0 + (x1 - x0) * 0.05, y0 + (y1 - y0) * 0.06
    ax.plot([bx, bx + bar_deg], [by, by], color=INK, lw=2.5, solid_capstyle="butt", zorder=20)
    label = f"{bar_m / 1000:g} km" if bar_m >= 1000 else f"{bar_m:g} m"
    ax.text(
        bx + bar_deg / 2,
        by + (y1 - y0) * 0.02,
        label,
        ha="center",
        va="bottom",
        fontsize=7,
        color=INK,
        zorder=20,
    )
    nx, ny = x0 + (x1 - x0) * 0.94, y0 + (y1 - y0) * 0.86
    ax.annotate(
        "",
        xy=(nx, ny + (y1 - y0) * 0.08),
        xytext=(nx, ny),
        arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.2},
        zorder=20,
    )
    ax.text(
        nx,
        ny + (y1 - y0) * 0.09,
        "N",
        ha="center",
        va="bottom",
        fontsize=8,
        fontweight="bold",
        color=INK,
        zorder=20,
    )
    box = {"facecolor": "white", "edgecolor": "none", "alpha": 0.75, "pad": 1.5}
    ax.text(
        x1,
        y0,
        attribution,
        ha="right",
        va="bottom",
        fontsize=5.5,
        color="#555555",
        zorder=20,
        bbox=box,
    )
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(True)
        s.set_color("#9a9a9a")
        s.set_linewidth(0.6)


def _polys(geoms: Sequence[Any]) -> list[np.ndarray]:
    out = []
    for g in geoms:
        if g is None or g.is_empty:
            continue
        parts = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
        for p in parts:
            if p.geom_type == "Polygon":
                out.append(np.asarray(p.exterior.coords))
    return out


def _lines(geoms: Sequence[Any]) -> list[np.ndarray]:
    out = []
    for g in geoms:
        if g is None or g.is_empty:
            continue
        parts = list(g.geoms) if g.geom_type.startswith("Multi") else [g]
        for p in parts:
            if p.geom_type == "LineString":
                out.append(np.asarray(p.coords))
            elif p.geom_type == "Polygon":
                out.append(np.asarray(p.exterior.coords))
    return out


def base_map(
    bounds: tuple[float, float, float, float],
    site: Any,
    roads: Sequence[Any] = (),
    water: Sequence[Any] = (),
    size: tuple[float, float] = (6.6, 4.6),
) -> tuple[Figure, Any]:
    fig, ax = plt.subplots(figsize=size)
    ax.set_facecolor("#fbfaf7")
    if water:
        polys = [g for g in water if g is not None and g.geom_type in ("Polygon", "MultiPolygon")]
        lines = [g for g in water if g is not None and "Line" in g.geom_type]
        ax.add_collection(
            PolyCollection(_polys(polys), facecolor=WATER, edgecolor="none", zorder=1)
        )
        ax.add_collection(LineCollection(_lines(lines), colors=WATER, linewidths=1.2, zorder=1))
    if roads:
        ax.add_collection(LineCollection(_lines(roads), colors=ROAD, linewidths=0.6, zorder=2))
    if site is not None:
        ax.add_collection(
            PolyCollection(
                _polys([site]),
                facecolor="none",
                edgecolor=INK,
                linewidths=1.4,
                linestyle="--",
                zorder=6,
            )
        )
    ax.set_xlim(bounds[0], bounds[2])
    ax.set_ylim(bounds[1], bounds[3])
    return fig, ax


def pad_bounds(
    b: tuple[float, float, float, float], frac: float = 0.08, min_deg: float = 0.004
) -> tuple[float, float, float, float]:
    w = max(b[2] - b[0], min_deg)
    h = max(b[3] - b[1], min_deg)
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    w, h = w * (1 + 2 * frac), h * (1 + 2 * frac)
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def legend_below(ax: Any, handles: list[Any], ncol: int = 4) -> None:
    ax.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.02),
        ncol=ncol,
        fontsize=7,
        handler_map={RampPatch: _RampHandler()},
    )


class RampPatch(Patch):
    """The legend's swatch for the households, the chance of connecting's ramp."""


class _RampHandler(HandlerBase):
    def create_artists(
        self,
        legend: Any,
        orig_handle: Any,
        xdescent: float,
        ydescent: float,
        width: float,
        height: float,
        fontsize: float,
        trans: Any,
    ) -> list[Any]:
        n = 12
        return [
            Rectangle(
                (-xdescent + width * i / n, -ydescent),
                width / n,
                height,
                facecolor=ramp((i + 0.5) / n),
                edgecolor="none",
                transform=trans,
            )
            for i in range(n)
        ]


def patch(color: str, label: str, hatch: str | None = None, edge: str | None = None) -> Any:
    return Patch(
        facecolor=color,
        edgecolor=edge or ("#555555" if hatch else color),
        hatch=hatch,
        label=label,
    )


def line_handle(color: str, label: str, lw: float = 1.5, ls: str = "-") -> Any:
    from matplotlib.lines import Line2D

    return Line2D([0], [0], color=color, lw=lw, ls=ls, label=label)


def dot_handle(color: str, label: str, marker: str = "o", size: float = 6) -> Any:
    from matplotlib.lines import Line2D

    return Line2D(
        [0],
        [0],
        marker=marker,
        color="none",
        markerfacecolor=color,
        markeredgecolor=INK,
        markersize=size,
        label=label,
    )


# ------------------------------------------------------------------ maps


def country_inset(border: Any, site_pt: tuple[float, float], country: str) -> str:
    fig, ax = plt.subplots(figsize=(2.6, 3.4))
    if border is not None:
        ax.add_collection(
            PolyCollection(_polys([border]), facecolor=C_SAND, edgecolor="#6b6b6b", linewidths=0.6)
        )
        b = border.bounds
        ax.set_xlim(b[0] - 0.5, b[2] + 0.5)
        ax.set_ylim(b[1] - 0.5, b[3] + 0.5)
    ax.plot(
        [site_pt[0]],
        [site_pt[1]],
        marker="o",
        color=C_RED,
        markersize=7,
        markeredgecolor="white",
        zorder=5,
    )
    ax.text(site_pt[0] + 0.4, site_pt[1], "site", fontsize=7, va="center", color=INK)
    furnish(ax, site_pt[1], f"{country} border: Overture divisions (ODbL)")
    return svg(fig)


def site_map(d: Mapping[str, Any], show_network: bool = True, title: str | None = None) -> str:
    """The polygon, the buildings, roads, water and (optionally) the network. `home_cells`, a
    distributed copy's households as 100 m squares, stands in for the buildings it may not draw."""
    site = d["site"]
    b = pad_bounds(site.bounds)
    fig, ax = base_map(b, site, d.get("roads", ()), d.get("water", ()))
    ax.add_collection(
        PolyCollection(
            _polys(d.get("buildings", ())), facecolor="#7a7a7a", edgecolor="none", zorder=3
        )
    )
    cells = list(d.get("home_cells", ()))
    if cells:
        ax.add_collection(
            PolyCollection(
                _polys(cells), facecolor="#bdbdbd", edgecolor="#8a8a8a", linewidths=0.3, zorder=3
            )
        )
    handles = [
        line_handle(INK, "study polygon", 1.2, "--"),
        patch("#bdbdbd", "households, by 100 m cell") if cells else patch("#7a7a7a", "buildings"),
        line_handle(ROAD, "roads", 0.8),
    ]
    if show_network and d.get("network"):
        ax.add_collection(
            LineCollection(_lines(d["network"]), colors=C_ORANGE, linewidths=1.3, zorder=5)
        )
        handles.append(line_handle(C_ORANGE, "designed network"))
    ph = d.get("power_house")
    if ph is not None:
        ax.plot(
            [ph[0]],
            [ph[1]],
            marker="s",
            color=C_RED,
            markersize=7,
            markeredgecolor="white",
            zorder=8,
        )
        handles.append(dot_handle(C_RED, "power house", "s"))
    furnish(ax, site.centroid.y, d.get("attribution", ""))
    legend_below(ax, handles)
    return png(fig)


def location_map(d: Mapping[str, Any]) -> str:
    """The polygon in its district: grid lines, main roads, water, the nearest MV line."""
    site = d["site"]
    c = site.centroid
    span = float(d.get("span_deg", 0.18))
    b = (c.x - span, c.y - span * 0.75, c.x + span, c.y + span * 0.75)
    fig, ax = base_map(b, None, d.get("roads", ()), d.get("water", ()))
    handles = []
    for kind, color, lw, label in (
        ("hv", C_RED, 1.6, "HV line"),
        ("mv", C_DARK, 1.2, "MV line (mapped)"),
        ("mv_model", C_LIGHT, 1.0, "MV line (gridfinder model)"),
    ):
        geoms = [g for g, k in d.get("grid", ()) if k == kind]
        if geoms:
            ax.add_collection(LineCollection(_lines(geoms), colors=color, linewidths=lw, zorder=4))
            handles.append(line_handle(color, label, lw))
    ax.add_collection(
        PolyCollection(
            _polys([site]), facecolor=C_ORANGE, edgecolor=INK, linewidths=0.8, alpha=0.8, zorder=6
        )
    )
    handles.insert(0, patch(C_ORANGE, "study polygon"))
    handles.append(line_handle(ROAD, "roads", 0.8))
    furnish(ax, c.y, d.get("attribution", ""))
    legend_below(ax, handles)
    return png(fig)


def _mm2(conductor: str) -> float:
    """A conductor's phase section from its name, "ABC 4x50" 50 mm², 0 when unnamed."""
    m = re.search(r"x(\d+)", conductor)
    return float(m.group(1)) if m else 0.0


def _building_handle(label: str, face: str, edge: str, note: str) -> Any:
    return patch(face, f"{label} ({note})", edge=edge)


def buildings_map(d: Mapping[str, Any]) -> str:
    """Buildings by what they are, in the classification, words and colours of the app's
    Demand map: the households by their chance of connecting, the institutions and the
    productive users that hold no household, then the buildings that are no customer.
    Every building is in one entry, and `notes` gives each entry's count."""
    site = d["site"]
    b = pad_bounds(d.get("focus") or site.bounds)
    fig, ax = base_map(b, site, d.get("roads", ()), d.get("water", ()))
    groups = d["groups"]  # label -> geometries
    notes = d.get("notes") or {}
    handles = [line_handle(INK, "study polygon", 1.2, "--")]
    homes = [(g, p) for g, p in d.get("households") or () if g is not None and not g.is_empty]
    polys, faces = [], []
    for g, chance in homes:
        for part in _polys([g]):
            polys.append(part)
            faces.append(ramp(chance))
    if polys:
        ax.add_collection(
            PolyCollection(polys, facecolor=faces, edgecolor=faces, linewidths=0.4, zorder=4)
        )
    handles.append(RampPatch(label=f"{HOUSEHOLD} ({notes.get(HOUSEHOLD, len(homes))})"))
    for label, (face, edge) in {**CUSTOMER_STYLE, **OTHER_STYLE}.items():
        geoms = groups.get(label) or []
        if geoms:
            ax.add_collection(
                PolyCollection(
                    _polys(geoms),
                    facecolor=face,
                    edgecolor=edge,
                    linewidths=0.4,
                    zorder=3 if label in OTHER_STYLE else 4,
                )
            )
        if geoms or label in ALWAYS:
            handles.append(_building_handle(label, face, edge, notes.get(label, f"{len(geoms):,}")))
    furnish(ax, site.centroid.y, d.get("attribution", ""))
    legend_below(ax, handles, ncol=2)
    return png(fig)


def network_map(d: Mapping[str, Any]) -> str:
    """The network over the buildings, in the words and colours of the app's Network map:
    connected, the three reasons a building is not, and the buildings that are no
    customer. Every building is in one entry, and `notes` gives each entry's count. The LV
    lines are drawn in the first feeder colour by their section, the MV line and the power
    house in ink, so that no colour means two things."""
    site = d["site"]
    b = pad_bounds(d.get("focus") or site.bounds)
    fig, ax = base_map(b, site, d.get("roads", ()), ())
    groups = d.get("buildings") or {}  # label -> geometries
    notes = d.get("notes") or {}
    building_handles = []
    # a distributed copy draws no building, so its legend lists none
    styles = {} if d.get("no_buildings") else {**REACH_STYLE, **OTHER_STYLE}
    for label, (face, edge) in styles.items():
        geoms = groups.get(label) or []
        if not geoms and label not in REACH_STYLE:
            continue
        if geoms:
            ax.add_collection(
                PolyCollection(
                    _polys(geoms),
                    facecolor=face,
                    edgecolor=edge,
                    linewidths=0.3,
                    zorder=4 if label == CONNECTED else 3,
                )
            )
        shown = d.get("labels", {}).get(label, label)
        building_handles.append(
            _building_handle(shown, face, edge, notes.get(label, f"{len(geoms):,}"))
        )
    handles = [line_handle(INK, "study polygon", 1.2, "--")]
    for cond, geoms in sorted(d.get("lines_by_type", {}).items(), key=lambda kv: _mm2(kv[0])):
        lw = 0.6 + 0.017 * _mm2(cond) if _mm2(cond) else 1.1
        ax.add_collection(LineCollection(_lines(geoms), colors=LV_LINE, linewidths=lw, zorder=6))
        handles.append(line_handle(LV_LINE, f"LV {cond} mm²", lw))
    if d.get("mv"):
        ax.add_collection(
            LineCollection(_lines(d["mv"]), colors=INK, linewidths=2.4, linestyles="--", zorder=6)
        )
        handles.append(line_handle(INK, "MV line", 2.4, "--"))
    if d.get("drops"):
        ax.add_collection(
            LineCollection(_lines(d["drops"]), colors=DROP_LINE, linewidths=0.4, zorder=5)
        )
        handles.append(line_handle(DROP_LINE, "service drops", 0.6))
    ph = d.get("power_house")
    if ph is not None:
        ax.plot(
            [ph[0]],
            [ph[1]],
            marker="s",
            color=INK,
            markersize=8,
            markeredgecolor="white",
            zorder=9,
        )
        handles.append(dot_handle(INK, "the power house", "s"))
    handles += building_handles
    furnish(ax, site.centroid.y, d.get("attribution", ""))
    legend_below(ax, handles, ncol=2)
    return png(fig)


def points_map(d: Mapping[str, Any], kinds: Mapping[str, tuple[str, str, str]]) -> str:
    """Points by kind over the site: kinds maps kind -> (label, colour, marker). `cells`, (square,
    kind) pairs, draws a kind as its 100 m squares instead."""
    site = d["site"]
    pts = d.get("points", [])
    cells = list(d.get("cells", ()))
    xs = [p[0] for p in pts] + [site.bounds[0], site.bounds[2]]
    ys = [p[1] for p in pts] + [site.bounds[1], site.bounds[3]]
    for g, _ in cells:
        xs += [g.bounds[0], g.bounds[2]]
        ys += [g.bounds[1], g.bounds[3]]
    b = pad_bounds((min(xs), min(ys), max(xs), max(ys)))
    fig, ax = base_map(b, site, d.get("roads", ()), d.get("water", ()))
    ax.add_collection(
        PolyCollection(
            _polys(d.get("buildings", ())), facecolor="#b5b5b5", edgecolor="none", zorder=3
        )
    )
    handles = [line_handle(INK, "study polygon", 1.2, "--")]
    for kind, (label, color, marker) in kinds.items():
        squares = [g for g, k in cells if k == kind]
        if squares:
            ax.add_collection(
                PolyCollection(
                    _polys(squares),
                    facecolor=color,
                    edgecolor=INK,
                    linewidths=0.4,
                    alpha=0.75,
                    zorder=7,
                )
            )
            words = (d.get("cell_labels") or {}).get(kind, label)
            handles.append(patch(color, f"{words}, by 100 m cell ({len(squares)})"))
        sel = [(x, y) for x, y, k in pts if k == kind]
        if not sel:
            continue
        ax.scatter(
            [s[0] for s in sel],
            [s[1] for s in sel],
            s=22,
            c=color,
            marker=marker,
            edgecolors=INK,
            linewidths=0.4,
            zorder=8,
        )
        handles.append(dot_handle(color, f"{label} ({len(sel)})", marker))
    furnish(ax, site.centroid.y, d.get("attribution", ""))
    legend_below(ax, handles, ncol=3)
    return png(fig)


# ------------------------------------------------------------------ charts


def subsidy_curve(
    passes: Sequence[Mapping[str, Any]],
    bound: float | None,
    points: Mapping[str, tuple[float, float]],
    ceiling: float | None,
    figure: str = "grant",
) -> str:
    """The grant per connection against the tariff (`figure` names the quantity drawn, the tariff
    shortfall's label for a study stored before the grant), take-up on the second axis, the
    affordable bound and the headline and second-line points."""
    rows = sorted(
        {
            (round(float(p["tariff"]), 4), float(p["subsidy"]), float(p["share"]))
            for p in passes
            if p.get("tariff") is not None
        }
    )
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    if rows:
        t = [r[0] for r in rows]
        ax.plot(
            t,
            [r[1] for r in rows],
            color=C_DARK,
            lw=1.8,
            marker="o",
            ms=2.5,
            label=f"{figure} per connection",
        )
        ax2 = ax.twinx()
        ax2.plot(
            t,
            [r[2] * 100 for r in rows],
            color=C_ORANGE,
            lw=1.4,
            ls="--",
            label="take-up (share of households)",
        )
        ax2.set_ylabel("take-up, % of households", color="#8a5a00")
        ax2.set_ylim(0, 100)
        ax2.spines["right"].set_visible(True)
    if ceiling is not None:
        ax.axvline(ceiling, color=C_GREEN, lw=1.2, ls=":")
        ax.text(
            ceiling, ax.get_ylim()[1], " affordable ceiling", color="#00664b", fontsize=7, va="top"
        )
    for label, (x, y) in points.items():
        ax.plot([x], [y], marker="D", color=C_RED, ms=6, markeredgecolor="white", zorder=6)
        ax.annotate(
            label, (x, y), textcoords="offset points", xytext=(6, 6), fontsize=7, color=C_RED
        )
    ax.set_xlabel("tariff, USD/kWh")
    ax.set_ylabel(
        "grant per connection, USD (present value)"
        if figure == "grant"
        else "per connection, USD (present value)"
    )
    ax.yaxis.set_major_formatter(thousands)
    h1, l1 = ax.get_legend_handles_labels()
    if rows:
        h2, l2 = ax2.get_legend_handles_labels()
        ax.legend(
            h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=3, fontsize=7
        )
    return svg(fig)


def year_series(
    series: Sequence[tuple[str, Sequence[int], Sequence[float], str, str]],
    ylabel: str,
    marker_year: int | None = None,
) -> str:
    """Lines against the year: (label, years, values, colour, style)."""
    fig, ax = plt.subplots(figsize=(6.4, 2.6))
    for label, years, vals, color, style in series:
        if len(years):
            ax.plot(
                years,
                vals,
                color=color,
                ls=style,
                lw=1.6,
                marker="o" if len(years) < 20 else None,
                ms=2.5,
                label=label,
            )
    if marker_year is not None:
        ax.axvline(marker_year, color="#9a9a9a", lw=0.8, ls=":")
    ax.set_ylabel(ylabel)
    top = max((max(v) for _, _, v, _, _ in series if len(v)), default=1.0)
    ax.yaxis.set_major_formatter(auto_ticks if top < 20 else thousands)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(loc="upper left")
    return svg(fig)


def stacked_day(classes: Sequence[tuple[str, Sequence[float]]]) -> str:
    fig, ax = plt.subplots(figsize=(6.4, 2.6))
    hours = np.arange(24)
    base = np.zeros(24)
    for (label, vals), color in zip(classes, PALETTE, strict=False):
        v = np.asarray(vals, dtype=float)[:24]
        ax.fill_between(
            hours, base, base + v, step="mid", color=color, label=label, alpha=0.95, linewidth=0
        )
        base = base + v
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xlabel("hour of the day")
    ax.set_ylabel("kW")
    ax.legend(loc="upper left")
    return svg(fig)


def monthly_bars(
    values: Sequence[float],
    ylabel: str,
    color: str = C_DARK,
    overlay: Sequence[float] | None = None,
    overlay_label: str | None = None,
) -> str:
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    fig, ax = plt.subplots(figsize=(6.4, 2.4))
    ax.bar(months, values, color=color, width=0.7)
    if overlay is not None:
        ax.plot(months, overlay, color=C_ORANGE, marker="o", ms=3, lw=1.2, label=overlay_label)
        ax.legend(loc="upper right")
    ax.set_ylabel(ylabel)
    ax.yaxis.set_major_formatter(thousands)
    return svg(fig)


def dispatch_layers(day: Mapping[str, Sequence[float]]) -> dict[str, np.ndarray]:
    """The day's stacked layers. Block 6's PV used already holds the PV that charges the
    battery, so it splits into PV to the load and PV to the battery; a charge the PV can't
    cover came from the generator, whose band already holds it."""
    pv = np.asarray(day["pv_used"], dtype=float)
    net = np.asarray(day["battery_net"], dtype=float)
    pv_charge = np.minimum(-np.clip(net, None, 0), pv)
    n = len(day["load"])
    return {
        "pv_load": pv - pv_charge,
        "discharge": np.clip(net, 0, None),
        "genset": np.asarray(day["genset"], dtype=float),
        "pv_charge": pv_charge,
        "spilled": np.asarray(day.get("spilled", np.zeros(n)), dtype=float),
    }


def dispatch_day(day: Mapping[str, Sequence[float]]) -> str:
    """A typical day: PV to the load, battery discharge and genset stacked against the
    load, PV to the battery and spilled PV hatched above them, the battery's state of
    charge on the second axis."""
    fig, ax = plt.subplots(figsize=(6.4, 2.9))
    h = np.arange(len(day["load"]))
    lay = dispatch_layers(day)
    ax.stackplot(
        h,
        lay["pv_load"],
        lay["discharge"],
        lay["genset"],
        colors=(C_ORANGE, C_DARK, C_RED),
        labels=("PV to the load", "battery discharge", "generator"),
        alpha=0.95,
    )
    top = lay["pv_load"] + lay["discharge"] + lay["genset"]
    charge = lay["pv_charge"]
    ax.fill_between(
        h,
        top,
        top + charge,
        color=C_LIGHT,
        hatch="///",
        edgecolor="#5f8fb0",
        linewidth=0,
        label="PV to the battery",
    )
    spill = lay["spilled"]
    if spill.sum() > 0:
        ax.fill_between(
            h,
            top + charge,
            top + charge + spill,
            color="white",
            hatch="...",
            edgecolor=C_GREY,
            linewidth=0,
            label="PV spilled",
        )
    ax.plot(h, day["load"], color=INK, lw=1.4, label="load served")
    ax2 = ax.twinx()
    ax2.plot(
        h,
        np.asarray(day["soc"], dtype=float) * 100,
        color=C_GREEN,
        lw=1.2,
        ls="--",
        label="battery state of charge",
    )
    ax2.set_ylim(0, 100)
    ax2.set_ylabel("state of charge, %", color="#00664b")
    ax2.spines["right"].set_visible(True)
    ax.set_xlim(0, len(h) - 1)
    ax.set_xticks(range(0, len(h), 3))
    ax.set_xlabel("hour of the day")
    ax.set_ylabel("kW")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", ncol=2, fontsize=6.5)
    return svg(fig)


def hbars(
    items: Sequence[tuple[str, float]],
    xlabel: str,
    colors: Sequence[str] | None = None,
    ref: Sequence[tuple[str, float]] = (),
) -> str:
    fig, ax = plt.subplots(figsize=(6.4, 0.45 * max(len(items), 2) + 0.8))
    labels = [i[0] for i in items]
    vals = [i[1] for i in items]
    ax.barh(labels, vals, color=list(colors) if colors else C_DARK, height=0.6)
    for y, v in enumerate(vals):
        ax.text(v, y, f"  {v:,.0f}" if abs(v) >= 10 else f"  {v:,.2f}", va="center", fontsize=7)
    for label, x in ref:
        ax.axvline(x, color=C_GREEN, lw=1, ls=":")
        ax.text(
            x, len(items) - 0.4, f" {label}", color="#00664b", fontsize=6.5, rotation=0, va="bottom"
        )
    ax.invert_yaxis()
    ax.set_xlabel(xlabel)
    ax.xaxis.set_major_formatter(auto_ticks if max(vals, default=0) < 20 else thousands)
    ax.set_xlim(0, max(vals, default=1) * 1.15)
    return svg(fig)


def stacked_bar(parts: Sequence[tuple[str, float]], xlabel: str) -> str:
    """One horizontal bar split into components, labelled in the legend."""
    fig, ax = plt.subplots(figsize=(6.4, 1.7))
    left = 0.0
    hatches = (None, None, None, "//", None, "..")
    for (label, v), color, hatch in zip(parts, PALETTE * 2, hatches * 2, strict=False):
        ax.barh(
            [0],
            [v],
            left=left,
            color=color,
            hatch=hatch,
            edgecolor="white",
            label=f"{label}, {v:,.0f}",
        )
        left += v
    ax.set_yticks([])
    ax.set_xlabel(xlabel)
    ax.xaxis.set_major_formatter(thousands)
    ax.spines["left"].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.45), ncol=3)
    return svg(fig)


def cashflow(
    years: Sequence[int], rows: Mapping[str, Sequence[float]], cumulative: Sequence[float]
) -> str:
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    x = np.asarray(years)
    pos = np.zeros(len(x))
    neg = np.zeros(len(x))
    for (label, vals), color in zip(rows.items(), PALETTE, strict=False):
        v = np.asarray(vals, dtype=float)
        base = np.where(v >= 0, pos, neg)
        ax.bar(x, v, bottom=base, color=color, width=0.75, label=label)
        pos = pos + np.clip(v, 0, None)
        neg = neg + np.clip(v, None, 0)
    ax.plot(
        x, cumulative, color=INK, lw=1.4, marker="o", ms=2, label="cumulative project cash flow"
    )
    ax.axhline(0, color="#6b6b6b", lw=0.6)
    ax.set_xlabel("project year")
    ax.set_ylabel("USD, real")
    ax.yaxis.set_major_formatter(thousands)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=3, fontsize=7)
    return svg(fig)


def grid_vs_offgrid(chart: Mapping[str, Any]) -> str:
    d = chart.get("distance_km") or []
    fig, ax = plt.subplots(figsize=(6.4, 3.0))
    band = chart.get("grid_band_per_connection_usd") or []
    if len(band) == 2 and d:
        ax.fill_between(
            d, band[0], band[1], color=C_LIGHT, alpha=0.6, lw=0, label="grid extension, range"
        )
    central = chart.get("grid_per_connection_usd") or []
    if len(central) == len(d) and d:
        ax.plot(d, central, color=C_DARK, lw=1.6, label="grid extension, central")
    mg = chart.get("minigrid_per_connection_usd")
    mb = chart.get("minigrid_band_per_connection_usd") or []
    if len(mb) == 2 and all(isinstance(v, int | float) for v in mb) and d:
        ax.fill_between(
            [d[0], d[-1]],
            [mb[0]] * 2,
            [mb[1]] * 2,
            color=C_ORANGE,
            alpha=0.25,
            lw=0,
            label="mini-grid, range",
        )
    if isinstance(mg, int | float):
        ax.axhline(mg, color=C_ORANGE, lw=1.6, ls="--", label="mini-grid, central")
    elif isinstance(mg, list) and len(mg) == len(d):
        ax.plot(d, mg, color=C_ORANGE, lw=1.6, ls="--", label="mini-grid, central")
    top = ax.get_ylim()[1]
    be = chart.get("breakeven_km")
    if be is not None:
        ax.axvline(float(be), color=C_RED, ls=":", lw=1.2)
        ax.text(
            float(be),
            top * 0.97,
            f" break-even {float(be):.1f} km",
            color=C_RED,
            fontsize=7,
            va="top",
        )
    markers = chart.get("markers") or []
    if not markers and chart.get("site_km") is not None:
        markers = [
            {"km": chart["site_km"], "label": chart.get("site_label", "grid layer not recorded")}
        ]
    for i, marker in enumerate(markers):
        km = marker.get("km")
        if not isinstance(km, int | float) or not math.isfinite(km):
            continue
        ax.axvline(float(km), color=INK, ls="-.", lw=1)
        ax.text(
            float(km),
            top * (0.90 - i * 0.10),
            f" {marker.get('label', 'grid layer not recorded')} {float(km):.1f} km",
            color=INK,
            fontsize=7,
            va="top",
            ha="right" if float(km) > sum(ax.get_xlim()) / 2 else "left",
        )
    ax.set_ylim(0, top)
    ax.set_xlabel("distance to the grid, km")
    ax.set_ylabel("USD per connection")
    ax.yaxis.set_major_formatter(thousands)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=4, fontsize=7)
    return svg(fig)


# ------------------------------------------------------------------ the data behind each chart
# Each chart's numbers as a table (columns, rows), from the same arguments the chart is drawn
# from, so the HTML report can offer them as CSV. Maps have none:
# a distributed file shows no single home.

Table = tuple[list[str], list[list[Any]]]


def subsidy_curve_table(
    passes: Sequence[Mapping[str, Any]],
    bound: float | None,
    points: Mapping[str, tuple[float, float]],
    ceiling: float | None,
    figure: str = "grant",
) -> Table:
    rows: list[list[Any]] = [
        [t, s, share, ""]
        for t, s, share in sorted(
            {
                (round(float(p["tariff"]), 4), float(p["subsidy"]), float(p["share"]))
                for p in passes
                if p.get("tariff") is not None
            }
        )
    ]
    rows += [[x, y, "", label] for label, (x, y) in points.items()]
    if ceiling is not None:
        rows.append([ceiling, "", "", "affordable ceiling"])
    # the grant per connection, or the tariff shortfall for a study stored before it
    figure_col = (
        "grant_per_connection_usd" if figure == "grant" else "subsidy_pv_per_connection_usd"
    )
    cols = ["tariff_usd_kwh", figure_col, "take_up_share", "point"]
    return cols, rows


def year_series_table(
    series: Sequence[tuple[str, Sequence[int], Sequence[float], str, str]],
    ylabel: str,
    marker_year: int | None = None,
) -> Table:
    rows = [
        [label, int(y), v]
        for label, years, vals, _, _ in series
        for y, v in zip(years, vals, strict=False)
    ]
    return ["series", "year", ylabel], rows


def stacked_day_table(classes: Sequence[tuple[str, Sequence[float]]]) -> Table:
    cols = ["hour"] + [f"{label}, kW" for label, _ in classes]
    rows = [[h] + [list(vals)[h] for _, vals in classes] for h in range(24)]
    return cols, rows


def monthly_bars_table(
    values: Sequence[float],
    ylabel: str,
    color: str = C_DARK,
    overlay: Sequence[float] | None = None,
    overlay_label: str | None = None,
) -> Table:
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    cols = ["month", ylabel] + ([overlay_label or "overlay"] if overlay is not None else [])
    rows = [
        [m, v] + ([overlay[i]] if overlay is not None else [])
        for i, (m, v) in enumerate(zip(months, values, strict=False))
    ]
    return cols, rows


def dispatch_day_table(day: Mapping[str, Sequence[float]]) -> Table:
    keys = [
        ("load", "load served, kW"),
        ("pv_used", "PV used, kW"),
        ("battery_net", "battery, kW (discharge positive, charge negative)"),
        ("genset", "generator, kW"),
        ("spilled", "PV spilled, kW"),
        ("soc", "battery state of charge, share"),
    ]
    keys = [(k, label) for k, label in keys if k in day]
    rows = [[h] + [list(day[k])[h] for k, _ in keys] for h in range(len(day["load"]))]
    return ["hour"] + [label for _, label in keys], rows


def hbars_table(
    items: Sequence[tuple[str, float]],
    xlabel: str,
    colors: Sequence[str] | None = None,
    ref: Sequence[tuple[str, float]] = (),
) -> Table:
    rows: list[list[Any]] = [[label, v, ""] for label, v in items]
    rows += [[label, x, "reference"] for label, x in ref]
    return ["item", xlabel, "kind"], rows


def stacked_bar_table(parts: Sequence[tuple[str, float]], xlabel: str) -> Table:
    return ["component", xlabel], [[label, v] for label, v in parts]


def cashflow_table(
    years: Sequence[int], rows: Mapping[str, Sequence[float]], cumulative: Sequence[float]
) -> Table:
    cols = ["project year"] + [f"{k}, USD real" for k in rows] + ["cumulative project, USD real"]
    out = [
        [y] + [list(v)[i] for v in rows.values()] + [list(cumulative)[i]]
        for i, y in enumerate(years)
    ]
    return cols, out


def grid_vs_offgrid_table(chart: Mapping[str, Any]) -> Table:
    d = list(chart.get("distance_km") or [])
    band = chart.get("grid_band_per_connection_usd") or []
    central = list(chart.get("grid_per_connection_usd") or [])
    mg = chart.get("minigrid_per_connection_usd")
    mb = chart.get("minigrid_band_per_connection_usd") or []

    def at(series: Any, i: int) -> Any:
        if isinstance(series, int | float):
            return series
        if isinstance(series, list) and len(series) == len(d):
            return series[i]
        return ""

    lo, hi = (band[0], band[1]) if len(band) == 2 else ("", "")
    mlo, mhi = (mb[0], mb[1]) if len(mb) == 2 else ("", "")
    cols = [
        "distance_km",
        "grid_central_usd_per_connection",
        "grid_low_usd_per_connection",
        "grid_high_usd_per_connection",
        "minigrid_central_usd_per_connection",
        "minigrid_low_usd_per_connection",
        "minigrid_high_usd_per_connection",
    ]
    rows = [
        [km, at(central, i), at(lo, i), at(hi, i), at(mg, i), at(mlo, i), at(mhi, i)]
        for i, km in enumerate(d)
    ]
    return cols, rows


TABLES: dict[Callable[..., str], Callable[..., Table]] = {
    subsidy_curve: subsidy_curve_table,
    year_series: year_series_table,
    stacked_day: stacked_day_table,
    monthly_bars: monthly_bars_table,
    dispatch_day: dispatch_day_table,
    hbars: hbars_table,
    stacked_bar: stacked_bar_table,
    cashflow: cashflow_table,
    grid_vs_offgrid: grid_vs_offgrid_table,
}


def plot(draw: Callable[..., str], *args: Any, **kw: Any) -> tuple[str, Table | None]:
    """A chart and the table of its numbers, from the same arguments. The numbers are an
    extra: a table that fails leaves the chart without its CSV, never the report without
    the chart."""
    body = draw(*args, **kw)
    table = TABLES.get(draw)
    try:
        data = table(*args, **kw) if table is not None else None
    except Exception:
        log.warning("no CSV for %s", draw.__name__, exc_info=True)
        data = None
    return body, data
