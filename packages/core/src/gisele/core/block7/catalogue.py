"""Conductors and breakers for block 7.

Resistances are the IEC 60228 class 2 maxima for aluminium at 20 degrees C, the basis pandapower's
own NAYY types use; the ABC reactance and current ratings are typical values for NF C 33-209 cables
in free air at 30 degrees C. All tagged default until the country row replaces them (the datasheet
host tried could not be reached).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

ABC_BASIS = (
    "ABC 0.6/1 kV, R: IEC 60228 aluminium class 2 at 20 C; X and rating: typical NF C 33-209 "
    "values in free air at 30 C; placeholder until the country row"
)
NAYY_BASIS = (
    "NAYY 0.6/1 kV underground family of the ported engine (gisele-local v0.7.2), pandapower's "
    "standard types; NAVY 4x70 as defined in the port"
)


@dataclass(frozen=True)
class Conductor:
    name: str
    family: str  # abc (overhead LV), nayy (underground LV), acsr (overhead MV)
    r_ohm_km: float
    x_ohm_km: float
    c_nf_km: float
    i_max_a: float
    cost_id: str | None  # the cost catalogue row block 8 prices it with
    basis: str

    @property
    def line_type(self) -> str:
        return "cs" if self.family == "nayy" else "ol"


ABC: tuple[Conductor, ...] = (
    Conductor("ABC 4x16", "abc", 1.910, 0.10, 12.0, 75.0, "lv_abc_4x16", ABC_BASIS),
    Conductor("ABC 4x35", "abc", 0.868, 0.10, 12.0, 138.0, "lv_abc_4x35", ABC_BASIS),
    Conductor("ABC 4x50", "abc", 0.641, 0.10, 12.0, 168.0, "lv_abc_4x50", ABC_BASIS),
    Conductor("ABC 4x70", "abc", 0.443, 0.10, 12.0, 213.0, "lv_abc_4x70", ABC_BASIS),
    Conductor("ABC 4x95", "abc", 0.320, 0.10, 12.0, 258.0, "lv_abc_4x95", ABC_BASIS),
)
NAYY: tuple[Conductor, ...] = (
    Conductor("NAYY 4x50 SE", "nayy", 0.642, 0.083, 210.0, 141.0, "lv_ug_nayy_4x50", NAYY_BASIS),
    Conductor("NAVY 4x70 SE", "nayy", 0.4442, 0.0823, 210.0, 176.0, "lv_ug_navy_4x70", NAYY_BASIS),
    Conductor("NAYY 4x120 SE", "nayy", 0.225, 0.080, 264.0, 246.0, "lv_ug_nayy_4x120", NAYY_BASIS),
    Conductor("NAYY 4x150 SE", "nayy", 0.208, 0.080, 261.0, 276.0, "lv_ug_nayy_4x150", NAYY_BASIS),
)
# the ported engine's breaker ratings (A)
BREAKERS: tuple[float, ...] = (60, 100, 160, 200, 250, 400, 630, 800)

# The MV backbone option: overhead ACSR on the three sizes rural MV lines use most, priced per km of
# three conductors (a single-phase line strings two, SWER one); the line's poles, insulators and
# labour are in the per-km line row of the system (the grid-extension rows), which covers the
# smallest size, so a larger size adds only its conductor's difference.
ACSR_BASIS = (
    "ACSR overhead conductor, BS 215-2 sizes: R the DC resistance at 20 C; X at about 1.2 m "
    "flat spacing and the ratings typical values; placeholder until the country row"
)
MV_ACSR: tuple[Conductor, ...] = (
    Conductor(
        "ACSR 25 Gopher", "acsr", 1.093, 0.39, 9.5, 120.0, "mv_conductor_acsr_25", ACSR_BASIS
    ),
    Conductor(
        "ACSR 50 Rabbit", "acsr", 0.5426, 0.37, 9.8, 180.0, "mv_conductor_acsr_50", ACSR_BASIS
    ),
    Conductor(
        "ACSR 100 Dog", "acsr", 0.2733, 0.35, 10.2, 280.0, "mv_conductor_acsr_100", ACSR_BASIS
    ),
)
MV_SYSTEMS = ("three_phase", "single_phase", "swer")
MV_LINE_ROW = {
    ("three_phase", True): "minigrid_mv_line_33kv",  # 22 kV and above
    ("three_phase", False): "minigrid_mv_line_11kv",
    ("single_phase", True): "minigrid_mv_line_single_phase",
    ("single_phase", False): "minigrid_mv_line_single_phase",
    ("swer", True): "minigrid_swer_line",
    ("swer", False): "minigrid_swer_line",
}
MV_WIRES = {"three_phase": 3, "single_phase": 2, "swer": 1}
# Carson's earth-return resistance, pi^2 f 1e-4 ohm/km at 50 Hz, and a typical SWER
# loop reactance (the earth return is deep); placeholders
EARTH_RETURN_OHM_KM = 0.0493
SWER_X_OHM_KM = 0.75

# Pole-mounted distribution transformers (kVA), three-phase and single-phase (SWER and single-phase
# MV), and the step-up at the power house; standard ratings. The small single-phase units also serve
# the small clusters of a three-phase MV design, connected across two phases with a 230 V LV
# network, where that is cheaper and passes; the small units of both kinds (three-phase 10 and 16
# kVA) are each priced as installed on their own catalogue row.
TX_3PH_SMALL: tuple[int, ...] = (10, 16)
TX_3PH_KVA: tuple[int, ...] = (*TX_3PH_SMALL, 25, 50, 100, 160, 200, 250, 315)
TX_1PH_SMALL: tuple[int, ...] = (5, 10, 16)
TX_1PH_KVA: tuple[int, ...] = (*TX_1PH_SMALL, 25, 50)
STEP_UP_3PH_KVA: tuple[int, ...] = (50, 100, 160, 250, 400, 630, 800, 1000, 1250, 1600, 2000)
STEP_UP_1PH_KVA: tuple[int, ...] = (25, 50, 100, 150, 200)
# IS 1180 (Part 1):2014 with Amendment No. 4 (March 2021), maximum total losses at 50 and 100
# percent load, energy efficiency level 1 (the least efficient allowed), split into no load and load
# at the rating with NLL = (4/3) TL50 - (1/3) TL100 and FLL = TL100 - NLL (no-load losses constant,
# load losses with the square of the load). Every unit comes from this one standard: Table 3 for
# three-phase 16 to 200 kVA, Table 6 for 250 to 2 500 kVA (the step-ups), Table 9 for single-phase 5
# to 100 kVA. The amendment gives the 11 kV class; the 22 and 33 kV classes use the same figures
# (the base standard's allowance for them is not in the copy read).
IS1180 = (
    "IS 1180 (Part 1):2014 Amendment No. 4 (March 2021), Tables 3, 6 and 9, energy "
    "efficiency level 1, maximum total losses at 50 and 100 percent load split into no load "
    "and load; the 11 kV class figures, used for 22 and 33 kV too; copy at "
    "mjp.maharashtra.gov.in; cross-checked against 10 CFR 431.196(b)(2), whose minimum "
    "efficiencies at half load allow within about 10 percent of the same totals"
)
# (rating kVA): (maximum total loss at 50 percent load, at 100 percent load), W
IS1180_TABLE3: dict[int, tuple[float, float]] = {
    16: (135.0, 440.0),
    25: (190.0, 635.0),
    63: (340.0, 1140.0),
    100: (475.0, 1650.0),
    160: (670.0, 1950.0),
    200: (780.0, 2300.0),
}
IS1180_TABLE6: dict[int, tuple[float, float]] = {
    250: (980.0, 2930.0),
    315: (1025.0, 3100.0),
    400: (1225.0, 3450.0),
    500: (1510.0, 4300.0),
    630: (1860.0, 5300.0),
    800: (2287.0, 6403.0),
    1000: (2790.0, 7700.0),
    1250: (3300.0, 9200.0),
    1600: (4200.0, 11800.0),
    2000: (5050.0, 15000.0),
    2500: (6150.0, 18500.0),
}
IS1180_TABLE9: dict[int, tuple[float, float]] = {
    5: (35.0, 95.0),
    10: (60.0, 170.0),
    16: (82.0, 224.0),
    25: (110.0, 300.0),
    50: (210.0, 590.0),
    75: (310.0, 880.0),
    100: (410.0, 1140.0),
}


def _split(tl50: float, tl100: float) -> tuple[float, float]:
    no_load = (4.0 * tl50 - tl100) / 3.0
    return no_load, tl100 - no_load


def split_losses(tl50: float, tl100: float) -> tuple[float, float]:
    """(no-load W, load-loss W at the rating) from the totals at half and full load."""
    no_load, load = _split(tl50, tl100)
    return round(no_load, 1), round(load, 1)


def _between(kva: int, table: dict[int, tuple[float, float]]) -> tuple[float, float]:
    """A rating the standard does not list, on the power law through its two listed
    neighbours (each loss on its own exponent)."""
    below = max(k for k in table if k < kva)
    above = min(k for k in table if k > kva)
    lo, hi = _split(*table[below]), _split(*table[above])
    t = math.log(kva / below) / math.log(above / below)
    return (
        round(lo[0] * (hi[0] / lo[0]) ** t, 1),
        round(lo[1] * (hi[1] / lo[1]) ** t, 1),
    )


_IS1180_3PH = {**IS1180_TABLE3, **IS1180_TABLE6}
# three-phase units and the step-ups: (no-load W, load-loss W at the rating). The
# ratings this tool uses that IS 1180 does not list take the power law between their
# listed neighbours (50 kVA between 25 and 63, 150 kVA between 100 and 160); 10 kVA, a
# non-preferred rating below the table, scales from the 16 kVA row, no load by
# (S/16)^0.5 and load by (S/16)^0.75
TX_LOSSES_W: dict[int, tuple[float, float]] = {
    **{k: split_losses(*v) for k, v in _IS1180_3PH.items()},
    50: _between(50, _IS1180_3PH),
    150: _between(150, _IS1180_3PH),
}
_p0, _pk = _split(*IS1180_TABLE3[16])
TX_LOSSES_W[10] = (round(_p0 * (10 / 16) ** 0.5, 1), round(_pk * (10 / 16) ** 0.75, 1))
TX_LOSSES_W = dict(sorted(TX_LOSSES_W.items()))
# single-phase distribution units: IS 1180 Table 9 (single-phase step-ups above 100 kVA
# take the three-phase row of their rating)
TX_1PH_LOSSES_W: dict[int, tuple[float, float]] = {
    k: split_losses(*v) for k, v in IS1180_TABLE9.items()
}
TX_LOSSES_BASIS = (
    IS1180 + "; three-phase 50 and 150 kVA, ratings the standard does not list, on the "
    "power law between their listed neighbours; three-phase 10 kVA scaled from the 16 kVA "
    "row; single-phase step-ups above 100 kVA on the three-phase row of their rating"
)
EN_50464_1_W: dict[int, tuple[float, float]] = {
    25: (63.0, 700.0),
    50: (90.0, 1100.0),
    100: (145.0, 1750.0),
    150: (200.0, 2250.0),
    160: (210.0, 2350.0),
    200: (250.0, 2800.0),
    250: (300.0, 3250.0),
    315: (360.0, 3900.0),
    400: (430.0, 4600.0),
    630: (600.0, 6500.0),
    800: (650.0, 8400.0),
    1000: (770.0, 10500.0),
    1250: (950.0, 13500.0),
    1600: (1200.0, 17000.0),
    2000: (1450.0, 21000.0),
}


def tx_losses(rating: int, single_phase: bool = False) -> tuple[float, float]:
    """(no-load W, load-loss W at the rating) of a distribution unit."""
    table = TX_1PH_LOSSES_W if single_phase else TX_LOSSES_W
    return table.get(rating, TX_LOSSES_W.get(rating, (0.0, 0.0)))


def tx_row(rating: int | None, single_phase: bool = False) -> str | None:
    """The cost catalogue row of a small unit, priced each as installed (the other
    ratings are priced per kVA plus a fixed cost each)."""
    if single_phase and rating in TX_1PH_SMALL:
        return f"transformer_1ph_{rating}kva"
    if not single_phase and rating in TX_3PH_SMALL:
        return f"transformer_3ph_{rating}kva"
    return None


def mv_family(system: str) -> tuple[Conductor, ...]:
    """The MV conductors as the balanced flow sees them: a single-phase line between
    two phases as its three-phase equivalent (impedance x 2, rating / sqrt 3 at the
    line voltage); SWER at sqrt 3 times its phase-to-earth voltage (impedance x 3 with
    the earth return, rating / 3)."""
    if system == "single_phase":
        k = math.sqrt(3.0)
        return tuple(
            replace(c, r_ohm_km=2 * c.r_ohm_km, x_ohm_km=2 * c.x_ohm_km, i_max_a=c.i_max_a / k)
            for c in MV_ACSR
        )
    if system == "swer":
        return tuple(
            replace(
                c,
                r_ohm_km=3 * (c.r_ohm_km + EARTH_RETURN_OHM_KM),
                x_ohm_km=3 * SWER_X_OHM_KM,
                i_max_a=c.i_max_a / 3.0,
            )
            for c in MV_ACSR
        )
    return MV_ACSR


def single_phase_lv(fam: tuple[Conductor, ...]) -> tuple[Conductor, ...]:
    """LV behind a single-phase transformer, phase to neutral at 230 V, as its
    three-phase equivalent at 400 V (impedance x 6, rating / 3)."""
    return tuple(
        replace(c, r_ohm_km=6 * c.r_ohm_km, x_ohm_km=6 * c.x_ohm_km, i_max_a=c.i_max_a / 3.0)
        for c in fam
    )


def smallest_rating(kva: float, ratings: tuple[int, ...], limit: float) -> int | None:
    """The smallest standard rating that carries `kva` at the loading limit, or None."""
    for r in ratings:
        if kva <= r * limit + 1e-9:
            return r
    return None


# Service drops, design defaults the user can edit (block7.max_drop_m, block7.drop_target_m) and the
# country table will override. The preferred length was added without being asked: with the maximum
# alone the connection-node cover minimises poles and drops run to 100 m (58 m on average on the
# synthetic village); a road pole within the preferred length is chosen first.
MAX_DROP_M = 100.0
MAX_DROP_BASIS = "maximum service drop, tagged default until a public source is pinned"
DROP_TARGET_M = 40.0
DROP_TARGET_BASIS = (
    "preferred service-drop length: road poles within it are chosen first, the maximum drop "
    "covers the rest; a design default without a published source (utility standards differ), "
    "tagged default until the country table carries one"
)


def family(mode: str) -> tuple[Conductor, ...]:
    """Overhead designs use ABC, underground designs the NAYY family."""
    return NAYY if mode == "underground" else ABC


def smallest_breaker(current_a: float) -> float | None:
    """The smallest breaker rated for the current, or None past the largest (no crash)."""
    for b in BREAKERS:
        if b >= current_a:
            return float(b)
    return None


def smallest_conductor(fam: tuple[Conductor, ...], current_a: float) -> int | None:
    """Index of the smallest conductor rated for the current, or None when none is."""
    for i, c in enumerate(fam):
        if c.i_max_a >= current_a:
            return i
    return None
