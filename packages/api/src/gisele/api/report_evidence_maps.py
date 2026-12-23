"""The v7 map slots: stored geometry and stored layers where available (`report_layer_maps`),
explicit placeholders elsewhere."""

from __future__ import annotations

import html
from collections.abc import Callable
from typing import TYPE_CHECKING

from gisele.api import report_figs as figs
from gisele.api import report_layer_maps as layer_maps
from gisele.api import report_maps as maps

if TYPE_CHECKING:
    from gisele.api.report import Doc, RunData

# These are map subjects in the reference, not inferred layers or new study outputs.
MISSING = {
    "context": [
        ("landcover", "Land cover", "The run's clipped land-cover layer and legend."),
        ("people", "Population density", "The run's population cells and density legend."),
        (
            "regional-access",
            "Regional destinations",
            "Named towns, ports and airports with their stored locations and distances.",
        ),
    ],
    # v7's Annex 2, the concentration pair
    "annex-2": [
        (
            "population-concentration",
            "Where is the population concentrated?",
            "Population cells on the same spatial basis as the electricity comparison.",
        ),
        (
            "electricity-concentration",
            "Where is electricity demand concentrated?",
            "Demand cells matched to the population comparison, with their year and units.",
        ),
    ],
    "supply": [
        ("wind-map", "Wind exposure", "The run's wind raster and any confirmed observation site."),
        (
            "biomass-map",
            "Feedstock and collection areas",
            "Georeferenced feedstock quantities, collection areas and their sources.",
        ),
    ],
    "risks": [
        (
            "risk-map",
            "Where evidence and physical risk meet",
            "Tree-cover and hazard layers on the designed network, with dates and sources.",
        ),
    ],
}


# a map whose drawing failed: the report goes on without it, says so, and is not kept, so the next
# report draws it again (a map never fails the report)
FAILED = "This map could not be drawn for this report, so it is left out; the next one draws it."


def drawn_safely(key: str, draw: Callable[[], str | None]) -> tuple[str | None, bool]:
    """A slot's drawing, any failure caught and noted as a hole, so the report is sent
    without it and never kept."""
    from gisele.api import report_cache as kept

    try:
        return draw(), False
    except Exception as exc:
        kept.note_hole(f"map {key}: {type(exc).__name__}")
        return None, True


def honest(text: str) -> str:
    """A slot the run cannot draw, said in one plain sentence of why (never "not supplied")."""
    return f"<div class='missing'>{html.escape(text)}</div>"


def slots(doc: Doc, d: RunData, section: str) -> list[str]:
    from gisele.api import report as rp

    out = []

    def slot(key: str, title: str, body: str) -> None:
        out.append(
            f"<section class='report-map-section' id='{key}'><h3>{title}</h3>{body}</section>"
        )

    for key, title, _need in MISSING.get(section, []):
        # Drawn from the layers the run stores where it holds them; the placeholder stays only where
        # it holds none (`report_layer_maps`)
        if key not in layer_maps.SLOTS:
            slot(key, title, honest(layer_maps.not_drawn(d, key)))
            continue
        draw = layer_maps.SLOTS[key]
        drawn, failed = drawn_safely(key, lambda: draw(doc, d))  # noqa: B023 - called at once
        slot(
            key, title, honest(FAILED) if failed else drawn or honest(layer_maps.not_drawn(d, key))
        )

    site = d.polygon()
    if section == "community":
        facilities = [
            b for b in d.buildings() if b.get("class") == "public" and b.get("geom") is not None
        ]
        points = [(b["geom"].centroid.x, b["geom"].centroid.y, "public") for b in facilities]
        if points:
            body = doc.figure(
                figs.points_map(
                    {
                        "site": site,
                        "points": points,
                        "roads": d.roads(),
                        "water": d.water,
                        "attribution": rp.attribution("public facilities: stored community record"),
                    },
                    {"public": ("public facility", figs.C_GREEN, "s")},
                ),
                "Public facilities in the stored community record; no private homes are drawn.",
                "Community record, mapped or classified public facilities (P)",
                map_spec=maps.spec(
                    rp.points_frame(site, points),
                    [
                        *rp.base_layers(site, d.roads(), d.water),
                        maps.points(
                            "public facilities",
                            figs.C_GREEN,
                            [(x, y) for x, y, _ in points],
                            [rp.human(b.get("subtype")) for b in facilities],
                        ),
                    ],
                    rp.attribution("public facilities: stored community record"),
                ),
            )
        else:
            body = honest("No public facility is stored for this run, so this map is not drawn.")
        slot("public-geography", "Where are the services people rely on?", body)

    if section == "supply":
        b5 = d.read("block5") or {}
        reaches = (b5.get("hydro_reaches") or {}).get("reaches") or []
        points = []
        for reach in reaches:
            for key in ("intake", "powerhouse"):
                point = reach.get(key) or {}
                x, y = rp.num(point, "lon"), rp.num(point, "lat")
                if x is not None and y is not None:
                    points.append((x, y, key))
        if points:
            body = doc.figure(
                figs.points_map(
                    {
                        "site": site,
                        "points": points,
                        "water": d.water,
                        "attribution": rp.attribution("hydro: stored reach assessment"),
                    },
                    {
                        "intake": ("estimated intake", figs.C_LIGHT, "o"),
                        "powerhouse": ("estimated hydro power house", figs.C_DARK, "s"),
                    },
                ),
                "Stored candidate intake and power-house locations. "
                "These points do not trace a surveyed watercourse.",
                "Site and resource, stored river-reach assessment (P)",
                map_spec=maps.spec(
                    rp.points_frame(site, points),
                    [
                        *rp.base_layers(site, [], d.water),
                        *[
                            maps.points(
                                label,
                                color,
                                [(x, y) for x, y, k in points if k == key],
                                [label for _, _, k in points if k == key],
                            )
                            for key, label, color in (
                                ("intake", "estimated intake", figs.C_LIGHT),
                                ("powerhouse", "estimated hydro power house", figs.C_DARK),
                            )
                        ],
                    ],
                    rp.attribution("hydro: stored reach assessment"),
                ),
            )
        else:
            body = honest(
                "This run stores no candidate river reach, so there is no intake or "
                "power-house location to map."
            )
        slot("hydro-map", "Hydropower: where are the candidate locations?", body)
        ph = d.power_house()
        # The plan from what the run stores (the chosen plot, the power house and the equipment's
        # sizes); the fenced compound and the PV rows are not designed at this step, so they are
        # said, not drawn. v8 keeps the power house in its community's frame too (M11), so that map
        # comes first and the plan (M15) after it
        planned = bool(((d.read("block5") or {}).get("chosen") or {}).get("polygon"))
        if ph:
            body = doc.figure(
                figs.points_map(
                    {
                        "site": site,
                        "points": [(*ph, "powerhouse")],
                        "roads": d.roads(),
                        "water": d.water,
                        "attribution": rp.attribution("power house: stored design"),
                    },
                    {"powerhouse": ("power house", figs.C_RED, "s")},
                ),
                "The power-house location in the saved design, in its community's frame; "
                "the plan with the plot block 5 chose follows."
                if planned
                else "The power-house location in the saved design. The fenced compound's "
                "layout is not designed at this step, so it is not drawn.",
                "Saved site selection and network design (D)",
                map_spec=maps.spec(
                    figs.pad_bounds(site.bounds),
                    [
                        *rp.base_layers(site, d.roads(), d.water),
                        maps.points("power house", figs.C_RED, [ph], ["Saved design location"]),
                    ],
                    rp.attribution("power house: stored design"),
                ),
            )
            # numbered after the frame above, as it is read after it
            if planned:
                plan, failed = drawn_safely("powerhouse", lambda: layer_maps.powerhouse(doc, d))
                body += honest(FAILED) if failed else plan or ""
        else:
            body = honest("This run stores no power-house location, so this map is not drawn.")
        slot("powerhouse-map", "Powerhouse: the site plan", body)

    if section == "fieldplan":
        roads = d.roads() or list(d.district_roads)
        if roads:
            body = doc.figure(
                figs.location_map(
                    {
                        "site": site,
                        "roads": roads,
                        "water": d.water,
                        "attribution": rp.attribution(),
                    }
                ),
                "Mapped roads and water around the site. "
                "Crossings and road condition need a field check.",
                "Stored roads and water (P)",
                map_spec=maps.spec(
                    figs.pad_bounds(site.bounds),
                    rp.base_layers(site, roads, d.water),
                    rp.attribution(),
                ),
            )
        else:
            body = honest(
                "This run stores no road geometry, so this map is not drawn. Roads, crossings "
                "and service access are checked in the field."
            )
        slot("access-map", "Roads, crossings and service access", body)

    # v8's new rows for LAYERS: drawn where the run stores what they read, and left out where it
    # does not, since none was a v7 slot. the v8 pages place them by `report_layer_maps.V8`
    for key, title, row in V8_ROWS.get(section, ()):
        draw_row = layer_maps.V8[row]
        got, failed = drawn_safely(key, lambda: draw_row(doc, d))  # noqa: B023 - called at once
        if failed:
            slot(key, title, honest(FAILED))
        elif got:
            slot(key, title, got)
    return out


# each section's v8 rows, in reading order: (slot id, title, register ID)
V8_ROWS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "community": (
        ("wealth-cells", "Relative wealth around the site", "M07"),
        ("national-wealth", "Relative wealth across the country", "P01"),
        ("wealth-histograms", "Where the site sits: wealth rank histograms", "C27"),
        ("wealth-table", "Where the site sits: the reference sets", "T26"),
    ),
    "supply": (("solar-map", "Solar resource", "P04"),),
    "risks": (("trees-map", "Tree cover under the network", "P08"),),
    "fieldplan": (("sections-map", "Where the household survey samples", "P13"),),
}
