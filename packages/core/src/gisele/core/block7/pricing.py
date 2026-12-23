"""What block 7's searches minimise, at the cost catalogue's central unit costs.

Block 8 prices the finished bill of quantities; these are the lighter costs block 7 compares designs
on: the LV feeder-count search (cable by type and a breaker per feeder, the route being the same for
every count) and the LV-only against MV+LV comparison, which adds the poles, since the MV line's
per-km cost carries its own. A catalogue row that is missing (a bare test) falls back to the
catalogue's central value.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from gisele.core.block7.catalogue import MV_ACSR, MV_LINE_ROW, MV_WIRES, Conductor, tx_row

# the catalogue rows block 7 reads besides the LV cables (lv_*): an edit of any of them
# re-runs block 7 and the connection cost cap, an edit of any other row does not
BLOCK7_ROWS = (
    "breaker_feeder",
    "pole_wood_9m",
    "pole_hardware",
    "drop_cable",
    "drop_fittings",
    "trenching",
    "minigrid_mv_line_33kv",
    "minigrid_mv_line_11kv",
    "minigrid_swer_line",
    "minigrid_mv_line_single_phase",
    "mv_conductor_acsr_25",
    "mv_conductor_acsr_50",
    "mv_conductor_acsr_100",
    "transformer",
    "transformer_fixed",
    "transformer_1ph_5kva",
    "transformer_1ph_10kva",
    "transformer_1ph_16kva",
    "transformer_3ph_10kva",
    "transformer_3ph_16kva",
    "step_up_transformer",
    "mv_recloser",
)

# the conductors a sourced MV line row's printed total covers: Uganda NES 2021's 33 kV package names
# a 100 mm2 AAAC conductor, so ACSR 25, 50 and 100 take the package rate as it stands, with no step
# over ACSR 25 and no downgrade credit
PACKAGE_CONDUCTORS = ("mv_conductor_acsr_25", "mv_conductor_acsr_50", "mv_conductor_acsr_100")

# the catalogue's central values, for a run without a catalogue (tests)
FALLBACK = {
    "breaker_feeder": 200.0,
    "pole_wood_9m": 150.0,
    "pole_hardware": 40.0,
    "minigrid_mv_line_33kv": 15000.0,  # catalogue v7
    "minigrid_mv_line_11kv": 11000.0,
    "minigrid_swer_line": 6000.0,
    "minigrid_mv_line_single_phase": 9000.0,
    "mv_conductor_acsr_25": 1500.0,
    "mv_conductor_acsr_50": 2500.0,
    "mv_conductor_acsr_100": 4500.0,
    "transformer": 80.0,
    "transformer_fixed": 2500.0,
    "transformer_1ph_5kva": 1800.0,  # catalogue v4
    "transformer_1ph_10kva": 2200.0,
    "transformer_1ph_16kva": 2600.0,
    "transformer_3ph_10kva": 3300.0,  # catalogue v5
    "transformer_3ph_16kva": 3800.0,
    "step_up_transformer": 100.0,
    "mv_recloser": 15000.0,
    "drop_cable": 1.8,
    "drop_fittings": 30.0,
    "trenching": 10.0,
}


def cost_of(costs: Mapping[str, float], rid: str) -> float:
    return float(costs[rid]) if rid in costs else FALLBACK[rid]


def unit_cost(fam: tuple[Conductor, ...], ci: int, costs: Mapping[str, float]) -> float:
    """USD per metre of conductor `ci`: its catalogue row, else the next larger size
    that has one, else the largest priced size below it (sizes the catalogue does not
    price yet, such as NAVY 4x70, are never cheaper than a smaller priced one)."""
    for c in fam[ci:]:
        if c.cost_id and c.cost_id in costs:
            return float(costs[c.cost_id])
    for c in reversed(fam[:ci]):
        if c.cost_id and c.cost_id in costs:
            return float(costs[c.cost_id])
    return 10.0  # no catalogue at all (a bare test): every size costs the same


def design_cost(d: Any, fam: tuple[Conductor, ...], costs: Mapping[str, float]) -> float:
    """What the feeder-count search minimises: cable by type plus a breaker per feeder."""
    total = float(sum(m * unit_cost(fam, ci, costs) for ci, m in d.cable_m().items()))
    total += len(d.feeders) * float(costs.get("breaker_feeder", 200.0))
    return total


def pole_unit(costs: Mapping[str, float]) -> float:
    """An LV pole with its hardware (block 8's default wood pole)."""
    return cost_of(costs, "pole_wood_9m") + cost_of(costs, "pole_hardware")


def transformer_cost(rating: int, costs: Mapping[str, float], single_phase: bool = False) -> float:
    """A pole-mounted transformer as installed: a small unit (single-phase 5 to 16 kVA,
    three-phase 10 and 16 kVA) on its own row, any other rating per kVA plus the fixed
    cost each (structure, fuse cutouts, surge arresters, earthing, LV board)."""
    row = tx_row(rating, single_phase)
    if row is not None:
        return cost_of(costs, row)
    return rating * cost_of(costs, "transformer") + cost_of(costs, "transformer_fixed")


def mv_line_row(system: str, mv_kv: float) -> str:
    return MV_LINE_ROW[(system, mv_kv >= 22.0)]


def mv_line_cost(
    d: Any,
    system: str,
    mv_kv: float,
    costs: Mapping[str, float],
    package_rows: Collection[str] = (),
) -> float:
    """The MV line: the system's per-km line row (poles, insulators, labour and the smallest
    conductor) on every km, plus a larger conductor's difference over the smallest for the wires the
    system strings. On a row in `package_rows`, a sourced printed total for a whole line, the
    conductors it covers add nothing: the selection is block 7's electrical choice, the price the
    row's."""
    row = mv_line_row(system, mv_kv)
    per_km = cost_of(costs, row)
    base = cost_of(costs, str(MV_ACSR[0].cost_id))
    wires = MV_WIRES[system] / 3.0
    package = row in package_rows
    total = 0.0
    for ci, m in d.cable_m().items():
        cid = str(MV_ACSR[ci].cost_id)
        extra = 0.0
        if not (package and cid in PACKAGE_CONDUCTORS):
            extra = max(cost_of(costs, cid) - base, 0.0) * wires
        total += m / 1000.0 * (per_km + extra)
    return total
