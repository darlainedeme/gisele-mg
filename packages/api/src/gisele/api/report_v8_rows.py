"""v8's rows the report did not draw before: each read from what the run already stores, display
only, and placed on its v8 page. A row whose stored field a run lacks draws nothing, never a
placeholder: the page keeps today's content."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from gisele.api import report_figs as figs

if TYPE_CHECKING:
    from gisele.api.report import Doc, RunData


def _num(x: Any) -> float | None:
    """A stored number, bare or in its value record."""
    if isinstance(x, Mapping):
        x = x.get("value")
    if isinstance(x, bool) or not isinstance(x, int | float):
        return None
    return float(x)


def _tag(x: Any, default: str = "D") -> str:
    from gisele.api.report import TAG_LETTER

    t = x.get("tag") if isinstance(x, Mapping) else None
    return TAG_LETTER.get(str(t), default) if t else default


def _n(x: float | None, digits: int = 0, unit: str = "") -> str:
    if x is None:
        return "not stored"
    return f"{x:,.{digits}f}" + (f" {unit}" if unit else "")


# ---- C02, twin: the mapped structures by kind (block 2's stored subtypes)


def structures(doc: Doc, d: RunData) -> str:
    from gisele.api.report import human

    by = ((d.read("block2") or {}).get("summary") or {}).get("by_subtype") or {}
    items = sorted(
        ((human(str(k).replace("/", ": ")), float(v)) for k, v in by.items() if _num(v)),
        key=lambda kv: -kv[1],
    )
    if not items:
        return ""
    return doc.figure(
        figs.plot(figs.hbars, items, "buildings"),
        "The mapped structures by kind: how many are houses or their small ancillary buildings.",
        "block 2's classes of the mapped buildings (P)",
    )


# ---- T08, sun: the yield exceeded in the stated share of years


YIELD_KINDS = (
    ("empirical", "The years' own spread"),
    ("normal", "The weather's spread, as a normal distribution"),
    ("combined", "With the estimate's own uncertainty added"),
)
YIELD_LEVELS = ("P50", "P90", "P95", "P99")


def yield_range(doc: Doc, d: RunData) -> str:
    yr = ((d.read("block5") or {}).get("resource") or {}).get("yield_range") or {}
    if yr.get("status") not in (None, "computed"):
        return ""
    rows, tags = [], []
    for key, label in YIELD_KINDS:
        cells = yr.get(key)
        if not isinstance(cells, Mapping):
            continue
        vals = [_num(cells.get(p)) for p in YIELD_LEVELS]
        if all(v is None for v in vals):
            continue
        rows.append((label, *(_n(v) for v in vals)))
        tags.append(_tag(cells.get("P90"), "D"))
    if not rows:
        return ""
    years = yr.get("years") or []
    span = f", {years[0]} to {years[-1]}" if len(years) == 2 else ""
    return doc.table(
        ["kWh/kWp/year", *YIELD_LEVELS],
        rows,
        "Annual yield exceeded in the stated share of years. P90 means exceeded in 90% of years. "
        "The additional uncertainty row rests on model choices, not a measured P90 cash flow.",
        f"block 5, {yr.get('database') or 'the solar database'}'s years{span}",
        num_cols=(1, 2, 3, 4),
        tags=tags,
    )


# ---- T09, water: the first three reach estimates, never a confirmed dry-season power


def reaches(doc: Doc, d: RunData) -> str:
    from gisele.api.report import human

    hr = (d.read("block5") or {}).get("hydro_reaches") or {}
    rows = []
    for r in (hr.get("reaches") or [])[:3]:
        if not isinstance(r, Mapping):
            continue
        flow = r.get("flow") or {}
        rows.append(
            (
                str(r.get("reach_id") or ""),
                _n(_num(r.get("distance_m")), 0, "m"),
                _n(_num(r.get("fall_m")), 1, "m"),
                _n(_num(r.get("guarded_head_m")), 1, "m"),
                _n(_num(flow.get("lowest_month_m3s")), 2, "m³/s"),
                human(r.get("label") or r.get("outcome") or ""),
            )
        )
    if not rows:
        return ""
    return doc.table(
        ["reach", "distance", "fall", "head kept", "lowest month", "reading"],
        rows,
        "The first three reach estimates, kept separate from confirmed dry-season power. Power is "
        "estimated at the screen's 20% allowance; no dependable-flow measurement.",
        "block 5's river-reach screen, RiverATLAS monthly flows (P)",
        num_cols=(1, 2, 3, 4),
    )


# ---- T32 and C31, resource annex: every candidate plot, and what the search excluded


def candidates(doc: Doc, d: RunData) -> str:
    rows = []
    for c in (d.read("block5") or {}).get("candidates") or []:
        if not isinstance(c, Mapping):
            continue
        comp = c.get("components") or {}
        rows.append(
            (
                str(c.get("rank") or ""),
                _n(_num(c.get("score")), 3),
                _n(_num(c.get("area_m2")), 0, "m²"),
                _n(_num(comp.get("slope_pct")), 1, "%"),
                _n(_num(comp.get("load_km")), 2, "km"),
                _n(_num(c.get("access_road_m")), 0, "m")
                if c.get("access_road_m") is not None
                else _n(_num(comp.get("road_m")), 0, "m"),
                str(c.get("landcover") or ""),
            )
        )
    if not rows:
        return ""
    return doc.table(
        ["rank", "score", "area", "slope", "to the load", "to a road", "land cover"],
        rows,
        "Every candidate plot block 5 scored, with its access distance.",
        "block 5's plot search (P: distances and slope; D: the score's weights)",
        num_cols=(1, 2, 3, 4, 5),
    )


def exclusions(doc: Doc, d: RunData) -> str:
    g = (d.read("block5") or {}).get("grid") or {}
    by = g.get("excluded_by") or {}
    items = sorted(((str(k), float(v)) for k, v in by.items() if _num(v)), key=lambda kv: -kv[1])
    if not items:
        return ""
    return doc.figure(
        figs.plot(figs.hbars, [(k[:1].upper() + k[1:], v) for k, v in items], "cells excluded"),
        "Why the search excluded each cell, each cell counted under one rule only. Cells failing "
        "several rules at once are a different count.",
        "block 5's suitability grid (P)",
    )


# ---- T33 and C32, supply annex: the public detailed plant's monthly energy (block 6, planner)

MIX = (
    ("load", "load"),
    ("pv_used", "solar used"),
    ("battery_discharge", "battery discharge"),
    ("genset", "generator"),
    ("biomass", "biomass"),
    ("hydro", "hydro"),
    ("wind", "wind"),
    ("network_losses", "network losses"),
    ("unserved", "unserved"),
)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _months(xs: Any) -> list[float] | None:
    if not isinstance(xs, Sequence) or len(xs) != 12:
        return None
    vals = [_num(x) for x in xs]
    return None if any(v is None for v in vals) else [float(v or 0.0) for v in vals]


def _public_plant(d: RunData) -> tuple[Mapping[str, Any], str]:
    b6 = d.read("block6@planner") or {}
    year = _num(b6.get("design_year"))
    return b6, f", design year {year:.0f}" if year is not None else ""


def monthly_energy(doc: Doc, d: RunData) -> str:
    b6, year = _public_plant(d)
    mix = b6.get("monthly_mix_kwh") or {}
    cols = [(k, label, m) for k, label in MIX if (m := _months(mix.get(k))) is not None]
    if not cols:
        return ""
    rows = [(month, *(_n(m[i]) for _, _, m in cols)) for i, month in enumerate(MONTHS)]
    rows.append(("Year", *(_n(sum(m)) for _, _, m in cols)))
    return doc.table(
        ["kWh", *(label for _, label, _ in cols)],
        rows,
        f"The public detailed plant's energy by month{year}. Battery discharge reuses energy "
        "the plant generated, so the sources do not add to the load.",
        "block 6, the planner's hourly dispatch (D)",
        num_cols=tuple(range(1, len(cols) + 1)),
    )


def monthly_genset(doc: Doc, d: RunData) -> str:
    b6, year = _public_plant(d)
    genset = _months((b6.get("monthly_mix_kwh") or {}).get("genset"))
    if genset is None or not any(genset):
        return ""
    return doc.figure(
        figs.plot(figs.monthly_bars, genset, "kWh"),
        f"The public detailed plant's generator output by month{year}: its seasonal variation.",
        "block 6, the planner's hourly dispatch (D)",
    )


# ---- C16, T15, T35, T54: the network as block 7 stores it, never a drawn line's length


def _network(d: RunData) -> Mapping[str, Any]:
    return d.read("block7@planner") or d.br("block7") or {}


def conductors(doc: Doc, d: RunData) -> str:
    b7 = d.br("block7") or {}
    items = [
        (f"{kind} {name}", v)
        for kind, key in (("LV", "cable_m"), ("MV", "mv_cable_m"))
        for name, rec in (b7.get(key) or {}).items()
        if (v := _num(rec))
    ]
    if not items:
        return ""
    return doc.figure(
        figs.plot(figs.hbars, items, "metres"),
        "The stored cable length by conductor, as the network design priced it.",
        "block 7's stored lengths (D)",
    )


def checks(doc: Doc, d: RunData) -> str:
    el = _network(d).get("electrical") or {}
    rows = []
    vc = el.get("voltage_check") or {}
    worst, limit = _num(vc.get("worst_drop")), _num(vc.get("country_tolerance"))
    if worst is not None:
        over = vc.get("feeders_over_country_limit") or []
        rows.append(
            (
                "Steady demand, every feeder at the design-horizon load",
                f"worst drop {worst:.1%}" + (f" against {limit:.0%}" if limit is not None else ""),
                f"{len(over)} feeder{'s' if len(over) != 1 else ''} over the limit"
                if over
                else "every feeder within the limit",
            )
        )
    for r in (el.get("motor_starting") or {}).get("rows") or []:
        if not isinstance(r, Mapping) or r.get("status") != "checked":
            continue
        kw = _num(r.get("motor_kw"))
        where = f", feeder {int(r['feeder']) + 1}" if isinstance(r.get("feeder"), int) else ""
        rows.append(
            (
                f"Starting {r.get('type') or 'a motor'}" + (f" ({kw:g} kW)" if kw else "") + where,
                str(r.get("verdict") or ""),
                str(r.get("text") or ""),
            )
        )
    if not rows:
        return ""
    return doc.table(
        ["check", "result", "what it means"],
        rows,
        "Check both steady demand and equipment starting. "
        + (
            "The project cost includes each fix on the network."
            if (el.get("motor_starting") or {}).get("costed")
            else "Proposed fixes are not included in the project cost."
        ),
        "block 7's power flow and motor-start checks (D)",
    )


def _item(key: str) -> str:
    """A bill key as words, its unit left to the quantity: "backbone_route_m" reads
    "Backbone route"."""
    for unit in ("_m", "_kva"):
        if key.endswith(unit):
            key = key[: -len(unit)]
    words = key.replace("_", " ")
    return words[:1].upper() + words[1:]


def bill(doc: Doc, d: RunData) -> str:
    b7 = d.br("block7") or {}
    rows, tags = [], []
    for key, rec in (b7.get("bill") or {}).items():
        v = _num(rec)
        if v is None:
            continue
        unit = rec.get("unit") if isinstance(rec, Mapping) else None
        rows.append((_item(key), _n(v, 0, str(unit or ""))))
        tags.append(_tag(rec))
    for kind, key in (("LV", "cable_m"), ("MV", "mv_cable_m")):
        for name, rec in (b7.get(key) or {}).items():
            if (v := _num(rec)) is not None:
                rows.append((f"{kind} cable, {name}", _n(v, 0, "m")))
                tags.append(_tag(rec))
    if not rows:
        return ""
    return doc.table(
        ["item", "quantity"],
        rows,
        "The network's bill of quantities and its cable by conductor, as the design stores them.",
        "block 7's stored bill (D)",
        num_cols=(1,),
        tags=tags,
    )


def feeders(doc: Doc, d: RunData) -> str:
    rows = []
    for f in _network(d).get("feeders") or []:
        if not isinstance(f, Mapping) or not isinstance(f.get("feeder"), int):
            continue
        loading = _num(f.get("max_loading"))
        rows.append(
            (
                str(f["feeder"] + 1),
                _n(_num(f.get("length_m")), 0, "m"),
                _n(_num(f.get("customers")), 0),
                _n(_num(f.get("coincident_peak_kw")), 1, "kW"),
                _n(_num(f.get("breaker_a")), 0, "A"),
                f"{loading:.0%}" if loading is not None else "not stored",
                _n(_num(f.get("power_factor")), 2),
                _n(_num(f.get("v_min_pu_horizon")), 3, "pu"),
            )
        )
    if not rows:
        return ""
    return doc.table(
        ["feeder", "length", "customers", "peak", "breaker", "loading", "power factor", "lowest V"],
        rows,
        "The public network's feeder checks, at the design horizon's customer set.",
        "block 7, the planner's network: power flow per feeder (D)",
        cls="small",
        num_cols=(1, 2, 3, 4, 5, 6, 7),
    )


# ---- T02 and C03: block 1's own readings of the grid and the land


def _indicators(d: RunData) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for i in (d.read("block1") or {}).get("indicators") or []:
        if isinstance(i, Mapping) and i.get("key"):
            out[str(i["key"])] = i
    return out


GRID_LAYERS = (
    ("mapped", "The connection point: a mapped MV line or substation"),
    ("mv", "The nearest MV line, mapped or modelled"),
    ("mv_osm", "The nearest MV line mapped in OpenStreetMap"),
    ("mv_model", "The nearest MV line gridfinder models"),
    ("hv", "The nearest HV line"),
    ("substation", "The nearest substation"),
    ("transformer", "The nearest transformer"),
    ("planned.mv", "The nearest planned MV line"),
    ("planned.hv", "The nearest planned HV line"),
)


def grid_distances(doc: Doc, d: RunData) -> str:
    ind = _indicators(d)
    rows, tags = [], []
    for key, label in GRID_LAYERS:
        c = ind.get(f"grid.{key}.centroid_km") or {}
        e = ind.get(f"grid.{key}.edge_km") or {}
        cv, ev = _num(c.get("value")), _num(e.get("value"))
        if cv is None and ev is None:
            continue
        rec = e.get("value") if isinstance(e.get("value"), Mapping) else c.get("value")
        sources = (rec or {}).get("sources") if isinstance(rec, Mapping) else None
        rows.append(
            (label, _n(cv, 1, "km"), _n(ev, 1, "km"), ", ".join(map(str, sources or [])) or "")
        )
        tags.append(_tag(rec, "P"))
    if not rows:
        return ""
    return doc.table(
        ["layer", "from the centre", "from the site edge", "source"],
        rows,
        "Each distance keeps its source and its reference point; each layer's priced route is in "
        "the table before.",
        "block 1's grid readings (P)",
        num_cols=(1, 2),
        tags=tags,
    )


def land_cover(doc: Doc, d: RunData) -> str:
    items = []
    for key, i in _indicators(d).items():
        if key.startswith("landcover.") and (v := _num(i.get("value"))):
            name = key.split(".", 1)[1].replace("_", " ").replace("-", " ")
            items.append((name[:1].upper() + name[1:], v * 100))
    if not items:
        return ""
    items.sort(key=lambda kv: -kv[1])
    return doc.figure(
        figs.plot(figs.hbars, items, "% of the study outline"),
        "The land-cover proportions inside the study outline.",
        "block 1's land-cover shares, ESA WorldCover (P)",
    )


# ---- C11 and T10: the biomass the collection disk holds, and when it is usable


def crops(doc: Doc, d: RunData) -> str:
    r = ((d.read("block5") or {}).get("biomass") or {}).get("residues") or {}
    items = sorted(
        (
            (str(k).replace("_", " ").capitalize(), t)
            for k, raw in (r.get("by_crop") or {}).items()
            if (t := _num(raw))
        ),
        key=lambda kv: -kv[1],
    )
    if not items:
        return ""
    radius = _num(((d.read("block5") or {}).get("biomass") or {}).get("radius_km"))
    disk = f" within {radius:.1f} km" if radius else ""
    return doc.figure(
        figs.plot(figs.hbars, items, "tonnes a year"),
        f"The crop tonnage read in the collection disk{disk}, by crop.",
        "block 5's biomass reading, MapSPAM 2020 (P)",
    )


def season(doc: Doc, d: RunData) -> str:
    r = ((d.read("block5") or {}).get("biomass") or {}).get("residues") or {}
    sea = r.get("seasonal") or {}
    if sea.get("status") != "computed":
        return ""
    rows = [
        (
            str(c.get("crop") or "").replace("_", " ").capitalize(),
            str(c.get("released") or ""),
            str(c.get("expires") or ""),
            _n(_num(c.get("usable_days")), 0),
            _n(_num(c.get("residue_t")), 1, "t"),
            _n(_num(c.get("kwh")), 0, "kWh"),
        )
        for c in sea.get("cohorts") or []
        if isinstance(c, Mapping)
    ]
    if not rows:
        return ""
    months = _num(sea.get("storage_months"))
    kept = f" Each cohort keeps {months:.0f} months." if months else ""
    return doc.table(
        ["crop", "released", "expires", "usable days", "residue", "electricity"],
        rows,
        f"When the residue cohorts enter and leave the usable stock.{kept}",
        f"block 5's seasonal residue reading, {sea.get('calendar') or 'the crop calendar'} (P)",
        num_cols=(3, 4, 5),
    )


# ---- T53, network options: LV only beside MV and LV, as block 7 compared them


def architectures(doc: Doc, d: RunData) -> str:
    mv = _network(d).get("mv_option") or {}
    c = mv.get("comparison") or {}
    rows = []
    for key, label in (("lv_only", "LV only"), ("mv_lv", "MV and LV")):
        capital = _num(c.get(f"{key}_usd"))
        if capital is None:
            continue
        rows.append(
            (
                label + (" (chosen)" if mv.get("chosen") == key else ""),
                _n(capital, 0),
                _n(_num(c.get(f"{key}_losses_pv_usd")), 0),
                _n(_num(c.get(f"{key}_lifetime_usd")), 0),
            )
        )
    if not rows:
        return ""
    life = c.get("lifetime") or {}
    value, years, rate = (
        _num(life.get("loss_value_usd_kwh")),
        _num(life.get("project_years")),
        _num(life.get("discount_rate")),
    )
    priced = (
        f" Losses priced at USD {value:.3f}/kWh over {years:.0f} years at {rate:.0%} real;"
        if value is not None and years is not None and rate is not None
        else ""
    )
    return doc.table(
        ["design", "capital, USD", "losses, present value, USD", "lifetime, USD"],
        rows,
        f"The network's architectures as the design compared them.{priced} the capital column "
        "is a network comparison, not the whole project's capital.",
        "block 7, the planner's network: its MV option (D)",
        num_cols=(1, 2, 3),
    )


# ---- T11, powerhouse: what can be decided from the saved site information


def plot(doc: Doc, d: RunData) -> str:
    c = (d.read("block5") or {}).get("chosen") or {}
    if not isinstance(c, Mapping) or _num(c.get("area_m2")) is None:
        return ""
    comp = c.get("components") or {}
    land = c.get("land_status") or {}
    inside = (land.get("inside_settlement") or {}).get("value")
    road = _num(c.get("access_road_m"))
    width, height = _num(c.get("width_m")), _num(c.get("height_m"))
    rows = [
        ("The plot's area", _n(_num(c.get("area_m2")), 0, "m²"), "decided from the saved plot"),
        (
            "Its shape",
            f"{width:.0f} m by {height:.0f} m" if width and height else "not stored",
            "decided from the saved plot",
        ),
        ("Its slope", _n(_num(comp.get("slope_pct")), 1, "%"), "a desk reading, checked on site"),
        ("Its land cover", str(c.get("landcover") or "not stored"), "a desk reading"),
        (
            "Inside a mapped settlement",
            "yes" if inside is True else "no" if inside is False else "not stored",
            "a desk reading",
        ),
        (
            "To the nearest road",
            _n(road if road is not None else _num(comp.get("road_m")), 0, "m"),
            str(c.get("access_note") or "the access track is checked on site"),
        ),
        ("Who holds the land", "not decided at a desk", "a field item: the field plan carries it"),
    ]
    return doc.table(
        ["what", "the saved site", "how it is settled"],
        rows,
        "What can be decided from the saved site information, and what waits for the field.",
        "block 5's chosen plot (P: slope, land cover and distances; D: the score)",
    )


# ---- T22, T38: the leading risk on the risks page, the screen's reasons on Annex 7

LEVELS = {"high": 0, "medium": 1, "field": 2, "review": 3, "low": 4, "not_assessed": 5}


def leading_risks(doc: Doc, d: RunData) -> str:
    from gisele.api.report import human

    rows = [r for r in (d.risks or {}).get("rows") or [] if isinstance(r, Mapping)]
    if not rows:
        return ""
    ranked = sorted(rows, key=lambda r: LEVELS.get(str(r.get("level")), 9))
    lead = [ranked[0]] + [r for r in ranked[1:] if str(r.get("level")) == "field"]
    return doc.table(
        ["risk", "level", "field check"],
        [
            (str(r.get("item") or ""), human(r.get("level")), str(r.get("field_check") or ""))
            for r in lead
        ],
        "The leading risk, and the checks that cannot be settled at a desk. The full register "
        "is in Annex 7.",
        "block 10's risk register (D: rules; P: the evidence each reads)",
    )


def screen_reasons(doc: Doc, d: RunData) -> str:
    scr = (d.risks or {}).get("screen") or {}
    rows = []
    for key in ("ifc", "wb", "afdb", "national"):
        fw = (scr.get("frameworks") or {}).get(key)
        if not isinstance(fw, Mapping):
            continue
        rows.append(
            (
                str(fw.get("framework") or key),
                str(fw.get("category") or ""),
                "; ".join(map(str, fw.get("reasons") or [])) or "none recorded",
                "; ".join(map(str, fw.get("documents") or [])) or "none listed",
            )
        )
    for st in scr.get("standards") or []:
        if isinstance(st, Mapping) and st.get("ps"):
            rows.append(
                (
                    f"{st['ps']}, {st.get('title') or ''}".rstrip(", "),
                    "triggered" if st.get("why") else "not triggered",
                    str(st.get("why") or ""),
                    "",
                )
            )
    if not rows:
        return ""
    return doc.table(
        ["framework or standard", "indicative category", "why", "documents it asks for"],
        rows,
        "Each framework's indicative category with its reasons and documents, and the "
        "performance standards the register's rows touch.",
        "block 10's screen (D: trigger rules)",
        cls="small",
    )


# ---- T23, C22, T42: the field plan as block 11 saved it


def samples(doc: Doc, d: RunData) -> str:
    plan = d.fieldplan or {}
    rows = [
        (
            str(x.get("section")),
            _n(_num(x.get("households")), 0),
            _n(_num(x.get("sample")), 0),
            str(x.get("rule") or ""),
        )
        for x in plan.get("samples") or []
        if isinstance(x, Mapping)
    ]
    if not rows:
        return ""
    total = _num(plan.get("sample_total"))
    if total is not None:
        rows.append(("All sections", "", _n(total, 0), ""))
    return doc.table(
        ["section", "households", "sample", "how the homes are chosen"],
        rows,
        "Sample allocation by section. Section aggregates only: no household id or single home.",
        "block 11's survey design (D)",
        num_cols=(1, 2),
    )


def priorities(doc: Doc, d: RunData) -> str:
    items: list[tuple[str, float]] = []
    for i in (d.fieldplan or {}).get("items") or []:
        if isinstance(i, Mapping) and not i.get("dropped"):
            v = _num(i.get("swing_usd"))
            if v:
                items.append((str(i.get("title") or ""), v))
    if not items:
        return ""
    items = sorted(items, key=lambda kv: -kv[1])[:10]
    return doc.figure(
        figs.plot(figs.hbars, items, "swing, USD per connection"),
        "The field checks that can change the decision most: each check's swing in the grant per "
        "connection. Checks without a priced swing are ranked in the checklist.",
        "block 11's checklist, the swing from block 9's tornado (D)",
    )


def visit(doc: Doc, d: RunData) -> str:
    plan = d.fieldplan or {}
    days = [x for x in plan.get("schedule") or [] if isinstance(x, Mapping)]
    if not days:
        return ""
    budget = plan.get("budget") or {}
    low, central, high = (_num(budget.get(k)) for k in ("low_usd", "central_usd", "high_usd"))
    cap, within = _num(budget.get("cap_usd")), budget.get("within_cap")
    said = ""
    if low is not None and central is not None and high is not None:
        said = f" The budget is USD {central:,.0f} (USD {low:,.0f} to {high:,.0f})"
        if cap is not None:
            said += f", {'within' if within else 'over'} the USD {cap:,.0f} cap"
        said += "."
    return doc.table(
        ["day", "tasks", "interviews"],
        [
            (
                str(x.get("day")),
                "; ".join(map(str, x.get("tasks") or [])),
                _n(_num(x.get("interviews")), 0),
            )
            for x in days
        ],
        f"The saved visit plan, day by day.{said}",
        "block 11's schedule and budget (D)",
        num_cols=(2,),
    )


# ---- C24, context annex: the built-up area over the record, projected epochs apart


def built_up(doc: Doc, d: RunData) -> str:
    rows = [
        r
        for r in ((d.hist or {}).get("growth") or {}).get("ghsl") or []
        if isinstance(r, Mapping) and _num(r.get("built_ha")) is not None and r.get("year")
    ]
    seen = [(int(r["year"]), float(r["built_ha"])) for r in rows if not r.get("projected")]
    ahead = [(int(r["year"]), float(r["built_ha"])) for r in rows if r.get("projected")]
    if not seen:
        return ""
    series = [
        ("built-up area, the record", [y for y, _ in seen], [v for _, v in seen], figs.C_DARK, "-")
    ]
    if ahead:
        bridge = seen[-1:] + ahead
        series.append(
            (
                "built-up area, projected",
                [y for y, _ in bridge],
                [v for _, v in bridge],
                figs.C_ORANGE,
                "--",
            )
        )
    return doc.figure(
        figs.plot(figs.year_series, series, "hectares"),
        "The built-up area over the historical record; projected epochs remain distinct.",
        "GHSL built-up surface (P)",
    )


# ---- C10, wind: each class's mean at its hub against the study's entry line


def hubs(doc: Doc, d: RunData) -> str:
    b5 = d.read("block5") or {}
    items: list[tuple[str, float]] = []
    entry: float | None = None
    for pl in (b5.get("wind") or {}).get("placements") or []:
        if not isinstance(pl, Mapping):
            continue
        where = "at the plot" if pl.get("placement") == "plot" else str(pl.get("label") or "")
        for c in pl.get("classes") or []:
            if not isinstance(c, Mapping):
                continue
            v, hub = _num(c.get("hub_mean_ms")), _num(c.get("hub_m"))
            if v is None or hub is None:
                continue
            items.append((f"{c.get('turbine_class') or ''} at {hub:.0f} m, {where}", v))
            entry = entry if entry is not None else _num((c.get("entry") or {}).get("threshold_ms"))
    if not items:
        return ""
    if entry is None:
        entry = _num((b5.get("parameters") or {}).get("wind_entry_ms"))
    ref = [(f"entry {entry:g} m/s", entry)] if entry is not None else []
    line = f", against the study's {entry:g} m/s entry line" if entry is not None else ""
    return doc.figure(
        figs.plot(figs.hbars, items, "mean wind speed at the hub, m/s", ref=ref),
        f"Each turbine class's mean wind at its hub, at the plot and in the optimistic case{line}.",
        "block 5's wind reading, Global Wind Atlas carried to each hub (P)",
    )


# ---- T13, service: what the public detailed plant's service statement covers


def service(doc: Doc, d: RunData) -> str:
    b6 = d.read("block6@planner") or {}
    sc = b6.get("service_continuity") or {}
    if sc.get("status") != "computed":
        return ""
    shares = b6.get("shares") or {}

    def pct(x: Any, digits: int = 1) -> str:
        v = _num(x)
        return f"{v:.{digits}%}" if v is not None else "not stored"

    floor = (b6.get("power_floor") or {}).get("binds")
    rows = [
        ("The period it covers", str(sc.get("period") or "not stored")),
        ("Demand in that period", _n(_num(sc.get("demand_kwh")), 0, "kWh")),
        ("Hours with any unserved load", _n(_num(sc.get("hours_with_unserved_load")), 0, "h")),
        ("The longest outage", _n(_num(sc.get("longest_outage_hours")), 0, "h")),
        ("Unserved share of the energy", pct(shares.get("unserved"), 2)),
        ("Renewable share", pct(shares.get("renewable"))),
        ("Diesel share", pct(shares.get("diesel"))),
    ]
    value = floor.get("value") if isinstance(floor, Mapping) else floor
    if isinstance(value, bool):
        rows.append(
            ("The firm-power floor", "sets the sizing" if value else "met without changing it")
        )
    note = str(sc.get("note") or "").strip()
    return doc.table(
        ["what the statement covers", "the public detailed plant"],
        rows,
        "What the service statement covers, read on the public detailed plant and never assigned "
        "to the private one." + (f" {note}" if note else ""),
        "block 6, the planner's hourly dispatch (D)",
        num_cols=(1,),
    )


# ---- T07, resources: every resource keeps its own result and follow-up


def resources(doc: Doc, d: RunData) -> str:
    b5 = d.read("block5") or {}
    sizes = (d.read("block6@planner") or {}).get("sizes") or {}

    def size(*keys: str) -> str:
        """The public plant's size for a resource: "none built" where the plant stores its sizes
        but none for this one, "not stored" where it stores no sizes at all."""
        vals = [v for k in keys if (v := _num(sizes.get(k))) is not None]
        if vals and sum(vals):
            return _n(sum(vals), 1, "kW")
        return "none built" if sizes else "not stored"

    rows = []
    res = b5.get("resource") or {}
    if (y := _num(res.get("annual_kwh_per_kwp"))) is not None:
        rows.append(
            (
                "Solar",
                f"{y:,.0f} kWh a year per kWp, the typical year",
                _n(_num(sizes.get("pv_kwp")), 1, "kWp"),
                "shading and the plot are checked on site",
            )
        )
    best: tuple[float, str] | None = None
    for pl in (b5.get("wind") or {}).get("placements") or []:
        for c in (pl.get("classes") or []) if isinstance(pl, Mapping) else []:
            v = _num(c.get("hub_mean_ms")) if isinstance(c, Mapping) else None
            if v is not None and (best is None or v > best[0]):
                best = (v, f"{c.get('turbine_class') or ''} at {_num(c.get('hub_m')) or 0:.0f} m")
    if best is not None:
        rows.append(
            (
                "Wind",
                f"a best mean of {best[0]:.2f} m/s, {best[1]}",
                size("wind_kw"),
                "a mast reading before any turbine is costed",
            )
        )
    hr = b5.get("hydro_reaches") or {}
    if hr.get("status"):
        counted, admitted = _num(hr.get("counted")), _num(hr.get("admitted"))
        rows.append(
            (
                "Water",
                f"{counted or 0:.0f} reaches read, {admitted or 0:.0f} admitted",
                size("hydro_kw"),
                "a dry-season flow measurement on any admitted reach",
            )
        )
    bio = b5.get("biomass") or {}
    residues, biogas = bio.get("residues") or {}, bio.get("biogas") or {}
    kwh = [v for v in (_num(residues.get("kwh_year")), _num(biogas.get("kwh_year"))) if v]
    if kwh:
        rows.append(
            (
                "Biomass",
                f"{sum(kwh):,.0f} kWh a year in the collection disk, residues and biogas",
                size("gasifier_kw", "biogas_kw"),
                "the fuel and its collection, verified with the growers",
            )
        )
    if not rows:
        return ""
    return doc.table(
        ["resource", "what the screen found", "in the public plant", "the follow-up"],
        rows,
        "Every resource keeps its own result and follow-up.",
        "block 5's resource readings (P); block 6, the planner's sizing (D)",
    )


# ---- T14, network: the original network beside its tariff-adjusted customer set


def network_sets(doc: Doc, d: RunData) -> str:
    rows = []
    for lens in ("planner", "investor"):
        b7 = d.read(f"block7@{lens}") or {}
        cs = b7.get("connected_set") or {}
        lengths = b7.get("lengths") or {}
        if not cs and not lengths:
            continue
        rows.append(
            (
                f"The {lens}'s network, at the offer tariff",
                _n(_num(cs.get("meters_p50")), 0),
                _n(_num(cs.get("households_in_set_p90")), 0),
                _n(_num(lengths.get("cable_total_m")), 0, "m"),
                _n(_num(lengths.get("mv_route_m")), 0, "m"),
            )
        )
    net = ((d.read("affordability@planner") or {}).get("at_affordable") or {}).get("network")
    if isinstance(net, Mapping) and net.get("status") == "computed":
        rows.append(
            (
                "The planner's network, pruned to the affordable tariff's customers",
                _n(_num(net.get("meters")), 0),
                "",
                _n(_num(net.get("lv_cable_m")), 0, "m"),
                _n(_num(net.get("mv_route_m")), 0, "m"),
            )
        )
    if not rows:
        return ""
    return doc.table(
        ["network", "meters", "households checked at the horizon", "LV cable", "MV route"],
        rows,
        "The original network and its tariff-adjusted customer set, never mixed: the offer's "
        "network is designed and checked at the offer tariff, the pruned one at the affordable "
        "tariff.",
        "block 7's stored sets and lengths (D); the affordability loop's pruned network (D)",
        num_cols=(1, 2, 3, 4),
    )


# ---- T25, policy: the conditions to take to the responsible institution

POLICY = (
    ("regulation.framework", "The regulation that applies"),
    ("regulation.tariff_basis", "How a mini-grid tariff is set"),
    ("regulation.licence_exempt_kw", "The size below which no licence is needed"),
    ("regulation.minigrid_tariff", "The mini-grid tariff on record"),
    ("regulation.utility_tariff", "The utility's domestic tariff"),
    ("regulation.utility_lifeline", "The utility's lifeline tariff"),
    ("regulation.connection_fee", "The connection fee"),
    ("regulation.grid_arrival", "What happens when the grid arrives"),
    ("regulation.rbf", "Results-based funding on record"),
)


def policy(doc: Doc, d: RunData) -> str:
    ind = _indicators(d)
    rows, tags = [], []
    for key, label in POLICY:
        rec = (ind.get(key) or {}).get("value")
        if not isinstance(rec, Mapping):
            continue
        v = rec.get("value")
        unit = str(rec.get("unit") or "")
        if v is None:
            shown = "not verified in the country record: ask the regulator"
        elif isinstance(v, int | float) and not isinstance(v, bool):
            shown = f"{v:,.4f}".rstrip("0").rstrip(".") + (f" {unit}" if unit else "")
        else:
            shown = str(v)
        rows.append((label, shown))
        tags.append(_tag(rec, "R"))
    if not rows:
        return ""
    return doc.table(
        ["condition", "as the country record holds it"],
        rows,
        "Conditions to take to the responsible institution, as the country record holds them; "
        "an item the record does not verify is said so.",
        "block 1's country record (R)",
        tags=tags,
    )


# each row on its v8 page, in v8's order within the page
ROWS: tuple[tuple[str, str, Callable[[Doc, RunData], str]], ...] = (
    ("grid-geography", "T02", grid_distances),
    ("twin", "C02", structures),
    ("land", "C03", land_cover),
    ("resources", "T07", resources),
    ("sun", "T08", yield_range),
    ("wind", "C10", hubs),
    ("water", "T09", reaches),
    ("biomass", "C11", crops),
    ("season", "T10", season),
    ("powerhouse", "T11", plot),
    ("service", "T13", service),
    ("network", "T14", network_sets),
    ("checks", "C16", conductors),
    ("checks", "T15", checks),
    ("risks", "T22", leading_risks),
    ("policy", "T25", policy),
    ("field", "T23", samples),
    ("field-priority", "C22", priorities),
    ("context-annex", "C24", built_up),
    ("resource-annex", "T32", candidates),
    ("resource-annex", "C31", exclusions),
    ("supply-annex", "T33", monthly_energy),
    ("supply-annex", "C32", monthly_genset),
    ("network-annex", "T35", bill),
    ("network-options", "T53", architectures),
    ("network-options", "T54", feeders),
    ("risk-annex", "T38", screen_reasons),
    ("field-budget", "T42", visit),
)


def rows(doc: Doc, d: RunData) -> dict[str, list[str]]:
    """Each drawn row by its page. A row that fails draws nothing, as for a run that does not store
    its field: its page keeps today's content, the figure and table counts and the sources go back
    to where they were before it, and a hole is noted, so the report is sent without it and never
    kept."""
    from gisele.api import report as rp

    out: dict[str, list[str]] = {}
    for page, rid, draw in ROWS:
        figs_n, tabs_n, sources_n = doc.figs, doc.tabs, len(doc.sources)
        try:
            html = draw(doc, d)
        except Exception as exc:
            doc.figs, doc.tabs = figs_n, tabs_n
            del doc.sources[sources_n:]
            rp.hole(f"v8 row {rid}", exc)
            continue
        if html:
            out.setdefault(page, []).append(html)
    return out


__all__: Sequence[str] = ["ROWS", "rows"]
