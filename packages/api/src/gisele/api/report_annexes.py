"""v7's numbered annexes, each drawn from what the run stores, or, where it stores nothing for one,
the closest honest version in one plain sentence. The assumptions register leaves the report: its
place is the run passport's short list of the choices that set this answer, with a line naming the
methodology document (the register stays in the tool's Settings, Assumptions).

Every figure here reads a stored output; nothing is computed again. `report` is imported
when an annex is drawn, as it imports this module."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from gisele.api import report_scenarios

if TYPE_CHECKING:
    from gisele.api.report import Doc, RunData


# the choices that set this answer, in groups: the model's own choices, the switches as the run's
# stored parameters hold them, and the investor's debt terms; every value the user changed comes
# first
DECISIVE: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "the model's choices",
        (
            "finance.social_rate_real",
            "finance.wacc_real",
            "block9.affordability_rule",
            "block9.affordability_share",
            "block2.household_rule",
            "block3.wealth_source",
        ),
    ),
    (
        "the switches",
        (
            "block4.population_productive",
            "block5.hydro_option",
            "block5.wind_option",
            "block5.biomass_option",
            "block3.everyone_connects_from_year",
        ),
    ),
    (
        "the investor's debt terms",
        (
            "finance.debt_share",
            "block9.debt_tenor_years",
            "block9.debt_grace_years",
            "finance.cost_of_debt_real",
            "block9.dscr_covenant",
        ),
    ),
)
# the parked items a reader meets in the report, each with what it needs
LATER = (
    "The low and high demand cases, sized through supply, network and affordability: the "
    "run sizes the report scenario only.",
    "The hourly values by appliance: the Demand step needs to store each appliance's hours "
    "of the day, not only its hours a day.",
    "Airports and ports near the site: the tool does not yet hold them; a later version adds them.",
    "The drawn single-line diagram: it needs the isolation and metering stored with the ratings.",
    "The plant's service organisation, its maintenance and customer care: it needs an "
    "ownership and operations model beyond the stored operating models.",
    "Delivery and handover, from study to service: it needs a delivery plan beyond the field plan.",
    "Each outcome measured on the ground: it needs its own baseline, which the field plan sets.",
)
METHODOLOGY = (
    "Every input the run used, with its value, tag and source, is in the methodology "
    "document, which is being written, and in the tool's Settings, Assumptions. This "
    "report keeps the few that decide this site's answer."
)


def said(text: str) -> str:
    from gisele.api import report as rp

    return rp.para(text)


def annex_1(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    b8 = d.br("block8") or {}
    b5 = d.read("block5") or {}
    chosen = b5.get("chosen") or {}
    rows: list[tuple[str, str]] = []
    if chosen.get("access_road_m") is not None:
        rows.append(
            (
                "From the power house's plot to the nearest mapped road",
                rp.n0(chosen["access_road_m"], "m"),
            )
        )
    track = next(
        (ln for ln in b8.get("capex_lines") or [] if ln.get("line") == "access_track"), None
    )
    if track is not None:
        rows.append(
            (
                rp.ACCESS_ROW,
                f"{rp.usd(rp.num(track, 'amount_usd'))} "
                f"({float(track.get('quantity') or 0):,.2f} km)",
            )
        )
    if not rows:
        return said(
            "The run stores no access distance for this site; the field plan's route is the "
            "check on the ground."
        )
    return rp.Doc.table(
        doc,
        ["", "value"],
        rows,
        "Access to the power house's plot, as the run stored it.",
        "blocks 5 and 8 (P)",
        num_cols=(1,),
    )


def annex_4(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    el = (d.br("block7") or {}).get("electrical") or {}
    checks = rp.network_checks(el) if el else []
    if not checks:
        return said("The run stores no feeder checks for this site's network.")
    return "<ul>" + "".join(f"<li>{rp.esc(c)}</li>" for c in checks) + "</ul>"


def annex_5(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    town = ((d.ranks or {}).get("indicators") or {}).get("town_km") or {}
    lines = []
    if town.get("value") is not None:
        lines.append(
            f"The nearest town is {rp.human(town['value'])} {town.get('unit') or 'km'} away, "
            "as the settlement atlas measures it."
        )
    lines.append("The tool does not yet hold airports and ports; a later version adds them.")
    return "".join(said(x) for x in lines)


def choice_value(r: Mapping[str, Any]) -> str | None:
    """A choice's value as the run used it, in the report's words; None where the run holds
    no value (never the schema's default in its place)."""
    from gisele.api import report as rp
    from gisele.core.bankability import minimum_cover_words

    v = r.get("value")
    if v is None:
        return None
    if r.get("key") == "block9.dscr_covenant" and isinstance(v, int | float):
        return minimum_cover_words(float(v))
    if r.get("key") == "block3.everyone_connects_from_year" and not v:
        return "off"
    if isinstance(v, bool):
        return "on" if v else "off"
    return rp.short(v, 48) + (f" {r.get('unit')}" if r.get("unit") else "")


# a row's status in the source audit, as the register serves it; a row the audit does not rate
# (measured, a proxy, a reference or set by the user) reads its tag
STATUS = {
    "sourced": "sourced",
    "proxy": "proxy",
    "model choice": "model choice",
    "not yet sourced": "not yet sourced",
}
STATUS_OF_TAG = {
    "measured": "measured",
    "proxy": "proxy",
    "reference": "reference",
    "user": "set by you",
    "default": "not yet sourced",
}


def status_of(r: Mapping[str, Any]) -> str:
    s = str(r.get("source_status") or "")
    return STATUS.get(s) or STATUS_OF_TAG.get(str(r.get("tag") or ""), "not yet sourced")


def choices(doc: Doc, d: RunData) -> str:
    """The run passport's first part: the choices that set this answer, in place of the assumptions
    register, each with its value and its status in the source audit, and the line naming the
    methodology document. One page: the document holds the rest. A choice the user changed is listed
    once, among the user's."""
    from gisele.api import report as rp

    user = {
        str(r.get("key")): r
        for r in d.assumptions
        if str(r.get("tag")) == "user" and r.get("value") is not None
    }
    by_key = {str(r.get("key")): r for r in d.assumptions}
    body: list[tuple[str, str, str, str]] = [
        ("set by you", rp.assumption_label(r), choice_value(r) or "", "set by you")
        for r in user.values()
    ]
    chosen = report_scenarios.selected(d.run.get("params"))
    body.append(("the model's choices", "Sizing", rp.sizing_words(d), "model choice"))
    body.append(
        (
            "the model's choices",
            "Report scenario",
            chosen.title() if chosen else "none named in the run",
            "model choice",
        )
    )
    for group, keys in DECISIVE:
        for k in keys:
            r = by_key.get(k)
            if r is None or k in user:
                continue
            value = choice_value(r)
            if value is None:
                continue
            body.append((group, rp.assumption_label(r), value, status_of(r)))
    # a power-house plot the user chose (block 5's pick)
    pick = d.read("block5_pick") or {}
    if (pick.get("root") or {}).get("tag") == "user":
        body.append(("the switches", "The power house's plot", "chosen by you", "set by you"))
    return (
        "<h3>The choices that set this answer</h3>"
        + rp.Doc.table(
            doc,
            ["", "choice", "as the run used it", "source status"],
            body,
            "The local choices that decide this site's answer, with each one's status in the "
            "source audit.",
            "the run's assumptions and parameters",
            cls="annex",
        )
        + said(METHODOLOGY)
    )


def annex_7(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    t = d.parquet(f"block9@{d.lens}", "annual.parquet") or d.parquet("block9", "annual.parquet")
    if t is None or not t.num_rows:
        return said("The run stores no yearly cash flow for this lens.")
    cols = [
        ("revenue_real_usd", "revenue"),
        ("opex_real_usd", "operating cost"),
        ("collection_real_usd", "collection"),
        ("capex_real_usd", "capital cost"),
        ("replacement_real_usd", "replacements"),
        ("grants_real_usd", "grants"),
        ("public_support_real_usd", "public support"),
        ("project_real_usd", "project cash flow"),
    ]
    have = [(c, n) for c, n in cols if c in t.column_names]
    years = t.column("year").to_pylist()
    values = {c: t.column(c).to_pylist() for c, _ in have}
    rows = [(str(y), *(rp.n0(values[c][i]) for c, _ in have)) for i, y in enumerate(years)]
    return rp.Doc.table(
        doc,
        ["year", *(n for _, n in have)],
        rows,
        f"The cash flow's values, real USD, {rp.human(d.lens)}.",
        f"block 9, {rp.human(d.lens)} (D)",
        cls="annex tiny",
        num_cols=tuple(range(1, len(have) + 1)),
    )


def annex_8(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    lines = (d.br("block8") or {}).get("capex_lines") or []
    if not lines:
        return said("The run stores no bill of quantities for this site.")
    rows = [
        (
            rp.human(ln.get("group")),
            rp.human(ln.get("line")),
            f"{rp.human(ln.get('quantity'))} {ln.get('unit') or ''}".strip(),
            rp.usd(rp.num(ln, "amount_usd")),
        )
        for ln in lines
    ]
    return rp.Doc.table(
        doc,
        ["group", "item", "quantity", "cost"],
        rows,
        "The capital cost's lines, as block 8 priced them.",
        "block 8, cost catalogue (D)",
        cls="annex tiny",
        num_cols=(3,),
    )


def annex_9(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    sens = (d.br("block9") or {}).get("sensitivities") or {}
    rows = []
    for name, case in sens.items():
        f = (case or {}).get("figures") or {}
        if f.get("base"):
            continue
        rows.append(
            (
                rp.short(str((case or {}).get("basis") or rp.human(name)), 110),
                rp.usd(rp.num(f, "capital_gap_per_connection_usd")),
                rp.tariff(rp.num(f, "cost_reflective_usd_kwh")),
            )
        )
    if not rows:
        # parked: drawn only where the run stores its cases
        return said(
            "The stress cases come in a later version of the tool for this run: they need "
            "the Business model step to store each case, one change at a time, for this lens."
        )
    return rp.Doc.table(
        doc,
        ["case", "capital gap per connection", "tariff that covers cost"],
        rows,
        "Each stress case the run stores, one change at a time from the base.",
        f"block 9, {rp.human(d.lens)} (D)",
        cls="annex",
        num_cols=(1, 2),
    )


def annex_10(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    tags: dict[str, int] = {}
    for r in d.assumptions:
        t = rp.TAG_LETTER.get(str(r.get("tag")), str(r.get("tag") or "")) or "untagged"
        tags[t] = tags.get(t, 0) + 1
    words = {"M": "measured", "P": "proxy", "D": "assumed", "U": "set by you", "R": "reference"}
    rows = [(words.get(k, k), str(v)) for k, v in sorted(tags.items(), key=lambda kv: -kv[1])]
    out = ""
    if rows:
        out += rp.Doc.table(
            doc,
            ["the inputs that are", "count"],
            rows,
            "Where the run's inputs stand: measured, a proxy, assumed, set by you or a reference.",
            "the run's assumptions",
            cls="annex",
            num_cols=(1,),
        )
    out += said(
        "What to check before committing funds, and in what order, is the field plan's list."
    )
    # what the reader meets that comes later, said plainly in one place
    out += "<h3>What comes in a later version of the tool</h3><ul>" + "".join(
        f"<li>{rp.esc(x)}</li>" for x in LATER
    )
    return out + "</ul>"


def annex_12(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    years = rp.annual_energy(d)
    if not years:
        return said("The run stores no year-by-year demand for this site.")
    return rp.Doc.table(
        doc,
        ["year", "energy served, kWh"],
        [(str(y), rp.n0(kwh)) for y, kwh in years],
        "The demand served each year, as the run stored it.",
        "blocks 3 and 6 (P)",
        cls="annex",
        num_cols=(1,),
    )


def annex_13(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    h = rp.headline(d)
    b5 = d.read("block5") or {}
    res = b5.get("resource") or {}
    # the tariff at the point the summary reads, gated as it gates it (an engine's swap)
    where, at_tariff, _, _ = rp.lead_point(h)
    rows = [
        ("Solar yield, kWh a year per kWp", rp.n0(rp.num(res, "annual_kwh_per_kwp"))),
        ("Solar", rp.n0(h["pv_kwp"], "kWp")),
        ("Battery, usable", rp.n0(h["battery_kwh"], "kWh")),
        ("Generator", rp.n0(h["genset_kw"], "kW")),
        (
            f"Tariff, {where}" if where else "Tariff",
            rp.tariff(at_tariff) if where else "not reached in this run",
        ),
        ("Tariff that covers every cost", rp.tariff(h["cost_reflective"])),
        ("Generation cost (supply only)", rp.tariff(h["lcoe_gen"])),
    ]
    return rp.Doc.table(
        doc,
        ["", "value"],
        rows,
        "The solar and tariff values behind the main figures.",
        "blocks 5, 6 and 9 and the affordability loop (P)",
        cls="annex",
        num_cols=(1,),
    )


def annex_14(doc: Doc, d: RunData) -> str:
    from gisele.api import report as rp

    b5 = d.read("block5") or {}
    rows = []
    for name in ("hydro", "wind", "biomass"):
        r = b5.get(name) or {}
        note = r.get("reason") or r.get("note") or r.get("status")
        if note:
            rows.append((name.title(), rp.short(str(note), 160)))
    if not rows:
        return said("The run stores no screen for hydro, wind or biomass at this site.")
    return rp.Doc.table(
        doc,
        ["resource", "what the screen found"],
        rows,
        "The resources the design did not select, as block 5 screened them.",
        "block 5 (P)",
        cls="annex",
    )


# ---------------------------------------------------------------- v7's other pages
# v7 draws pages the report had no counterpart for: drawn here where the run stores what
# they need, inside the section v7 places them by; what it does not store, said once.

COMPONENTS = (
    ("pv_kwp", "Solar array", "generation"),
    ("wind_kw", "Wind turbines", "generation"),
    ("hydro_kw", "Hydro turbine", "generation"),
    ("biogas_kw", "Biogas generator", "generation"),
    ("genset_kw", "Diesel generator", "back-up generation"),
    ("battery_inverter_kw", "Battery inverter", "conversion"),
    ("battery_kwh_usable", "Battery, usable", "storage"),
)


def system_at_a_glance(doc: Doc, d: RunData) -> str:
    """v7's "The electrical system at a glance": each component the design sized, its rating
    and its role, as block 6 stores them; the drawn single-line diagram comes later."""
    from gisele.api import report as rp

    sizes = (d.br("block6") or {}).get("sizes") or {}
    rows = []
    for key, name, role in COMPONENTS:
        v = sizes.get(key) or {}
        value = v.get("value") if isinstance(v, Mapping) else None
        if isinstance(value, int | float) and value > 0:
            rows.append((name, role, rp.n0(value, str(v.get("unit") or ""))))
    if not rows:
        return ""
    return (
        "<h3>The electrical system at a glance</h3>"
        + rp.Doc.table(
            doc,
            ["component", "role", "rating"],
            rows,
            "Generation, conversion and storage, as the design sized them.",
            "block 6 (D)",
            num_cols=(2,),
        )
        + said(
            "The drawn single-line diagram, with its isolation and metering, comes in a later "
            "version of the tool."
        )
    )


def confidence(doc: Doc, d: RunData) -> str:
    """v7's "How much confidence belongs in the verdict?": the spread of the headline figures
    over the run's draws and the inputs that move them most, as block 9 stores them."""
    from gisele.api import report as rp

    if rp.no_network(d):
        return ""
    b9 = d.br("block9") or {}
    dist = b9.get("distributions") or {}
    named = (
        ("capital_gap_per_connection_usd", "Capital gap per connection", rp.usd),
        ("npv_lens_usd", f"Net present value, {rp.human(d.lens)}", rp.usd),
        ("operating_subsidy_usd_kwh", "Operating subsidy per kWh", rp.tariff),
    )
    spread = [
        (label, show(v.get("p10")), show(v.get("p50")), show(v.get("p90")))
        for key, label, show in named
        if isinstance(v := dist.get(key), Mapping)
    ]
    swings = [
        (
            rp.human(t.get("parameter")),
            str(t.get("range") or ""),
            rp.usd(rp.num(t, "npv_low_usd")),
            rp.usd(rp.num(t, "npv_high_usd")),
        )
        for t in b9.get("tornado") or []
    ]
    if not spread and not swings:
        return ""
    out = "<h3>How much confidence belongs in the verdict?</h3>"
    if spread:
        out += rp.Doc.table(
            doc,
            ["", "P10", "P50", "P90"],
            spread,
            "The headline's spread over the run's draws.",
            f"block 9, {rp.human(d.lens)} (D)",
            num_cols=(1, 2, 3),
        )
    if swings:
        out += rp.Doc.table(
            doc,
            ["input", "range tried", "net present value, low", "high"],
            swings,
            "The inputs that move the net present value most, one at a time.",
            f"block 9, {rp.human(d.lens)} (D)",
            num_cols=(2, 3),
        )
    return out


def access_and_climate(doc: Doc, d: RunData) -> str:
    """v7's "Access, climate and SDG 7": the access the country and province start from, as
    block 1 reads it, and the diesel the design displaces, as block 6 stores it. An outcome
    measured on the ground needs its own baseline, the field plan's."""
    from gisele.api import report as rp

    rows = []
    for i in (d.read("block1") or {}).get("indicators") or []:
        key = str(i.get("key") or "")
        v = i.get("value") or {}
        if (
            key.endswith("sdg_7_1_1")
            and key.split(".")[0] in ("country", "province")
            and isinstance(v.get("value"), int | float)
        ):
            rows.append((str(i.get("label") or key), f"{v['value']:.1f}%"))
    em = (d.br("block6") or {}).get("emissions") or {}
    for key, label in (
        ("diesel_only_baseline_t_co2_per_year", "CO2 a year if diesel alone served the demand"),
        ("diesel_t_co2_per_year", "CO2 a year from this design's diesel"),
        ("avoided_t_co2_per_year", "CO2 a year avoided"),
    ):
        v = em.get(key) or {}
        if isinstance(v.get("value"), int | float):
            rows.append((label, f"{v['value']:,.1f} t"))
    if not rows:
        return ""
    return (
        "<h3>Access, climate and SDG 7</h3>"
        + rp.Doc.table(
            doc,
            ["", "value"],
            rows,
            "The access the design starts from, and the diesel it displaces.",
            "block 1, the country table; block 6 (P)",
            num_cols=(1,),
        )
        + said(
            "These are design results and the starting point, not a measured outcome: each "
            "outcome needs its own baseline and check on the ground, which the field plan sets."
        )
    )


# today's annex content in v8's annex pages: each drawing, by the v8 page it lands on. A drawing
# with nothing stored for the run gives nothing, never a placeholder
V8_PAGES: tuple[tuple[str, Callable[[Doc, RunData], str]], ...] = (
    ("access-annex", annex_1),
    ("access-annex", annex_5),
    ("network-options", annex_4),
    ("finance-annex", annex_7),
    ("network-annex", annex_8),
    ("finance-stress-annex", confidence),
    ("finance-stress-annex", annex_9),
    ("limits", annex_10),
    ("demand-annex", annex_12),
    ("supply-annex", annex_13),
    ("resource-annex", annex_14),
    ("place", access_and_climate),
)
# a drawing that only says the run stores nothing for it stays out of v8's pages
NOTHING_STORED = (
    "The run stores no",
    "The stress cases come in a later version",
)


def v8_annexes(doc: Doc, d: RunData) -> dict[str, list[str]]:
    """Today's annex content by v8 page; a drawing never fails the report."""
    from gisele.api import report as rp

    out: dict[str, list[str]] = {}
    for key, draw in V8_PAGES:
        try:
            html = draw(doc, d)
        except Exception as exc:
            rp.hole(f"annex {draw.__name__}", exc)
            html = rp.missing(f"{draw.__name__.replace('_', ' ')} ({type(exc).__name__})")
        text = re.sub(r"<[^>]+>", "", html).strip()
        if html and not text.startswith(NOTHING_STORED):
            out.setdefault(key, []).append(html)
    return out


__all__ = ["V8_PAGES", "choices", "v8_annexes"]
