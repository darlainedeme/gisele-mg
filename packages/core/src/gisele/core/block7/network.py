"""Block 7, the distribution network.

Routing (`graph.route`) depends only on the buildings, the roads and the power house, so the runner
starts it as soon as block 5 fixes the root. The design (`run_network`) then takes the loads: each
potential customer's expected peak from blocks 3 and 4, grown to the design year, partitions the
tree into k feeders for every k in the range, sizes the conductors of each (`engine.design`, the k
are independent and the runner spreads them across processes or containers), keeps the cheapest
design that passes, prunes it to the connected buildings, and counts the bill of quantities. The MV
backbone option is designed beside it on the same tree, for a range of transformer counts, and the
cheaper passing design of the two kinds is kept, both reported. When neither passes, the result is a
structured infeasibility naming the binding constraint and the remedies tried.

The designs are kept on lifetime cost, capital plus the present value of their losses, in three
steps: the search designs every candidate on the loads alone (`search_designs`), the choice reads
its table with the run's discount rate and the value of the energy lost (`choose`), and the kept
design is given in full (`design_result`) with the lens's figures on it (`choice_fields`). The
runner caches the search apart from the lens and the kept design on which design it is, so a lens
switch re-runs the choice alone.

Routed to every potential customer, so a change of offer prunes and never lengthens, and sized for
the P50 connected set: block 3's P50 connected households in the design year, the likeliest
buildings first, with every productive user of block 4 and every public facility. The bill is the
design pruned to that set; the conductors are grown until the P90 set passes on it; the spread
prunes it to sampled connected sets. The design reaches every connection node, the ones outside the
P50 set on their feeder's starting conductor. Islanded protection is pending.

The coincidence factor is applied per feeder, by the feeder's expected customers
(the port's convention); per-node factors by customers downstream would need a
flow per line and are left for later.
"""

from __future__ import annotations

import io
import math
import pickle
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core import canonical
from gisele.core import draws as keyed
from gisele.core.block7 import checks, engine, guard, unbalance
from gisele.core.block7.bom import PoleParams, SerialDesign, pole_classes, prune, serialise
from gisele.core.block7.catalogue import (
    DROP_TARGET_BASIS,
    DROP_TARGET_M,
    MAX_DROP_BASIS,
    MAX_DROP_M,
    MV_ACSR,
    MV_SYSTEMS,
    TX_1PH_KVA,
    TX_3PH_KVA,
    Conductor,
    family,
    tx_row,
)
from gisele.core.block7.connect import LABEL as NOT_CONNECTED
from gisele.core.block7.connect import CapCosts, Exclusion, Transformers, exclusion
from gisele.core.block7.design_load import DayCase
from gisele.core.block7.graph import Route, restrict
from gisele.core.block7.mv import (
    MvDesign,
    MvJob,
    MvParams,
    _renumber,
    adjacency,
    cell_route,
    cover,
    design_mv,
    electrical,
    lv_family,
    serialise_mv,
    transformer_flow,
)
from gisele.core.block7.pricing import (
    cost_of,
    design_cost,
    mv_line_row,
    pole_unit,
    transformer_cost,
)
from gisele.core.block7.pricing import unit_cost as _unit_cost
from gisele.core.block7.pricing import unit_cost as unit_cost  # re-exported for the tests
from gisele.core.params import Param, param, resolve, values
from gisele.core.types import Band, Tag, Value

CODE_VERSION = "block7/55"
# what an output prints where the guard stopped nothing: 32's bytes, byte for byte
OUTPUT_VERSION = "block7/32"
# what an output prints where the guard stopped the design: 34's bytes, byte for byte
GUARD_OUTPUT_VERSION = "block7/34"
SPEC = "docs/methods/08-network.md"
# the LV cable per service drop: a drop is a connected building, which can hold several meters, so
# this is not per meter or per connection
PER_DROP_NOTE = "per service drop, one per connected building; a building can hold several meters"

MAQELEPO_2022 = (
    "Maqelepo, Williams and Taneja 2022, Environ. Res.: Infrastruct. Sustain. 2 045009, "
    "doi 10.1088/2634-4505/ac9711, s3.3"
)
CECCATO_2025 = "Ceccato et al. 2025, Energies 18(7) 1784, doi 10.3390/en18071784"
ESMAP_2017_KENYA = (
    "ESMAP 2017, Mini Grids in Kenya: A Case Study of a Market at a Turning Point, "
    "conference edition, p. 19"
)
ESMAP_2000_TP007 = (
    "ESMAP 2000, Mini-Grid Design Manual, Technical Paper 007 (A. R. Inversin): the 6% "
    "voltage-drop sizing rule, Ch. VII, p. 71; the worked example of three 1.0 km lines held "
    "to 6%, App. 7, pp. 233 to 234"
)
IEC_62257_9_2 = (
    "IEC TS 62257-9-2:2016, Annex B, maximum LV lengths by active power: authoritative "
    "source, not consulted (paywalled); to check against a group copy if one is available"
)
# named sensitivities: edits a run can take as a set, with their basis
SENSITIVITIES: dict[str, dict[str, Any]] = {
    "lv_reach_600m": {
        "label": "LV reach 600 m",
        "edits": {"block7.lv_max_reach_m": 600.0},
        "basis": "Kenya's grid-extension rule: the Last Mile Connectivity Programme connects "
        "the people within 600 m of a transformer (ESMAP 2017, p. 19; Maqelepo, "
        "Williams and Taneja 2022, s3.3)",
        "sources": [ESMAP_2017_KENYA, MAQELEPO_2022],
    },
    "lv_reach_none": {
        "label": "No LV reach limit",
        "edits": {"block7.lv_max_reach_m": 0.0},
        "basis": "the voltage limit and the lifetime losses alone set how far the LV runs; the "
        "cost cap keeps its own cover, so the design can reach further than the cap assumes",
        "sources": [ESMAP_2000_TP007],
    },
}
LV_REACH_SENSITIVITIES = ("lv_reach_600m", "lv_reach_none")
SENSITIVITIES["lv_drop_5pct"] = {
    "label": "LV voltage drop 5%",
    "edits": {"block7.v_min_pu": 0.95},
    "basis": "the planning voltage limit, 0.95 pu: thicker cable, lower losses and a shorter "
    "reach for the same load",
    "sources": [f"{SPEC}"],
}
SENSITIVITIES["lv_drop_country"] = {
    "label": "LV voltage drop at the country's tolerance",
    "edits": {"block7.v_min_pu": 0.90},
    "basis": "the LV network sized to Mozambique's supply tolerance itself, 10% at the "
    "customer, with no planning margin for the service drop, "
    "the source's regulation or the phases' unbalance: thinner cable, higher losses",
    "sources": ["the network page's What's next"],
}
VOLTAGE_SENSITIVITIES = ("lv_drop_5pct", "lv_drop_country")
SENSITIVITIES["horizon_high_growth"] = {
    "label": "Design horizon on the high-growth bundle",
    "edits": {"block7.horizon_bundle": "high"},
    "basis": "block 3's high demand-growth bundle in its final design year at P90, each "
    "household's peak grown at that bundle's rate (20% a year over 5 years, 2.49 "
    "times)",
    "sources": ["the growth bundles"],
}
HORIZON_SENSITIVITIES = ("horizon_high_growth",)

PARAMS: dict[str, Param] = {
    "mode": param("overhead", None, f"{SPEC}: overhead (ABC) or underground (NAYY)"),
    "k_min": param(1, "feeders", f"{SPEC}: feeder count range 1 to 8"),
    "k_max": param(8, "feeders", f"{SPEC}: feeder count range 1 to 8"),
    "max_drop_m": param(MAX_DROP_M, "m", MAX_DROP_BASIS),
    "drop_target_m": param(DROP_TARGET_M, "m", DROP_TARGET_BASIS),
    "min_drop_m": param(10.0, "m", "a building next to its pole still takes a short drop"),
    "node_spacing_m": param(10.0, "m", f"{SPEC}: roads densified every 10 m"),
    "road_weight": param(0.05, None, "routing weight per metre along roads (the ported engine)"),
    "offroad_weight": param(0.5, None, "per metre off-road (the ported engine)"),
    "pole_to_pole_weight": param(1.0, None, "per metre between two off-road poles (the port)"),
    "max_offroad_m": param(1000.0, "m", "longest off-road link considered"),
    "v_min_pu": param(
        0.94,
        "pu",
        "the LV voltage-drop limit, 6%: the mini-grid design manual's sizing rule (ESMAP 2000, "
        "Technical Paper 007, Ch. VII, p. 71), the rule the 1.0 km reach stands for. With the "
        "thermal limit it decides whether an LV run, from the power house or a transformer, is "
        "feasible, at the design-horizon load (the final design year of the run's own growth "
        "bundle at P90). Named sensitivity: lv_drop_5pct",
        Tag.DEFAULT,
        (ESMAP_2000_TP007,),
    ),
    "thermal_limit": param(0.8, "share", f"{SPEC}: thermal planning limit, 80% of rating"),
    "lv_kv": param(0.4, "kV", f"{SPEC}: LV standard 400/230 V"),
    "power_factor": param(
        0.9,
        None,
        "households' loads (lighting, phones, TVs, fridges): the ported engine's single "
        "factor, kept for them; placeholder",
    ),
    "power_factor_public": param(
        0.9, None, "public facilities' loads (lighting, computers, vaccine fridges); placeholder"
    ),
    "power_factor_productive": param(
        0.8,
        None,
        "productive users' loads, most of them motors at part load (mills, presses, pumps, "
        "compressors), the rated power factor of a small induction motor; placeholder",
    ),
    "lv_voltage_tolerance": param(
        0.10,
        "share",
        "the supply-voltage tolerance at the customer's terminals every LV feeder is checked "
        "against at the design-horizon load: the country table's where it has one (Mozambique "
        "10% for systems up to 150 kW; the regulation's article not verified), IEC 60038's 10% "
        "at the supply terminals otherwise. The design keeps its planning limit "
        "(block7.v_min_pu) where that is tighter; placeholder",
    ),
    "motor_start_multiplier": param(
        6.0,
        "x rated current",
        "a motor started direct on line draws this multiple of its rated current (locked-rotor "
        "current, 5 to 8 times for IEC 60034-12 design N motors); placeholder",
    ),
    "motor_start_pf": param(
        0.35, None, "the power factor of a motor's locked-rotor current at start; placeholder"
    ),
    "motor_efficiency": param(
        0.85,
        "share",
        "a small motor's efficiency at rated load, for its rated current; placeholder",
    ),
    "motor_min_start_pu": param(
        0.8,
        "pu",
        "the lowest voltage at a motor's terminals during its start for it to accelerate; "
        "placeholder",
    ),
    "motor_dip_limit": param(
        0.10,
        "share",
        "the largest dip a start may cause at the motor's pole, where its neighbours are "
        "connected; placeholder",
    ),
    "inverter_surge_factor": param(
        2.0,
        "x rating",
        "the battery inverter's surge over its rating for the few seconds of a start "
        "(the supply preview's inverter); placeholder",
    ),
    "soft_starter_multiplier": param(
        3.0, "x rated current", "a soft starter's starting current; placeholder"
    ),
    "vfd_multiplier": param(
        1.2, "x rated current", "a variable-speed drive's starting current; placeholder"
    ),
    "soft_starter_usd_per_kw": param(
        35.0, "USD per kW", "a soft starter for a small motor, installed; placeholder"
    ),
    "vfd_usd_per_kw": param(
        90.0, "USD per kW", "a variable-speed drive for a small motor, installed; placeholder"
    ),
    "transformer_uk": param(
        0.04,
        "share",
        "a pole transformer's short-circuit impedance, for the dip behind it (IEC 60076-5's "
        "minimum up to 630 kVA); placeholder",
    ),
    "productive_load_factor": param(
        0.7, "share", "productive loads at 70% of rated power at the peak (block 4's factor)"
    ),
    "pole_span_m": param(45.0, "m", f"{SPEC}: 45 m default span"),
    "earthing_every": param(5, "poles", "earthing every N poles, N = 5 by default"),
    "angle_deg": param(20.0, "deg", "a deflection above 20 degrees makes an angle pole"),
    "switch_every_m": param(
        1000.0, "m", "a sectionalising switch per km of feeder, placeholder rule"
    ),
    "draws": param(200, "draws", "connected sets sampled for the network's spread"),
    "compare_every_building": param(
        False,
        None,
        "also route a tree to every building, to measure what the drops save; "
        "off by default, it doubles the routing",
    ),
    "sc_grid_mva": param(
        5.36, "MVA", "grid source for the reference short-circuit ratio (the ported engine's)"
    ),
    "peak_multiplier": param(
        "ramp_10min_mean_household",
        None,
        "the default: the multiplier c(N) on a "
        "feeder's summed customer peaks before every power flow. placeholder: 1.6 at 20 meters "
        "or fewer, 1.0 at 200 or more, log-linear between. ramp_10min (the plan's choice when "
        "on), ramp_1min, ramp_15min: derived offline from RAMP groups of 1 to 500 households at "
        "one-minute resolution, the group's largest w-minute mean over its largest hourly mean "
        "(gisele.data.peak_multiplier; derived, RAMP archetypes). ramp_10min_mean_household: "
        "the same 10-minute peak over N times the per-household peak block 7 is given (each "
        "tier's peak of a 100-household series), the value the release turns on (10 Dec "
        "2026): block 7 multiplies N mean-household hourly peaks, so the factor must take that "
        "product to the group's 10-minute peak",
        Tag.DEFAULT,
        choices=(
            ("placeholder", "today's rule, 1.6 to 1.0"),
            ("ramp_10min", "RAMP groups, 10-minute peak over the group's hourly peak"),
            ("ramp_1min", "RAMP groups, 1-minute peak over the group's hourly peak"),
            ("ramp_15min", "RAMP groups, 15-minute peak over the group's hourly peak"),
            (
                "ramp_10min_mean_household",
                "RAMP groups, 10-minute peak over N mean household peaks",
            ),
        ),
    ),
    "conductor_datasheets": param(
        True,
        None,
        "On: ABC takes the manufacturer's reactance by size (Nexans Olex "
        "datasheet table 1: 0.100 to 0.087 ohm/km); after every power flow each ABC line's "
        "resistance is taken at its conductor temperature, T = 40 + 40 (I / I_rated)^2 C and "
        "R(T) = R20 [1 + 0.00403 (T - 20)] (the Olex ratings' 40 C ambient and 80 C conductor), "
        "and the flow runs once more, in the sizing (each case at its own load: the design "
        "horizon's for growth) and at each of the three loss levels; and each service drop is "
        "checked: its voltage drop at the building's own peak times the single-meter multiplier "
        "against a 2% budget (our choice), one size up where it fails, and its losses added to "
        "the network's (gisele.core.block7.drops)",
        Tag.DEFAULT,
    ),
    "economic_conductors": param(
        True,
        None,
        ""
        "On, after an LV-only design passes, conductors go up one size where the present value of "
        "the loss saving beats the extra cable, at the view's own rate, never larger than the "
        "section upstream; then the feeder count is chosen again on lifetime cost. MV+LV designs: "
        "not implemented",
        Tag.DEFAULT,
    ),
    "losses_at_flow_peak": param(
        True,
        None,
        ""
        "Block 7's three loss flows stand at the P50 coincident design peak (each customer's own "
        "peak times the peak multiplier). Off, the year's hours are read as a share of the "
        "highest hourly load, as if that hour were the flow's. On, they are read as a share of "
        "the load the flow stood at, in the year's losses, in the losses block 6 serves and in "
        "the lifetime cost the design is chosen on. The hour's mean load carries no swing inside "
        "the hour or between customers, so the losses on are a low reading",
        Tag.DEFAULT,
    ),
    "coincident_design_load": param(
        True,
        None,
        ""
        "Off, the network's design load adds every business and machine at 70% of its rated power "
        "(block7.productive_load_factor) to every household's own evening peak. On, each one "
        "enters at its own value in the hour of the year's highest load, from its daily profile "
        "in block 4; a second case, the hour of the highest productive load, must pass too, where "
        "a transformer also carries its largest machine running. The motor-start check, the "
        "service drops and the connection limits stay on rated power "
        "(gisele.core.block7.design_load)",
        Tag.DEFAULT,
    ),
    "motor_start_fixes": param(
        True,
        None,
        "Off, a motor whose start is flagged is reported with its fix and the "
        "costs do "
        "not hold it. On, every machine with a motor is checked, version 2's and the ones on their "
        "transformer's own pole too, and each flagged one takes the cheapest option that passes "
        "(gisele.core.block7.starters): a soft starter or a drive, or, for a single-phase machine, "
        "a three-phase motor, with a drive or on a three-phase connection. It is in the bill of "
        "quantities and the capital cost, at list prices (tables/motor_equipment_v1.csv), bought "
        "the year before the machine runs; a machine nothing starts is a line of the field plan",
        Tag.DEFAULT,
    ),
    "upgrades_to_the_end": param(
        True,
        None,
        "The "
        "conductor search "
        "upgrades one line at a time and gives a feeder count up after 400 upgrades. Off, that "
        "count is reported infeasible, undecided. On, it is decided: where the limits fail even "
        "with the largest conductor on every line nothing can pass; where they hold the upgrades "
        "go on to the end",
        Tag.DEFAULT,
    ),
    "transformer_flow": param(
        True,
        None,
        ""
        "On, an MV+LV design's transformers enter the flow: each a pandapower transformer between "
        "the MV voltage at its node and its cluster's LV busbar (uk 4%, the manufacturer's "
        "no-load and load losses where table 3 has them), one off-load tap (+/-2 x 2.5%) per unit "
        "chosen at "
        "P50 for the busbar nearest 1.0 pu without passing 1.05 and held for the design horizon, "
        "the "
        "step-up likewise for the MV source; each cluster's LV checked from its busbar and grown "
        "again where it fails; transformer losses from the flow. LV-only designs do not change",
        Tag.DEFAULT,
    ),
    "store_node_voltages": param(
        True,
        None,
        "On, each stored load case's power flow (the P50 set on the grown design, "
        "the design-horizon P90 set on it, the P50 set on the design before growth; on an "
        "MV+LV design each cluster's LV and the MV line) is written to design.npz: per node "
        "its feeder, distance along the route from its source, |V| in pu and angle; per line "
        "its current, loading and losses. Storage only: no number moves. Our choice",
        Tag.DEFAULT,
    ),
    "unbalance_zero_sequence_scale": param(
        1.0,
        None,
        "The unbalance check's derived "
        "zero-sequence r0 "
        "and x0 multiplied by this (0.5 and 2.0 were tried), to show how far the result rests on "
        "the placeholder. Placeholder",
        Tag.DEFAULT,
    ),
    "unbalance_check": param(
        True,
        None,
        "On, after the design is final every single-phase meter goes on a phase "
        "and pandapower's three-phase flow runs at the P50 and design-horizon cases: planned "
        "(round-robin along each feeder) and careless (20 seeded random draws) allocations; "
        "per feeder the lowest phase voltage and the voltage unbalance factor, flagged above "
        "2% (EN 50160). Report only: no conductor and no cost changes. Our choice",
        Tag.DEFAULT,
    ),
    "reuse_existing_lv": param(
        False,
        None,
        "off by default. On, a mapped LV line the design "
        "follows (block 2's infrastructure layer) is reused at no cost: its "
        "metres buy no cable, carry no pole share and dig no trench, and a pole position "
        "whose edges all run along it counts no new pole, for a brownfield site whose "
        "network is the project's own. Off, the route still prefers mapped lines as "
        "corridors (0.01 per metre), but their cable, poles and trench are bought and "
        "counted as new: a mapped LV line is often the utility's (EDM's), and a developer "
        "cannot assume it for free",
    ),
    "mv_option": param(
        "automatic",
        None,
        "automatic designs the LV-only network and an MV backbone with transformers and keeps "
        "the cheaper that passes; lv_only or mv force one",
    ),
    "mv_system": param(
        "three_phase",
        None,
        f"{SPEC}: the country's MV standard, three_phase, single_phase or swer; the country "
        f"table's when it has one ({', '.join(MV_SYSTEMS)})",
    ),
    "mv_kv": param(33.0, "kV", f"{SPEC}: MV standard, 11 or 33 kV; placeholder"),
    "swer_kv": param(19.1, "kV", "SWER phase-to-earth voltage on a 33 kV network (33 / sqrt 3)"),
    "swer_allowed": param(
        False,
        None,
        "SWER designed beside the country's system only where the country allows it; off until "
        "the country table says so",
    ),
    "mv_v_min_pu": param(
        0.95,
        "pu",
        "MV planning limit at every transformer; the transformer's off-load tap (+-5% in "
        "2.5% steps) holds its LV busbar at 1.0 pu; placeholder",
    ),
    "transformer_loading_limit": param(
        0.8,
        "share",
        "a transformer carries its cluster's coincident peak at up to 80% of its rating (the "
        "LV thermal planning limit applied to it); placeholder",
    ),
    "transformers_max": param(
        96,
        "transformers",
        "the transformer-count search: eight counts from the fewest that can pass (the largest "
        "pole-mounted rating's load, the LV reach's cover), eight more while the cheapest is at "
        "the top, at most this many (the cover's count when it needs more)",
    ),
    "lv_max_reach_m": param(
        1000.0,
        "m",
        "a design target for the longest LV run along the route from its source, a pole "
        "transformer or the power house's busbar; the cover radius the MV+LV design places "
        "its transformers on. 1.0 km: the mini-grid design manual's worked "
        "example of three 1.0 km "
        "single-phase lines held to a 6% drop (ESMAP 2000, Technical Paper 007, App. 7, pp. 233 "
        "to 234), under its sizing rule of a 6% voltage-drop budget (Ch. VII, p. 71), which "
        "block 7 checks at its own voltage limit whatever the reach; also the LV reach of the "
        "group's national model (Ceccato et al. 2025). Named sensitivities: lv_reach_600m, "
        "Kenya's grid-extension rule (ESMAP 2017, p. 19), and lv_reach_none, the voltage and "
        "the lifetime losses alone. IEC TS 62257-9-2:2016, Annex B: authoritative source, not "
        "consulted (paywalled); to check against a group copy if one is available. The "
        "reach is a design target, not a feasibility veto: whether an LV "
        "run is feasible, from the power house or a transformer, is decided by the 6% "
        "voltage-drop check and the thermal check at the design-horizon load, the final "
        "design year of the run's own growth bundle at P90. An LV run past the reach that "
        "passes both is kept, flagged with its voltage drop at that load, and competes on "
        "lifetime cost, losses included; when the kept design's LV run from the power house "
        "passes it, block 5's other plots are weighed on lifetime network cost after the "
        "verdict. 0 switches the target off",
        Tag.PROXY,
        (ESMAP_2000_TP007, CECCATO_2025, ESMAP_2017_KENYA, MAQELEPO_2022, IEC_62257_9_2),
    ),
    "horizon_bundle": param(
        "run",
        None,
        "the design-horizon load every LV run is checked at: the run's own "
        "growth bundle (central by default) in its final design year at P90, each household's "
        "peak grown at that bundle's rate, at the offer tariff; high uses block 3's high "
        "demand-growth bundle, the named sensitivity horizon_high_growth",
    ),
    "transformer_colocation_m": param(
        100.0,
        "m",
        "a transformer this close to the power house along the route is co-located with it"
        ": no MV line between them and its LV starts at the power house's "
        "busbar, so its cluster joins the power house's own LV; 0 switches it off",
    ),
    "power_house_move_min_saving": param(
        0.02,
        "share",
        "block 7 recommends moving the power house to another of block 5's plots only when "
        "the network's lifetime cost falls by more than this share of the design kept"
        "; the user applies the move from pages 5 and 8, and a batch run "
        "applies it by itself, at most once a run and never back to a plot already tried",
    ),
    "connection_cost_cap_cover_m": param(
        1000.0,
        "m",
        "the cost cap's own LV cover: the cap prices each branch on the MV+LV "
        "network of the fewest transformer sites that put every connection node within this "
        "distance along the route, whatever the design's LV reach, so the cap and the default "
        "design see the same network; 0 prices along the LV network from the power house",
        Tag.PROXY,
        (ESMAP_2000_TP007,),
    ),
    "connection_cost_cap_on": param(
        True,
        None,
        "leave out the customers whose extra network cost is above the cap (not connected: too "
        "costly to reach); by the run's operating model (block 9): on for a private developer "
        "or a community model, off for a public agency or utility (FUNAE, EDM); editable per "
        "run",
    ),
    "connection_cost_cap_mv_spur": param(
        True,
        None,
        "an MV spur that serves only one cluster counts in that cluster's marginal connection "
        "cost, split over its customers; the MV line shared by several clusters is backbone and "
        "does not",
    ),
    "connection_cost_cap_usd": param(
        1500.0,
        "USD per connection",
        "roughly AMDA's median cost per connection; the extra network cost of a customer is the "
        "LV line and poles, the service drop and a share of the transformer their branch adds, "
        "per expected connection (block7.connect)",
    ),
    "lv_feeders_per_transformer": param(
        3, "feeders", "LV feeders searched from each transformer, 1 to 3"
    ),
    "single_phase_transformers": param(
        True,
        None,
        "in a three-phase MV design, a cluster that a single-phase 5, 10 or 16 kVA pole "
        "transformer carries and that has no three-phase meter also gets that option, across "
        "two phases with a 230 V LV network; the cheaper that passes is kept (the units on "
        "catalogue rows transformer_1ph_5kva to _16kva, placeholders)",
    ),
    "mv_span_m": param(
        80.0, "m", "MV pole span, for the MV pole count shown; the line's per-km cost has them"
    ),
}


class FeederRow(BaseModel):
    feeder: int
    customers: float
    connection_nodes: int
    coincident_peak_kw: float
    length_m: float
    conductors_m: dict[str, float]
    breaker_a: float
    max_loading: float
    transformer: int | None = None  # the MV+LV design's LV cluster
    # the network checks: the lowest voltage and the drop at the design-horizon load, against the
    # country's tolerance; the losses on the grown conductors at the P50 peak and over the year; the
    # loads' combined power factor
    v_min_pu_horizon: float | None = None
    voltage_drop_horizon: float | None = None
    within_country_limit: bool | None = None
    losses_peak_kw: float | None = None
    losses_annual_kwh: float | None = None
    losses_share: float | None = None
    power_factor: float | None = None


class NetworkResult(BaseModel):
    site_id: str
    status: str  # computed, infeasible, no_customers
    message: str | None = None
    mode: str
    configuration: str
    feeders_chosen: int | None = None
    search: list[dict[str, Any]] = Field(default_factory=list)
    feeders: list[FeederRow] = Field(default_factory=list)
    lengths: dict[str, Value] = Field(default_factory=dict)
    cable_m: dict[str, Value] = Field(default_factory=dict)
    mv_cable_m: dict[str, Value] = Field(default_factory=dict)
    bill: dict[str, Value] = Field(default_factory=dict)
    electrical: dict[str, Any] = Field(default_factory=dict)
    growth: dict[str, Any] = Field(default_factory=dict)
    connected_set: dict[str, Any] = Field(default_factory=dict)
    losses: dict[str, Value] = Field(default_factory=dict)
    # how the design was chosen: on lifetime cost, and what capex alone would have chosen
    choice: dict[str, Any] = Field(default_factory=dict)
    # the LV reach at the power house: how far its feeders run and, past the reach, the three
    # answers weighed
    power_house: dict[str, Any] = Field(default_factory=dict)
    protection: dict[str, Any] = Field(default_factory=dict)
    mv_option: dict[str, Any] = Field(default_factory=dict)
    infeasibility: dict[str, Any] | None = None
    unreachable: list[dict[str, Any]] = Field(default_factory=list)
    # The routing step's count of how water divides the potential customers
    # (gisele.core.block7.split), carried on block 7's own output for the pages; None on the steps
    # before it
    river_split: dict[str, Any] | None = None
    not_placed: list[dict[str, Any]] = Field(default_factory=list)
    not_connected: list[dict[str, Any]] = Field(default_factory=list)  # the cost cap's
    spread: dict[str, Band] = Field(default_factory=dict)
    tie_candidates: list[dict[str, Any]] = Field(default_factory=list)
    routing: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    parameters: dict[str, Value] = Field(default_factory=dict)
    code_version: str = OUTPUT_VERSION
    layers: dict[str, Any] = Field(default_factory=dict, exclude=True)
    serial: Any = Field(default=None, exclude=True)
    timings: dict[str, float] = Field(default_factory=dict, exclude=True)


@dataclass
class Customers:
    """Potential customers (buildings and placed points, in the route's order), with
    their design loads when they connect."""

    ids: np.ndarray  # (B,) building or load id
    lonlat: np.ndarray  # (B, 2)
    kind: np.ndarray  # (B,) residential, public, productive
    households: np.ndarray  # (B,) households (residential), for the new entrepreneurs
    peak_kw: np.ndarray  # (B,) kW at the peak in the design year when it connects
    meters: np.ndarray  # (B,) meters when it connects (households, businesses, facilities)
    meters_3ph: np.ndarray  # (B,) of which three-phase
    three_phase: np.ndarray  # (B,) bool, a three-phase load on the building
    probability: np.ndarray  # (B,) chance it connects (households' in block 3; 1 otherwise)
    p50: np.ndarray  # (B,) bool, in the P50 connected set (the sizing case)
    p90: np.ndarray  # (B,) bool, in the P90 connected set (the check)
    # what the connection cost cap needs besides: pinned facilities and anchors, always
    # connected; each building's productive users and public facilities with their kW
    exempt: np.ndarray | None = None  # (B,) bool
    productive_users: np.ndarray | None = None  # (B,)
    productive_kw: np.ndarray | None = None  # (B,) rated kW at the load factor
    public_facilities: np.ndarray | None = None  # (B,)
    # the design-horizon load: the final year of the run's high demand-growth bundle at P90, the set
    # every LV run must carry at the 6% drop and the thermal limit, and each building's kW then when
    # it connects
    horizon: np.ndarray | None = None  # (B,) bool
    horizon_kw: np.ndarray | None = None  # (B,)
    # the power factor by class: each building's public facilities' kW, and the motors of its
    # productive users (id, building, type, motor_kw, three_phase)
    public_kw: np.ndarray | None = None  # (B,)
    motors: tuple[dict[str, Any], ...] = ()
    # the meters that are one load each, for the input guard (block7.guard): block 4's
    # productive users and the public facilities (id, building, kind, type, kw, three_phase)
    connections: tuple[dict[str, Any], ...] = ()
    # `peak_kw` and `horizon_kw` stay each building's own peak, for its drop, its connection limit
    # and the connection cost cap.
    hour_kw: np.ndarray | None = None
    hour_productive_kw: np.ndarray | None = None
    hour_horizon_kw: np.ndarray | None = None
    day_kw: np.ndarray | None = None
    day_productive_kw: np.ndarray | None = None
    run_extra_kw: np.ndarray | None = None


@dataclass(frozen=True)
class DesignJob:
    """One feeder count to design: what a worker process or container needs besides
    the route."""

    k: int
    node_load: np.ndarray
    node_cust: np.ndarray
    mode: str
    params: engine.DesignParams
    coincidence: Callable[[int], float]
    reach: np.ndarray  # connection nodes the design must reach
    grow_load: np.ndarray | None = None  # the larger set the design must carry (P90)
    grow_cust: np.ndarray | None = None
    day: DayCase | None = None  # the daytime hour's case


@dataclass
class DesignPair:
    """A feeder count's design for the P50 set and the same route grown for P90, and
    the grown design's line losses at the P50 peak (the search's lifetime cost)."""

    plain: engine.Design
    grown: engine.Design | None
    losses: dict[str, float] = field(default_factory=dict)


def design_job(route: Route, job: DesignJob | MvJob) -> DesignPair | MvDesign:
    """One job of the search: an LV feeder count or an MV transformer count."""
    if isinstance(job, MvJob):
        return design_mv(route, job)
    fam = family(job.mode)
    # the search needs neither the losses nor the reference ratio: the chosen design's
    # come from `engine.check`
    dp = replace(job.params, losses=False)
    plain = engine.design(
        route,
        job.node_load,
        job.node_cust,
        job.k,
        fam,
        job.coincidence,
        dp,
        False,
        reach_nodes=job.reach,
    )
    grown = None
    if plain.feasible and job.grow_load is not None and job.grow_cust is not None:
        grown = engine.grow_cases(
            route, plain, job.grow_load, job.grow_cust, fam, job.coincidence, dp, job.day
        )
    losses: dict[str, float] = {}
    if grown is not None and grown.feasible:
        # one flow at the P50 peak on the grown conductors, as the chosen design's
        at50 = engine.check(
            route, grown, job.node_load, job.node_cust, fam, job.coincidence, dp, peak_loss=True
        )
        losses = {"line_peak_kw": round(float(at50.get("loss_peak_kw") or 0.0), 4)}
        if dp.loss_reference:
            losses["coincident_kw"] = round(float(at50.get("coincident_load_kw") or 0.0), 4)
    return DesignPair(plain, grown, losses)


def node_loads(
    r: Route,
    cu: Customers,
    members: np.ndarray,
    new_entrepreneur_kw: float,
    peak_kw: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """kW and meters at each connection node for a connected set (at the design year's
    peaks, or `peak_kw`); block 4's new entrepreneurs (no address) spread over the set's
    households."""
    n = len(r.xy)
    ok = (r.building_node >= 0) & members
    peak = np.where(ok, cu.peak_kw if peak_kw is None else peak_kw, 0.0)
    hh = np.where(ok, cu.households, 0.0)
    if new_entrepreneur_kw > 0 and hh.sum() > 0:
        peak = peak + new_entrepreneur_kw * hh / hh.sum()
    node_load = np.zeros(n)
    node_cust = np.zeros(n)
    np.add.at(node_load, r.building_node[ok], peak[ok])
    np.add.at(node_cust, r.building_node[ok], cu.meters[ok])
    return node_load, node_cust


@dataclass
class NetworkInputs:
    site_id: str
    route: Route
    customers: Customers
    coincidence: Callable[[int], float]
    unit_costs: Mapping[str, float]  # cost id -> USD per unit (catalogue central)
    hourly_load_kw: np.ndarray | None = None  # the site's design year, for the losses
    # the year the plant is sized for and its hourly load, where that year is set before the load is
    # read (block 6's `ageing.plant_year`): the losses block 7 reports are read on it, each hour
    # against the design year's peak as block 6 reads them; the design's own on `hourly_load_kw`
    losses_load_kw: np.ndarray | None = None
    losses_year: int | None = None
    configuration: str = "off_grid"
    assumptions: Mapping[str, Any] | None = None
    to_lonlat: Callable[[np.ndarray], np.ndarray] | None = None
    seed: int = 20260924
    # the designs of the feeder and transformer counts on a route: the runner passes a
    # parallel map (processes or containers); by default they run one after the other
    mapper: Callable[[Route | list[Route], list[Any]], list[Any]] | None = None
    route_timings: dict[str, float] = field(default_factory=dict)
    not_placed: list[dict[str, Any]] = field(default_factory=list)
    new_entrepreneur_kw: float = 0.0  # block 4's new entrepreneurs at the peak, in total
    sets: dict[str, Any] = field(default_factory=dict)  # how the P50 and P90 sets were made
    # the country table's MV standard (mv_system, mv_kv, swer_allowed), under the user's
    mv_country: dict[str, Any] = field(default_factory=dict)
    # the MV line rows the catalogue prices as sourced packages: block 7 adds no conductor step on
    # them
    mv_package_rows: frozenset[str] = frozenset()
    # the connection cost cap's (`connection_cap`): the buildings left out, and their rows
    excluded: np.ndarray | None = None
    not_connected: list[dict[str, Any]] = field(default_factory=list)
    operating_model: str | None = None  # the run's (block 9), for the cap's default
    # the lifetime cost the designs are chosen on: each design's losses over the project at the
    # run's discount rate, valued at the supply preview's generation cost, on the served load by
    # year; no value: capital cost alone
    loss_value_usd_kwh: float | None = None
    loss_value_basis: str | None = None
    discount_rate: float = 0.0
    project_years: int = 20
    load_by_year: Mapping[int, np.ndarray] | None = None
    # block 5's other plots, routed when the power house's feeders run past the LV reach: each plot
    # with its route, and the routing step's record (the plots or why there are none)
    plot_routes: list[tuple[dict[str, Any], Route]] = field(default_factory=list)
    plots_record: dict[str, Any] | None = None
    # the design-horizon load: block 4's new entrepreneurs then, and what the case is (the bundle,
    # the year, the connected households)
    horizon_new_entrepreneur_kw: float = 0.0
    day_new_entrepreneur_kw: float = 0.0  # in the daytime hour
    # The listed units that fix a motor's start (gisele.data.motor_equipment), with
    # block7.motor_start_fixes on
    motor_equipment: tuple[Any, ...] = ()
    horizon_case: dict[str, Any] = field(default_factory=dict)


class ConnectResult(BaseModel):
    """The connection cost cap on the routed tree, before the supply and the design
    (block 6 serves and block 7 designs for the customers it keeps)."""

    site_id: str
    status: str  # computed, off, no_customers
    label: str = NOT_CONNECTED
    rule: str = ""
    cap_usd: Value | None = None
    not_connected: list[dict[str, Any]] = Field(default_factory=list)
    counts: dict[str, float] = Field(default_factory=dict)
    kept_share: dict[str, float] = Field(default_factory=dict)
    views: dict[str, Any] = Field(default_factory=dict)
    costs_used: dict[str, float] = Field(default_factory=dict)
    parameters: dict[str, Value] = Field(default_factory=dict)
    code_version: str = OUTPUT_VERSION


CAP_RULE = (
    "a branch of the routed network (a part hanging from the rest) is left out when its cost "
    "per expected connection is above the cap: its LV line and poles with the span that joins "
    "it, its service drops and its customers' share of their transformer and of the MV spur "
    "that serves only their cluster, over the "
    "connections expected in it (block 3's probability times the meters; productive users "
    "and public facilities always connect); from the ends inwards; on the MV+LV network the "
    "MV option would build (the transformer sites of the cap's own LV cover, 1.0 km by "
    "default whatever the design's reach, at their clusters' medians), or along "
    "the LV network from the power house when the MV option is off; "
    "pinned facilities and anchors always connect; the MV line shared by several clusters is "
    "backbone and not counted"
)


# the connection cost cap's default by the run's operating model
CAP_ON_BY_MODEL = {
    "public": False,
    "community": True,
    "private_local": True,
    "private_portfolio": True,
}


def resolved(
    assumptions: Mapping[str, Any] | None, operating_model: str | None = None
) -> dict[str, Param]:
    """Block 7's parameters with the user's edits, and the cost cap switched by the run's
    operating model where the user left it alone."""
    params_in = resolve(PARAMS, assumptions, "block7")
    if operating_model and "block7.connection_cost_cap_on" not in (assumptions or {}):
        on = CAP_ON_BY_MODEL.get(operating_model, True)
        base = PARAMS["connection_cost_cap_on"]
        params_in["connection_cost_cap_on"] = param(
            on,
            base.unit,
            f"{'on' if on else 'off'} for the run's operating model, {operating_model}"
            f"; {base.basis}",
        )
    return params_in


def _mv_country(
    p: dict[str, Any], assumptions: Mapping[str, Any] | None, country: Any
) -> list[str]:
    edited = {k.partition(".")[2] for k in (assumptions or {}) if k.startswith("block7.")}
    used = []
    for key in ("mv_system", "mv_kv", "swer_allowed", "lv_voltage_tolerance"):
        if key in (country or {}) and key not in edited:
            p[key] = country[key]
            used.append(key)
    return used


def _share(kept: float, total: float) -> float:
    return round(kept / total, 6) if total > 0 else 1.0


def connection_cap(
    site_id: str,
    r: Route,
    cu: Customers,
    unit_costs: Mapping[str, float],
    coincidence: Callable[[int], float],
    assumptions: Mapping[str, Any] | None = None,
    mv_country: Mapping[str, Any] | None = None,
    to_lonlat: Callable[[np.ndarray], np.ndarray] | None = None,
    operating_model: str | None = None,
) -> tuple[ConnectResult, np.ndarray]:
    """Block 7's connection cost cap (`connect`) with the run's parameters: the result
    and the buildings it leaves out, in the route's order."""
    params_in = resolved(assumptions, operating_model)
    p = values(params_in)
    _mv_country(p, assumptions, mv_country)
    n = len(cu.ids)
    none = np.zeros(n, dtype=bool)
    parameters = {
        k: params_in[k].as_value()
        for k in (
            "connection_cost_cap_on",
            "connection_cost_cap_usd",
            "connection_cost_cap_mv_spur",
            "connection_cost_cap_cover_m",
        )
    }
    base = ConnectResult(site_id=site_id, status="computed", rule=CAP_RULE, parameters=parameters)
    if not bool(p["connection_cost_cap_on"]):
        return base.model_copy(update={"status": "off", "rule": "switched off"}), none
    if n == 0 or not len(r.terminals):
        return base.model_copy(update={"status": "no_customers"}), none
    mode = str(p["mode"])
    overhead = mode == "overhead"
    fam = family(mode)
    route_per_m = (
        pole_unit(unit_costs) / float(p["pole_span_m"])
        if overhead
        else cost_of(unit_costs, "trenching")
    )
    mv_on = overhead and str(p["mv_option"]) != "lv_only"
    # the cap's own cover, whatever the design's reach
    reach = max(float(p["connection_cost_cap_cover_m"]), 0.0)
    system = str(p["mv_system"])
    mvp = _mv_params(p, system)
    ratings = TX_1PH_KVA if mvp.single_phase else TX_3PH_KVA
    costs = CapCosts(
        lv_per_m=_unit_cost(fam, 0, unit_costs) + route_per_m,
        drop_per_m=cost_of(unit_costs, "drop_cable"),
        drop_each=cost_of(unit_costs, "drop_fittings"),
        tx_per_kva=cost_of(unit_costs, "transformer"),
        tx_fixed=cost_of(unit_costs, "transformer_fixed"),
        tx_each={x: transformer_cost(x, unit_costs, mvp.single_phase) for x in ratings},
        # the MV line's per-km row (its poles and smallest conductor): a spur serving one
        # small cluster carries little load
        mv_per_m=cost_of(unit_costs, mv_line_row(system, float(p["mv_kv"]))) / 1000.0
        if bool(p["connection_cost_cap_mv_spur"])
        else 0.0,
    )
    tx = (
        Transformers(
            reach_m=reach,
            ratings=ratings,
            loading_limit=mvp.loading_limit,
            power_factor=float(p["power_factor"]),
            coincidence=coincidence,
        )
        if mv_on and reach > 0
        else None
    )
    exempt = np.zeros(n, dtype=bool) if cu.exempt is None else np.asarray(cu.exempt, dtype=bool)
    ex: Exclusion = exclusion(
        r,
        cu.probability,
        cu.meters.astype(np.float64),
        cu.peak_kw,
        exempt,
        float(p["connection_cost_cap_usd"]),
        costs,
        tx,
    )
    gone = ex.excluded
    lonlat = (
        to_lonlat(r.xy[r.building_node[gone]]) if to_lonlat is not None and gone.any() else None
    )
    rows = []
    for j, row in enumerate(ex.rows):
        i = row["index"]
        rows.append(
            {
                "id": str(cu.ids[i]),
                "kind": str(cu.kind[i]),
                "lon": None if lonlat is None else round(float(lonlat[j][0]), 7),
                "lat": None if lonlat is None else round(float(lonlat[j][1]), 7),
                "households": float(cu.households[i]),
                "meters": int(cu.meters[i]),
                "in_p50": bool(cu.p50[i]),
                "expected_connections": row["expected_connections"],
                "cost_per_connection_usd": row["cost_per_connection_usd"],
                "reason": NOT_CONNECTED,
            }
        )
    placed = r.building_node >= 0
    keep = placed & ~gone
    res = cu.households > 0
    hh_exp = cu.probability * cu.households
    res_kw = cu.probability * cu.peak_kw
    prod_n = cu.productive_users if cu.productive_users is not None else np.zeros(n)
    prod_kw = cu.productive_kw if cu.productive_kw is not None else np.zeros(n)
    pub_n = cu.public_facilities if cu.public_facilities is not None else np.zeros(n)
    other_kw = res_kw - prod_kw  # households and public facilities (productive always connect)
    counts = {
        "buildings": int(gone.sum()),
        "meters": int(cu.meters[gone].sum()),
        "meters_p50": int(cu.meters[gone & cu.p50].sum()),
        "households_expected": round(float(hh_exp[gone & res].sum()), 3),
        "productive_users": float(prod_n[gone].sum()),
        "public_facilities": float(pub_n[gone].sum()),
        "expected_connections": round(float((cu.probability * cu.meters)[gone].sum()), 3),
    }
    kept_share = {
        "households": _share(float(hh_exp[keep & res].sum()), float(hh_exp[placed & res].sum())),
        "productive_users": _share(float(prod_n[keep].sum()), float(prod_n[placed].sum())),
        "public_facilities": _share(float(pub_n[keep].sum()), float(pub_n[placed].sum())),
        "residential_public_load": _share(
            float(other_kw[keep].sum()), float(other_kw[placed].sum())
        ),
        "productive_load": _share(float(prod_kw[keep].sum()), float(prod_kw[placed].sum())),
    }
    return (
        base.model_copy(
            update={
                "cap_usd": params_in["connection_cost_cap_usd"].as_value(),
                "not_connected": rows,
                "counts": counts,
                "kept_share": kept_share,
                "views": ex.views,
                "costs_used": {
                    "lv_per_m": round(costs.lv_per_m, 4),
                    "drop_per_m": costs.drop_per_m,
                    "drop_each": costs.drop_each,
                    "transformer_per_kva": costs.tx_per_kva,
                    "transformer_fixed": costs.tx_fixed,
                    **{f"transformer_{k}kva": v for k, v in sorted(costs.tx_each.items())},
                    "mv_spur_per_m": round(costs.mv_per_m, 4),
                },
            }
        ),
        gone,
    )


def _v(value: float, unit: str | None, note: str | None = None, digits: int = 3) -> Value:
    return Value(value=round(float(value), digits), unit=unit, tag=Tag.DEFAULT, note=note)


def _full(value: float, unit: str | None, note: str | None = None) -> Value:
    """A value printed unrounded, for a figure another block computes with."""
    return Value(value=float(value), unit=unit, tag=Tag.DEFAULT, note=note)


def _mv_params(p: Mapping[str, Any], system: str) -> MvParams:
    return MvParams(
        system=system,
        mv_kv=float(p["mv_kv"]),
        swer_kv=float(p["swer_kv"]),
        v_min_pu=float(p["mv_v_min_pu"]),
        loading_limit=float(p["transformer_loading_limit"]),
        lv_feeders_max=int(p["lv_feeders_per_transformer"]),
        lv_reach_m=max(float(p["lv_max_reach_m"]), 0.0),
        colocation_m=max(float(p["transformer_colocation_m"]), 0.0),
        single_phase_units=bool(p["single_phase_transformers"]),
    )


def _mv_start(
    inp: NetworkInputs, r: Route, p: Mapping[str, Any], loads: Any, pf: float
) -> tuple[dict[str, Any], int]:
    """Per MV system, the fewest clusters that can pass (the largest pole-mounted
    rating's load, and the LV reach's cover when it is on) and the most the search may
    try; and the cover's count."""
    load50, _, load90, cust90 = loads
    systems = [str(p["mv_system"])]
    if bool(p["swer_allowed"]) and "swer" not in systems:
        systems.append("swer")
    reach = max(float(p["lv_max_reach_m"]), 0.0)
    n_cover = len(cover(r, reach)) if reach > 0 else 0
    eligible = max(int(np.count_nonzero(load50 > 0)), n_cover)
    kva90 = float(load90.sum()) * float(inp.coincidence(max(round(float(cust90.sum())), 1))) / pf
    out = {}
    for system in systems:
        mvp = _mv_params(p, system)
        largest = (TX_1PH_KVA if mvp.single_phase else TX_3PH_KVA)[-1] * mvp.loading_limit
        m_min = max(1, math.ceil(kva90 / largest), n_cover)
        out[system] = (mvp, m_min, max(min(int(p["transformers_max"]), eligible), m_min))
    return out, n_cover


def _mv_batch(
    inp: NetworkInputs,
    p: Mapping[str, Any],
    loads: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    dp: engine.DesignParams,
    pp_: PoleParams,
    mvp: MvParams,
    ms: range,
    node_3ph: np.ndarray | None = None,
    day: DayCase | None = None,
) -> list[MvJob]:
    load50, cust50, load90, cust90 = loads
    return [
        MvJob(
            m,
            load50,
            cust50,
            load90,
            cust90,
            str(p["mode"]),
            dp,
            mvp,
            inp.coincidence,
            dict(inp.unit_costs),
            pp_,
            node_3ph,
            frozenset(inp.mv_package_rows),
            day,
        )
        for m in ms
    ]


def node_three_phase(r: Route, cu: Customers) -> np.ndarray:
    """Three-phase meters at each connection node: a cluster with one keeps a
    three-phase transformer."""
    out = np.zeros(len(r.xy))
    ok = r.building_node >= 0
    np.add.at(out, r.building_node[ok], np.asarray(cu.meters_3ph)[ok])
    return out


LIFETIME_RULE = (
    "each design's capital cost plus the present value of its losses over the project at the "
    "run's discount rate, valued at the supply preview's generation cost: the no-load losses "
    "every hour, the load losses (lines and the transformers' windings) at the P50 peak from "
    "one power flow on the grown conductors, taken with the square of each hour's served load "
    "over its design-year peak; it chooses the LV-only feeder count, the MV+LV transformer "
    "count and between the two"
)


@dataclass(frozen=True)
class Lifetime:
    """USD of present value per kW of no-load loss and per kW of load loss at the peak."""

    no_load_usd_per_kw: float = 0.0
    peak_load_usd_per_kw: float = 0.0
    record: dict[str, Any] = field(default_factory=dict)
    # the highest hourly load of the design year, kW, what `peak_load_usd_per_kw` takes as 1
    ref_kw: float = 0.0

    def scale(self, at_kw: float | None) -> float:
        """The share of a load loss found at `at_kw` that falls at the highest hourly load; 1
        without `at_kw`, the loss read as if it fell there."""
        return (self.ref_kw / at_kw) ** 2 if at_kw and self.ref_kw > 0 else 1.0

    def pv(self, no_load_kw: float, peak_load_kw: float, at_kw: float | None = None) -> float:
        load = peak_load_kw * self.peak_load_usd_per_kw
        return no_load_kw * self.no_load_usd_per_kw + load * self.scale(at_kw)


def _loss_ref(losses: Mapping[str, float]) -> dict[str, float]:
    """The load a design's loss flow stood at, for its row, when the switch kept it."""
    kw = losses.get("coincident_kw")
    return {"loss_ref_kw": float(kw)} if kw else {}


def lifetime(inp: NetworkInputs) -> Lifetime:
    """The present value of one kW of each kind of loss, from the served load by year
    (each hour's load over the design year's peak, squared, for the load losses), the
    run's discount rate and the project's years; zero without a value for the energy."""
    return lifetime_of(
        inp.loss_value_usd_kwh,
        inp.loss_value_basis,
        inp.hourly_load_kw,
        inp.load_by_year,
        inp.discount_rate,
        inp.project_years,
    )


def lifetime_of(
    value: float | None,
    basis: str | None,
    hourly: np.ndarray | None,
    load_by_year: Mapping[int, np.ndarray] | None,
    discount_rate: float,
    project_years: int,
) -> Lifetime:
    """`lifetime` from its parts, which is all the choice re-reads on a lens switch."""
    by_year = dict(load_by_year or {})
    if not value or hourly is None or not len(hourly) or float(np.max(hourly)) <= 0:
        why = "no value for the lost energy" if not value else "no load"
        return Lifetime(record={"basis": f"capital cost alone: {why}"})
    ref = float(np.max(hourly))
    years = sorted(by_year) or [1]
    r = float(discount_rate)
    a_no = a_ld = 0.0
    for t in range(1, int(project_years) + 1):
        y = max((x for x in years if x <= t), default=years[0])
        f = np.asarray(by_year.get(y, hourly), dtype=np.float64) / ref
        df = 1.0 / (1.0 + r) ** t
        a_no += df * len(f)
        a_ld += df * float(np.sum(f * f))
    return Lifetime(
        no_load_usd_per_kw=float(value) * a_no,
        peak_load_usd_per_kw=float(value) * a_ld,
        ref_kw=ref,
        record={
            "basis": LIFETIME_RULE,
            "loss_value_usd_kwh": round(float(value), 5),
            "loss_value_basis": basis,
            "discount_rate": round(r, 6),
            "project_years": int(project_years),
            "usd_per_kw_no_load": round(float(value) * a_no, 2),
            "usd_per_kw_peak_load_loss": round(float(value) * a_ld, 2),
        },
    )


def _mv_losses(d: MvDesign) -> tuple[float, float]:
    """(no-load kW, load-loss kW at the P50 peak) of an MV+LV design."""
    x = d.losses or {}
    peak = float(x.get("line_peak_kw", 0.0)) + float(x.get("transformer_peak_kw", 0.0))
    return float(x.get("no_load_kw", 0.0)), peak


def _mv_row(d: MvDesign) -> dict[str, Any]:
    tx = [c.rating for c in d.cells if c.rating is not None]
    return {
        "system": d.system,
        "transformers_asked": d.m,
        "transformers": len(tx),
        "feasible": d.feasible,
        "comparison_usd": d.costs.get("total") if d.feasible else None,
        "mv_route_m": d.mv_route_m if d.feasible else None,
        "constraint": d.constraint,
    }


# ------------------------------------------------------------------ the three steps
# The design search is cached apart from the discount rate, and the
# choice re-runs on a lens switch. `search_designs` designs every candidate on the
# loads alone; `choose` keeps one on lifetime cost from the search's table;
# `design_result` gives the kept design in full, keyed in the runner on which design it
# is; `choice_fields` adds what the lens changes. `run_network` is the four in a row.

SEARCH_RULE = (
    "every candidate design on the connected set's P50 loads, grown for P90: the LV-only design "
    "at each feeder count and the MV+LV design at each transformer count tried, with its "
    "capital cost and its losses at the P50 peak; neither the discount rate nor the value of "
    "the losses enters, so a lens switch finds the search in the cache"
)
REACH_RULE = (
    "the LV reach is a design target, not a feasibility veto: an LV run, "
    "from the power house or a transformer, is feasible when it passes the 6% voltage-drop "
    "check and the thermal check at the design-horizon load; one past the reach that passes "
    "is kept, flagged with its voltage drop at that load, and competes on lifetime cost. When "
    "the kept design's LV run from the power house passes the reach, block 5's other plots "
    "are weighed after the verdict (block7_plots)"
)
PLOTS_RULE = (
    "block 5's other plots are weighed only when the kept design's LV run from the power "
    "house passes the reach at the design-horizon load, and after blocks 6 to 9 and the "
    "verdict, which use the current plot: each plot that passes its land "
    "checks is routed and its LV-only network designed at the most feeders, and at every "
    "other count when that passes, in parallel across plots; the plots are ranked on the "
    "lifetime cost of their cheapest passing design, and one that saves more than the "
    "threshold's share of the kept design's lifetime cost is recommended"
)
MOVE_BY_USER = (
    "the user applies the move from pages 5 and 8: the run starts again with the plot "
    "pinned, as a drag of the power house would"
)
MOVE_IN_BATCH = (
    "a batch run has no user to apply it: the orchestrator starts the run again with the "
    "plot pinned, at most once and never back to a plot already tried"
)
MORE_FEEDERS = (
    "every feeder follows the route from the power house, so each feeder count reaches the "
    "same farthest connection node: more feeders split the load, not the distance"
)
COMPARISON_BASIS = (
    "the catalogue's central unit costs: LV cable by type and a breaker per "
    "LV feeder, LV poles with their hardware where no MV line runs, the MV line per "
    "km (its poles included) with any larger conductor, the transformers, the "
    "step-up and a recloser per MV feeder; to every potential customer"
)
COVER_RULE = (
    "the fewest sites, the power house one of them, that put every "
    "connection node within the LV reach along the route; the search starts there"
)


@dataclass
class _Setup:
    """What every step derives from block 7's inputs before designing."""

    params_in: dict[str, Param]
    p: dict[str, Any]
    from_country: list[str]
    option: str
    mv_on: bool
    base: NetworkResult
    ctx: _Ctx | None = None  # None: nobody to connect
    reach_nodes: np.ndarray | None = None
    node3: np.ndarray | None = None


def _guard(
    inp: NetworkInputs, r: Route, base: NetworkResult, p: Mapping[str, Any]
) -> NetworkResult | None:
    """The input guard (block7.guard): None where every connection is within its limit, or
    the result that stops the design, printed at this version."""
    limits = guard.resolved(inp.assumptions)
    cu = inp.customers
    found = guard.breaches(
        cu.ids,
        r.building_node >= 0,
        cu.kind,
        cu.peak_kw,
        cu.households,
        cu.productive_kw,
        cu.public_kw,
        cu.connections,
        values(limits),
        float(p["power_factor"]),
        float(p["power_factor_public"]),
        float(p["power_factor_productive"]),
    )
    if not found:
        return None
    return base.model_copy(
        update={
            "status": "infeasible",
            "message": guard.message(found),
            "infeasibility": guard.record(found, limits),
            "code_version": GUARD_OUTPUT_VERSION,
        }
    )


def _setup(inp: NetworkInputs) -> _Setup:
    params_in = resolved(inp.assumptions, inp.operating_model)
    p = values(params_in)
    from_country = _mv_country(p, inp.assumptions, inp.mv_country)
    fam = family(str(p["mode"]))
    r = inp.route
    if inp.excluded is not None and bool(np.any(inp.excluded)):
        r = restrict(r, ~np.asarray(inp.excluded, dtype=bool))
    cu = inp.customers
    overhead = str(p["mode"]) == "overhead"
    option = str(p["mv_option"])
    mv_on = overhead and option != "lv_only"
    base = NetworkResult(
        site_id=inp.site_id,
        status="computed",
        mode=str(p["mode"]),
        configuration=inp.configuration,
        parameters={k: v.as_value() for k, v in params_in.items()},
        unreachable=r.unreachable,
        not_placed=inp.not_placed,
        not_connected=inp.not_connected,
        routing={k: v for k, v in r.stats.items() if not k.endswith("_s")},
        protection=_protection(inp.configuration),
        mv_option={
            "status": "not evaluated",
            "option": option,
            "note": "switched off (block7.mv_option = lv_only)"
            if overhead
            else "the MV option is designed for overhead networks only",
        },
        tie_candidates=[],
    )
    if len(cu.ids) == 0 or not len(r.terminals):
        base = base.model_copy(update={"status": "no_customers", "message": "nobody to connect"})
        return _Setup(params_in, p, from_country, option, mv_on, base)

    node_load, node_cust = node_loads(r, cu, cu.p50, inp.new_entrepreneur_kw, peak_kw=cu.hour_kw)
    placed = r.building_node >= 0
    connected_set = {
        **inp.sets,
        "meters_p50": int(cu.meters[cu.p50 & placed].sum()),
        "buildings_p50": int((cu.p50 & placed).sum()),
        "meters_p90": int(cu.meters[cu.p90 & placed].sum()),
        "meters_all_potential": int(cu.meters[placed].sum()),
        "buildings_all_potential": int(placed.sum()),
    }
    horizon = cu.horizon is not None and cu.horizon_kw is not None
    if horizon:
        assert cu.horizon is not None
        connected_set["meters_horizon_p90"] = int(cu.meters[cu.horizon & placed].sum())
        connected_set["design_horizon"] = dict(inp.horizon_case)
    if inp.excluded is not None:
        gone = np.asarray(inp.excluded, dtype=bool)
        connected_set["not_connected"] = {
            "label": NOT_CONNECTED,
            "buildings": int(gone.sum()),
            "meters": int(cu.meters[gone].sum()),
            "meters_p50": int(cu.meters[gone & cu.p50].sum()),
            "meters_p90": int(cu.meters[gone & cu.p90].sum()),
            "expected_connections": round(float((cu.probability * cu.meters)[gone].sum()), 3),
        }
    base = base.model_copy(update={"connected_set": connected_set})
    stopped = _guard(inp, r, base, p)
    if stopped is not None:
        return _Setup(params_in, p, from_country, option, mv_on, stopped)
    placed_all = np.ones(len(cu.ids), dtype=bool)
    tan = checks.node_tan(
        r.building_node,
        cu.peak_kw if cu.hour_kw is None else cu.hour_kw,
        cu.public_kw,
        cu.productive_kw if cu.hour_productive_kw is None else cu.hour_productive_kw,
        placed_all,
        len(r.xy),
        float(p["power_factor"]),
        float(p["power_factor_public"]),
        float(p["power_factor_productive"]),
    )
    dp = engine.DesignParams(
        lv_kv=float(p["lv_kv"]),
        power_factor=float(p["power_factor"]),
        # the planning limit, or the country's supply tolerance where that is tighter
        v_min_pu=max(float(p["v_min_pu"]), 1.0 - float(p["lv_voltage_tolerance"])),
        thermal_limit=float(p["thermal_limit"]),
        sc_grid_mva=float(p["sc_grid_mva"]),
        node_tan=tan,
        datasheet=bool(p["conductor_datasheets"]),
        loss_reference=bool(p["losses_at_flow_peak"]),
        to_the_end=bool(p["upgrades_to_the_end"]),
    )
    pp_ = PoleParams(
        span_m=float(p["pole_span_m"]),
        angle_deg=float(p["angle_deg"]),
        earthing_every=int(p["earthing_every"]),
        switch_every_m=float(p["switch_every_m"]),
        reuse_existing=bool(p["reuse_existing_lv"]),
    )
    ks = list(range(int(p["k_min"]), int(p["k_max"]) + 1))
    # the load every LV run must carry at the 6% drop and the thermal limit: the design horizon's,
    # the P90 set in the design year where there is none
    if horizon:
        assert cu.horizon is not None
        load90, cust90 = node_loads(
            r,
            cu,
            cu.horizon,
            inp.horizon_new_entrepreneur_kw,
            peak_kw=cu.horizon_kw if cu.hour_horizon_kw is None else cu.hour_horizon_kw,
        )
    else:
        load90, cust90 = node_loads(r, cu, cu.p90, inp.new_entrepreneur_kw, peak_kw=cu.hour_kw)
    ctx = _Ctx(inp, p, fam, r, cu, dp, pp_, ks, node_load, node_cust, load90, cust90)
    ctx.connected_set = connected_set
    if cu.day_kw is not None:
        ctx.day = _day_case(inp, r, cu, p, cu.horizon if horizon else cu.p90)
    return _Setup(
        params_in,
        p,
        from_country,
        option,
        mv_on,
        base,
        ctx,
        np.asarray(r.terminals, dtype=np.int64),
        node_three_phase(r, cu),
    )


def _day_case(
    inp: NetworkInputs,
    r: Route,
    cu: Customers,
    p: Mapping[str, Any],
    members: np.ndarray | None,
) -> DayCase:
    """The daytime hour's load at each node for the set the design must carry."""
    assert cu.day_kw is not None
    assert members is not None
    load, cust = node_loads(r, cu, members, inp.day_new_entrepreneur_kw, peak_kw=cu.day_kw)
    extra = np.zeros(len(r.xy))
    if cu.run_extra_kw is not None:
        ok = (r.building_node >= 0) & np.asarray(members, dtype=bool)
        np.maximum.at(extra, r.building_node[ok], cu.run_extra_kw[ok])
    tan = checks.node_tan(
        r.building_node,
        cu.day_kw,
        cu.public_kw,
        cu.day_productive_kw,
        np.ones(len(cu.ids), dtype=bool),
        len(r.xy),
        float(p["power_factor"]),
        float(p["power_factor_public"]),
        float(p["power_factor_productive"]),
    )
    return DayCase(load, cust, tan, extra, float(p["power_factor_productive"]))


@dataclass
class Search:
    """Block 7's design search: every candidate design on the loads alone. `table` is plain JSON
    with its floats exact, all the choice reads; the designs stay beside it for the kept design's
    details, and each MV+LV design's summary for the page."""

    table: dict[str, Any]
    pairs: list[DesignPair] = field(default_factory=list)
    mv_designs: list[MvDesign] = field(default_factory=list)
    summaries: list[dict[str, Any] | None] = field(default_factory=list)
    timings: dict[str, Any] = field(default_factory=dict)


class SearchResult(BaseModel):
    """The search's output: the candidates, rounded as every output is."""

    site_id: str
    status: str  # computed, no_customers
    rule: str = SEARCH_RULE
    option: str
    mv_on: bool
    cover_sites: int = 0
    lv: list[dict[str, Any]] = Field(default_factory=list)
    lv_worst: dict[str, Any] | None = None
    mv: list[dict[str, Any]] = Field(default_factory=list)
    power_house: dict[str, Any] | None = None
    code_version: str = OUTPUT_VERSION


def _exact(obj: Any) -> Any:
    """Plain JSON with every float kept exact (17 significant digits round-trip)."""
    return canonical.normalise(obj, 17)


def search_designs(inp: NetworkInputs) -> Search:
    """Every candidate design (the LV-only feeder counts and the MV+LV transformer
    counts) with its capital cost and its losses at the P50 peak, on the loads alone."""
    s = _setup(inp)
    table: dict[str, Any] = {
        "site_id": inp.site_id,
        "status": s.base.status,
        "rule": SEARCH_RULE,
        "option": s.option,
        "mv_on": s.mv_on,
        "cover_sites": 0,
        "lv": [],
        "lv_worst": None,
        "mv": [],
        "code_version": s.base.code_version,
    }
    if s.ctx is None:
        return Search(_exact(table))
    ctx, p = s.ctx, s.p
    r, dp, pp_ = ctx.r, ctx.dp, ctx.pp_
    jobs: list[Any] = _lv_jobs(inp, ctx, s.reach_nodes)
    # the MV option's transformer counts: eight at a time from the fewest the largest
    # rating allows, with the LV feeder counts in the first map; eight more while the
    # cheapest that passes is at or next to the top of what was tried, or none passes
    loads = (ctx.node_load, ctx.node_cust, ctx.load90, ctx.cust90)
    starts, n_cover = _mv_start(inp, r, p, loads, dp.power_factor) if s.mv_on else ({}, 0)
    mv_jobs: list[MvJob] = []
    for mvp, m_min, m_cap in starts.values():
        mv_jobs += _mv_batch(
            inp, p, loads, dp, pp_, mvp, range(m_min, min(m_min + 7, m_cap) + 1), s.node3, ctx.day
        )

    run = _runner(inp)
    t_search = time.perf_counter()
    results = run(r, [*jobs, *mv_jobs])
    pairs: list[DesignPair] = list(results[: len(jobs)])
    mv_designs: list[MvDesign] = list(results[len(jobs) :])
    while True:
        more: list[MvJob] = []
        for system, (mvp, _m_min, m_cap) in starts.items():
            tried = [d for d in mv_designs if d.system == system]
            hi = max(d.m for d in tried)
            ok = [d for d in tried if d.feasible]
            best = min(ok, key=lambda d: (d.costs["total"], d.m), default=None)
            if hi < m_cap and (best is None or best.m >= hi - 1):
                more += _mv_batch(
                    inp,
                    p,
                    loads,
                    dp,
                    pp_,
                    mvp,
                    range(hi + 1, min(hi + 8, m_cap) + 1),
                    s.node3,
                    ctx.day,
                )
        if not more:
            break
        mv_jobs += more
        mv_designs += run(r, more)
    search_s = time.perf_counter() - t_search
    # the reach at the power house, a design target: its feeders follow the route, so every feeder
    # count runs as far; whether block 5's other plots are weighed is the kept design's to say
    # (plot_search_gate)
    reach_m = max(float(p["lv_max_reach_m"]), 0.0)
    far = _reach(r)
    within = reach_m <= 0 or far <= reach_m + 1e-6
    lv = _lv_entries(ctx, pairs, {"farthest_m": round(far, 1), "within_reach": within})
    worst = _worst(pairs, [pair for pair in pairs if pair.plain.feasible]) if pairs else None
    power_house: dict[str, Any] = {
        "rule": REACH_RULE,
        "reach_m": reach_m or None,
        "farthest_m": round(far, 1),
        "within_reach": within,
        "more_feeders": None
        if within
        else {
            "feeders": [ctx.ks[0], ctx.ks[-1]],
            "farthest_m": round(far, 1),
            "rule": MORE_FEEDERS,
        },
        "min_saving": float(p["power_house_move_min_saving"]),
    }
    mv: list[dict[str, Any]] = []
    summaries: list[dict[str, Any] | None] = []
    for md in mv_designs:
        mv.append({"row": _mv_row(md)})
        summaries.append(None)
        if md.feasible:
            no_load, peak = _mv_losses(md)
            mv[-1].update({"no_load_kw": no_load, "peak_load_loss_kw": peak, "costs": md.costs})
            mv[-1].update(_loss_ref(md.losses or {}))
            summaries[-1] = _mv_summary(ctx, md)
    table.update(
        {
            "cover_sites": n_cover,
            "lv": lv,
            "lv_worst": None if worst is None else {"k": worst.k, "constraint": worst.constraint},
            "mv": mv,
            "power_house": power_house,
        }
    )
    timings: dict[str, Any] = {"search_s": round(search_s, 3)}
    if mv_jobs:
        timings["mv_designs"] = len(mv_jobs)
        timings["mv_design_s"] = [d.seconds for d in mv_designs]
    return Search(_exact(table), pairs, mv_designs, _exact(summaries), timings)


def _runner(inp: NetworkInputs) -> Callable[[Route | list[Route], list[Any]], list[Any]]:
    """The designs of a batch on one route, or each job on its own route: the runner's
    parallel map when it passes one, one after the other otherwise."""

    def run(route: Route | list[Route], batch: list[Any]) -> list[Any]:
        if inp.mapper is not None:
            return list(inp.mapper(route, batch))
        routes = route if isinstance(route, list) else [route] * len(batch)
        return [design_job(rt, job) for rt, job in zip(routes, batch, strict=True)]

    return run


def _lv_jobs(inp: NetworkInputs, ctx: _Ctx, reach_nodes: np.ndarray | None) -> list[Any]:
    """The LV-only feeder counts to design on a route."""
    return [
        DesignJob(
            k,
            ctx.node_load,
            ctx.node_cust,
            str(ctx.p["mode"]),
            ctx.dp,
            inp.coincidence,
            reach_nodes,  # type: ignore[arg-type]
            grow_load=ctx.load90,
            grow_cust=ctx.cust90,
            day=ctx.day,
        )
        for k in ctx.ks
    ]


def _lv_entries(
    ctx: _Ctx, pairs: list[DesignPair], at_reach: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The search's row of each LV-only feeder count on a route, with how far it runs
    from its power house against the reach."""
    inp, r, cu, fam, pp_ = ctx.inp, ctx.r, ctx.cu, ctx.fam, ctx.pp_

    def cost(d: engine.Design | None) -> float | None:
        return None if d is None else round(design_cost(d, fam, inp.unit_costs), 2)

    everyone = np.ones(len(cu.ids), dtype=bool)
    lv = []
    for pair in pairs:
        d, g = pair.plain, pair.grown
        ok90 = g is not None and g.feasible
        entry: dict[str, Any] = {
            "row": {
                "k": d.k,
                "feasible": d.feasible,
                "feasible_p90": bool(ok90),
                "feeders_with_load": len(d.feeders),
                "cable_m": round(sum(d.cable_m().values()), 1),
                "cost_usd": cost(d),
                "cost_grown_usd": cost(g) if ok90 else None,
                "loss_peak_kw": pair.losses.get("line_peak_kw") if ok90 else None,
                **_loss_ref(pair.losses if ok90 else {}),
                "v_min_pu": None if np.isnan(d.v_min_pu) else round(d.v_min_pu, 5),
                "upgrades": d.iterations,
                "constraint": d.constraint,
                "constraint_p90": None if g is None else g.constraint,
                **at_reach,
            }
        }
        if d.feasible and g is not None and g.feasible:
            # the poles of the design to every potential customer, what the LV-only
            # design adds to its cable and breakers beside the MV+LV design
            poles = prune(serialise(r, g, cu.meters, cu.meters_3ph, pp_), everyone).poles
            entry["v_min_pu_grown"] = round(g.v_min_pu, 5)
            entry["lv_poles_usd"] = round(poles * pole_unit(inp.unit_costs), 2)
            entry["lv_poles_count"] = round(poles, 1)
        lv.append(entry)
    return lv


def search_plots(inp: NetworkInputs, here: Route, reach_m: float) -> dict[str, Any]:
    """Block 5's other plots, when the kept design's LV run from the power house passes the reach:
    the LV-only design at every feeder count from each plot that passes its land checks and whose
    route reaches the buildings the power house reaches, on the same connected set, in the runner's
    parallel map. `rank_plots` ranks them on lifetime cost against the design kept at the power
    house."""
    run = _runner(inp)
    given = dict(inp.plots_record or {})
    if not inp.plot_routes:
        return {
            "status": "not considered",
            "reason": str(given.get("reason") or "no route from another of block 5's plots"),
            "plots": [dict(x) for x in given.get("plots") or []],
        }
    if inp.excluded is not None and bool(np.any(inp.excluded)):
        # like with like: each plot's route below loses the buildings the connection cost
        # cap leaves out (`_setup`), so the power house's must lose them too
        here = restrict(here, ~np.asarray(inp.excluded, dtype=bool))
    plots: list[dict[str, Any]] = []
    setups: list[tuple[dict[str, Any], _Setup]] = []
    for plot, route_p in inp.plot_routes:
        ms = _setup(replace(inp, route=route_p))
        rec: dict[str, Any] = {**plot}
        if ms.ctx is None:
            rec.update(status="not considered", reason=ms.base.message or "nobody to connect")
        elif not np.array_equal(ms.ctx.r.building_node >= 0, here.building_node >= 0):
            # the same customers or no comparison: water or a road gap can cut a plot off
            rec.update(
                status="not considered",
                reason="its route does not reach the buildings the power house reaches",
            )
        else:
            far = _reach(ms.ctx.r)
            rec.update(
                status="designed",
                farthest_m=round(far, 1),
                within_reach=reach_m <= 0 or far <= reach_m + 1e-6,
            )
            setups.append((rec, ms))
        plots.append(rec)
    # each plot at the most feeders first, in one parallel map, each job with its own
    # route: more feeders split the load, so a plot whose LV network fails there fails
    # at fewer too, and only the plots that pass are designed at every other count
    jobs_of = [_lv_jobs(inp, ms.ctx, ms.reach_nodes) for _rec, ms in setups if ms.ctx]
    heads = [ms.ctx.r for _rec, ms in setups if ms.ctx]
    first = list(run(heads, [j[-1] for j in jobs_of])) if jobs_of else []
    passed = [
        i
        for i, pair in enumerate(first)
        if pair.plain.feasible and pair.grown is not None and pair.grown.feasible
    ]
    routes: list[Route] = []
    jobs: list[Any] = []
    for i in passed:
        ms = setups[i][1]
        assert ms.ctx is not None
        routes += [ms.ctx.r] * (len(jobs_of[i]) - 1)
        jobs += jobs_of[i][:-1]
    rest = list(run(routes, jobs)) if jobs else []
    at = 0
    for i, (rec, ms) in enumerate(setups):
        assert ms.ctx is not None
        pairs: list[DesignPair] = [first[i]]
        if i in passed:
            n = len(jobs_of[i]) - 1
            pairs = [*rest[at : at + n], first[i]]
            at += n
        else:
            rec["note"] = (
                f"no LV network from this plot passes at {ms.ctx.ks[-1]} feeders, the most "
                "the search designs, so fewer are not designed"
            )
        reach = {"farthest_m": rec["farthest_m"], "within_reach": rec["within_reach"]}
        rec["lv"] = _lv_entries(ms.ctx, pairs, reach)
    return {"status": "considered", "reason": None, "plots": plots}


@dataclass(frozen=True)
class Choice:
    """The designs the lifetime cost keeps, as rows of the search's table: the kind, the
    best LV-only and MV+LV designs, and the same on capital cost alone for the record."""

    kind: str | None  # lv_only, mv_lv, or None when nothing passes
    lv: int | None
    mv: int | None
    capex_kind: str | None
    lv_capex: int | None
    mv_capex: int | None
    life: Lifetime

    def design(self, table: Mapping[str, Any]) -> dict[str, Any]:
        """Which design is kept: what the kept design's details are cached on."""
        if self.kind == "lv_only" and self.lv is not None:
            return {"kind": "lv_only", "feeders": table["lv"][self.lv]["row"]["k"]}
        if self.kind == "mv_lv" and self.mv is not None:
            row = table["mv"][self.mv]["row"]
            return {
                "kind": "mv_lv",
                "system": row["system"],
                "transformers_asked": row["transformers_asked"],
            }
        return {"kind": None}


def plot_rows(plots_rec: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Block 5's other plots the plot search designed, with their LV rows."""
    return [p for p in plots_rec.get("plots") or [] if p.get("status") == "designed"]


def lv_lifetime(entry: Mapping[str, Any], life: Lifetime) -> float | None:
    """An LV-only design's lifetime cost to every potential customer: its cable and
    breakers grown for the design-horizon load, its poles, and its losses in present
    value; None when it does not pass."""
    row = entry["row"]
    if not (row["feasible"] and row["feasible_p90"]):
        return None
    capex = round(float(row["cost_grown_usd"] or 0.0) + float(entry["lv_poles_usd"]), 2)
    return capex + round(life.pv(0.0, float(row["loss_peak_kw"] or 0.0), row.get("loss_ref_kw")), 2)


def choose(table: Mapping[str, Any], life: Lifetime) -> Choice:
    """The choice on lifetime cost: each design's capital cost plus the present value of its losses,
    for the LV-only feeder count, the MV+LV transformer count and between the two. It reads the
    search's table alone."""
    lv, mv = table["lv"], table["mv"]

    def lv_capex_usd(i: int) -> float:
        return float(lv[i]["row"]["cost_grown_usd"] or 0.0)

    def lv_pv(i: int) -> float:
        row = lv[i]["row"]
        return life.pv(0.0, float(row["loss_peak_kw"] or 0.0), row.get("loss_ref_kw"))

    def mv_total(i: int) -> float:
        return float(mv[i]["costs"]["total"])

    def mv_pv(i: int) -> float:
        e = mv[i]
        return life.pv(float(e["no_load_kw"]), float(e["peak_load_loss_kw"]), e.get("loss_ref_kw"))

    def mv_tie(i: int) -> tuple[int, str]:
        return int(mv[i]["row"]["transformers_asked"]), str(mv[i]["row"]["system"])

    passing = [i for i, e in enumerate(lv) if e["row"]["feasible"] and e["row"]["feasible_p90"]]
    ok = [i for i, e in enumerate(mv) if e["row"]["feasible"]]
    lv_choice = min(
        passing, key=lambda i: (lv_capex_usd(i) + lv_pv(i), lv[i]["row"]["k"]), default=None
    )
    lv_capex = min(passing, key=lambda i: (lv_capex_usd(i), lv[i]["row"]["k"]), default=None)
    mv_choice = min(ok, key=lambda i: (mv_total(i) + mv_pv(i), *mv_tie(i)), default=None)
    mv_capex = min(ok, key=lambda i: (mv_total(i), *mv_tie(i)), default=None)
    kinds: list[tuple[str, float]] = []
    capex_kinds: list[tuple[str, float]] = []
    if lv_choice is not None and lv_capex is not None and table["option"] != "mv":
        poles = float(lv[lv_choice]["lv_poles_usd"])
        total = round(lv_capex_usd(lv_choice) + poles, 2)
        kinds.append(("lv_only", total + round(lv_pv(lv_choice), 2)))
        # the same route and so the same poles whatever the feeder count
        capex_kinds.append(("lv_only", lv_capex_usd(lv_capex) + poles))
    if mv_choice is not None and mv_capex is not None:
        kinds.append(("mv_lv", mv_total(mv_choice) + round(mv_pv(mv_choice), 2)))
        capex_kinds.append(("mv_lv", mv_total(mv_capex)))

    def cheapest(xs: list[tuple[str, float]]) -> str | None:
        return min(xs, key=lambda x: (x[1], x[0] != "lv_only"))[0] if xs else None

    return Choice(
        cheapest(kinds), lv_choice, mv_choice, cheapest(capex_kinds), lv_capex, mv_capex, life
    )


def design_result(inp: NetworkInputs, found: Search, choice: Choice) -> NetworkResult:
    """The kept design in full: its bill, its checks at the P50 and P90 sets, its losses,
    the spread and the map. Nothing here depends on the lens once the design is known, so
    the runner caches it on which design is kept; `choice_fields` adds the rest."""
    t0 = time.perf_counter()
    s = _setup(inp)
    if s.ctx is None:
        return s.base
    ctx, p, table = s.ctx, s.p, found.table
    search = [dict(e["row"]) for e in table["lv"]]
    mv_record: dict[str, Any] = dict(s.base.mv_option)
    if s.mv_on:
        n_cover = int(table["cover_sites"] or 0)
        mv_record = {
            "status": "computed"
            if any(e["row"]["feasible"] for e in table["mv"])
            else "infeasible",
            "option": s.option,
            "system": str(p["mv_system"]),
            "mv_kv": float(p["mv_kv"]),
            "swer_allowed": bool(p["swer_allowed"]),
            "from_country_table": s.from_country,
            "lv_reach_m": float(p["lv_max_reach_m"]) or None,
            "lv_reach_sensitivities": {k: SENSITIVITIES[k] for k in LV_REACH_SENSITIVITIES},
            "colocation_m": float(p["transformer_colocation_m"]) or None,
            "cover_sites": n_cover or None,
            "cover_rule": COVER_RULE if n_cover else None,
            "search": [dict(e["row"]) for e in table["mv"]],
        }
    timings: dict[str, Any] = {**inp.route_timings, **found.timings}
    plain_ok = [pair for pair in found.pairs if pair.plain.feasible]
    if choice.kind is None:
        return _infeasible_result(
            ctx,
            s.base,
            search,
            found.pairs,
            plain_ok,
            found.mv_designs,
            mv_record,
            timings,
        )
    if choice.kind == "mv_lv":
        assert choice.mv is not None
        d = found.mv_designs[choice.mv]
        loads = (ctx.node_load, ctx.node_cust, ctx.load90, ctx.cust90)
        mvp = _mv_params(p, d.system)
        job = _mv_batch(inp, p, loads, ctx.dp, ctx.pp_, mvp, range(d.m, d.m + 1), s.node3)[0]
        return _cap_cover(_mv_result(ctx, s.base, search, d, job, mv_record, timings, t0), p)
    assert choice.lv is not None
    pair = found.pairs[choice.lv]
    econ: dict[str, Any] = {}
    if bool(p["economic_conductors"]):
        pair, econ = _economic_choice(ctx, found, choice, table)
    assert pair.grown is not None
    serial = serialise(ctx.r, pair.grown, ctx.cu.meters, ctx.cu.meters_3ph, ctx.pp_)
    res = _lv_result(ctx, s.base, search, pair, serial, mv_record, timings, t0)
    if econ:
        res = res.model_copy(update={"growth": {**res.growth, "economic_pass": econ}})
    return _cap_cover(res, p)


ECONOMIC_RULE = (
    "after the design passes, conductors go up one size where the present value of the loss "
    "saving beats the extra cable (the segment's own loss at the P50 peak, the share one size "
    "up removes, valued at the view's present value of one kW of peak load loss); never larger "
    "than the section upstream; the flow run again every 10 upgrades and at the end; then the "
    "feeder count chosen again on lifetime cost. MV+LV designs: not implemented"
)


def _economic_choice(
    ctx: _Ctx, found: Search, choice: Choice, table: Mapping[str, Any]
) -> tuple[DesignPair, dict[str, Any]]:
    """The economic conductor pass on every feeder count that passes, then the count with the lowest
    lifetime cost."""
    from gisele.core.block7.pricing import unit_cost as _uc

    life = choice.life
    usd = float(life.peak_load_usd_per_kw)
    fam, costs = ctx.fam, ctx.inp.unit_costs
    lv = table["lv"]
    assert choice.lv is not None
    rows: list[dict[str, Any]] = []
    best: tuple[float, int, int] | None = None
    designs: dict[int, engine.Design] = {}
    for i, e in enumerate(lv):
        r = e["row"]
        pair = found.pairs[i]
        if (
            not (r["feasible"] and r["feasible_p90"])
            or pair.grown is None
            or not pair.grown.feasible
        ):
            continue
        g2, st = engine.economic_pass(
            ctx.r,
            pair.grown,
            ctx.node_load,
            ctx.node_cust,
            fam,
            ctx.inp.coincidence,
            ctx.dp,
            lambda ci: _uc(fam, ci, costs),
            usd * life.scale(r.get("loss_ref_kw")),
        )
        at = r.get("loss_ref_kw")
        before = float(r["cost_grown_usd"] or 0.0) + life.pv(
            0.0, float(r["loss_peak_kw"] or 0.0), at
        )
        delta_cable = design_cost(g2, fam, costs) - design_cost(pair.grown, fam, costs)
        delta_loss = life.pv(0.0, float(st.get("loss_peak_kw_after", 0.0)), at) - life.pv(
            0.0, float(st.get("loss_peak_kw_before", 0.0)), at
        )
        after = before + delta_cable + delta_loss
        if after > before:  # never worse than the design as it was
            g2, after = pair.grown, before
            st = {**st, "kept": "the pass did not pay here: the design as it was"}
        designs[i] = g2
        rows.append(
            {
                "k": r["k"],
                "lifetime_before_usd": round(before, 2),
                "lifetime_after_usd": round(after, 2),
                **st,
            }
        )
        key = (round(after, 2), int(r["k"]), i)
        if best is None or key < best:
            best = key
    if best is None:
        return found.pairs[choice.lv], {}
    i = best[2]
    chosen = replace(found.pairs[i], grown=designs[i])
    return chosen, {
        "status": "computed",
        "rule": ECONOMIC_RULE,
        "usd_per_peak_kw": round(usd, 2),
        "k_before": int(lv[choice.lv]["row"]["k"]),
        "k_after": int(lv[i]["row"]["k"]),
        "rows": rows,
    }


HORIZON_FALLBACK = "the P90 connected set in the design year (the run has no growth bundle for it)"


def _horizon(ctx: _Ctx, check: Mapping[str, Any], meters: int | None) -> dict[str, Any]:
    """The kept design at the design-horizon load: the case, the lowest voltage and the drop, the
    highest loading, against the 6% drop and the thermal limit."""
    v = check.get("v_min_pu")
    case = ctx.inp.horizon_case or {}
    return {
        "case": str(case.get("label") or HORIZON_FALLBACK),
        "status": check.get("status"),
        "v_min_pu": v,
        "voltage_drop": None if v is None else round(1.0 - float(v), 5),
        "voltage_drop_limit": round(1.0 - float(ctx.p["v_min_pu"]), 5),
        "max_loading": check.get("max_loading"),
        "thermal_limit": float(ctx.p["thermal_limit"]),
        "meters": meters,
        "voltage_drop_sensitivities": {k: SENSITIVITIES[k] for k in VOLTAGE_SENSITIVITIES},
        "horizon_sensitivities": {k: SENSITIVITIES[k] for k in HORIZON_SENSITIVITIES},
    }


def _beyond(
    runs: list[tuple[str, float, float | None, bool]], reach_m: float
) -> tuple[list[dict[str, Any]], list[str]]:
    """The LV runs past the reach that pass: kept, and flagged with their voltage drop at the
    design-horizon load. `runs` holds each run's source, its length along the route to its farthest
    connection node, its lowest voltage then and whether it starts at the power house (what decides
    whether block 5's other plots are weighed)."""
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    if reach_m <= 0:
        return rows, notes
    for source, length, v, from_power_house in runs:
        if length <= reach_m + 1e-6:
            continue
        drop = None if v is None else round(1.0 - float(v), 5)
        text = (
            f"LV run {length:,.0f} m, beyond the {reach_m / 1000:.1f} km guideline, voltage "
            f"drop {'n/a' if drop is None else f'{drop:.2%}'} at design-horizon P90 load"
        )
        rows.append(
            {
                "source": source,
                "from_power_house": from_power_house,
                "length_m": round(length, 1),
                "reach_m": reach_m,
                "voltage_drop_horizon": drop,
                "flag": text,
            }
        )
        notes.append(f"{text} ({source})")
    return rows, notes


def _cap_cover(res: NetworkResult, p: Mapping[str, Any]) -> NetworkResult:
    """The cost cap priced its customers on its own cover: record the cover beside what the cap left
    out, and say so when the kept design's LV runs further than the cover, as it can without a reach
    limit."""
    gone = res.connected_set.get("not_connected")
    if not isinstance(gone, dict):
        return res
    cover = max(float(p["connection_cost_cap_cover_m"]), 0.0)
    reach = res.lengths.get("lv_reach_m")
    longest = float(reach.value or 0.0) if reach is not None else 0.0
    beyond = cover > 0 and longest > cover + 1e-6
    notes = list(res.notes)
    if beyond:
        out = int(gone["buildings"])
        notes.append(
            f"the design's longest LV run, {longest:,.0f} m, reaches beyond the {cover:,.0f} m "
            f"cover the cost cap priced its customers on; the cap left out {out} buildings on "
            "that cover"
        )
    note = {**gone, "cap_cover_m": cover or None, "design_reaches_beyond_cap_cover": beyond}
    return res.model_copy(
        update={"connected_set": {**res.connected_set, "not_connected": note}, "notes": notes}
    )


def _picked(
    table: Mapping[str, Any], kind: str | None, lv: int | None, mv: int | None
) -> dict[str, Any]:
    return {
        "kind": kind,
        "lv_feeders": None if lv is None else table["lv"][lv]["row"]["k"],
        "transformers": None if mv is None else table["mv"][mv]["row"]["transformers"],
        "mv_system": None if mv is None else table["mv"][mv]["row"]["system"],
    }


def _lifetime_rows(
    entries: list[dict[str, Any]], shown: list[dict[str, Any]], life: Lifetime
) -> list[dict[str, Any]]:
    """The LV-only rows with each design's losses in present value and lifetime cost."""
    rows = []
    for e, row in zip(entries, shown, strict=True):
        ok = bool(e["row"]["feasible_p90"])
        ref = e["row"].get("loss_ref_kw")
        pv = life.pv(0.0, float(e["row"]["loss_peak_kw"] or 0.0), ref) if ok else 0.0
        capex = float(e["row"]["cost_grown_usd"] or 0.0)
        rows.append(
            {
                **row,
                "losses_pv_usd": round(pv, 2) if ok else None,
                "lifetime_usd": round(capex + pv, 2) if ok else None,
            }
        )
    return rows


def _power_house(table: Mapping[str, Any], choice: Choice) -> dict[str, Any]:
    """The LV reach at the power house, a design target: how far its feeders run, and the kept
    design's lifetime cost, what block 5's other plots are weighed against when `plot_search_gate`
    says they are."""
    ph = dict(table.get("power_house") or {})
    if not ph:
        return {}
    life = choice.life
    kept_life: float | None = None
    if choice.kind == "lv_only" and choice.lv is not None:
        kept_life = lv_lifetime(table["lv"][choice.lv], life)
    elif choice.kind == "mv_lv" and choice.mv is not None:
        e = table["mv"][choice.mv]
        pv = life.pv(float(e["no_load_kw"]), float(e["peak_load_loss_kw"]), e.get("loss_ref_kw"))
        kept_life = float(e["costs"]["total"]) + round(pv, 2)
    ph["kept_lifetime_usd"] = None if kept_life is None else round(kept_life, 2)
    ph["option"] = table.get("option")
    return ph


def plot_search_gate(out: Mapping[str, Any]) -> dict[str, Any]:
    """Whether block 5's other plots can matter: only when an LV run of the kept design from the
    power house passes the reach at the design-horizon load, or when no design passes and the power
    house's feeders run past it. Otherwise the plot search is not needed and the choice record says
    so."""
    ph = out.get("power_house") or {}
    reach = ph.get("reach_m")
    base: dict[str, Any] = {"reach_m": reach, "rule": PLOTS_RULE}
    if out.get("status") == "no_customers" or not ph:
        return {**base, "status": "not needed", "reason": "block 7 has nobody to connect"}
    if not reach:
        return {**base, "status": "not needed", "reason": "no reach target"}
    if ph.get("option") == "mv":
        return {
            **base,
            "status": "not needed",
            "reason": "the MV option is forced: no LV-only network from another plot is kept",
        }
    if out.get("status") != "computed":
        if ph.get("within_reach", True):
            return {
                **base,
                "status": "not needed",
                "reason": "no design passes, and the power house's feeders run within the reach",
            }
        return {
            **base,
            "status": "needed",
            "reason": f"no design passes from the power house, whose feeders run "
            f"{float(ph.get('farthest_m') or 0.0):,.0f} m, past the {float(reach):,.0f} m reach",
            "longest_lv_run_from_power_house_m": ph.get("farthest_m"),
        }
    flagged = (out.get("electrical") or {}).get("lv_runs_beyond_reach") or []
    runs = [x for x in flagged if x.get("from_power_house")]
    if not runs:
        return {
            **base,
            "status": "not needed",
            "reason": f"the kept design's LV runs from the power house stay within the "
            f"{float(reach):,.0f} m reach at the design-horizon load",
        }
    longest = max(float(x["length_m"]) for x in runs)
    return {
        **base,
        "status": "needed",
        "reason": f"the kept design's LV run from the power house is {longest:,.0f} m, past "
        f"the {float(reach):,.0f} m reach at the design-horizon load: block 5's other plots "
        "are weighed after the verdict",
        "longest_lv_run_from_power_house_m": round(longest, 1),
    }


def with_plot_search_gate(out: dict[str, Any]) -> dict[str, Any]:
    """Block 7's output with the gate in its choice record and its power-house record,
    and what was kept said in a sentence."""
    gate = plot_search_gate(out)
    ph = dict(out.get("power_house") or {})
    if ph:
        ph["plot_search"] = gate
        if ph.get("reach_m") is None:
            ph["kept"] = "the power house where block 5 put it, with no reach target"
        elif gate["status"] == "needed":
            ph["kept"] = "the power house where block 5 put it; block 5's other plots are "
            ph["kept"] += "weighed after the verdict"
        else:
            ph["kept"] = "the power house where block 5 put it: the plot search is not needed"
    choice = {**(out.get("choice") or {}), "plot_search": gate}
    return {**out, "power_house": ph, "choice": choice}


class PlotSearchResult(BaseModel):
    """Block 5's other plots, weighed after the verdict: why they were or were not, each plot's
    LV-only designs and lifetime cost, and the plot recommended when it saves more than the
    threshold, with how the move is applied."""

    site_id: str
    status: str  # not needed, not considered, considered
    reason: str | None = None
    rule: str = PLOTS_RULE
    gate: dict[str, Any] = Field(default_factory=dict)
    reach_m: float | None = None
    kept_lifetime_usd: float | None = None
    min_saving: float | None = None
    plots: list[dict[str, Any]] = Field(default_factory=list)
    recommended_plot: dict[str, Any] | None = None
    not_moved: str | None = None
    kept: str | None = None
    move: str = MOVE_BY_USER
    code_version: str = OUTPUT_VERSION


def rank_plots(
    plots_rec: Mapping[str, Any],
    life: Lifetime,
    kept_life: float | None,
    min_saving: float,
    access_usd: Mapping[int, float] | None = None,
    kept_access_usd: float = 0.0,
) -> dict[str, Any]:
    """Block 5's other plots on the lifetime cost of their cheapest passing LV-only design, cheapest
    first, and the one recommended when it saves more than `min_saving` of the kept design's
    lifetime cost (any that passes when nothing is kept), or why none is. With `access_usd` (plot
    rank to its access track) each plot's track enters its cost and the kept plot's track the kept
    cost, so a plot far from a road pays for the road it needs."""
    access = dict(access_usd or {})
    kept = (
        None
        if kept_life is None
        else kept_life + (kept_access_usd if access_usd is not None else 0.0)
    )
    best: dict[int, tuple[int, float]] = {}
    for rec in plot_rows(plots_rec):
        costs = [(lv_lifetime(e, life), e["row"]["k"], i) for i, e in enumerate(rec["lv"])]
        passing = [(c, k, i) for c, k, i in costs if c is not None]
        if passing:
            c, _k, i = min(passing)
            best[int(rec["rank"])] = (i, c + access.get(int(rec["rank"]), 0.0))
    ranked: list[dict[str, Any]] = []
    for rec in plots_rec.get("plots") or []:
        rec = dict(rec)
        entries = rec.pop("lv", None) or []
        if entries:
            rec["search"] = _lifetime_rows(entries, [dict(e["row"]) for e in entries], life)
        hit = best.get(int(rec["rank"]))
        rec["lifetime_usd"] = None if hit is None else round(hit[1], 2)
        rec["feeders"] = None if hit is None else entries[hit[0]]["row"]["k"]
        if access_usd is not None:
            rec["access_usd"] = round(access.get(int(rec["rank"]), 0.0), 2)
        ranked.append(rec)
    ranked.sort(key=lambda x: (x["lifetime_usd"] is None, x["lifetime_usd"] or 0.0, int(x["rank"])))
    top = next((x for x in ranked if x.get("lifetime_usd") is not None), None)
    out: dict[str, Any] = {
        "plots": ranked,
        "kept_lifetime_usd": kept,
        "min_saving": min_saving,
        "recommended_plot": None,
        "not_moved": None,
    }
    if access_usd is not None:
        out["kept_access_usd"] = round(kept_access_usd, 2)
    kept_life = kept
    if top is None:
        out["kept"] = "the power house where block 5 put it: no LV network from another plot passes"
        return out
    cost = float(top["lifetime_usd"])
    # a move only for a real saving: more than the threshold's share of the design kept, 2% by
    # default; with nothing kept, any plot that passes
    if kept_life is not None and not cost < kept_life * (1.0 - min_saving) - 0.005:
        saving = (kept_life - cost) / kept_life if kept_life else 0.0
        if saving > 0:
            out["not_moved"] = (
                f"plot {top['rank']} would save {saving:.1%} of the network's lifetime cost, "
                f"not more than the {min_saving:.0%} a move needs"
            )
            out["kept"] = "the power house where block 5 put it: no other plot saves enough"
        else:
            out["kept"] = "the power house where block 5 put it: no other plot costs less"
        return out
    out["recommended_plot"] = {
        "rank": int(top["rank"]),
        "lon": top.get("lon"),
        "lat": top.get("lat"),
        "lifetime_usd": top["lifetime_usd"],
        "feeders": top["feeders"],
        "farthest_m": top.get("farthest_m"),
        "saves_usd": None if kept_life is None else round(kept_life - cost, 2),
        "saves_share": None if not kept_life else round((kept_life - cost) / kept_life, 5),
        "min_saving": min_saving,
    }
    out["kept"] = f"block 5's plot {top['rank']} recommended: its LV network costs less"
    return out


def weigh_plots(inp: NetworkInputs, kept: Mapping[str, Any]) -> PlotSearchResult:
    """The plot search in one call, for the tests and the scripts, as the runner's
    block7_plots runs it: on block 7's kept output (`kept`, with its gate) and the plots'
    routes in `inp`."""
    gate = (kept.get("choice") or {}).get("plot_search") or plot_search_gate(kept)
    ph = kept.get("power_house") or {}
    res = PlotSearchResult(
        site_id=inp.site_id,
        status=str(gate["status"]),
        reason=gate.get("reason"),
        gate=dict(gate),
        reach_m=ph.get("reach_m"),
        kept_lifetime_usd=ph.get("kept_lifetime_usd"),
        min_saving=ph.get("min_saving"),
    )
    if gate["status"] != "needed":
        return res
    found = search_plots(inp, inp.route, float(ph.get("reach_m") or 0.0))
    if found["status"] != "considered":
        return res.model_copy(
            update={"status": found["status"], "reason": found["reason"], "plots": found["plots"]}
        )
    ranked = rank_plots(
        found, lifetime(inp), ph.get("kept_lifetime_usd"), float(ph.get("min_saving") or 0.0)
    )
    return res.model_copy(update={"status": "considered", **ranked})


def choice_fields(
    search: list[dict[str, Any]],
    mv_option: Mapping[str, Any],
    table: Mapping[str, Any],
    choice: Choice,
    summary: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """What the lens changes in block 7's output, on the kept design's details: every
    design's losses in present value and its lifetime cost, the kind kept, the two kinds
    compared and the record of the choice. `summary` is the kept MV+LV design's, from the
    search."""
    life = choice.life
    lv, mv = table["lv"], table["mv"]
    rows = []
    for e, row in zip(lv, search, strict=True):
        ok = bool(e["row"]["feasible_p90"])
        ref = e["row"].get("loss_ref_kw")
        pv = life.pv(0.0, float(e["row"]["loss_peak_kw"] or 0.0), ref) if ok else 0.0
        capex = float(e["row"]["cost_grown_usd"] or 0.0)
        rows.append(
            {
                **row,
                "losses_pv_usd": round(pv, 2) if ok else None,
                "lifetime_usd": round(capex + pv, 2) if ok else None,
            }
        )
    now = _picked(table, choice.kind, choice.lv, choice.mv)
    capex_alone = _picked(table, choice.capex_kind, choice.lv_capex, choice.mv_capex)
    out: dict[str, Any] = {
        "search": rows,
        "power_house": _power_house(table, choice),
        "choice": {
            **life.record,
            "chosen_on": "lifetime cost" if life.no_load_usd_per_kw else "capital cost",
            "chosen": now,
            "capex_only": capex_alone,
            # what the lifetime cost changed against capex alone: the kind, the LV-only
            # design's feeder count, the MV+LV design's transformer count and system
            "changed": {k: now[k] != capex_alone[k] for k in now},
        },
    }
    if not table["mv_on"]:
        return out
    m = dict(mv_option)
    lv_parts: dict[str, float] | None = None
    lv_pv = 0.0
    if choice.lv is not None:
        e = lv[choice.lv]
        lv_parts = {
            "lv_cable_and_breakers": float(e["row"]["cost_grown_usd"] or 0.0),
            "lv_poles": float(e["lv_poles_usd"]),
        }
        lv_parts["total"] = round(sum(lv_parts.values()), 2)
        lv_parts["lv_poles_count"] = float(e["lv_poles_count"])
        ref = e["row"].get("loss_ref_kw")
        lv_pv = round(life.pv(0.0, float(e["row"]["loss_peak_kw"] or 0.0), ref), 2)
    kept = None if choice.mv is None else mv[choice.mv]
    mv_pv = 0.0
    if kept is not None:
        pk, ref = float(kept["peak_load_loss_kw"]), kept.get("loss_ref_kw")
        mv_pv = round(life.pv(float(kept["no_load_kw"]), pk, ref), 2)
    m["chosen"] = choice.kind
    m["comparison"] = {
        "basis": COMPARISON_BASIS,
        "lv_only_usd": None if lv_parts is None else lv_parts["total"],
        "lv_only_parts": lv_parts,
        "mv_lv_usd": None if kept is None else kept["costs"]["total"],
        "mv_lv_parts": None if kept is None else kept["costs"],
        "lv_only_losses_pv_usd": None if lv_parts is None else lv_pv,
        "mv_lv_losses_pv_usd": None if kept is None else mv_pv,
        "lv_only_lifetime_usd": None if lv_parts is None else round(lv_parts["total"] + lv_pv, 2),
        "mv_lv_lifetime_usd": None
        if kept is None
        else round(float(kept["costs"]["total"]) + mv_pv, 2),
        "lifetime": life.record,
    }
    mv_rows = []
    for e, row in zip(mv, m.get("search") or [], strict=True):
        row = dict(row)
        if e["row"]["feasible"]:
            no_load, peak = float(e["no_load_kw"]), float(e["peak_load_loss_kw"])
            pv = life.pv(no_load, peak, e.get("loss_ref_kw"))
            row["no_load_kw"] = round(no_load, 4)
            row["peak_load_loss_kw"] = round(peak, 4)
            row["losses_pv_usd"] = round(pv, 2)
            row["lifetime_usd"] = round(float(e["costs"].get("total", 0.0)) + pv, 2)
        mv_rows.append(row)
    m["search"] = mv_rows
    m.pop("design", None)
    if kept is not None and summary is not None:
        m["design"] = dict(summary)
    m.pop("lv_only", None)
    if choice.kind == "mv_lv":
        rec: dict[str, Any] = {
            "status": "passes" if choice.lv is not None else "infeasible",
            "feeders": None if choice.lv is None else lv[choice.lv]["row"]["k"],
            "comparison_usd": None if lv_parts is None else lv_parts["total"],
            "lifetime_usd": None if lv_parts is None else round(lv_parts["total"] + lv_pv, 2),
            "v_min_pu": None if choice.lv is None else lv[choice.lv].get("v_min_pu_grown"),
        }
        worst = table.get("lv_worst")
        if choice.lv is None and worst:
            rec["binding"] = worst["constraint"]
            rec["at_feeders"] = worst["k"]
        m["lv_only"] = rec
    out["mv_option"] = m
    return out


# the search's designs, stored beside its table for the kept design's details: a
# pickle read back through an allowlist of the classes it holds, and nothing else
_STORED = {
    ("gisele.core.block7.engine", "Design"),
    ("gisele.core.block7.engine", "Feeder"),
    ("gisele.core.block7.engine", "Line"),
    ("gisele.core.block7.mv", "Cell"),
    ("gisele.core.block7.mv", "MvDesign"),
    ("gisele.core.block7.network", "DesignPair"),
    ("numpy", "dtype"),
    ("numpy._core.multiarray", "scalar"),
    ("numpy._core.multiarray", "_reconstruct"),
    ("numpy._core.numeric", "_frombuffer"),
    ("numpy.core.multiarray", "scalar"),
    ("numpy.core.multiarray", "_reconstruct"),
    ("numpy.core.numeric", "_frombuffer"),
}


class _Designs(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        if (module, name) in _STORED:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"not a block 7 design: {module}.{name}")


def designs_to_bytes(pairs: list[DesignPair], mv_designs: list[MvDesign]) -> bytes:
    return pickle.dumps((list(pairs), list(mv_designs)), protocol=5)


def designs_from_bytes(data: bytes) -> tuple[list[DesignPair], list[MvDesign]]:
    pairs, mv_designs = _Designs(io.BytesIO(data)).load()
    return list(pairs), list(mv_designs)


def run_network(inp: NetworkInputs) -> NetworkResult:
    """Block 7 in one call, for the tests and the scripts: the search, the choice on lifetime cost,
    the kept design in full and the lens's figures on it, with whether block 5's other plots are to
    be weighed (`weigh_plots` weighs them). The runner runs them as their own blocks, so a lens
    switch re-runs the choice alone."""
    found = search_designs(inp)
    choice = choose(found.table, lifetime(inp))
    out = design_result(inp, found, choice)
    if found.table["status"] != "computed":
        return out
    summary = None if choice.mv is None else found.summaries[choice.mv]
    out = out.model_copy(
        update=choice_fields(out.search, out.mv_option, found.table, choice, summary)
    )
    gated = with_plot_search_gate(
        {
            "status": out.status,
            "power_house": out.power_house,
            "electrical": out.electrical,
            "choice": out.choice,
        }
    )
    return out.model_copy(update={"power_house": gated["power_house"], "choice": gated["choice"]})


@dataclass
class _Ctx:
    inp: NetworkInputs
    p: Mapping[str, Any]
    fam: tuple[Conductor, ...]
    r: Route
    cu: Customers
    dp: engine.DesignParams
    pp_: PoleParams
    ks: list[int]
    node_load: np.ndarray
    node_cust: np.ndarray
    load90: np.ndarray
    cust90: np.ndarray
    connected_set: dict[str, Any] = field(default_factory=dict)
    day: DayCase | None = None  # the daytime hour's case


def _worst(pairs: list[DesignPair], plain_ok: list[DesignPair]) -> engine.Design:
    if plain_ok:
        tried = [pair.grown for pair in plain_ok if pair.grown is not None]
        return max(tried, key=lambda d: -1.0 if np.isnan(d.v_min_pu) else d.v_min_pu)
    return max(
        (pair.plain for pair in pairs),
        key=lambda d: -1.0 if np.isnan(d.v_min_pu) else d.v_min_pu,
    )


def _infeasible_result(
    ctx: _Ctx,
    base: NetworkResult,
    search: list[dict[str, Any]],
    pairs: list[DesignPair],
    plain_ok: list[DesignPair],
    mv_designs: list[MvDesign],
    mv_record: dict[str, Any],
    timings: dict[str, Any],
) -> NetworkResult:
    ks = ctx.ks
    worst = _worst(pairs, plain_ok)
    if plain_ok:  # the P50 set passes but no conductor carries the P90 set
        message = "the P90 connected set cannot pass on the largest conductor"
        tried = [f"conductors up to the largest on the P50 route, {ks[0]} to {ks[-1]} feeders"]
    else:
        message = "no feeder count passes the checks"
        tried = [f"{ks[0]} to {ks[-1]} feeders"]
    pending = []
    record: dict[str, Any] = {
        "case": "P90 connected set" if plain_ok else "P50 connected set",
        "binding": worst.constraint,
        "at_feeders": worst.k,
    }
    if mv_designs:
        counts = sorted({d.m for d in mv_designs})
        systems = sorted({d.system for d in mv_designs})
        tried.append(
            f"an MV backbone ({', '.join(systems)}) with {counts[0]} to {counts[-1]} transformers"
        )
        record["mv_binding"] = [
            {"system": d.system, "transformers": d.m, **(d.constraint or {})} for d in mv_designs
        ]
        message += "; nor does an MV backbone"
    elif str(ctx.p["mode"]) != "overhead":
        pending.append("an MV backbone for an underground network (the MV option is overhead only)")
    else:
        pending.append("the MV backbone option (switched off: block7.mv_option = lv_only)")
    record["remedies_tried"] = tried
    record["remedies_pending"] = pending
    return base.model_copy(
        update={
            "status": "infeasible",
            "message": message,
            "search": search,
            "infeasibility": record,
            "mv_option": mv_record,
            "timings": timings,
        }
    )


def connected_samples(
    seed: int, ids: np.ndarray, probability: np.ndarray, draws: int
) -> np.ndarray:
    """Who connects in each sampled set, (draws, customers): each customer with its probability, on
    draws keyed by its id and not by its place in the route, so a customer's sets stay the same
    whichever customers run beside it."""
    u = keyed.KeyedDraws(seed, 7, "connected", keyed.keys(ids)).random((draws, len(ids)))
    out: np.ndarray = u < np.asarray(probability, dtype=np.float64)[None, :]
    return out


def _spread(ctx: _Ctx, serial: SerialDesign) -> tuple[dict[str, Band], float]:
    """The spread over sampled connected sets: each building's households connect with block 3's
    probability, productive users and facilities always."""
    cu = ctx.cu
    draws = int(ctx.p["draws"])
    t_draw = time.perf_counter()
    samples = connected_samples(ctx.inp.seed, cu.ids, cu.probability, draws)
    lengths = np.zeros(draws)
    drop_counts = np.zeros(draws)
    meter_counts = np.zeros(draws)
    for i in range(draws):
        pr = prune(serial, samples[i])
        lengths[i] = sum(pr.cable_m.values())
        drop_counts[i] = pr.drops
        meter_counts[i] = pr.meters_1ph + pr.meters_3ph
    prune_ms = (time.perf_counter() - t_draw) / max(draws, 1) * 1000.0
    return (
        {"cable_m": _band(lengths), "drops": _band(drop_counts), "meters": _band(meter_counts)},
        prune_ms,
    )


def _lv_bill(
    ctx: _Ctx, med: Any, poles_med: dict[str, int], breakers: int, extra: dict[str, Value]
) -> dict[str, Value]:
    return lv_bill(med, poles_med, breakers, extra, str(ctx.p["mode"]), ctx.pp_)


def lv_bill(
    med: Any,
    poles_med: dict[str, int],
    breakers: int,
    extra: dict[str, Value],
    mode: str,
    pp_: PoleParams,
) -> dict[str, Value]:
    """The LV part of the bill on a pruned design (its cable and drops, the poles by
    class scaled from the whole design's, what hangs on them, the switches, trenches)."""
    switches = sum(int(m // pp_.switch_every_m) for m in med.feeder_m.values())
    bill: dict[str, Value] = {
        "backbone_route_m": _v(med.union_m, "m", "the network's route length (poles, trenches)", 1),
        "service_drops": _v(med.drops, "drops", digits=0),
        "service_drop_m": _v(med.drop_m, "m", digits=1),
        "meters_single_phase": _v(med.meters_1ph, "meters", digits=0),
        "meters_three_phase": _v(med.meters_3ph, "meters", digits=0),
        "breakers_feeder": _v(breakers, "breakers", digits=0),
        "switches_sectionalising": _v(switches, "switches", "one per km of feeder, placeholder", 0),
        **extra,
    }
    if mode == "overhead":
        total_poles = sum(poles_med.values())
        bill.update(
            {
                "poles_total": _v(total_poles, "poles", digits=0),
                **{f"poles_{k}": _v(v, "poles", digits=0) for k, v in poles_med.items()},
                "stays": _v(
                    poles_med["terminal"] + poles_med["angle"] + poles_med["junction"],
                    "stays",
                    "one at every end, angle and branch pole",
                    0,
                ),
                "earthing_sets": _v(-(-total_poles // pp_.earthing_every), "sets", digits=0),
            }
        )
    else:
        bill.update(
            {
                # an existing line's metres are reused, not trenched again, with the reuse switch
                # on; off, the default, they are trenched as road verge
                "trench_road_verge_m": _v(
                    med.union_by_kind.get("road", 0.0)
                    + (0.0 if pp_.reuse_existing else med.union_by_kind.get("existing", 0.0)),
                    "m",
                    digits=1,
                ),
                "trench_field_m": _v(
                    med.union_by_kind.get("offroad", 0.0) + med.union_by_kind.get("spur", 0.0),
                    "m",
                    digits=1,
                ),
            }
        )
    return bill


# the reused metres' note, by the reuse switch
REUSED_NOTE = {
    True: "existing lines reused at no cost",
    False: "none: block7.reuse_existing_lv is off (the default), so the mapped LV lines the "
    "route follows are bought, poled and trenched as new",
}


def reused_m(med: Any, reuse: bool) -> float:
    """The metres of mapped LV line the pruned design reuses at no cost: those it follows with the
    reuse switch on, none with it off."""
    return float(med.union_by_kind.get("existing", 0.0)) if reuse else 0.0


def _notes(ctx: _Ctx, at_max: bool) -> list[str]:
    notes = [
        "routed to every potential customer and sized for the P50 connected set; the bill "
        "is the design pruned to that set, the P90 set is checked on it, and the spread "
        "prunes it to sampled connected sets (never re-routed)",
        "terrain and land-cover multipliers, edges through buildings, phase balancing of "
        "single-phase drops and the tie points are not in this version",
    ]
    if at_max:
        notes.append(f"the search stopped at its maximum of {ctx.ks[-1]} feeders")
    if ctx.inp.not_placed:
        n = len(ctx.inp.not_placed)
        notes.append(
            f"{n} pinned facilit{'y has' if n == 1 else 'ies have'} no point on the map: counted "
            "in the demand and the supply, not in the network, whose length and cost exclude "
            "them until they are placed"
        )
    return notes


def _lv_result(
    ctx: _Ctx,
    base: NetworkResult,
    search: list[dict[str, Any]],
    chosen: DesignPair,
    serial: SerialDesign,
    mv_record: dict[str, Any],
    timings: dict[str, Any],
    t0: float,
) -> NetworkResult:
    inp, p, fam, r, cu, dp, pp_ = ctx.inp, ctx.p, ctx.fam, ctx.r, ctx.cu, ctx.dp, ctx.pp_
    plain = chosen.plain
    best = chosen.grown
    assert best is not None

    def cost(d: engine.Design) -> float:
        return round(design_cost(d, fam, inp.unit_costs), 2)

    plain_cost, grown_cost = cost(plain), cost(best)
    full = prune(serial, np.ones(len(cu.ids), dtype=bool))
    med = prune(serial, cu.p50)

    # the grown design at the P50 set (the bill's case) and at the design-horizon load it was grown
    # for
    motor_nodes = _motor_nodes(ctx)
    prof: dict[str, dict[str, np.ndarray]] | None = (
        {"p50": {}, "p90_horizon": {}, "p50_plain": {}} if bool(p["store_node_voltages"]) else None
    )
    at50 = engine.check(
        r,
        best,
        ctx.node_load,
        ctx.node_cust,
        fam,
        inp.coincidence,
        dp,
        True,
        nodes=motor_nodes,
        profile=None if prof is None else prof["p50"],
    )
    drop_prof: dict[str, np.ndarray] = {}  # the horizon's bus voltages for the drop check
    p90_check = engine.check(
        r,
        best,
        ctx.load90,
        ctx.cust90,
        fam,
        inp.coincidence,
        dp,
        profile=prof["p90_horizon"] if prof is not None else (drop_prof if dp.datasheet else None),
    )
    drops_out = (
        _service_drops(ctx, serial, _pole_v(prof["p90_horizon"] if prof is not None else drop_prof))
        if dp.datasheet
        else {}
    )
    node_voltages: dict[str, Any] = {}
    if prof is not None:
        engine.check(
            r,
            plain,
            ctx.node_load,
            ctx.node_cust,
            fam,
            inp.coincidence,
            dp,
            profile=prof["p50_plain"],
        )
        node_voltages = _store_profiles(serial, prof, r.root)
    unbal = _unbalance_lv(ctx, best) if bool(p["unbalance_check"]) else {}
    meters_h = ctx.connected_set.get("meters_horizon_p90", ctx.connected_set["meters_p90"])
    p90_check["meters"] = meters_h
    # each feeder is an LV run from the power house: its length to its farthest connection
    # node and its lowest voltage at the design-horizon load, flagged past the reach
    dist = r.dist_to_root()
    v_by = p90_check.get("v_min_by_feeder") or {}
    runs = [
        (
            f"feeder {f.fid + 1} from the power house",
            float(dist[[*f.loads, *f.ends]].max()) if (f.loads or f.ends) else 0.0,
            v_by.get(str(f.fid)),
            True,
        )
        for f in best.feeders
    ]
    flagged, flag_notes = _beyond(runs, max(float(p["lv_max_reach_m"]), 0.0))
    fam_names = {i: c.name for i, c in enumerate(fam)}
    growth = {
        "rule": "routed and billed on the P50 set; conductors upsized on the P50 route until "
        "the design-horizon load passes the 6% voltage drop and the loading limit, never "
        "re-routed",
        "plain_p50_cost_usd": plain_cost,
        "grown_cost_usd": grown_cost,
        "extra_cost_usd": round(grown_cost - plain_cost, 2),
        "cost_basis": "cable by type at the catalogue's central unit cost plus a breaker per "
        "feeder; poles, drops and meters are the same route's",
        "upgrades": best.iterations,
        "cable_plain_m": {fam_names[c]: round(m, 1) for c, m in sorted(plain.cable_m().items())},
        "cable_grown_m": {fam_names[c]: round(m, 1) for c, m in sorted(best.cable_m().items())},
        "breakers_plain_a": {str(f): a for f, a in sorted(plain.breakers_a.items())},
        "breakers_grown_a": {str(f): a for f, a in sorted(best.breakers_a.items())},
    }
    spread, prune_ms = _spread(ctx, serial)
    conn_nodes = {int(x) for x in r.building_node[r.building_node >= 0]}
    union_nodes = sorted(set(serial.fe_child.tolist()))
    classes = pole_classes(r, union_nodes, conn_nodes, pp_)
    _keep_sets(serial, classes, cu)
    ratio = med.poles / max(full.poles, 1e-9)
    poles_med = {k: round(v * ratio) for k, v in classes.items()}
    cable = {
        fam_names[ci]: _v(m, "m", f"cost id {fam[ci].cost_id}; {fam[ci].basis}", digits=1)
        for ci, m in sorted(med.cable_m.items())
    }
    feeder_rows = _feeder_checks(
        ctx,
        _feeder_rows(best, fam),
        best,
        p90_check,
        at50,
        float(at50.get("coincident_load_kw") or 0.0) if dp.loss_reference else None,
    )
    motors = checks.motor_starting(
        list(cu.motors),
        serial,
        {f.fid: fam for f in best.feeders},
        _v_at(at50),
        {},
        p,
        float(at50.get("coincident_load_kw") or 0.0),
        r.root,
        _site_peak(inp),
        inp.motor_equipment,
        inp.unit_costs,
    )
    bill = _lv_bill(
        ctx,
        med,
        poles_med,
        len(best.feeders),
        {"transformers": _v(0, "units", "LV from the power house", 0)},
    )
    if unbal:
        unbal = {**unbal, "by_feeder_horizon": unbalance.side_by_side(feeder_rows, unbal)}
        bill = {**bill, "phase_allocation_planned": _phase_line(unbal)}
    flow_kw = float(at50.get("coincident_load_kw") or 0.0) if dp.loss_reference else None
    hourly, ref_kw, year = _reported(inp)
    losses = _losses(
        _with_drops(at50.get("losses_kw") or {}, drops_out), hourly, flow_kw, ref_kw, year
    )
    layers = _layers(inp, r, best.k, serial, med, fam) if inp.to_lonlat is not None else {}
    reuse = reused_m(med, pp_.reuse_existing)
    return base.model_copy(
        update={
            "feeders_chosen": best.k,
            "search": search,
            "feeders": feeder_rows,
            "lengths": {
                "cable_total_m": _v(sum(med.cable_m.values()), "m", "per circuit", 1),
                "route_m": _v(med.union_m, "m", digits=1),
                "cable_total_full_design_m": _v(
                    sum(full.cable_m.values()), "m", "to every potential customer", 1
                ),
                "existing_reused_m": _v(reuse, "m", REUSED_NOTE[pp_.reuse_existing], 1),
                "per_service_drop_m": _v(
                    sum(med.cable_m.values()) / max(med.drops, 1), "m", PER_DROP_NOTE, 2
                ),
                "lv_reach_m": _v(
                    _reach(r),
                    "m",
                    "along the route from the power house to the farthest connection node; the "
                    f"reach, a design target ({_reach_limit(p)}), flags a run past it that "
                    "passes the 6% drop and the loading limit at the design-horizon load",
                    1,
                ),
            },
            "cable_m": cable,
            "bill": bill,
            "electrical": {
                "case": "P50 connected set, on the design grown for P90",
                "v_min_pu": at50.get("v_min_pu"),
                "v_min_feeder": at50.get("v_min_feeder"),
                "max_loading": at50.get("max_loading"),
                "voltage_limit_pu": float(p["v_min_pu"]),
                "thermal_limit": float(p["thermal_limit"]),
                "p90_check": p90_check,
                "horizon": _horizon(ctx, p90_check, meters_h),
                "voltage_check": _voltage_check(ctx, feeder_rows),
                "motor_starting": motors,
                "lv_runs_beyond_reach": flagged,
                "plain_p50": {
                    "v_min_pu": round(plain.v_min_pu, 5),
                    "max_loading": round(plain.max_loading, 5),
                    "upgrades": plain.iterations,
                },
                **({"node_voltages": node_voltages} if node_voltages else {}),
                **({"unbalance": unbal} if unbal else {}),
                **({"service_drops": drops_out} if drops_out else {}),
            },
            "growth": growth,
            "connected_set": ctx.connected_set,
            "losses": losses,
            "protection": {
                **_protection(inp.configuration),
                "grid_reference_sc_ratio": None
                if at50.get("sc_ratio_grid") is None
                else round(float(at50["sc_ratio_grid"]), 4),
            },
            "mv_option": mv_record,
            "spread": spread,
            "notes": [*_notes(ctx, best.k == ctx.ks[-1]), *flag_notes],
            "layers": layers,
            "serial": serial,
            "timings": {
                **timings,
                "prune_ms": round(prune_ms, 3),
                "total_s": round(time.perf_counter() - t0, 3),
            },
        }
    )


def _pole_v(profile: dict[str, np.ndarray]) -> dict[int, float]:
    """Each route node's lowest voltage in a flow's bus results."""
    out: dict[int, float] = {}
    if not profile:
        return out
    for node, v in zip(profile["bus_node"].tolist(), profile["bus_vm_pu"].tolist(), strict=True):
        out[int(node)] = min(float(v), out.get(int(node), 2.0))
    return out


def _service_drops(ctx: _Ctx, serial: SerialDesign, pole_v: dict[int, float]) -> dict[str, Any]:
    """Every connected building's service drop (gisele.core.block7.drops)."""
    from gisele.core.block7 import drops

    cu = ctx.cu
    horizon = cu.horizon is not None and cu.horizon_kw is not None
    members_check = cu.horizon if horizon else cu.p90
    peak_check = cu.horizon_kw if horizon else cu.peak_kw
    assert members_check is not None
    assert peak_check is not None
    labels: list[str | None] = [None] * len(cu.ids)
    for c in cu.connections:
        labels[int(c["building"])] = f"{c.get('kind') or ''}: {c.get('type') or ''}".strip(": ")
    three = (np.asarray(cu.meters_3ph) > 0) | np.asarray(cu.three_phase, dtype=bool)
    dp = ctx.dp

    def pf_of(node: int) -> float:
        return math.cos(math.atan(dp.tan_at(node)))

    return drops.check(
        serial.b_node,
        serial.b_drop,
        three,
        members_check,
        peak_check,
        cu.p50,
        cu.peak_kw,
        pf_of,
        float(ctx.inp.coincidence(1)),
        pole_v,
        labels,
        float(ctx.p["drop_target_m"]),
    )


def _with_drops(lk: dict[str, float], drops_out: dict[str, Any]) -> dict[str, float]:
    """The network's losses at the three load levels with the drops' added."""
    if not drops_out or not lk:
        return lk
    extra = drops_out.get("losses_kw") or {}
    return {k: float(v) + float(extra.get(k, 0.0)) for k, v in lk.items()}


def _node_meters(r: Route, cu: Customers, members: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Single-phase and three-phase meters at each connection node for a connected set."""
    n = len(r.xy)
    ok = (r.building_node >= 0) & members
    every = np.zeros(n)
    three = np.zeros(n)
    np.add.at(every, r.building_node[ok], cu.meters[ok])
    np.add.at(three, r.building_node[ok], cu.meters_3ph[ok])
    m3 = np.rint(three).astype(np.int64)
    return np.clip(np.rint(every).astype(np.int64) - m3, 0, None), m3


def _unbalance_cases(ctx: _Ctx) -> list[tuple[str, np.ndarray, np.ndarray, np.ndarray]]:
    """The stored load cases the unbalance check runs at: the P50 set and the design
    horizon's (the P90 set in the design year where there is none), as the checks."""
    cu = ctx.cu
    horizon = cu.horizon if cu.horizon is not None and cu.horizon_kw is not None else cu.p90
    return [
        ("p50", ctx.node_load, ctx.node_cust, cu.p50),
        ("p90_horizon", ctx.load90, ctx.cust90, horizon),
    ]


def _unbalance_lv(ctx: _Ctx, best: engine.Design) -> dict[str, Any]:
    """The unbalance check on an LV-only design, report only."""
    tol = float(ctx.p["lv_voltage_tolerance"])
    cases: dict[str, Any] = {}
    for case, load, cust, members in _unbalance_cases(ctx):
        m1, m3 = _node_meters(ctx.r, ctx.cu, members)
        cases[case] = unbalance.case_report(
            ctx.r,
            best,
            load,
            cust,
            m1,
            m3,
            ctx.fam,
            ctx.inp.coincidence,
            ctx.dp,
            ctx.dp.v_min_pu,
            tol,
            zs_scale=float(ctx.p["unbalance_zero_sequence_scale"]),
        )
    return {**unbalance.basis(), "cases": cases}


def _phase_line(unbal: Mapping[str, Any]) -> Value:
    """The bill's line for the planned phase allocation: a requirement, no cost."""
    n1 = int(((unbal.get("cases") or {}).get("p50") or {}).get("single_phase_meters") or 0)
    return _v(n1, "single-phase meters", unbalance.REQUIREMENT + "; no extra cost", 0)


def _unbalance_mv(ctx: _Ctx, d: MvDesign, job: MvJob) -> dict[str, Any]:
    """The unbalance check on an MV+LV design: each three-phase cluster's LV from its transformer,
    its feeders numbered as the site's; a single-phase cluster has no phase to allocate."""
    tol = float(ctx.p["lv_voltage_tolerance"])
    adj = adjacency(ctx.r)
    cases: dict[str, Any] = {}
    for case, load, cust, members in _unbalance_cases(ctx):
        m1, m3 = _node_meters(ctx.r, ctx.cu, members)
        planned: list[dict[str, Any]] = []
        median: list[dict[str, Any]] = []
        worst: list[dict[str, Any]] = []
        n1 = n3 = 0
        offset = 0
        for c in d.cells:
            assert c.grown is not None
            here, offset = offset, offset + len(c.grown.feeders)
            if not c.grown.lines:
                continue
            if c.single_phase:
                note = {"status": "single-phase network: no phase to allocate"}
                rows = [{"feeder": f.fid + 1 + here, **note} for f in c.grown.feeders]
                planned += rows
                median += rows
                worst += rows
                continue
            cr = cell_route(ctx.r, adj, set(c.nodes), c.site)
            mask = np.zeros(len(ctx.r.xy), dtype=bool)
            mask[c.nodes] = True
            rep = unbalance.case_report(
                cr,
                c.grown,
                np.where(mask, load, 0.0),
                np.where(mask, cust, 0.0),
                np.where(mask, m1, 0),
                np.where(mask, m3, 0),
                lv_family(str(ctx.p["mode"]), False),
                job.coincidence,
                job.lv,
                job.lv.v_min_pu,
                tol,
                offset=here,
                zs_scale=float(ctx.p["unbalance_zero_sequence_scale"]),
            )
            planned += rep["planned"]
            median += rep["careless"]["median"]
            worst += rep["careless"]["worst"]
            n1 += rep["single_phase_meters"]
            n3 += rep["three_phase_meters"]
        cases[case] = {
            "planned": planned,
            "careless": {
                "draws": unbalance.DRAWS,
                "seed": unbalance.SEED,
                "median": median,
                "worst": worst,
            },
            "single_phase_meters": n1,
            "three_phase_meters": n3,
        }
    return {**unbalance.basis(), "cases": cases}


NODE_VOLTAGES_EXPORT = (
    "GET /api/runs/{run_id}/network/voltage-profile?case=<case>&feeder=<n>&lens=<lens>, as CSV "
    "(feeder counts from 1; no feeder: every feeder)"
)


def _store_profiles(
    serial: SerialDesign, prof: dict[str, dict[str, np.ndarray]], root: int
) -> dict[str, Any]:
    """The load cases' flows onto the serial design (design.npz) and their summary for the output. A
    case whose flow did not run (a design that did not pass) is left out."""
    kept = {k: v for k, v in prof.items() if v}
    for cols in kept.values():
        if "bus_source" not in cols:
            cols["bus_source"] = np.full(len(cols["bus_node"]), root, dtype=np.int64)
    serial.profiles = kept
    return {
        "stored_in": "design.npz beside block 7's output, columns pf__<case>__<column>",
        "export": NODE_VOLTAGES_EXPORT,
        "basis": "the balanced power flow of each stored load case, as the checks ran it; "
        "each network's source busbar at 1.0 pu; distance along the route from that source",
        "cases": {
            case: {
                "v_min_pu": round(float(cols["bus_vm_pu"].min()), 5),
                "buses": len(cols["bus_node"]),
                "lines": len(cols["line_child"]),
            }
            for case, cols in sorted(kept.items())
        },
    }


PRUNE_RULE = (
    "the design at the run's offer cut back to the customers who connect at the pass's "
    "tariff: the drops and meters of those who do not, then every LV edge "
    "with nobody below it, and the cable, poles, stays, earthing, switches and trenches "
    "recounted on what is left. Never re-routed or re-sized: the MV line, the transformers "
    "and the conductors stay as designed, and a feeder's breaker goes with its last "
    "customer"
)


def pruned_output(
    out: Mapping[str, Any],
    serial: SerialDesign,
    connected: np.ndarray,
    sets: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Block 7's output (its JSON) with the LV quantities recounted on the design pruned
    to `connected` (the route's building order), for the affordability loop's passes;
    the output as it is when no design was made."""
    if out.get("status") != "computed" or serial.classes is None or serial.design_set is None:
        return dict(out)
    par = {
        k: (v.get("value") if isinstance(v, dict) else v)
        for k, v in (out.get("parameters") or {}).items()
    }
    mode = str(out.get("mode") or par.get("mode") or "overhead")
    pp_ = PoleParams(
        span_m=float(par.get("pole_span_m") or 45.0),
        angle_deg=float(par.get("angle_deg") or 20.0),
        earthing_every=int(par.get("earthing_every") or 5),
        switch_every_m=float(par.get("switch_every_m") or 1000.0),
        # the reuse switch as the design was made
        reuse_existing=serial.reuse_existing,
    )
    fam = family(mode)
    n = len(serial.b_node)
    conn = np.asarray(connected, dtype=bool)
    full = prune(serial, np.ones(n, dtype=bool))
    base = prune(serial, serial.design_set)
    med = prune(serial, conn)
    ratio = med.poles / max(full.poles, 1e-9)
    poles_med = {k: round(v * ratio) for k, v in serial.classes.items()}
    bill0 = dict(out.get("bill") or {})
    breakers0 = int(float((bill0.get("breakers_feeder") or {}).get("value") or 0))
    lost = set(base.feeder_m) - set(med.feeder_m)
    lv = lv_bill(med, poles_med, max(breakers0 - len(lost), 0), {}, mode, pp_)
    bill = {**bill0, **{k: v.model_dump(mode="json") for k, v in lv.items()}}
    cable = {
        fam[ci].name: _v(m, "m", f"cost id {fam[ci].cost_id}; {fam[ci].basis}", 1).model_dump(
            mode="json"
        )
        for ci, m in sorted(med.cable_m.items())
    }
    total = sum(med.cable_m.values())
    lengths = {k: dict(v) for k, v in (out.get("lengths") or {}).items()}
    for key, value, digits in (
        ("cable_total_m", total, 1),
        ("route_m", med.union_m, 1),
        ("existing_reused_m", reused_m(med, pp_.reuse_existing), 1),
        ("per_service_drop_m", total / max(med.drops, 1), 2),
    ):
        if key in lengths:
            lengths[key]["value"] = round(float(value), digits)
    placed = serial.b_node >= 0
    beyond = (
        0
        if serial.check_set is None
        else int((conn & placed & ~np.asarray(serial.check_set, dtype=bool)).sum())
    )
    cset = {
        **(out.get("connected_set") or {}),
        **(sets or {}),
        "meters_p50": int(med.meters_1ph + med.meters_3ph),
        "buildings_p50": int(med.buildings),
    }
    record = {
        "rule": PRUNE_RULE,
        "cable_m_design": round(sum(base.cable_m.values()), 1),
        "cable_m": round(total, 1),
        "route_m_design": round(base.union_m, 1),
        "route_m": round(med.union_m, 1),
        "drops_design": int(base.drops),
        "drops": int(med.drops),
        "meters_design": int(base.meters_1ph + base.meters_3ph),
        "meters": int(med.meters_1ph + med.meters_3ph),
        "feeders_emptied": len(lost),
        "buildings_beyond_p90_set": beyond,
        "check": "the design's own (voltage and loading at its P90 set)"
        if beyond == 0
        else f"{beyond} buildings beyond the P90 set the conductors were grown for connect "
        "here: the voltage check is the design's and may not hold",
    }
    return {
        **out,
        "cable_m": cable,
        "bill": bill,
        "lengths": lengths,
        "connected_set": cset,
        "pruned": record,
    }


def prune_layer(
    serial: SerialDesign,
    xy: np.ndarray,
    before: np.ndarray,
    after: np.ndarray,
    to_lonlat: Callable[[np.ndarray], np.ndarray],
) -> dict[str, Any]:
    """The LV edges the loop's pruning removes between two connected sets (and any it
    brings back), as lines in lon and lat, for the network page's overlay."""
    a = {int(i) for i in prune(serial, before).kept_edges}
    b = {int(i) for i in prune(serial, after).kept_edges}
    feats = []
    for change, rows in (("pruned", sorted(a - b)), ("added", sorted(b - a))):
        for i in rows:
            c, par = int(serial.fe_child[i]), int(serial.fe_parent[i])
            coords = to_lonlat(xy[[c, par]])
            feats.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [round(float(x), 7), round(float(y), 7)] for x, y in coords
                        ],
                    },
                    "properties": {
                        "change": change,
                        "feeder": int(serial.fe_feeder[i]),
                        "length_m": round(float(serial.fe_len[i]), 1),
                    },
                }
            )
    return {"type": "FeatureCollection", "features": feats}


def _keep_sets(serial: SerialDesign, classes: dict[str, int], cu: Customers) -> None:
    """What the affordability loop's prune needs besides the tree (design.npz)."""
    serial.classes = dict(classes)
    serial.design_set = np.asarray(cu.p50, dtype=bool).copy()
    serial.check_set = np.asarray(cu.p90, dtype=bool).copy()


def _reach_limit(p: Mapping[str, Any]) -> str:
    x = float(p["lv_max_reach_m"])
    return f"{x:g} m" if x > 0 else "none, the voltage and the losses alone"


def _reach(r: Route) -> float:
    """The farthest connection node from the power house along the route."""
    if not len(r.terminals):
        return 0.0
    return float(r.dist_to_root()[r.terminals].max())


def _motor_nodes(ctx: _Ctx) -> list[int]:
    """The connection nodes of the productive users' motors, for their starting check."""
    nodes = [int(ctx.r.building_node[int(m["building"])]) for m in ctx.cu.motors]
    return sorted({n for n in nodes if n >= 0})


def _site_peak(inp: NetworkInputs) -> float | None:
    """The site's design-year hourly peak, what the supply carries when a motor starts."""
    h = inp.hourly_load_kw
    return None if h is None or not len(h) else float(np.max(h))


def _v_at(check: Mapping[str, Any]) -> dict[int, float]:
    return {int(k): float(v) for k, v in (check.get("v_at_node") or {}).items()}


def _annual_losses(
    levels: Mapping[str, float],
    hourly: np.ndarray | None,
    flow_kw: float | None = None,
    ref_kw: float | None = None,
) -> float | None:
    if not levels or hourly is None or not len(hourly) or float(np.max(hourly)) <= 0:
        return None
    return float(load_losses_kw(levels, hourly, flow_kw or ref_kw or float(np.max(hourly))).sum())


def _flow_kw(el: Mapping[str, Any]) -> float:
    """The load an MV+LV design's P50 flows stand at: its clusters' coincident loads, one with no LV
    line at its busbar's."""
    return sum(
        float(x.get("coincident_load_kw") or x.get("busbar_load_kw") or 0.0) for x in el["lv_p50"]
    )


def _feeder_checks(
    ctx: _Ctx,
    rows: list[FeederRow],
    design: engine.Design,
    horizon: Mapping[str, Any],
    at50: Mapping[str, Any],
    flow_kw: float | None = None,
) -> list[FeederRow]:
    """Each feeder's row with its drop at the design-horizon load against the country's supply
    tolerance, its losses at the P50 peak and over the year (its share of the site's energy by its
    P50 load), and its loads' power factor. `design` holds the feeders the checks name (a cluster's
    own numbering), `rows` the same in order."""
    tol = float(ctx.p["lv_voltage_tolerance"])
    v_by = horizon.get("v_min_by_feeder") or {}
    loss_by = at50.get("losses_by_feeder_kw") or {}
    hourly, ref_kw, _ = _reported(ctx.inp)
    energy = float(np.sum(hourly)) if hourly is not None else 0.0
    total_kw = float(ctx.node_load.sum())
    out = []
    for row, f in zip(rows, design.feeders, strict=True):
        v = v_by.get(str(f.fid))
        drop = None if v is None else round(1.0 - float(v), 5)
        levels = loss_by.get(str(f.fid)) or {}
        annual = _annual_losses(levels, hourly, flow_kw, ref_kw)
        kw = float(ctx.node_load[f.loads].sum()) if f.loads else 0.0
        e_f = energy * kw / total_kw if total_kw > 0 else 0.0
        out.append(
            row.model_copy(
                update={
                    "v_min_pu_horizon": None if v is None else round(float(v), 5),
                    "voltage_drop_horizon": drop,
                    "within_country_limit": None if drop is None else drop <= tol + 1e-9,
                    "losses_peak_kw": None
                    if not levels
                    else round(float(levels.get("peak", 0.0)), 4),
                    "losses_annual_kwh": None if annual is None else round(annual, 1),
                    "losses_share": None if annual is None or e_f <= 0 else round(annual / e_f, 5),
                    "power_factor": checks.feeder_power_factor(
                        f.loads, ctx.node_load, ctx.dp.node_tan, float(ctx.p["power_factor"])
                    ),
                }
            )
        )
    return out


def _voltage_check(ctx: _Ctx, rows: list[FeederRow]) -> dict[str, Any]:
    """Every feeder against the country's supply tolerance, with where the tolerance came
    from."""
    edited = "block7.lv_voltage_tolerance" in (ctx.inp.assumptions or {})
    country = "lv_voltage_tolerance" in (ctx.inp.mv_country or {})
    basis = (
        "edited by the user"
        if edited
        else "the country table's"
        if country
        else "block 7's default, IEC 60038's 10% at the supply terminals (placeholder until the "
        "country table carries it)"
    )
    case = str((ctx.inp.horizon_case or {}).get("label") or HORIZON_FALLBACK)
    return checks.voltage_check(
        [x.model_dump() for x in rows],
        1.0 - float(ctx.p["v_min_pu"]),
        float(ctx.p["lv_voltage_tolerance"]),
        basis,
        case,
    )


def _feeder_rows(
    best: engine.Design, fam: tuple[Conductor, ...], transformer: int | None = None
) -> list[FeederRow]:
    fam_name = {i: c.name for i, c in enumerate(fam)}
    rows = []
    for f in best.feeders:
        mix: dict[str, float] = {}
        for ln in best.lines:
            if ln.feeder == f.fid:
                mix[fam_name[ln.conductor]] = round(
                    mix.get(fam_name[ln.conductor], 0.0) + ln.length_m, 1
                )
        rows.append(
            FeederRow(
                feeder=f.fid,
                customers=round(f.customers, 3),
                connection_nodes=len(f.loads),
                coincident_peak_kw=round(f.peak_kw, 4),
                length_m=round(sum(mix.values()), 1),
                conductors_m=mix,
                breaker_a=best.breakers_a.get(f.fid, 0.0),
                max_loading=round(
                    max((ln.loading for ln in best.lines if ln.feeder == f.fid), default=0.0), 4
                ),
                transformer=transformer,
            )
        )
    return rows


def _mv_summary(ctx: _Ctx, d: MvDesign) -> dict[str, Any]:
    """The MV+LV design in a few lines: its transformers, its MV line, its cost parts."""
    assert d.mv is not None
    names = {i: c.name for i, c in enumerate(MV_ACSR)}
    ratings = [c.rating for c in d.cells if c.rating is not None]
    # the design's own kind, and the small single-phase units of a three-phase design
    small = d.system == "three_phase"
    by_kva: dict[str, int] = {}
    by_kva_1ph: dict[str, int] = {}
    for c in sorted(d.cells, key=lambda c: c.rating or 0):
        if c.rating is None:
            continue
        into = by_kva_1ph if small and c.single_phase else by_kva
        into[str(c.rating)] = into.get(str(c.rating), 0) + 1
    xy = ctx.inp.to_lonlat(ctx.r.xy[[c.site for c in d.cells]]) if ctx.inp.to_lonlat else None
    return {
        "system": d.system,
        "transformers": len(ratings),
        "transformers_by_kva": by_kva,
        "single_phase_by_kva": by_kva_1ph,
        "transformer_kva_total": sum(ratings),
        "clusters": [
            {
                "node": c.site,
                "lon": None if xy is None else round(float(xy[i][0]), 7),
                "lat": None if xy is None else round(float(xy[i][1]), 7),
                "at_power_house": c.rating is None,
                "rating_kva": c.rating,
                "rating_p50_kva": c.rating_p50,
                "single_phase": c.single_phase,
                "phase_costs_usd": c.phase_costs or None,
                "kva_p50": c.kva_p50,
                "kva_p90": c.kva_p90,
                **({} if c.kva_day is None else {"kva_daytime": c.kva_day}),
                "customers_p50": c.customers_p50,
                "lv_feeders": None if c.grown is None else len(c.grown.feeders),
                "lv_cable_m": None
                if c.grown is None
                else round(sum(c.grown.cable_m().values()), 1),
                "lv_reach_m": c.reach_m,
            }
            for i, c in enumerate(d.cells)
        ],
        "lv_reach_max_m": max((c.reach_m for c in d.cells), default=0.0),
        "mv_route_m": d.mv_route_m,
        "mv_feeders": len(d.mv.feeders),
        "mv_cable_m": {names[ci]: round(m, 1) for ci, m in sorted(d.mv.cable_m().items())},
        "mv_v_min_pu": round(d.mv.v_min_pu, 5),
        "step_up_kva": d.step_up_kva,
        "head_kva_p90": d.head_kva_p90,
        "cost_parts_usd": d.costs,
    }


def _mv_result(
    ctx: _Ctx,
    base: NetworkResult,
    search: list[dict[str, Any]],
    d: MvDesign,
    job: MvJob,
    mv_record: dict[str, Any],
    timings: dict[str, Any],
    t0: float,
) -> NetworkResult:
    inp, p, r, cu, pp_ = ctx.inp, ctx.p, ctx.r, ctx.cu, ctx.pp_
    assert d.mv is not None
    assert d.mv_plain is not None
    fam = family(str(p["mode"]))  # the names; a single-phase cluster's differ in impedance
    # The transformers in the flow, before the design is written (a cluster may grow)
    tx = transformer_flow(r, d, job) if bool(p["transformer_flow"]) else None
    serial, classes = serialise_mv(r, d, cu.meters, cu.meters_3ph, pp_)
    _keep_sets(serial, classes, cu)
    full = prune(serial, np.ones(len(cu.ids), dtype=bool))
    med = prune(serial, cu.p50)
    keep_prof = bool(p["store_node_voltages"]) or ctx.dp.datasheet
    mv_prof: dict[str, dict[str, np.ndarray]] | None = {} if keep_prof else None
    el = electrical(r, d, job, nodes=_motor_nodes(ctx), profile=mv_prof, tx=tx)
    mv_drops = (
        _service_drops(ctx, serial, _pole_v((mv_prof or {}).get("p90_horizon") or {}))
        if ctx.dp.datasheet
        else {}
    )
    if mv_drops:
        el["line_losses_kw"] = _with_drops(el["line_losses_kw"], mv_drops)
    mv_node_voltages = (
        _store_profiles(serial, mv_prof, r.root)
        if mv_prof and bool(p["store_node_voltages"])
        else {}
    )
    mv_unbal = _unbalance_mv(ctx, d, job) if bool(p["unbalance_check"]) else {}
    spread, prune_ms = _spread(ctx, serial)
    ratio = med.poles / max(full.poles, 1e-9)
    poles_med = {k: round(v * ratio) for k, v in classes.items()}
    fam_names = {i: c.name for i, c in enumerate(fam)}
    cable = {
        fam_names[ci]: _v(m, "m", f"cost id {fam[ci].cost_id}; {fam[ci].basis}", digits=1)
        for ci, m in sorted(med.cable_m.items())
    }
    mv_names = dict(enumerate(MV_ACSR))
    mv_cable = {
        mv_names[ci].name: _v(
            m, "m", f"cost id {mv_names[ci].cost_id}; {mv_names[ci].basis}", digits=1
        )
        for ci, m in sorted(d.mv.cable_m().items())
    }
    feeder_rows: list[FeederRow] = []
    fams: dict[int, tuple[Conductor, ...]] = {}
    sources: dict[int, dict[str, Any]] = {}
    v_pre: dict[int, float] = {}
    offset = 0
    for i, c in enumerate(d.cells):
        assert c.grown is not None
        g = _renumber(c.grown, offset)
        cell_fam = lv_family(str(p["mode"]), c.single_phase)
        for f in g.feeders:
            fams[f.fid] = cell_fam
        if c.rating is not None and c.site != r.root:
            sources[c.site] = {"kva": float(c.rating), "single_phase": bool(c.single_phase)}
        v_pre.update(_v_at(el["lv_p50"][i]))
        offset += len(c.grown.feeders)
        rows_i = _feeder_rows(g, fam, transformer=i)
        feeder_rows += _feeder_checks(
            ctx,
            rows_i,
            c.grown,
            el["lv_p90"][i],
            el["lv_p50"][i],
            _flow_kw(el) if ctx.dp.loss_reference else None,
        )
    motors = checks.motor_starting(
        list(cu.motors),
        serial,
        fams,
        v_pre,
        sources,
        p,
        sum(float(x.get("coincident_load_kw") or 0.0) for x in el["lv_p50"]),
        r.root,
        _site_peak(inp),
        inp.motor_equipment,
        inp.unit_costs,
    )
    ratings = [c.rating for c in d.cells if c.rating is not None]
    # priced per kVA plus a fixed cost each, or each on its own row (the small units)
    per_kva = [
        c.rating
        for c in d.cells
        if c.rating is not None and tx_row(c.rating, c.single_phase) is None
    ]
    each: dict[str, list[int]] = {}
    for c in d.cells:
        rid = None if c.rating is None else tx_row(c.rating, c.single_phase)
        if rid is not None and c.rating is not None:
            each.setdefault(rid, []).append(c.rating)
    row = mv_line_row(d.system, float(p["mv_kv"]))
    mv_poles = d.mv_route_m / max(float(p["mv_span_m"]), 1.0)
    bill = _lv_bill(
        ctx,
        med,
        poles_med,
        offset,
        {
            "transformers_total": _v(
                len(ratings),
                "units",
                "pole-mounted, one per LV cluster away from the power house",
                0,
            ),
            "transformers": _v(
                len(per_kva),
                "units",
                "priced per kVA plus a fixed cost each (rows transformer and transformer_fixed)",
                0,
            ),
            "transformer_kva": _v(sum(per_kva), "kVA", "their ratings, summed", 0),
            **{
                rid: _v(
                    len(xs),
                    "units",
                    (
                        f"single-phase {xs[0]} kVA pole transformer with a 230 V LV network"
                        if "_1ph_" in rid
                        else f"three-phase {xs[0]} kVA pole transformer"
                    )
                    + f", priced each on row {rid}",
                    0,
                )
                for rid, xs in sorted(each.items())
            },
            "mv_route_m": _v(
                d.mv_route_m, "m", f"MV line, {d.system}, priced per km on row {row}", 1
            ),
            "mv_poles": _v(mv_poles, "poles", "in the MV line's per-km cost, for the record", 0),
            "step_up_kva": _v(
                d.step_up_kva or 0, "kVA", "step-up transformer at the power house", 0
            ),
            "mv_reclosers": _v(len(d.mv.feeders), "units", "one at the head of each MV feeder", 0),
        },
    )
    if mv_unbal:
        mv_unbal = {**mv_unbal, "by_feeder_horizon": unbalance.side_by_side(feeder_rows, mv_unbal)}
        bill = {**bill, "phase_allocation_planned": _phase_line(mv_unbal)}
    mv50, mv90 = el["mv_p50"], el["mv_p90"]
    p90_ok = el["lv_p90_status"] == "passes" and mv90.get("status") == "passes"
    meters_h = ctx.connected_set.get("meters_horizon_p90", ctx.connected_set["meters_p90"])
    # each cluster's LV is a run from its transformer, or from the power house's busbar (a
    # co-located transformer's included): flagged past the reach
    v_site = {x.get("site"): x.get("v_min_pu") for x in el["lv_p90"]}
    runs = [
        (
            "the power house" if c.site == r.root else f"the transformer at node {c.site}",
            float(c.reach_m),
            v_site.get(c.site),
            c.site == r.root,
        )
        for c in d.cells
    ]
    flagged, flag_notes = _beyond(runs, max(float(p["lv_max_reach_m"]), 0.0))
    horizon_check = {
        "status": "passes" if p90_ok else "fails",
        "v_min_pu": el["lv_v_min_p90_pu"],
        "max_loading": max((x.get("max_loading", 0.0) for x in el["lv_p90"]), default=0.0),
    }
    hourly, ref_kw, year = _reported(inp)
    flow = _flow_kw(el) if ctx.dp.loss_reference else None
    losses = _losses_mv(el, hourly, flow, ref_kw, year)
    layers = (
        {
            **_layers(inp, r, len(d.mv.feeders), serial, med, fam),
            **_mv_layers(inp, r, d),
        }
        if inp.to_lonlat is not None
        else {}
    )
    upsized = sum(1 for c in d.cells if c.rating is not None and c.rating != c.rating_p50)
    reuse = reused_m(med, pp_.reuse_existing)
    lv_full = sum(full.cable_m.values())
    return base.model_copy(
        update={
            "feeders_chosen": offset,
            "search": search,
            "feeders": feeder_rows,
            "lengths": {
                "cable_total_m": _v(sum(med.cable_m.values()), "m", "LV, per circuit", 1),
                "route_m": _v(med.union_m, "m", "LV route", 1),
                "cable_total_full_design_m": _v(lv_full, "m", "LV, to every potential customer", 1),
                "existing_reused_m": _v(reuse, "m", REUSED_NOTE[pp_.reuse_existing], 1),
                "per_service_drop_m": _v(
                    sum(med.cable_m.values()) / max(med.drops, 1), "m", f"LV; {PER_DROP_NOTE}", 2
                ),
                "mv_route_m": _v(d.mv_route_m, "m", "MV line", 1),
                "lv_reach_m": _v(
                    max((c.reach_m for c in d.cells), default=0.0),
                    "m",
                    "the longest LV reach along the route from a transformer (or the power "
                    f"house's busbar); the limit: {_reach_limit(p)}",
                    1,
                ),
            },
            "cable_m": cable,
            "mv_cable_m": mv_cable,
            "bill": bill,
            "electrical": {
                "case": "P50 connected set, on the design grown for P90; each LV network from "
                "its transformer's busbar at 1.0 pu (the off-load tap takes up the MV drop)",
                "v_min_pu": el["lv_v_min_pu"],
                "v_min_transformer_node": el["lv_v_min_site"],
                "max_loading": round(float(el["lv_max_loading"]), 5),
                "mv_v_min_pu": mv50.get("v_min_pu"),
                "mv_max_loading": mv50.get("max_loading"),
                "voltage_limit_pu": float(p["v_min_pu"]),
                "mv_voltage_limit_pu": float(p["mv_v_min_pu"]),
                "thermal_limit": float(p["thermal_limit"]),
                "p90_check": {
                    "status": "passes" if p90_ok else "fails",
                    "v_min_pu": el["lv_v_min_p90_pu"],
                    "mv_v_min_pu": mv90.get("v_min_pu"),
                    "meters": meters_h,
                },
                "horizon": _horizon(ctx, horizon_check, meters_h),
                "voltage_check": _voltage_check(ctx, feeder_rows),
                "motor_starting": motors,
                "lv_runs_beyond_reach": flagged,
                "colocated_transformers": list(d.colocated),
                **({"node_voltages": mv_node_voltages} if mv_node_voltages else {}),
                **({"unbalance": mv_unbal} if mv_unbal else {}),
                **({"service_drops": mv_drops} if mv_drops else {}),
                **({"transformers_in_flow": tx} if tx else {}),
            },
            "growth": {
                "rule": "each LV network grown on its route for the design-horizon load; each "
                "transformer sized for its cluster's P50 load then upsized for that load; the "
                "MV line grown for it",
                "transformers_upsized": upsized,
                "mv_cable_plain_m": {
                    MV_ACSR[ci].name: round(m, 1) for ci, m in sorted(d.mv_plain.cable_m().items())
                },
                "mv_cable_grown_m": {
                    MV_ACSR[ci].name: round(m, 1) for ci, m in sorted(d.mv.cable_m().items())
                },
            },
            "connected_set": ctx.connected_set,
            "losses": losses,
            "protection": {
                **_protection(inp.configuration),
                "mv": "a recloser at the head of each MV feeder, fuse cutouts and surge arresters "
                "at each transformer (in its fixed cost)",
            },
            "mv_option": mv_record,
            "spread": spread,
            "notes": [
                *_notes(ctx, False),
                f"MV+LV: {len(ratings)} transformers on {d.mv_route_m / 1000:.2f} km of "
                f"{d.system.replace('_', '-')} MV line, chosen over the LV-only design on "
                "cost (mv_option.comparison)",
                *flag_notes,
            ],
            "layers": layers,
            "serial": serial,
            "timings": {
                **timings,
                "prune_ms": round(prune_ms, 3),
                "total_s": round(time.perf_counter() - t0, 3),
            },
        }
    )


def _losses_mv(
    el: dict[str, Any],
    hourly: np.ndarray | None,
    flow_kw: float | None = None,
    ref_kw: float | None = None,
    year: int | None = None,
) -> dict[str, Value]:
    """Line and transformer load losses at the three load levels, on the load's own
    year as for LV, plus the transformers' no-load losses every hour; the year's
    losses split into load (lines and the transformers' copper) and no load (the
    transformers' iron)."""
    levels = ("peak", "half", "fifth")
    tx = {k: float(el["transformer_load_losses_kw"][k]) for k in levels}
    lk = {k: el["line_losses_kw"][k] + tx[k] for k in levels}
    out = _losses(lk, hourly, flow_kw, ref_kw, year)
    no_load = float(el["transformer_no_load_kw"])
    out["no_load_kw"] = _full(no_load, "kW", "the transformers' iron losses, every hour")
    if "annual_kwh" in out and hourly is not None:
        load_kwh = float(out["annual_kwh"].value or 0.0)
        tx_part = _losses(tx, hourly, flow_kw, ref_kw).get("annual_kwh")
        tx_kwh = float(tx_part.value or 0.0) if tx_part is not None else 0.0
        iron = no_load * len(hourly)
        annual = load_kwh + iron
        energy = max(float(np.sum(hourly)), 1e-9)
        out["annual_kwh"] = _v(
            annual,
            "kWh/year",
            "lines and transformers: three power flows on the load's year"
            if year is None
            else f"lines and transformers: three power flows on {_plant_words(year)}",
        )
        out["share"] = _v(annual / energy, "share", "of the energy delivered", 6)
        out["load_annual_kwh"] = _v(
            load_kwh, "kWh/year", "load losses: the lines and the transformers' copper"
        )
        out["line_annual_kwh"] = _v(load_kwh - tx_kwh, "kWh/year", "of which in the lines")
        out["transformer_load_annual_kwh"] = _v(
            tx_kwh, "kWh/year", "of which in the transformers' windings"
        )
        out["no_load_annual_kwh"] = _v(
            iron, "kWh/year", "no-load losses: the transformers' iron, every hour of the year"
        )
        out["load_share"] = _v(load_kwh / energy, "share", "of the energy delivered", 6)
        out["no_load_share"] = _v(iron / energy, "share", "of the energy delivered", 6)
    return out


def _mv_layers(inp: NetworkInputs, r: Route, d: MvDesign) -> dict[str, Any]:
    to = inp.to_lonlat
    assert to is not None
    assert d.mv is not None
    cond: dict[int, int] = {}
    for ln in d.mv.lines:
        for a in ln.nodes[:-1]:
            cond[a] = ln.conductor
    feats = []
    for e in d.mv_edges:
        coords = to(r.xy[[e, int(r.parent[e])]])
        feats.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(float(x), 7), round(float(y), 7)] for x, y in coords],
                },
                "properties": {"conductor": MV_ACSR[cond.get(e, 0)].name, "system": d.system},
            }
        )
    pts = []
    for c in d.cells:
        if c.rating is None:
            continue
        x, y = to(r.xy[[c.site]])[0]
        pts.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(x), 7), round(float(y), 7)],
                },
                "properties": {
                    "rating_kva": c.rating,
                    "phases": 1 if c.single_phase else 3,
                    "kva_p50": c.kva_p50,
                    "customers_p50": c.customers_p50,
                },
            }
        )
    return {
        "mv_line": {"type": "FeatureCollection", "features": feats},
        "transformers": {"type": "FeatureCollection", "features": pts},
    }


def _band(x: np.ndarray) -> Band:
    p10, p50, p90 = np.percentile(x, [10, 50, 90])
    return Band(p10=round(float(p10), 3), p50=round(float(p50), 3), p90=round(float(p90), 3))


def _protection(configuration: str) -> dict[str, Any]:
    if configuration == "grid_connected":
        return {"mode": "grid_connected", "status": "not computed"}
    return {
        "mode": "islanded",
        "status": "islanded protection check pending",
        "note": "the islanded short-circuit check needs a source model that is not in this "
        "version; the ratio against a grid source is given for reference only",
    }


def load_losses_kw(
    levels: Mapping[str, float], load_kw: np.ndarray, reference_kw: float
) -> np.ndarray:
    """The load losses (the lines and the transformers' windings) at each hour's load: the
    least-squares quadratic on no loss at no load and the three power flows at a fifth, half and all
    of the peak, read at the hour's load as a share of `reference_kw`, the peak those power flows
    stand for. Block 6 serves them with the no-load losses on top.

    The fit is on the same four shares every time, so its coefficients are fixed combinations of the
    three losses (the normal equations solved exactly, over 517), worked in plain floats in a fixed
    order. `np.polyfit` went through LAPACK, whose answer moves in the last bits with the CPU's
    kernels; block 6's LP has many equally cheap dispatches, and those bits chose another one, a
    dollar of lifetime cost apart."""
    fifth = float(levels.get("fifth", 0.0))
    half = float(levels.get("half", 0.0))
    peak = float(levels.get("peak", 0.0))
    a2 = (965.0 * peak - 575.0 * fifth - 1700.0 * half) / 517.0
    a1 = (775.0 * fifth + 3640.0 * half - 941.0 * peak) / 1034.0
    a0 = (150.0 * fifth - 96.0 * half + 18.0 * peak) / 517.0
    f = np.asarray(load_kw, dtype=np.float64) / max(float(reference_kw), 1e-9)
    out: np.ndarray = np.clip((a2 * f + a1) * f + a0, 0.0, None)
    return out


def _plant_words(year: int) -> str:
    return f"year {year}'s load, the year the plant is sized for"


def _reported(inp: NetworkInputs) -> tuple[np.ndarray | None, float | None, int | None]:
    """The hourly load the reported losses are read on, the peak its hours are read
    against, and its year: the plant's year where it is set (`losses_year`), against the
    design year's highest hourly load as block 6 reads them; else the design year's own."""
    h = inp.hourly_load_kw
    if inp.losses_load_kw is None or inp.losses_year is None or h is None or not len(h):
        return h, None, None
    return np.asarray(inp.losses_load_kw, dtype=np.float64), float(np.max(h)), inp.losses_year


def _losses(
    lk: dict[str, float],
    hourly: np.ndarray | None,
    flow_kw: float | None = None,
    ref_kw: float | None = None,
    year: int | None = None,
) -> dict[str, Value]:
    """Losses at the three load levels of the P50 set on the finished conductors, and over the year
    on the load's own shape, each hour as a share of `flow_kw`, the load the flows stood at,
    or of `ref_kw`, the design year's highest hourly load where another year's load is read, or of
    the highest hourly load without either. `year` names the plant's year when the load is its."""
    if not lk:
        return {}
    # unrounded: block 6 serves the losses it reads from these
    out = {
        "peak_kw": _full(lk.get("peak", 0.0), "kW"),
        "half_load_kw": _full(lk.get("half", 0.0), "kW"),
        "fifth_load_kw": _full(lk.get("fifth", 0.0), "kW"),
    }
    if hourly is not None and len(hourly) and float(np.max(hourly)) > 0:
        if flow_kw:
            out["reference_peak_kw"] = _full(
                flow_kw, "kW", "the P50 coincident design load the three flows stand at"
            )
        ref = flow_kw or ref_kw or float(np.max(hourly))
        annual = float(load_losses_kw(lk, hourly, ref).sum())
        energy = float(np.sum(hourly))
        out["annual_kwh"] = _v(
            annual,
            "kWh/year",
            "three power flows on the load's own year"
            if year is None
            else f"three power flows on {_plant_words(year)}",
        )
        out["share"] = _v(annual / max(energy, 1e-9), "share", "of the energy delivered", 6)
    return out


def _layers(
    inp: NetworkInputs,
    r: Route,
    feeders: int,
    s: SerialDesign,
    med: Any,
    fam: tuple[Conductor, ...],
) -> dict[str, Any]:
    """GeoJSON dicts in lon and lat: backbone lines by feeder and conductor, drops,
    connection nodes, the power house, unreachable buildings."""
    to = inp.to_lonlat
    assert to is not None
    kept = {int(i) for i in med.kept_edges}
    feats = []
    for i in sorted(kept):
        c, par = int(s.fe_child[i]), int(s.fe_parent[i])
        coords = to(r.xy[[c, par]])
        feats.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(float(x), 7), round(float(y), 7)] for x, y in coords],
                },
                "properties": {
                    "feeder": int(s.fe_feeder[i]),
                    "conductor": fam[int(s.fe_cond[i])].name,
                    "kind": s.edge_kind.get(c, ""),
                },
            }
        )
    backbone = {"type": "FeatureCollection", "features": feats}
    cu = inp.customers
    drops = []
    for bi in np.flatnonzero((r.building_node >= 0) & cu.p50):
        a = cu.lonlat[bi]
        b = to(r.xy[[int(r.building_node[bi])]])[0]
        drops.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [round(float(a[0]), 7), round(float(a[1]), 7)],
                        [round(float(b[0]), 7), round(float(b[1]), 7)],
                    ],
                },
                "properties": {"id": str(cu.ids[bi]), "drop_m": round(float(r.drop_m[bi]), 1)},
            }
        )
    root = to(r.xy[[r.root]])[0]
    unreach = {u["building_id"]: u["reason"] for u in r.unreachable}
    upts = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(float(cu.lonlat[i][0]), 7), round(float(cu.lonlat[i][1]), 7)],
            },
            "properties": {"id": str(cu.ids[i]), "reason": unreach[str(cu.ids[i])]},
        }
        for i in range(len(cu.ids))
        if str(cu.ids[i]) in unreach
    ]
    return {
        "backbone": backbone,
        "drops": {"type": "FeatureCollection", "features": drops},
        "power_house": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [round(float(root[0]), 7), round(float(root[1]), 7)],
                    },
                    "properties": {"feeders": feeders},
                }
            ],
        },
        "unreachable": {"type": "FeatureCollection", "features": upts},
    }
