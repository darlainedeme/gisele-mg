"""Each asset is worth its purchase cost times the share of its life left at the end of the last
year, on a straight line. The purchase cost is block 8's amount for the line: the hardware, with no
installation labour, design, contingency, duty or VAT, none of which is recovered. A line block 8
replaces takes its last purchase and the life block 8 replaced it by; the others take the
catalogue's life for their kind (`LIFE_ROWS`). A line whose kind has no life in the catalogue is
worth nothing at the end, and is named, so the total reads low rather than resting on an unsourced
life. A purchase in an operating year is used from that year, as the grid-arrival book value counts
it (`cashflow._left`).

The value enters the project's and the equity's cash flow in the last year. It is never in the
cash available for debt service, so no loan is sized on it, nor in the operating account: it lowers
the grant, not the running subsidy. No tax is taken on it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

RULE = (
    "each asset at its purchase cost (no labour, soft cost or tax) times the share of its life "
    "left at the end of the last year, on a straight line; a line with no life in "
    "the catalogue is worth nothing"
)

# block 8's lines by the catalogue row of their life: the modules with their frames and DC
# cabling; the poles with what stands on them, and the MV line, poles and conductor in one price;
# the LV and service cables. Our reading (D): the catalogue's lives name the kind, not the line
LIFE_ROWS: dict[str, tuple[str, ...]] = {
    "life_pv": ("pv_module", "pv_mounting", "pv_dc_bos"),
    "life_poles": (
        "pole_wood_9m",
        "pole_concrete_9m",
        "pole_hardware",
        "stay",
        "earthing_pole",
        "minigrid_mv_line_33kv",
        "minigrid_mv_line_11kv",
    ),
    "life_cable": ("lv_abc_", "lv_abc1_", "drop_cable"),
    "life_meter": ("meter_1ph", "meter_3ph", "meter_anchor"),
    "life_inverter": ("inverter_pv", "battery_inverter"),
}
# a line bought again with another: its purchases and its life are the other's
WITH = {"battery_bms_enclosure": ("battery_lfp", "battery_leadacid")}
# not assets
NOT_ASSETS = ("soft", "taxes")


def life_row(line: str) -> str | None:
    """The catalogue row of a line's life; None where the catalogue names none."""
    for row, names in LIFE_ROWS.items():
        for name in names:
            if line == name or (name.endswith("_") and line.startswith(name)):
                return row
    return None


def left(horizon: int, year: int, life: float) -> float:
    """The share of a purchase's life left at the end of the last year."""
    used = horizon - year + (1 if year > 0 else 0)
    return max(1.0 - used / life, 0.0) if life > 0 else 0.0


def last_purchase(bought: int, life: float, horizon: int) -> int:
    """The year a thing bought in `bought` was last bought again before the horizon's end, as
    block 8 replaces it (`costing._replacement_years`)."""
    year, k = bought, 1
    while life > 0:
        y = bought + round(k * life)
        if y >= horizon:
            break
        year, k = int(y), k + 1
    return year


def residual(
    capex_lines: Sequence[Mapping[str, Any]],
    replacements: Sequence[Mapping[str, Any]],
    lives: Mapping[str, float],
    horizon: int,
    discount_rate: float,
) -> dict[str, Any]:
    """The assets' value at the end of year `horizon`, real USD, by line, from block 8's stored
    capital lines and replacements and the catalogue's lives (years)."""
    again: dict[str, list[Mapping[str, Any]]] = {}
    for r in replacements:
        again.setdefault(str(r["line"]), []).append(r)
    rows: list[dict[str, Any]] = []
    no_life: list[dict[str, Any]] = []
    for x in capex_lines:
        line = str(x["line"])
        if x.get("group") in NOT_ASSETS:
            continue
        amount = x.get("amount_usd")
        usd = float((amount.get("value") if isinstance(amount, Mapping) else amount) or 0.0)
        if usd <= 0:
            continue
        key = line if line in again else next((k for k in WITH.get(line, ()) if k in again), line)
        bought = again.get(key, [])
        row = life_row(line)
        if bought:
            life, basis = float(bought[-1]["life_years"]), "block 8's replacement life"
        elif row is not None and lives.get(row):
            life, basis = float(lives[row]), f"catalogue {row}"
        else:
            no_life.append({"line": line, "purchase_usd": round(usd, 2)})
            continue
        phasing = {int(y): float(s) for y, s in (x.get("phasing") or {"0": 1.0}).items()}
        value = 0.0
        for y, share in phasing.items():
            # a line bought all at once takes block 8's own last year, which a battery's state
            # of health may set; one bought by cohort is replaced cohort by cohort
            if bought and len(phasing) == 1:
                last = max([int(r["year"]) for r in bought if int(r["year"]) < horizon] or [y])
            else:
                last = last_purchase(y, life, horizon) if bought else y
            value += usd * share * left(horizon, last, life)
        rows.append(
            {
                "line": line,
                "purchase_usd": round(usd, 2),
                "life_years": round(life, 2),
                "basis": basis,
                "value_usd": round(value, 2),
            }
        )
    total = sum(r["value_usd"] for r in rows)
    return {
        "year": horizon,
        "total_usd": round(total, 2),
        "pv_usd": round(total / (1.0 + discount_rate) ** horizon, 2),
        "discount_rate": discount_rate,
        "lines": [r for r in rows if r["value_usd"] > 0],
        "worth_nothing": [r["line"] for r in rows if r["value_usd"] <= 0],
        "no_life_in_catalogue": no_life,
        "rule": RULE,
    }
