"""The report's daily energy by customer class.

- **Each class's daily energy in year 5**: the households stacked by group (each group's stored
  average day, all its connected households together), the productive users by activity (each
  activity's stored kWh in the year over 365 days) and the public buildings by kind (each kind's
  stored day).
- **What a household of each group runs in a day**: each group's basket, appliance by appliance,
  as units x rated W x hours a day, coloured by end use. An appliance whose hours change by month
  (a fan, an air conditioner) stands at its average day across the year.
- **Annex 3, appliance use and seasonal timing**: the baskets with their months and hours month
  by month, the activities and the kinds.

The households part is `demand_classes.households`, the function `/demand/classes` serves, so
the figures are What each group runs' on the page. No server table is read (the productive use
v2 catalogue, the type table): what the run stored is enough.

Parked: the hour-by-hour stack of appliances. Block 3 keeps each appliance's hours a day, not its
time of day, so it waits for that timing to be stored (an engine change).
"""

from __future__ import annotations

import html
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import matplotlib.pyplot as plt

from gisele.api import demand_classes as dc
from gisele.api import report_figs as figs
from gisele.api import report_scenarios

if TYPE_CHECKING:
    from gisele.api.report import Doc, RunData

log = logging.getLogger(__name__)

# the year the page's What each group runs opens on, and the year block 3 keeps a day for
YEAR = 5
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# block 3's end uses, each in one colour across both figures and the annex's key
END_USE_COLOUR = {
    "lighting": figs.C_ORANGE,
    "appliances": figs.C_DARK,
    "cooling": figs.C_LIGHT,
    "refrigeration": figs.C_GREEN,
    "water heating": figs.C_RED,
}
OTHER_COLOUR = figs.C_GREY
# v8's colours by class: household totals brown, public services rose, productive activity violet; a
# class's parts are its shades
CLASS_COLOUR = {
    "Households": "#8c564b",
    "Productive users": "#6a3d9a",
    "Public buildings": "#c2185b",
}


def _shade(colour: str, i: int) -> tuple[str, bool]:
    """A class's i-th part: its colour mixed toward white by 16% a step (to 64%), and whether
    the part is dark enough for white text."""
    t = min(0.64, 0.16 * i)
    rgb = [int(colour[k : k + 2], 16) for k in (1, 3, 5)]
    mixed = [round(c + (255 - c) * t) for c in rgb]
    return "#{:02x}{:02x}{:02x}".format(*mixed), t < 0.3


# the productive users' bar names its largest activities and sums the rest
TOP_ACTIVITIES = 5
ANNEX_ID = "annex_appliances"
# after Annex C until the numbered annexes place it as annex 3: the label is the one place that
# changes then
ANNEX_LABEL = "Annex D"
ANNEX_NAME = "Appliance use and seasonal timing"
ANNEX_TITLE = f"{ANNEX_LABEL}. {ANNEX_NAME}"
TIME_OF_DAY = (
    "When in the day each appliance runs is not stored: block 3 keeps each appliance's hours a "
    "day, not its time of day, so the hour-by-hour stack of appliances waits for that timing to "
    "be stored (an engine change)."
)
SOURCE = "block 3's stored baskets and days and block 4's stored activities, P50 (D)"


@dataclass
class Appliance:
    group: str
    name: str
    end_use: str
    units: float
    rated_w: float
    # hours a day in each month, 0 where the appliance does not run
    hours: tuple[float, ...]

    @property
    def kwh_day(self) -> float:
        """Its average day across the year, kWh a household."""
        days = sum(h * n for h, n in zip(self.hours, MONTH_DAYS, strict=True))
        return self.units * self.rated_w * days / 365 / 1000

    @property
    def seasonal(self) -> bool:
        return len(set(self.hours)) > 1


@dataclass
class Classes:
    bundle: str
    # (group, kWh a day for all its connected households), from each group's stored day
    groups: list[tuple[str, float]]
    appliances: list[Appliance]
    # (activity, count, kWh in the year)
    activities: list[tuple[str, float | None, float]]
    # (kind, kWh a day, the hour its day peaks)
    kinds: list[tuple[str, float, int | None]]
    basket_source: str
    # the release's few-households rule, where it applies: the groups whose day is held back, shown
    # only summed together; None where the households' bar is not shown at all
    held_back: frozenset[str] | None = frozenset()
    # the basket's state: "stored", "missing" (a run made before block 3 kept it) or
    # "not_stored" (block 3 recorded that it could not make it); its tag, as block 3 tags it
    basket_state: str = "stored"
    basket_tag: str = "D"
    # electric cooking's stored day, kWh, where the run has it on (block 3's "electric cooking")
    cooking_kwh_day: float | None = None
    # v8's pages: each group's and each public kind's stored average day (kW by hour), and the
    # listed public facilities as (kind, name, kWh a day)
    group_days: dict[str, list[float]] = field(default_factory=dict)
    kind_days: dict[str, list[float]] = field(default_factory=dict)
    listed: list[tuple[str, str, float]] = field(default_factory=list)


def month_hours(hours: Any, months: Any) -> tuple[float, ...] | None:
    """An appliance's hours a day month by month, from block 3's `hours_day` (one figure, or
    one per month as `{"1": 3.75, ...}`) and its months ("all", or the months it runs)."""
    if months in (None, "all", "not held"):
        on = set(range(1, 13))
    elif isinstance(months, str):  # "none": a cooling appliance in a climate with no cooling months
        on = set()
    else:
        on = {int(m) for m in months}
    if isinstance(hours, Mapping):
        return tuple(float(hours.get(str(m), 0.0) or 0.0) if m in on else 0.0 for m in range(1, 13))
    if isinstance(hours, int | float):
        return tuple(float(hours) if m in on else 0.0 for m in range(1, 13))
    return None


def _json(raw: bytes | None) -> dict[str, Any] | None:
    if not raw:
        return None
    out = json.loads(raw)
    return out if isinstance(out, dict) else None


def _protect(d: RunData) -> bool:
    """Whether the release's protections apply: the release view, or a copy to hand out (the
    portfolio zip's); until the release the granular view shows every group, as the page's
    Households by group does."""
    from gisele.api import release

    return release.protected() or d.distributed


def _held_back(d: RunData, bundle: str, load_shapes: Any) -> frozenset[str] | None:
    """The groups the few-households rule holds back, as `household_types.summary` blanks them
    for the release (fewer than 3 households, then the subtraction guard), or None where the
    site's households cannot be counted or hold fewer than 3 in all: then no households' bar."""
    from gisele.api import household_types as ht
    from gisele.api import households as hr

    data = d.file("block3", hr.FILE)
    if not data:
        return None
    s = ht.summary(data, bundle, YEAR, load_shapes, protect=True)
    totals = s.get("totals") or {}
    if totals.get("few_households"):
        return None
    return frozenset(str(t["type"]) for t in s.get("types") or [] if t.get("few_households"))


TAG_LETTER = {"measured": "M", "proxy": "P", "default": "D", "user": "U", "reference": "R"}
CACHE_KEY = "report_appliances.classes"


def classes(d: RunData) -> Classes | None:
    """What the run stored for the three classes in year 5, at the report scenario's bundle
    (else central), read once a report (`d.cache`); None for a run with no block 3. A run that
    keeps no basket for its households still gets its productive and public bars."""
    if CACHE_KEY not in d.cache:
        d.cache[CACHE_KEY] = _classes(d)
    out: Classes | None = d.cache[CACHE_KEY]
    return out


def _classes(d: RunData) -> Classes | None:
    from gisele.api import productive_activities as pa
    from gisele.api import productive_cases as pc

    b3 = d.read("block3")
    if not b3:
        return None
    bundles = b3.get("bundles") or {}
    name = report_scenarios.selected(d.run.get("params")) or (
        "central" if "central" in bundles else next(iter(bundles), "central")
    )
    bundle: Mapping[str, Any] = bundles.get(name) or {}
    held = sorted((bundle.get("daily_by_class_kw") or {}).keys())
    year = f"year{YEAR}"
    end_uses = _json(d.file("block3", "demand_end_uses.json"))
    hh = dc.households(end_uses, bundle, b3.get("load_shapes"), year, held)
    state = (
        "stored"
        if hh.get("held")
        else "not_stored"
        if (end_uses or {}).get("status") == "not_stored"
        else "missing"
    )
    groups: list[tuple[str, float]] = []
    appliances: list[Appliance] = []
    for level in hh.get("levels") or []:
        day = level.get("day_kw")
        if day is not None:
            groups.append((str(level["level"]), float(sum(day))))
        for a in level.get("appliances") or []:
            hours = month_hours(a.get("hours_day"), a.get("months"))
            if hours is None or a.get("units") is None or a.get("rated_w") is None:
                continue
            appliances.append(
                Appliance(
                    str(level["level"]),
                    str(a.get("appliance")),
                    str(a.get("end_use") or "other"),
                    float(a["units"]),
                    float(a["rated_w"]),
                    hours,
                )
            )
    pub = dc.public(None, bundle, b3.get("load_shapes"), year)
    kinds = [
        (
            str(k["kind"]),
            float(k["kwh_day"]),
            max(range(len(k["day_kw"])), key=lambda h: k["day_kw"][h]) if k["day_kw"] else None,
        )
        for k in pub["kinds"]
        if k.get("kwh_day") is not None
    ]
    cooking = ((bundle.get("daily_by_class_kw") or {}).get(year) or {}).get("electric cooking")
    activities: list[tuple[str, float | None, float]] = []
    cases = pc.stored(d.file("block4", pc.CASES_FILE))
    if cases is not None:
        try:
            rows = pa.table(cases, d.read("block4"), YEAR, None)["rows"]
        except ValueError:
            rows = []
        activities = [
            (str(r.get("name") or r.get("activity")), r.get("count"), float(r["kwh_year"]))
            for r in rows
            if isinstance(r.get("kwh_year"), int | float) and r["kwh_year"] > 0
        ]
    back = _held_back(d, name, b3.get("load_shapes")) if _protect(d) else frozenset()
    group_days = {
        str(lv["level"]): [float(x) for x in lv["day_kw"]]
        for lv in hh.get("levels") or []
        if lv.get("day_kw")
    }
    kind_days = {
        str(k["kind"]): [float(x) for x in k["day_kw"]] for k in pub["kinds"] if k.get("day_kw")
    }
    listed = [
        (str(f.get("kind")), str(f.get("name") or f.get("label") or ""), float(f["kwh_day"]))
        for f in [
            *(bundle.get("listed_facilities") or []),
            *(bundle.get("pinned_facilities") or []),
        ]
        if isinstance(f.get("kwh_day"), int | float)
    ]
    return Classes(
        name,
        groups,
        appliances,
        activities,
        kinds,
        str(hh.get("source") or ""),
        back,
        basket_state=state,
        basket_tag=TAG_LETTER.get(str(hh.get("tag") or ""), "D"),
        cooking_kwh_day=float(sum(cooking)) if cooking else None,
        group_days=group_days,
        kind_days=kind_days,
        listed=listed,
    )


# a bar's axes, as `figsize` 6.4 in draws them (matplotlib's default 0.775 of the width), and a
# label's characters in the kit's 6-point DejaVu Sans, in points
AXES_PT = 6.4 * 72 * 0.775
CHAR_PT = 3.6


def _fits(name: str, v: float, xmax: float) -> bool:
    """Whether a segment of `v` on an axis to `xmax` is wide enough for its name, with a little
    room each side; a narrower one goes unnamed (its name is in the annex)."""
    return v * AXES_PT / xmax >= len(name) * CHAR_PT + 4


def _colour(end_use: str) -> str:
    return END_USE_COLOUR.get(end_use, OTHER_COLOUR)


def class_parts(c: Classes) -> list[tuple[str, list[tuple[str, float]]]]:
    """Each class's bar, its parts in kWh a day: the groups, the largest activities and the
    rest, the kinds."""
    acts = sorted(c.activities, key=lambda a: -a[2])
    top = [(a[0], a[2] / 365) for a in acts[:TOP_ACTIVITIES]]
    rest = sum(a[2] for a in acts[TOP_ACTIVITIES:]) / 365
    if rest > 0:
        top.append((f"{len(acts) - TOP_ACTIVITIES} other activities", rest))
    if c.held_back is None:
        households: list[tuple[str, float]] = []
    else:
        households = [(f"{g} group", v) for g, v in c.groups if g not in c.held_back]
        held = [v for g, v in c.groups if g in c.held_back]
        # the rule holds back at least 3 households together, never one group alone: the
        # segment only where every held-back group's day is stored, else none
        if held and len(held) == len(c.held_back):
            many = f"{len(held)} smaller groups, together" if len(held) > 1 else "a smaller group"
            households.append((many, sum(held)))
        if c.cooking_kwh_day:
            households.append(("electric cooking", c.cooking_kwh_day))
    return [
        ("Households", households),
        ("Productive users", top),
        ("Public buildings", [(k, v) for k, v, _ in c.kinds]),
    ]


def classes_figure(c: Classes) -> tuple[str, figs.Table]:
    """Each class's daily energy in year 5: one bar a class, stacked by its parts."""
    bars = [(label, parts) for label, parts in class_parts(c) if parts]
    fig, ax = plt.subplots(figsize=(6.4, 0.5 * len(bars) + 1.0))
    rows: list[list[Any]] = []
    xmax = max(sum(p[1] for p in b[1]) for b in bars) * 1.15
    for y, (label, parts) in enumerate(bars):
        left = 0.0
        for i, (part, v) in enumerate(parts):
            colour, dark = _shade(CLASS_COLOUR.get(label, OTHER_COLOUR), i)
            ax.barh([y], [v], left=left, color=colour, edgecolor="white", height=0.6)
            if _fits(part, v, xmax):
                ax.text(
                    left + v / 2,
                    y,
                    part,
                    ha="center",
                    va="center",
                    fontsize=6,
                    color="white" if dark else figs.INK,
                )
            left += v
            rows.append([label, part, round(v, 3)])
        ax.text(left, y, f"  {left:,.1f}", va="center", fontsize=7)
    ax.set_yticks(range(len(bars)), [b[0] for b in bars])
    ax.invert_yaxis()
    ax.set_xlabel(f"kWh a day, year {YEAR}")
    ax.xaxis.set_major_formatter(figs.auto_ticks)
    ax.set_xlim(0, xmax)
    return figs.svg(fig), (["class", "part", "kwh_day"], rows)


def basket_figure(c: Classes) -> tuple[str, figs.Table]:
    """What a household of each group runs in a day: one bar a group, its appliances stacked,
    coloured by end use."""
    groups = list(dict.fromkeys(a.group for a in c.appliances))
    peak = max((sum(a.kwh_day for a in c.appliances if a.group == g) for g in groups), default=1.0)
    fig, ax = plt.subplots(figsize=(6.4, 0.42 * len(groups) + 1.2))
    rows: list[list[Any]] = []
    uses: list[str] = []
    for y, g in enumerate(groups):
        left = 0.0
        for a in (x for x in c.appliances if x.group == g):
            v = a.kwh_day
            ax.barh(
                [y],
                [v],
                left=left,
                color=_colour(a.end_use),
                edgecolor="white",
                linewidth=0.6,
                height=0.6,
            )
            # a segment wide enough for its name carries it; the rest are in annex 3
            if _fits(a.name, v, peak * 1.18):
                dark = _colour(a.end_use) in (figs.C_DARK, figs.C_RED, figs.C_GREEN)
                ax.text(
                    left + v / 2,
                    y,
                    a.name,
                    ha="center",
                    va="center",
                    fontsize=6,
                    color="white" if dark else figs.INK,
                )
            left += v
            rows.append(
                [
                    g,
                    a.name,
                    a.end_use,
                    a.units,
                    a.rated_w,
                    round(sum(h * n for h, n in zip(a.hours, MONTH_DAYS, strict=True)) / 365, 4),
                    round(v, 4),
                ]
            )
            if a.end_use not in uses:
                uses.append(a.end_use)
        ax.text(left, y, f"  {left:,.2f}", va="center", fontsize=7)
    ax.set_yticks(range(len(groups)), [f"{g} group" for g in groups])
    ax.invert_yaxis()
    ax.set_xlabel("kWh a household a day, its average day across the year")
    ax.xaxis.set_major_formatter(figs.auto_ticks)
    ax.set_xlim(0, peak * 1.18)
    # the end uses' key above the bars, clear of the axis and its label
    ax.legend(
        handles=[figs.patch(_colour(u), u) for u in uses],
        loc="lower center",
        bbox_to_anchor=(0.5, 1.0),
        ncol=min(len(uses), 5),
        fontsize=7,
    )
    return figs.svg(fig), (
        [
            "group",
            "appliance",
            "end_use",
            "units",
            "rated_w",
            "hours_day_average",
            "kwh_household_day",
        ],
        rows,
    )


def _no_basket(c: Classes | None) -> str:
    """Why there is no basket to draw, in words that fit the run."""
    if c is None:
        return "This run keeps no stored demand step"
    if c.basket_state == "not_stored":
        return "Block 3 recorded that it could not store this run's appliance lists"
    # The words for a run older than the baskets
    return "This run was made before each group's appliances were stored"


def _drawn_day(d: RunData) -> bool:
    """Whether the section above draws its average day by class: where the run holds its hours
    (`load_8760.parquet`), as community() draws it."""
    return bool(d.file("block4", "load_8760.parquet"))


def demand(doc: Doc, d: RunData) -> list[str]:
    """The demand section's part: the two figures and the line that points to the annex, or one
    plain line where the run keeps no basket for its households, or where drawing fails: never "not
    computed", and logged."""
    from gisele.api import report as rp

    above = "; the day by class above stands." if _drawn_day(d) else "."
    mark = _mark(doc)
    try:
        return _demand(doc, d, above)
    except Exception as exc:  # never fails the section
        log.warning("report_appliances: the stored files could not be drawn", exc_info=True)
        _failed(doc, mark, "the demand section's appliance figures", exc)
        return [
            rp.para(
                "Each class's daily energy by appliance could not be drawn from this run's "
                "stored files" + above
            )
        ]


def _demand(doc: Doc, d: RunData, above: str) -> list[str]:
    from gisele.api import report as rp

    c = classes(d)
    out: list[str] = []
    if c is None:
        return [rp.para(_no_basket(c) + ", so there is no daily energy by class to draw.")]
    # a bar with nothing to stack has no width to draw
    if max((sum(v for _, v in p) for _, p in class_parts(c)), default=0.0) > 0:
        out.append(
            doc.figure(
                classes_figure(c),
                f"Each class's daily energy in year {YEAR}, the {c.bundle} case: the households "
                "by group, all of a group's connected households together; the productive users "
                "by activity, the year's energy over 365 days; the public buildings by kind. "
                f"Parts too narrow to name are listed in {ANNEX_LABEL}.",
                SOURCE,
            )
        )
    if any(a.kwh_day > 0 for a in c.appliances):
        seasonal = any(a.seasonal for a in c.appliances)
        out.append(
            doc.figure(
                basket_figure(c),
                "What a household of each group runs in a day: units x rated W x hours a day, "
                "by appliance, coloured by end use"
                + (
                    ". Fans and air conditioners run only in the cooling months, so each stands "
                    "at its average day across the year"
                    if seasonal
                    else ""
                )
                # the basket against the group's stored day per household: equal only for the
                # smallest group on the three pins
                + ". Each basket is a household's appliance list before the run scales its use "
                "to the group's consumption, so it need not match the group's stored day per "
                "household.",
                f"{c.basket_source or 'block 3'} ({c.basket_tag})",
            )
        )
    else:
        # The words: the day by class above, where the section draws it
        shown = bool(out) or above != "."
        out.append(
            rp.para(_no_basket(c) + ("; its day by class is shown above." if shown else "."))
        )
    if c.appliances or c.activities or c.kinds:
        out.append(
            rp.para(
                f"{ANNEX_LABEL} gives each appliance's hours month by month, the months it runs, "
                "and each activity's and each kind's energy."
            )
        )
    return out


def _h(h: float) -> str:
    """Hours a day to two decimals at most, as a reader reads them (12.33, not 12.3266)."""
    return f"{round(h, 2):g}"


def _hours_text(a: Appliance) -> str:
    if not a.seasonal:
        return _h(a.hours[0])
    return ", ".join(f"{MONTHS[m]} {_h(h)}" for m, h in enumerate(a.hours) if h > 0)


def _months_text(a: Appliance) -> str:
    on = [MONTHS[m] for m, h in enumerate(a.hours) if h > 0]
    return "all year" if len(on) == 12 else ", ".join(on) or "none"


def _baskets_table(doc: Doc, c: Classes, rows: list[Appliance], caption: str) -> str:
    """A basket table: each appliance's group, end use, units, rated W, hours a day (month by
    month where they change), the months it runs and its kWh a day (T28, T29)."""
    return doc.table(
        ["group", "appliance", "end use", "units", "rated W", "hours a day", "months", "kWh a day"],
        [
            [
                a.group.replace(" ", "\u00a0"),
                a.name,
                a.end_use,
                f"{a.units:g}",
                f"{a.rated_w:,.0f}",
                _hours_text(a),
                _months_text(a),
                f"{a.kwh_day:.3f}",
            ]
            for a in rows
        ],
        caption,
        f"{c.basket_source or 'block 3'} ({c.basket_tag})",
        cls="annex small",
        num_cols=(3, 4, 7),
    )


def annex(doc: Doc, d: RunData) -> str:
    """The annex, appliance use and seasonal timing: each group's basket with its hours month by
    month, each productive activity's energy and each public kind's day; where the run keeps no
    basket, or drawing fails, one plain line (logged). It never fails the report."""
    from gisele.api import report as rp

    mark = _mark(doc)
    try:
        body = _annex(doc, d)
    except Exception as exc:
        log.warning("report_appliances: the annex could not be drawn", exc_info=True)
        _failed(doc, mark, "the appliance annex", exc)
        body = [rp.para("This annex could not be drawn from this run's stored files.")]
    return (
        f"<section id='{ANNEX_ID}' class='annex pb'><h2>{rp.esc(ANNEX_TITLE)}</h2>"
        + "".join(body)
        + "</section>"
    )


def _annex(doc: Doc, d: RunData) -> list[str]:
    from gisele.api import report as rp

    c = classes(d)
    body: list[str] = []
    if c is None:
        body.append(rp.para(_no_basket(c) + ", so this annex lists nothing but the line below."))
    elif not c.appliances:
        body.append(rp.para(_no_basket(c) + ", so it lists no basket."))
    else:
        body.append(
            doc.table(
                [
                    "group",
                    "appliance",
                    "end use",
                    "units",
                    "rated W",
                    "hours a day",
                    "months",
                    "kWh a day",
                ],
                [
                    [
                        a.group.replace(" ", "\u00a0"),
                        a.name,
                        a.end_use,
                        f"{a.units:g}",
                        f"{a.rated_w:,.0f}",
                        _hours_text(a),
                        _months_text(a),
                        f"{a.kwh_day:.3f}",
                    ]
                    for a in c.appliances
                ],
                f"Each group's basket, a household's appliances in the {c.bundle} case. Hours a "
                "day are month by month where they change; kWh a day is the average day across "
                "the year.",
                f"{c.basket_source or 'block 3'} ({c.basket_tag})",
                cls="annex small",
                num_cols=(3, 4, 7),
            )
        )
    if c is not None:
        body.extend(_class_tables(doc, c))
    body.append(rp.para(TIME_OF_DAY))
    return body


def _class_tables(doc: Doc, c: Classes) -> list[str]:
    """Each productive activity's energy and each public kind's day in year 5: the old annex's
    second and third tables, which v8's appliance annex carries too, so dropping `annex()` loses no
    number."""
    out: list[str] = []
    if c.activities:
        out.append(
            doc.table(
                ["activity", "count", "kWh in the year", "kWh a day"],
                [
                    [name, "" if n is None else f"{n:,.0f}", f"{kwh:,.0f}", f"{kwh / 365:,.1f}"]
                    for name, n, kwh in sorted(c.activities, key=lambda a: -a[2])
                ],
                f"Each productive activity in year {YEAR}: its stored energy in the year, and "
                "that over 365 days.",
                "block 4's stored activities (D)",
                cls="annex small",
                num_cols=(1, 2, 3),
            )
        )
    if c.kinds:
        out.append(
            doc.table(
                ["kind", "kWh a day", "its day peaks at"],
                [[k, f"{v:,.1f}", "" if h is None else f"{h:02d}:00"] for k, v, h in c.kinds],
                f"Each kind of public building in year {YEAR}: its stored day.",
                "block 3's stored days (D)",
                cls="annex small",
                num_cols=(1,),
            )
        )
    return out


# ----------------------------------------------------------------------- v8's pages
# The pages placed: appliances (T05, P02), facilities, demand-annex (T27, P09; C28 and
# C29 are report.py's average day by class and demand growth, which the page order moves) and
# appliance-annex (T28, T29). Every figure reads what the run stored.

# v8's reserved slots on these pages, in its words
P02 = (
    "Hourly load stacked by appliance: reserved.",
    "Store each appliance's hourly contribution with its clock, season and household-group "
    "reconciliation. Hours per day alone cannot locate a load in time.",
)
P09 = (
    "Complete low and high system cases: reserved.",
    "Store each named case's own linked demand, sizing, network, costs and finance before "
    "comparing whole systems.",
)


def _slot(code: str, words: tuple[str, str]) -> str:
    """v8's reserved slot in its words, marked with its register code, so a page that places it
    (which adds its own parked slot unless the page holds this mark) shows it once."""
    title, text = words
    return (
        f"<div class='missing' data-slot='{code}'><b>{html.escape(title)}</b> "
        f"{html.escape(text)}</div>"
    )


def _mark(doc: Doc) -> tuple[int, int, int]:
    """The figure and table counts and the sources listed, before a part is drawn."""
    return doc.figs, doc.tabs, len(doc.sources)


def _failed(doc: Doc, mark: tuple[int, int, int], what: str, exc: BaseException) -> None:
    """A part a failure left out: the counts rewound to what was printed, so the numbering has no
    gap and Annex B no source without its caption (as `report_finance._guarded` does), and a hole
    noted, so the build that lost it is never kept and a later reader gets it drawn again."""
    from gisele.api import report_cache

    doc.figs, doc.tabs = mark[0], mark[1]
    del doc.sources[mark[2] :]
    report_cache.note_hole(f"{what}: {type(exc).__name__}")


def _guarded(what: str, fn: Any, doc: Doc, d: RunData) -> list[str]:
    """A page's parts, or one plain line where drawing fails (logged): never "not computed", and
    never a failed report."""
    from gisele.api import report as rp

    mark = _mark(doc)
    try:
        out: list[str] = fn(doc, d)
    except Exception as exc:
        log.warning("report_appliances: %s could not be drawn", what, exc_info=True)
        _failed(doc, mark, what, exc)
        return [
            rp.para(f"{what[0].upper()}{what[1:]} could not be drawn from this run's stored files.")
        ]
    return out


def _basic(c: Classes) -> str | None:
    """The basic group: the first, the smallest service level (25 W on the pins)."""
    return next((a.group for a in c.appliances), None)


def basic_basket_figure(c: Classes, group: str) -> tuple[str, figs.Table]:
    """C05: the basic group's basket in one bar, each appliance's Wh a day, coloured by end use."""
    items = [a for a in c.appliances if a.group == group]
    total = sum(a.kwh_day for a in items) * 1000
    xmax = total * 1.18
    fig, ax = plt.subplots(figsize=(6.4, 1.5))
    left = 0.0
    rows: list[list[Any]] = []
    for a in items:
        wh = a.kwh_day * 1000
        colour = _colour(a.end_use)
        ax.barh([0], [wh], left=left, color=colour, edgecolor="white", height=0.6)
        label = f"{a.name}, {wh:,.0f} Wh"
        if _fits(label, wh, xmax):
            dark = colour in (figs.C_DARK, figs.C_RED, figs.C_GREEN)
            ax.text(
                left + wh / 2,
                0,
                label,
                ha="center",
                va="center",
                fontsize=6,
                color="white" if dark else figs.INK,
            )
        left += wh
        rows.append([group, a.name, a.end_use, a.units, a.rated_w, round(wh, 1)])
    ax.text(left, 0, f"  {left:,.0f} Wh", va="center", fontsize=7)
    ax.set_yticks([0], [f"{group} group"])
    ax.set_xlabel("Wh a household a day, its average day across the year")
    ax.set_xlim(0, xmax)
    return figs.svg(fig), (["group", "appliance", "end_use", "units", "rated_w", "wh_day"], rows)


def groups_table(doc: Doc, d: RunData, c: Classes) -> str | None:
    """T05: each household group's households, connected households, kWh in the year and a
    month's use per connected household in year 5, as Households by group serves them
    (`household_types.summary`), with the release's few-households rule where it applies."""
    from gisele.api import household_types as ht
    from gisele.api import households as hr

    data = d.file("block3", hr.FILE)
    if not data:
        return None
    b3 = d.read("block3") or {}
    s = ht.summary(data, c.bundle, YEAR, b3.get("load_shapes"), protect=_protect(d))
    rows = []
    for t in s.get("types") or []:
        if t.get("few_households"):
            rows.append(
                [t["type"], f"{t['households']:,}", "Not shown: fewer than 3 households", "", ""]
            )
            continue
        conn, kwh = t.get("connected"), t.get("kwh_year")
        rows.append(
            [
                t["type"],
                f"{t['households']:,}",
                "" if conn is None else f"{conn:,.1f}",
                "" if kwh is None else f"{kwh:,.0f}",
                "" if not conn or kwh is None else f"{kwh / conn / 12:,.1f}",
            ]
        )
    if not rows:
        return None
    return doc.table(
        [
            "group",
            "households",
            f"connected, year {YEAR}",
            "kWh in the year",
            "kWh a month, each connected",
        ],
        rows,
        f"Each household group's consumption and uptake in year {YEAR}, the {c.bundle} case, the "
        "run's median draw: connected households are expected numbers, so not whole.",
        "block 3's stored households, summed by group (D)",
        num_cols=(1, 2, 3, 4),
    )


def appliances(doc: Doc, d: RunData) -> list[str]:
    """The `appliances` page: C05 (the basic basket, stacked), T05 (each group's consumption and
    uptake) and P02 (the hourly stack by appliance, reserved: shown whatever else fails)."""

    return [*_guarded("the appliances page", _appliances, doc, d), _slot("P02", P02)]


def _appliances(doc: Doc, d: RunData) -> list[str]:
    from gisele.api import report as rp

    c = classes(d)
    group = _basic(c) if c is not None else None
    if c is None or group is None:
        return [rp.para(_no_basket(c) + ".")]
    items = [a for a in c.appliances if a.group == group]
    parts = " and ".join(f"{a.name} {a.kwh_day * 1000:,.0f}" for a in items)
    out = [
        doc.figure(
            basic_basket_figure(c, group),
            f"The basic ({group}) group's basket, stacked by appliance: {parts} Wh a day, units x "
            "rated W x hours a day, before the model scales consumption. The basket arithmetic is "
            "not the group's simulated electricity use.",
            f"{c.basket_source or 'block 3'} ({c.basket_tag})",
        )
    ]
    mark = _mark(doc)
    try:
        table = groups_table(doc, d, c)
    except Exception as exc:
        log.warning("report_appliances: the groups' table could not be drawn", exc_info=True)
        _failed(doc, mark, "the households by group", exc)
        out.append(
            rp.para("The households by group could not be drawn from this run's stored files.")
        )
        return out
    out.append(table or rp.para("This run keeps no record of its households by group."))
    return out


def _critical_priority(d: RunData) -> bool | None:
    """Block 6's priority service for critical loads, as the run set it (off by default)."""
    from gisele.core.block6 import supply as b6
    from gisele.core.params import resolve, values

    params = d.run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    try:
        on = values(resolve(b6.PARAMS, params.get("assumptions") or {}, "block6"))[
            "critical_priority"
        ]
    except (KeyError, TypeError, ValueError):
        return None
    return bool(on)


def facilities_figure(c: Classes) -> tuple[str, figs.Table]:
    """C06: each public kind's stored average day, named by its one facility where the kind's
    day is that facility's (its daily energy equal to the kind's)."""
    fig, ax = plt.subplots(figsize=(6.4, 2.4))
    hours = list(range(24))
    rows: list[list[Any]] = []
    rose = CLASS_COLOUR["Public buildings"]
    # v8's rose for public services, the kinds told apart by line as well as shade (its
    # contract: text, shapes and hatching carry meaning as well as colour)
    styles = ("-", "--", "-.", ":")
    for i, (kind, day) in enumerate(c.kind_days.items()):
        colour, _ = _shade(rose, min(i, 2))
        ax.plot(
            hours,
            day[:24],
            color=colour,
            lw=1.6,
            ls=styles[i % len(styles)],
            label=_facility_label(c, kind, day),
        )
        rows += [[kind, h, round(v, 4)] for h, v in zip(hours, day[:24], strict=False)]
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xlabel("hour of the day")
    ax.set_ylabel("kW")
    ax.legend(loc="upper left", fontsize=7)
    return figs.svg(fig), (["kind", "hour", "kw"], rows)


def _facility_label(c: Classes, kind: str, day: list[float]) -> str:
    mine = [f for f in c.listed if f[0] == kind]
    if len(mine) == 1 and abs(mine[0][2] - sum(day)) <= 0.01 * max(sum(day), 1e-9):
        return f"{kind}: {mine[0][1]}"
    return f"{kind}: {len(mine)} listed facilities and any others of its kind" if mine else kind


def facilities(doc: Doc, d: RunData) -> list[str]:
    """The `facilities` page: C06, each public kind's day, and the state of the priority-service
    switch."""
    return _guarded("the facilities' days", _facilities, doc, d)


def _facilities(doc: Doc, d: RunData) -> list[str]:
    """The `facilities` page: C06, each public kind's day, and the state of the priority-service
    switch."""
    from gisele.api import report as rp

    c = classes(d)
    out: list[str] = []
    if c is None or not c.kind_days:
        out.append(rp.para("This run keeps no stored day for its public buildings."))
    else:
        peaks = []
        for kind, day in c.kind_days.items():
            h = max(range(len(day)), key=lambda k: day[k])
            peaks.append(
                f"{_facility_label(c, kind, day)} peaks at {day[h]:,.2f} kW around {h:02d}:00"
            )
        out.append(
            doc.figure(
                facilities_figure(c),
                f"Each kind of public building's average day in year {YEAR}, the {c.bundle} "
                f"case: {'; '.join(peaks)}. Borrowed timing profiles, scaled to each facility's "
                "stated daily energy; not measured load, and no appliance list is kept for any "
                "facility.",
                "block 3's stored days (D: timing profiles)",
            )
        )
    on = _critical_priority(d)
    if on is not None:
        out.append(
            rp.para(
                "Priority service for critical loads is "
                + (
                    "on in this run: block 6 replays the design year serving them first."
                    if on
                    else "off in this run: the facilities are served with the rest of the load."
                )
            )
        )
    return out


def cases_table(doc: Doc, d: RunData) -> str | None:
    """T27: the named cases the run asked for and stored, each stored case's central band
    (P10, P50 and P90 of its connected households, connection share and a connection's month)."""
    params = d.run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    asked = [str(b) for b in params.get("bundles") or []] or ["central"]
    b3 = d.read("block3") or {}
    bundles = b3.get("bundles") or {}
    chosen = report_scenarios.selected(params)

    def band(x: Any, fmt: str) -> str:
        bd = (x or {}).get("band") or {}
        if not all(isinstance(bd.get(k), int | float) for k in ("p10", "p50", "p90")):
            return "not stored"
        return f"{fmt.format(bd['p50'])} ({fmt.format(bd['p10'])} to {fmt.format(bd['p90'])})"

    rows = []
    for name in dict.fromkeys([*asked, *bundles]):
        b = bundles.get(name)
        label = name + (" (the report scenario)" if name == chosen else "")
        if b is None:
            rows.append([label, "asked, not stored", "", "", ""])
            continue
        rows.append(
            [
                label,
                "stored",
                band(b.get("connected_households"), "{:,.0f}"),
                band(b.get("connection_share"), "{:.0%}"),
                band(b.get("kwh_per_connection_month"), "{:,.1f}"),
            ]
        )
    if not rows:
        return None
    return doc.table(
        [
            "case",
            "in this run",
            "connected households",
            "connection share",
            "kWh a month, each connection",
        ],
        rows,
        "The named demand cases and each stored case's band: its median draw, then P10 to P90 "
        "across the draws.",
        "block 3's stored bundles (D)",
    )


def demand_annex(doc: Doc, d: RunData) -> list[str]:
    """The `demand-annex` page's rows: T27, the cases and the central band, and P09,
    the complete low and high cases, reserved. C28 and C29 are report.py's figures."""

    def table(doc: Doc, d: RunData) -> list[str]:
        t = cases_table(doc, d)
        return [t] if t else []

    return [*_guarded("the demand cases", table, doc, d), _slot("P09", P09)]


def basic_day_figure(c: Classes, group: str) -> tuple[str, figs.Table]:
    """C30: the basic group's stored average day, all its connected households together."""
    day = c.group_days[group][:24]
    fig, ax = plt.subplots(figsize=(6.4, 2.2))
    hours = list(range(24))
    ax.plot(hours, day, color=CLASS_COLOUR["Households"], lw=1.8)
    ax.fill_between(hours, day, color=_shade(CLASS_COLOUR["Households"], 4)[0], alpha=0.6)
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xlabel("hour of the day")
    ax.set_ylabel("kW")
    return figs.svg(fig), (
        ["group", "hour", "kw"],
        [[group, h, round(v, 4)] for h, v in zip(hours, day, strict=False)],
    )


def appliance_annex(doc: Doc, d: RunData) -> list[str]:
    """The `appliance-annex` page: T28 (the full baskets), T29 (the basic group's displayed daily
    inputs) and C30 (the basic group's complete day), then each productive activity's energy and
    each public kind's day, which the old annex held, so `annex()` can go with no number lost."""
    return _guarded("this annex", _appliance_annex, doc, d)


def _appliance_annex(doc: Doc, d: RunData) -> list[str]:
    from gisele.api import report as rp

    c = classes(d)
    group = _basic(c) if c is not None else None
    if c is None or group is None:
        tables = _class_tables(doc, c) if c is not None else []
        return [rp.para(_no_basket(c) + ", so it lists no basket."), *tables, rp.para(TIME_OF_DAY)]
    out = [
        _baskets_table(
            doc,
            c,
            c.appliances,
            f"The full baskets, a household's appliances in each group, the {c.bundle} case. Hours "
            "a day are month by month where they change; kWh a day is the average day across the "
            "year.",
        ),
        _baskets_table(
            doc,
            c,
            [a for a in c.appliances if a.group == group],
            f"The basic ({group}) group's displayed daily inputs: units x rated W x hours a day.",
        ),
    ]
    if c.group_days.get(group):
        day = c.group_days[group]
        h = max(range(len(day)), key=lambda k: day[k])
        out.append(
            doc.figure(
                basic_day_figure(c, group),
                f"The basic ({group}) group's average day in year {YEAR}, all its connected "
                f"households together, highest at {day[h]:,.2f} kW around {h:02d}:00. This is its "
                "complete group profile, not an appliance-timing record.",
                "block 3's stored day (D: the archetype's timing; P: take-up)",
            )
        )
    out.extend(_class_tables(doc, c))
    out.append(rp.para(TIME_OF_DAY))
    return out
