"""Grid extension against the mini-grid against solar home systems.

Three options on the same connected set and the same twenty-year demand:

1. Grid extension: an MV line from the grid connection point (block 1: the nearest
   OSM-mapped MV line up to block 1's ceiling, 33 kV by default, or substation) to the
   power house, routed along the roads and attaching anywhere on the line (the grid
   route step, `block9.route`; the straight line times a detour factor where no route
   was found, placeholder) with the catalogue's terrain multiplier; a step-down
   transformer sized to the peak; the LV network and the connections, the same as the
   mini-grid's and carried at the same cost; energy at the utility's cost of supply plus
   the line's losses; reliability, the outage hours valued at the cost of lost load
   block 6 uses; the line's O&M.
2. The mini-grid, from blocks 6, 7 and 8 as designed.
3. Solar home systems for the households, at the service level they take.

All three on net present cost per connection at the lens's rates: the social rate
for all under the public lens; under the investor lens the WACC for the mini-grid and
the utility's rate for the grid. The breakeven distance

    d* = (NPC mini-grid - NPC grid without the MV line) / (MV cost per km with O&M)

comes out in km of priced route (road km plus the off-road multiplier times the km
across country) and, through the headline route's own ratio, in km of straight line
from the site's edge, with its band from the catalogue's low and high rows and block
8's capex band. The comparison carries several distances
and says which one each number uses: the connection point today for a design today,
the one mapped by the as-of year for a back-cast, gridfinder's predicted line as a
named sensitivity, any published distance as a named sensitivity, and a mapped HV
corridor nearer than the connection point, priced with a new HV/MV substation.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from string import Formatter
from typing import Any

import numpy as np

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import shs

PREDICTED_FLAG_TEXT = (
    "Predicted grid (gridfinder, an estimate) is {gridfinder} away, against {mapped} on the "
    "mapped line; the reading against it is {reading}."
)
COUNTRY_NOTES = {
    "MOZ": "In Mozambique the mapped layers miss most of EDM's 33 kV network, and EDM lines "
    "have been confirmed near several towns where gridfinder draws one, so check on the "
    "ground before relying on the headline distance."
}
LIT_TEXT = "The settlement shows night lights (VIIRS {year}): it may already be electrified."


def layer_reading(km: float | None, band: Sequence[float] | None) -> str | None:
    """Read each layer's priced route under the close-call rule."""
    if km is None or band is None:
        return None
    if km > band[1]:
        return "mini-grid"
    if km < band[0]:
        return "grid"
    return "too close to call"


def _flag_text(template: str, parameter: str, **values: Any) -> str:
    try:
        for _, name, _, _ in Formatter().parse(template):
            if name is not None and name not in values:
                raise ValueError(f"unknown placeholder {name}")
        return template.format(**values)
    except (ValueError, KeyError, IndexError, AttributeError) as exc:
        raise ValueError(f"{parameter}: {exc}") from exc


@dataclass(frozen=True)
class Distance:
    key: str  # current, as_of, gridfinder, named, hv_corridor
    label: str
    km: float | None  # straight line from the site's edge
    source: str
    kind: str  # connection point, predicted, published, hv corridor
    # the route along the roads from the power house (the grid route step), if found
    route_km: float | None = None
    priced_km: float | None = None  # road km plus the off-road multiplier times the rest
    road_share: float | None = None
    route_status: str | None = None  # routed, straight (no road helps)


@dataclass
class GridInputs:
    distances: Sequence[Distance]
    headline: str  # the distance the comparison's headline uses (current or as_of)
    uncertain: str | None  # block 1's "grid location uncertain" state
    uncertain_evidence: Sequence[str] = ()
    peak_kw: float = 0.0  # the design year's
    kwh_by_year: np.ndarray = field(default_factory=lambda: np.zeros(0))  # years 1..H
    network_capex_usd: float = 0.0  # LV network and connections, block 8
    households_year5: float = 0.0
    connections_year5: float = 0.0
    service_kwh_month: float = 0.0  # the P50 household's service level
    service_w: float = 0.0
    voll_usd_kwh: float = 1.0  # block 6's cost of lost load
    minigrid_unserved_share: float = 0.0  # block 6's
    mv_row: str = "grid_mv_line_33kv"
    # the band carries the row's transfer risk alone, terrain at its central, and terrain runs as
    # its own sensitivity; off, today's band of the two bands' product (the legacy v5 catalogue)
    terrain_separate: bool = False
    detour_factor: float = 1.3  # route over straight line where no route was found
    utility_rate_real: float = 0.08  # the investor lens's rate for the grid, placeholder
    power_factor: float = 0.9
    loading: float = 0.8
    predicted_flag_text: str = PREDICTED_FLAG_TEXT
    predicted_flag_country_note: str = ""
    predicted_flag_lit_text: str = LIT_TEXT
    settlement_lit_year: int | None = None
    site_note: str = ""


def _pv_factor(rate: float, years: int) -> float:
    t = np.arange(1, years + 1, dtype=np.float64)
    return float(np.sum(1.0 / (1.0 + rate) ** t))


def compare(g: GridInputs, s: Any, inp: Any) -> dict[str, Any]:
    """The three options, d* and the chart (s is block 9's setup, inp its inputs)."""
    # Validate even when no flag or lights sentence will be shown.
    _flag_text(
        g.predicted_flag_text,
        "grid_predicted_flag_text",
        gridfinder="no line",
        mapped="no line",
        reading="not assessed",
    )
    lit_text = _flag_text(
        g.predicted_flag_lit_text, "grid_predicted_flag_lit_text", year=g.settlement_lit_year
    )
    cat: Mapping[str, float] = inp.catalogue
    bands: Mapping[str, tuple[float, float, float]] = inp.catalogue_bands
    h = inp.demand.years
    lens = inp.lens
    social = lens in ("planner", "public")
    r_mg = s.case.finance.social_rate_real if social else s.case.finance.wacc_real
    same = bool(s.p["grid_comparison_same_basis"])
    r_grid = s.case.finance.social_rate_real if social else g.utility_rate_real
    if same:
        r_grid = r_mg
    af_grid = _pv_factor(r_grid, h)
    conn = max(g.connections_year5, 1.0)

    def row(rid: str, default: float) -> float:
        return float(cat.get(rid, default))

    def band(rid: str, default: float) -> tuple[float, float, float]:
        b = bands.get(rid)
        return b if b is not None else (default, default, default)

    # the mini-grid: blocks 6 to 8 as designed
    c = s.case.costs
    mg_npc = cf.npv(c.capex + c.opex + c.replacement, r_mg)
    kwh = np.asarray(g.kwh_by_year, dtype=np.float64)
    lost_mg = 0.0
    if same:  # the energy the mini-grid does not serve, at the cost of lost load, as the grid's
        share = min(max(g.minigrid_unserved_share, 0.0), 0.99)
        lost = kwh[:h] * share / (1.0 - share) * g.voll_usd_kwh
        lost_mg = float(np.sum(lost / (1.0 + r_mg) ** np.arange(1, min(h, len(kwh)) + 1)))
        mg_npc += lost_mg
    capex_band = inp.capex_band
    k_lo = capex_band[0] / capex_band[1] if capex_band and capex_band[1] else 0.9
    k_hi = capex_band[2] / capex_band[1] if capex_band and capex_band[1] else 1.15
    capex_pv = cf.npv(c.capex, r_mg)
    mg_band = (mg_npc - (1 - k_lo) * capex_pv, mg_npc, mg_npc + (k_hi - 1) * capex_pv)

    # the grid without its MV line
    kwh_pv = float(np.sum(kwh[:h] / (1.0 + r_grid) ** np.arange(1, min(h, len(kwh)) + 1)))
    cos = row("grid_cost_of_supply", 0.10)
    losses = row("grid_td_losses", 15.0) / 100.0
    energy = kwh_pv * cos * (1.0 + losses)
    outage_h = row("grid_outage_hours", 500.0)
    mean_kw = float(kwh.mean()) / 8760.0 if len(kwh) else 0.0
    reliability = outage_h * mean_kw * g.voll_usd_kwh * af_grid
    kva = g.peak_kw / g.power_factor / g.loading if g.peak_kw > 0 else 0.0
    transformer = kva * row("grid_transformer", 70.0)
    network = g.network_capex_usd
    without = network + transformer + energy + reliability
    # the MV line per km of route: the line row with the terrain multiplier, O&M in PV
    terrain_c = row("grid_terrain_multiplier", 1.2)  # a user's edit lands here
    t_low, _, t_high = band("grid_terrain_multiplier", terrain_c)
    per_km = row(g.mv_row, 15000.0) * terrain_c
    om = row("grid_line_om", 2.0) / 100.0
    per_km_pv = per_km * (1.0 + om * af_grid)
    # km of straight line into km of priced route: the headline route's own ratio, the detour factor
    # where it has none a headline at 0.0 km (a mapped line crosses the site) is a headline: the
    # table prices it as the verdict does; the route's ratio needs a km above 0
    lead = next((d for d in g.distances if d.key == g.headline and d.km is not None), None)
    if lead is not None and lead.priced_km is not None and lead.km is not None and lead.km > 0:
        ratio = float(lead.priced_km) / float(lead.km)
        ratio_basis = "the headline route's priced km over its straight km from the site edge"
    else:
        ratio = g.detour_factor
        ratio_basis = "the detour factor (no route along the roads for the headline distance)"
    per_km_straight = per_km_pv * ratio

    def priced(d: Distance) -> float:
        """The km the MV line is priced on: the route's, or the straight line's times the
        detour factor."""
        if d.priced_km is not None:
            return float(d.priced_km)
        return float(d.km or 0.0) * g.detour_factor

    def by(d: Distance) -> str:
        if d.priced_km is not None:
            return "route along the roads"
        return f"straight line x {g.detour_factor:g} (detour factor, no route)"

    def grid_npc(km: float) -> float:
        return without + per_km_straight * km

    def grid_npc_route(km: float) -> float:
        return without + per_km_pv * km

    d_star = (mg_npc - without) / per_km_straight if per_km_straight > 0 else None
    # the band: the MV row's low and high, the mini-grid's capex band
    mid_row = row(g.mv_row, 15000.0)
    lo_row, _, hi_row = band(g.mv_row, per_km / terrain_c)

    def priced_per_km(x: float) -> float:  # a per-km price with O&M, per straight km
        return x * (1.0 + om * af_grid) * ratio

    t_lo, t_hi = (terrain_c, terrain_c) if g.terrain_separate else (t_low, t_high)
    per_lo = priced_per_km(lo_row * t_lo)
    per_hi = priced_per_km(hi_row * t_hi)
    d_lo = (mg_band[0] - without) / per_hi if per_hi > 0 else None  # grid favoured least
    d_hi = (mg_band[2] - without) / per_lo if per_lo > 0 else None

    # Compute route figures directly, leaving the existing straight figures and chart alone.
    d_route = (mg_npc - without) / per_km_pv if per_km_pv > 0 else None
    route_lo = lo_row * t_lo * (1.0 + om * af_grid)
    route_hi = hi_row * t_hi * (1.0 + om * af_grid)
    route_band = (
        [(mg_band[0] - without) / route_hi, (mg_band[2] - without) / route_lo]
        if route_hi > 0 and route_lo > 0
        else None
    )

    def at(per: float, mg: float) -> float | None:
        return None if per <= 0 else round((mg - without) / per, 3)

    terrain_out: dict[str, Any] | None = None
    stress_out: dict[str, Any] | None = None
    if g.terrain_separate:
        # terrain alone, the row at its central and the mini-grid at its central
        terrain_out = {
            "terrain": [t_low, t_high],
            "breakeven_km": [at(priced_per_km(mid_row * x), mg_npc) for x in (t_low, t_high)],
            "rule": "terrain's low and high one at a time, the MV row at its central",
        }
        # today's product of the two bands, kept as a labelled stress, not a band
        stress_out = {
            "per_km_usd": round(hi_row * t_high, 2),
            "multiple_of_central": round(hi_row * t_high / per_km, 4) if per_km > 0 else None,
            "breakeven_km": at(priced_per_km(hi_row * t_high), mg_npc),
            "label": "combined adverse stress: the MV row's high times terrain's high, the "
            "mini-grid at its central; not a band",
        }

    # solar home systems for the households at the P50 service level. A proxy: the kit whose label
    # (50, 100 or 200 Wp of PV) is nearest the service level, a load in W, two different quantities,
    # so nothing checks that the kit serves the load; the pick stays until product records carry the
    # fields an eligibility check needs
    life = row("life_shs", 5.0)
    eligibility = bool(s.p["shs_eligibility"])
    kit: float | None
    matrix = []
    if eligibility:
        levels = list(dict.fromkeys([*inp.service_levels, (g.service_w, g.service_kwh_month)]))
        matrix = shs.matrix(levels, inp.shs_product_facts)
        service = next(
            r
            for r in matrix
            if (r["service_w"], r["kwh_month"]) == (g.service_w, g.service_kwh_month)
        )
        kit_row = shs.established(service, cat)
        kit = cat[kit_row] if kit_row is not None else None
    else:
        w = g.service_w
        kit_row = {50: "shs_kit_50", 100: "shs_kit_100", 200: "shs_kit_200"}.get(
            int(min((50, 100, 200), key=lambda x: abs(x - w))) if w else 50
        )
        kit = row(kit_row or "shs_kit_50", 180.0)
    buys = list(range(0, h, max(round(life), 1)))
    shs_pv_per_hh = sum(kit / (1.0 + r_mg) ** y for y in buys) if kit is not None else None
    for service in matrix:
        established = shs.established(service, cat)
        price = cat[established] if established is not None else None
        service.update(
            kit_row=established,
            kit_usd=price,
            per_household_usd=round(sum(price / (1.0 + r_mg) ** y for y in buys), 2)
            if price is not None
            else None,
        )

    # the distances and what each gives
    rows = []
    for dist in g.distances:
        if dist.km is None:
            rows.append({**dist.__dict__, "grid_per_connection_usd": None, "grid_wins": None})
            continue
        if dist.kind == "hv corridor":
            sub = row("new_substation_hv_mv", 2_230_000.0)
            npc = grid_npc_route(priced(dist)) + sub
            rows.append(
                {
                    **dist.__dict__,
                    "priced_km": round(priced(dist), 3),
                    "priced_by": by(dist),
                    "grid_per_connection_usd": round(npc / conn, 2),
                    "grid_wins": bool(npc < mg_npc),
                    "note": f"with a new HV/MV substation, USD {sub:,.0f} (catalogue "
                    "new_substation_hv_mv, placeholder)",
                }
            )
            continue
        npc = grid_npc_route(priced(dist))
        rows.append(
            {
                **dist.__dict__,
                "priced_km": round(priced(dist), 3),
                "priced_by": by(dist),
                "grid_per_connection_usd": round(npc / conn, 2),
                "grid_wins": bool(npc < mg_npc),
            }
        )
    layers: list[dict[str, Any]] = []
    for key, name, status in (
        (g.headline, "OpenStreetMap", "observed"),
        ("gridfinder", "gridfinder", "estimate"),
    ):
        distance = next((d for d in g.distances if d.key == key and d.km is not None), None)
        distance_row = next((x for x in rows if x["key"] == key), {})
        own_ratio = priced(distance) / distance.km if distance is not None and distance.km else None
        layers.append(
            {
                "key": key,
                "layer": "mapped" if key == g.headline else "predicted",
                "name": name,
                "status": status,
                "label": f"{name} ({status})",
                **{
                    field: distance_row.get(field) if distance is not None else None
                    for field in (
                        "km",
                        "route_km",
                        "priced_km",
                        "priced_by",
                        "grid_per_connection_usd",
                        "grid_wins",
                    )
                },
                "breakeven_route_km": round(d_route, 3)
                if distance is not None and d_route is not None
                else None,
                "breakeven_band_route_km": [round(x, 3) for x in route_band]
                if distance is not None and route_band is not None
                else None,
                "breakeven_km": round(d_route / own_ratio, 3)
                if own_ratio and d_route is not None
                else None,
                "breakeven_band_km": [round(x / own_ratio, 3) for x in route_band]
                if own_ratio and route_band is not None
                else None,
                "reading": layer_reading(priced(distance), route_band)
                if distance is not None
                else None,
            }
        )
    mapped, predicted = layers
    predicted_flag = None
    if predicted["km"] is not None and (mapped["km"] is None or predicted["km"] < mapped["km"]):
        text = _flag_text(
            g.predicted_flag_text,
            "grid_predicted_flag_text",
            gridfinder=f"{predicted['km']:.1f} km",
            mapped=f"{mapped['km']:.1f} km" if mapped["km"] is not None else "no line",
            reading=predicted["reading"] or "not assessed",
        )
        predicted_flag = {
            "gridfinder_km": predicted["km"],
            "mapped_km": mapped["km"],
            "reading": predicted["reading"],
            "text": " ".join(
                part.strip()
                for part in (
                    text,
                    g.predicted_flag_country_note,
                    lit_text if g.settlement_lit_year is not None else "",
                    g.site_note,
                )
                if part.strip()
            ),
        }
    head = next((x for x in rows if x["key"] == g.headline and x["km"] is not None), None)
    top = max([x["km"] for x in rows if x["km"] is not None] + [d_star or 0.0, 10.0])
    xs = np.linspace(0.0, 1.25 * top, 26)
    chart = {
        "distance_km": [round(float(x), 3) for x in xs],
        "grid_per_connection_usd": [round(grid_npc(float(x)) / conn, 2) for x in xs],
        "grid_band_per_connection_usd": [
            [round((without + per_lo * float(x)) / conn, 2) for x in xs],
            [round((without + per_hi * float(x)) / conn, 2) for x in xs],
        ],
        "minigrid_per_connection_usd": round(mg_npc / conn, 2),
        "minigrid_band_per_connection_usd": [
            round(mg_band[0] / conn, 2),
            round(mg_band[2] / conn, 2),
        ],
        "shs_per_household_usd": round(shs_pv_per_hh, 2) if shs_pv_per_hh is not None else None,
        "markers": [
            {"key": x["key"], "label": x["label"], "km": x["km"], "kind": x["kind"]}
            for x in rows
            if x["km"] is not None
        ],
        "breakeven_km": None if d_star is None else round(d_star, 3),
    }
    if head is not None and d_star is not None:
        wins = "grid" if head["grid_wins"] else "mini-grid"
        along = (
            f" ({head['route_km']:.1f} km along the roads)"
            if head.get("route_km") is not None
            else ""
        )
        sentence = (
            f"At {head['km']:.1f} km from the {head['label']}{along}, extending the grid costs "
            f"about USD {head['grid_per_connection_usd']:,.0f} per connection against USD "
            f"{mg_npc / conn:,.0f} for the mini-grid. The grid wins inside "
            f"{max(d_star, 0.0):.1f} km."
        )
        if d_star < 0:
            sentence = (
                f"At {head['km']:.1f} km from the {head['label']}{along}, extending the grid "
                f"costs about USD {head['grid_per_connection_usd']:,.0f} per connection "
                f"against USD {mg_npc / conn:,.0f} for the mini-grid: the mini-grid costs less "
                "at any distance for this demand."
            )
    else:
        wins, sentence = None, "no mapped connection point to compare against"
    kwh_pv_mg = float(np.sum(kwh[:h] / (1.0 + r_mg) ** np.arange(1, min(h, len(kwh)) + 1)))
    head_km = priced(lead) if head is not None and lead is not None else None
    grid_head = grid_npc_route(head_km) if head_km is not None else None
    table = [
        {
            "row": "LV network and connections (block 7 and 8, the same in both)",
            "grid_usd": round(network, 2),
            "minigrid_usd": round(network, 2),
            "shs_usd": None,
        },
        {
            "row": "Supply: the MV line and transformer, or generation, storage and site",
            "grid_usd": None if head_km is None else round(transformer + per_km * head_km, 2),
            "minigrid_usd": round(float(c.capex.sum()) - network, 2),
            "shs_usd": round(kit * g.households_year5, 2) if kit is not None else None,
        },
        {
            "row": "Net present cost",
            "grid_usd": None if grid_head is None else round(grid_head, 2),
            "minigrid_usd": round(mg_npc, 2),
            "shs_usd": round(shs_pv_per_hh * g.households_year5, 2)
            if shs_pv_per_hh is not None
            else None,
        },
        {
            "row": "Per connection (households for the kits)",
            "grid_usd": None if grid_head is None else round(grid_head / conn, 2),
            "minigrid_usd": round(mg_npc / conn, 2),
            "shs_usd": round(shs_pv_per_hh, 2) if shs_pv_per_hh is not None else None,
        },
        {
            "row": "Levelised cost per kWh served",
            "grid_usd": None if grid_head is None or kwh_pv <= 0 else round(grid_head / kwh_pv, 4),
            "minigrid_usd": round(mg_npc / kwh_pv_mg, 4) if kwh_pv_mg > 0 else None,
            "shs_usd": None,
        },
        {
            "row": "Hours without supply a year",
            "grid_usd": outage_h,
            "minigrid_usd": round(g.minigrid_unserved_share * 8760.0, 1),
            "shs_usd": None,
        },
    ]
    return {
        **({"shs_eligibility": matrix} if eligibility else {}),
        "headline_distance": g.headline,
        "table": table,
        "headline_rule": "the connection point today for a design today; the one mapped by "
        "the as-of year for a back-cast; gridfinder's predicted line is an estimate read beside "
        "the headline; published distances are named sensitivities; an HV corridor is priced "
        "with a new substation",
        "layers": layers,
        "layer_rule": "each layer's priced km of route against the band in km of route: "
        "above the high end, mini-grid; below the low end, grid; inside, the ends included, "
        "too close to call",
        "predicted_flag": predicted_flag,
        "winner_at_headline": wins,
        "verdict": sentence,
        "uncertain": g.uncertain,
        "uncertain_evidence": list(g.uncertain_evidence),
        "breakeven_km": None if d_star is None else round(d_star, 3),
        "breakeven_route_km": None if d_star is None else round(d_star * ratio, 3),
        "breakeven_band_km": [
            None if d_lo is None else round(d_lo, 3),
            None if d_hi is None else round(d_hi, 3),
        ],
        # the band's rule, terrain alone and the labelled stress, on 06's sourced lines only,
        # so a legacy v5 run's output stays as it was
        **(
            {
                "breakeven_band_rule": "the MV row's low and high at terrain's central, with "
                "the mini-grid's capex band",
                "terrain_sensitivity": terrain_out,
                "combined_adverse_stress": stress_out,
            }
            if g.terrain_separate
            else {}
        ),
        "distances": rows,
        "options": {
            "grid_without_mv_line": {
                "network_and_connections_usd": round(network, 2),
                "transformer_usd": round(transformer, 2),
                "transformer_kva": round(kva, 1),
                "energy_pv_usd": round(energy, 2),
                "reliability_pv_usd": round(reliability, 2),
                "total_usd": round(without, 2),
                "rate": r_grid,
            },
            "mv_line": {
                "row": g.mv_row,
                "per_km_usd": round(per_km, 2),
                "om_share_per_year": om,
                "per_km_with_om_pv_usd": round(per_km_pv, 2),
                "priced_per_straight_km": round(ratio, 4),
                "priced_per_straight_km_basis": ratio_basis,
                "detour_factor": g.detour_factor,
                "detour_note": "the straight line's multiplier where no route along the roads "
                "was found, placeholder",
            },
            "minigrid": {
                "npc_usd": round(mg_npc, 2),
                "band_usd": [round(mg_band[0], 2), round(mg_band[2], 2)],
                "per_connection_usd": round(mg_npc / conn, 2),
                **({"reliability_pv_usd": round(lost_mg, 2)} if same else {}),
                "rate": r_mg,
            },
            "shs": {
                "kit_row": kit_row,
                "kit_usd": kit,
                "life_years": life,
                "per_household_usd": round(shs_pv_per_hh, 2) if shs_pv_per_hh is not None else None,
                **(
                    {"status": "established" if kit_row else "not established"}
                    if eligibility
                    else {}
                ),
                "note": (
                    "kit established for the exact reference service; per household"
                    if kit_row
                    else "no kit established: product facts or service tests missing"
                )
                if eligibility
                else (
                    "a kit serves the household's lights, phone and small appliances, no "
                    "mill; per household at the P50 service level. A proxy: the kit is the one "
                    "whose label in Wp of PV is nearest the service level in W of load, not one "
                    "checked to serve it"
                ),
            },
        },
        "rates": {
            "lens": lens,
            "minigrid": r_mg,
            "grid": r_grid,
            "note": "the view's own rate for both options, and the energy each does not serve at "
            "the cost of lost load"
            if same
            else "public lens: the social rate for both; investor lens: the WACC for the "
            "mini-grid, the utility's rate for the grid (placeholder)",
        },
        "chart": chart,
        "connections_year5": round(conn, 1),
    }


def portfolio_row(
    inp: Any, grid: Mapping[str, Any], gap: Mapping[str, Any], t_cr: float | None
) -> dict[str, Any]:
    """Block 13's row format: the numbers the portfolio ranks on."""
    head: dict[str, Any] = next(
        (x for x in grid.get("distances", []) if x.get("key") == grid.get("headline_distance")),
        {},
    )
    layers = grid.get("layers") or []
    mapped: Mapping[str, Any] = next(
        (x for x in layers if x.get("key") == grid.get("headline_distance")), {}
    )
    predicted: Mapping[str, Any] = next((x for x in layers if x.get("key") == "gridfinder"), {})
    return {
        **(
            {"shs_eligibility": (grid.get("options") or {}).get("shs", {}).get("status")}
            if "shs_eligibility" in grid
            else {}
        ),
        "site_id": inp.site_id,
        "grid_reading": mapped.get("reading"),
        "breakeven_band_route_km": mapped.get("breakeven_band_route_km"),
        "gridfinder_distance_km": predicted.get("km"),
        "gridfinder_priced_km": predicted.get("priced_km"),
        "gridfinder_grid_per_connection_usd": predicted.get("grid_per_connection_usd"),
        "gridfinder_breakeven_band_km": predicted.get("breakeven_band_km"),
        "gridfinder_reading": predicted.get("reading"),
        "gridfinder_closer": None
        if predicted.get("km") is None
        else (mapped.get("km") is None or predicted["km"] < mapped["km"]),
        "grid_distance_km": head.get("km"),
        "grid_distance_source": head.get("source"),
        "grid_route_km": head.get("route_km"),
        "grid_priced_km": head.get("priced_km"),
        "grid_location_uncertain": grid.get("uncertain"),
        "breakeven_km": grid.get("breakeven_km"),
        "breakeven_band_km": grid.get("breakeven_band_km"),
        "grid_per_connection_usd": head.get("grid_per_connection_usd"),
        "minigrid_per_connection_usd": (grid.get("options") or {})
        .get("minigrid", {})
        .get("per_connection_usd"),
        "shs_per_household_usd": (grid.get("options") or {})
        .get("shs", {})
        .get("per_household_usd"),
        "winner": grid.get("winner_at_headline"),
        "gap_status": gap.get("status"),
        "operating_subsidy_usd_kwh": (gap.get("operating") or {}).get("subsidy_usd_kwh"),
        "capital_gap_per_connection_usd": (gap.get("capital") or {}).get("per_connection_usd"),
        "cost_reflective_usd_kwh": None if t_cr is None else round(t_cr, 4),
    }
