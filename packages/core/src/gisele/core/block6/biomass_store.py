"""The seasonal store a whole-unit gasifier buys.

With the seasonal residue limit a gasifier burns fuel that arrived at harvest, so its store holds
months of fuel. The store is sized from the candidate's own full-year dispatch:

- **The stock.** One common-time peak across the cohorts, from the full-year dated ledger: on each
  day, after that day's arrivals and before its withdrawals, the fuel already arrived that the
  plant will burn later, the carried part across 1 January included. Mapped, uncollected and unused
  fuel never counts. Representative days hold no stock, so the store reads "not evaluated" there.
- **The volume.** Each fuel's dry mass over its own dry density, summed across the fuels sharing the
  store at that one time; the peak is on volume, not mass. A fuel with no density leaves the store
  not evaluated, never a default.
- **The area.** ``ceil(volume / (stack height x floor share))``, never below the seven-day minimum,
  one store bought once.
- **The form.** An open-sided roofed shed at USD 125 a m2 is the central case; an enclosed store at
  USD 250 and a covered pile at USD 50 are reported beside it, each a recost of the same solved
  candidate.
- **Loose and baled.** Loose chopped fuel is the default. The baled sensitivity stores at the bale
  densities and charges USD 30 a dry tonne burned for baling, once.
- **Off-site stock** counts only with a named holder, dated deliveries and a price, and the plant
  still keeps its working buffer. Without that record the case is flagged and does not rank as
  complete.

The LP dispatches before the store is priced, so a candidate's complete cost may overstate the
best design with a store (`LP_BEFORE_STORE`).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from gisele.core import fuel_stock as fs

# dry kg per m3 of stored fuel, D: loose-filled chopped straw and stover, the default form
LOOSE_DENSITY: dict[str, float] = {"maize": 50.0, "rice": 40.0, "sorghum": 75.0, "millet": 60.0}
# dry kg per m3 of occupied bale stack, voids included, D; sorghum and millet are transfers from
# other bales
BALED_DENSITY: dict[str, float] = {"maize": 100.0, "rice": 60.0, "sorghum": 110.0, "millet": 90.0}
# streams that enter only on their own record, at their own density, D
RECORD_DENSITY: dict[str, float] = {"husks": 100.0, "cobs": 150.0, "chips": 200.0}
DENSITY_BASIS = (
    "D: loose chopped by default, bales as the sensitivity; sorghum and millet bales are transfers"
)
RECORD_STREAMS_BASIS = (
    "D: husks at 100, cobs at 150 and wood chips at 200 dry kg a m3, "
    "each entering the store only on its own supply record, at its own density, never as a "
    "crop's residue; no reading supplies one yet"
)
# the store's net present cost: its shed price at block 6's soft-cost markup
MARKUP_BASIS = (
    "the shed's price times block 6's soft-cost markup, 1 plus the cost catalogue's central "
    "shares for installation labour, design and engineering, project development and "
    "contingency, bought once with no O&M (D)"
)
# baling, USD per dry tonne burned, charged once
BALING_USD_T = 30.0
BALING_BASIS = (
    "D: USD 30 a dry tonne burned, charged once in the baled sensitivity, never in the plant-gate "
    "price or the plant bill; the USD 500 a kWe feed preparation stays"
)
# the seven-day working buffer, days of fuel at nameplate
WEEK_DAYS = 7
# The check 2 for both sentences; the references live in the methods record
LP_BEFORE_STORE = (
    "the hourly dispatch is solved before the store is priced, so a candidate's cost with its "
    "store may overstate the best design that includes a store"
)
DAYS_NOT_EVALUATED = (
    "not evaluated: representative days hold no stock, so the store needs the full year"
)

Stored = Literal["loose", "baled"]


@dataclass(frozen=True)
class Form:
    """A store's construction: its rate per gross m2 before installation labour and tax, its
    stack height and the share of its floor the stack occupies."""

    name: str
    usd_m2: float
    height_m: float
    floor_share: float
    label: str


FORMS: dict[str, Form] = {
    "shed": Form("shed", 125.0, 2.0, 0.60, "open-sided roofed shed, the central case"),
    # the enclosed store takes the shed's geometry (D: no stack geometry was given for it)
    "enclosed": Form("enclosed", 250.0, 2.0, 0.60, "enclosed store, beside it"),
    "covered_pile": Form(
        "covered_pile", 50.0, 1.5, 0.50, "covered pile on hardstanding, beside it"
    ),
}
FORM_BASIS = (
    "D: rates per gross m2 before installation labour and tax, engineering budget choices "
    "from GISEle's building placeholder; the shed and pile geometry a D choice; the "
    "enclosed store takes the shed's geometry (D)"
)


class StoreError(ValueError):
    """The store cannot be evaluated: the message says why (never a default)."""


def area_m2(volume_m3: float, form: Form) -> int:
    """The floor a stored volume needs: ``ceil(volume / (height x floor share))``, in whole m2.
    The quotient is rounded to the nanometre before the ceiling, so a volume that fills a whole
    number of m2 exactly is not lifted by the float's last bit."""
    if not math.isfinite(volume_m3) or volume_m3 < 0:
        raise StoreError(f"a stored volume is a finite amount at least zero, not {volume_m3!r}")
    if volume_m3 == 0:
        return 0
    return math.ceil(round(volume_m3 / (form.height_m * form.floor_share), 9))


def density(crop: str, stored: Stored, densities: Mapping[str, float] | None = None) -> float:
    """A fuel's dry density in its stored form, from the table or a stream's own record, or a
    `StoreError` where it has none (no fallback)."""
    table = (
        densities
        if densities is not None
        else (LOOSE_DENSITY if stored == "loose" else BALED_DENSITY)
    )
    value = table.get(crop)
    if value is None or not math.isfinite(value) or value <= 0:
        raise StoreError(f"no {stored} dry density for {crop!r}: the store is not evaluated")
    return float(value)


def plant_bound_kwh(
    cohorts: Sequence[tuple[float, int, int]],
    use: Sequence[np.ndarray] | Sequence[Sequence[float]],
    opening: str,
) -> np.ndarray:
    """Each cohort's fuel that has arrived and that the plant will still burn, on each day of the
    design year after that day's arrival and before its withdrawal: what the cohort gives from that
    day to its expiry. In the steady year a cohort crossing 1 January opens the year with the part
    it carries, which it gives before its carried expiry; its new part, from its release, also
    counts what it will give across the next 1 January, which in the steady year is the carried
    part's withdrawals. Fuel that expires unused never counts. Shape (cohorts, 365), kWh."""
    if opening not in fs.OPENINGS:
        raise StoreError(f"residue_opening must be one of {fs.OPENINGS}, not {opening!r}")
    if len(cohorts) != len(use):
        raise StoreError(f"{len(use)} withdrawal vectors for {len(cohorts)} cohorts")
    out = np.zeros((len(cohorts), fs.DAYS), dtype=np.float64)
    for i, ((_, release, usable), u) in enumerate(zip(cohorts, use, strict=True)):
        w = np.maximum(np.asarray(u, dtype=np.float64), 0.0)
        if w.shape != (fs.DAYS,):
            raise StoreError(f"cohort {i}'s withdrawals are not one a day ({w.size})")
        r, end = int(release), int(release) + int(usable)
        wraps = opening == "steady" and end > fs.DAYS
        carry_end = end - fs.DAYS if wraps else 0
        carried = float(w[:carry_end].sum()) if wraps else 0.0
        # what the cohort gives from day t to the year's end, within its own window
        tail = np.cumsum(w[::-1])[::-1]
        stop = min(end, fs.DAYS)
        after = float(tail[stop]) if stop < fs.DAYS else 0.0
        for t in range(r, stop):
            out[i, t] = float(tail[t]) - after + carried
        for t in range(carry_end):
            out[i, t] = float(tail[t] - tail[carry_end])
    return out


@dataclass(frozen=True)
class Peak:
    """The store's peak: the day, the volume and each crop's dry mass there."""

    day: int
    volume_m3: float
    dry_kg: dict[str, float]

    def record(self) -> dict[str, Any]:
        return {
            "day": self.day,
            "volume_m3": round(self.volume_m3, 3),
            "dry_kg": {k: round(v, 1) for k, v in sorted(self.dry_kg.items())},
        }


def peak_volume(
    crops: Sequence[str],
    stock_kwh: np.ndarray,
    kg_per_kwh: float,
    stored: Stored,
    densities: Mapping[str, float] | None = None,
) -> Peak:
    """The one common-time peak on summed volume: each cohort's stock in dry kg over its crop's
    density, summed across cohorts day by day, the largest day taken. Never the sum of each cohort's
    own peak."""
    if stock_kwh.shape[0] != len(crops):
        raise StoreError(f"{stock_kwh.shape[0]} stock rows for {len(crops)} crops")
    if not math.isfinite(kg_per_kwh) or kg_per_kwh <= 0:
        raise StoreError(f"the fuel's dry kg a kWh is {kg_per_kwh!r}: the store is not evaluated")
    rho = np.array([density(c, stored, densities) for c in crops], dtype=np.float64)
    kg = stock_kwh * kg_per_kwh
    volume = (kg / rho[:, None]).sum(axis=0) if len(crops) else np.zeros(fs.DAYS)
    day = int(np.argmax(volume)) if volume.size else 0
    by_crop: dict[str, float] = {}
    for c, row in zip(crops, kg, strict=True):
        by_crop[c] = by_crop.get(c, 0.0) + float(row[day])
    return Peak(day=day, volume_m3=float(volume[day]) if volume.size else 0.0, dry_kg=by_crop)


WEEK_BASIS = (
    "seven days at nameplate (D: a working buffer), each crop at its own density, weighted "
    "by its share of the fuel the plant burns: the week's volume is its dry "
    "mass times the sum of each crop's share over its density"
)


def burn_shares(crops: Sequence[str], stock_kwh: np.ndarray) -> dict[str, float]:
    """Each crop's share of the fuel the plant burns: a cohort's plant-bound stock is largest on
    its release day, where it is everything the plant burns of it in its window, so each
    cohort's burn is its row's largest value, summed by crop. Equal shares where it burns
    nothing (the floor still prices a week at nameplate)."""
    if not crops:
        return {}
    burn: dict[str, float] = {}
    for c, row in zip(crops, stock_kwh, strict=True):
        burn[c] = burn.get(c, 0.0) + (float(np.max(row)) if np.size(row) else 0.0)
    total = sum(burn.values())
    if total <= 0:
        return {c: 1.0 / len(burn) for c in burn}
    return {c: v / total for c, v in burn.items()}


def week_volume(
    kw: float,
    kg_per_kwh: float,
    crops: Sequence[str],
    stored: Stored,
    densities: Mapping[str, float] | None = None,
    shares: Mapping[str, float] | None = None,
) -> float:
    """The seven-day working buffer's volume (`WEEK_BASIS`): seven days at nameplate, each crop
    at its own density, weighted by its share of the fuel the plant burns (`burn_shares`;
    equal shares where none are given)."""
    if kw <= 0:
        return 0.0
    if not crops:
        raise StoreError("no crop to price the seven-day buffer: the store is not evaluated")
    names = list(dict.fromkeys(crops))
    w = dict(shares) if shares else {c: 1.0 / len(names) for c in names}
    per_kg = sum(float(w.get(c, 0.0)) / density(c, stored, densities) for c in names)
    return WEEK_DAYS * 24.0 * kw * kg_per_kwh * per_kg


@dataclass(frozen=True)
class Offsite:
    """A supplier holding the seasonal stock: a named holder, dated deliveries and a price a dry
    tonne. The plant still keeps its seven-day working buffer."""

    holder: str = ""
    deliveries: tuple[tuple[str, float], ...] = ()  # (MM-DD, dry tonnes)
    usd_t: float | None = None

    def complete(self) -> bool:
        return bool(self.holder.strip()) and bool(self.deliveries) and self.usd_t is not None


@dataclass(frozen=True)
class Store:
    """One stored form's store for one candidate: its area, its cost by construction form, the
    baling it buys, and whether it is complete (it can rank)."""

    stored: Stored
    peak: Peak | None
    week_m3: float
    area_m2: dict[str, int]
    usd: dict[str, float]
    baling_usd_year: float
    complete: bool
    held_usd_year: float = 0.0
    flag: str = ""
    offsite: dict[str, Any] = field(default_factory=dict)
    week_shares: dict[str, float] = field(default_factory=dict)

    def record(self) -> dict[str, Any]:
        return {
            "stored": self.stored,
            **({"peak": self.peak.record()} if self.peak is not None else {}),
            "week_m3": round(self.week_m3, 3),
            **(
                {
                    "week_shares": {k: round(v, 4) for k, v in sorted(self.week_shares.items())},
                    "week_basis": WEEK_BASIS,
                }
                if self.week_shares
                else {}
            ),
            "area_m2": dict(self.area_m2),
            "usd": {k: round(v, 2) for k, v in self.usd.items()},
            "baling_usd_year": round(self.baling_usd_year, 2),
            **({"held_usd_year": round(self.held_usd_year, 2)} if self.held_usd_year else {}),
            "complete": self.complete,
            **({"flag": self.flag} if self.flag else {}),
            **({"offsite": self.offsite} if self.offsite else {}),
        }


def store(
    kw: float,
    crops: Sequence[str],
    stock_kwh: np.ndarray,
    kg_per_kwh: float,
    burnt_kwh_year: float,
    stored: Stored = "loose",
    densities: Mapping[str, float] | None = None,
    offsite: Offsite | None = None,
) -> Store:
    """The store one candidate buys in one stored form: the greater of its peak's area and the
    seven-day minimum's, in each construction form, one store bought once; with bales, the
    baling of every dry tonne it burns, once. A zero gasifier buys no store. Off-site stock
    without its record is flagged and not complete; with it the plant keeps the seven-day
    buffer only. Raises `StoreError` where a density or the fuel's dry mass a kWh is missing."""
    if kw <= 0:
        zero = dict.fromkeys(FORMS, 0)
        return Store(stored, None, 0.0, zero, dict.fromkeys(FORMS, 0.0), 0.0, True)
    shares = burn_shares(crops, stock_kwh) if len(crops) == np.shape(stock_kwh)[0] else None
    week = week_volume(kw, kg_per_kwh, crops, stored, densities, shares)
    baling = BALING_USD_T * burnt_kwh_year * kg_per_kwh / 1000.0 if stored == "baled" else 0.0
    if offsite is not None:
        areas = {name: area_m2(week, f) for name, f in FORMS.items()}
        record = {
            "holder": offsite.holder,
            "deliveries": [list(d) for d in offsite.deliveries],
            "usd_t": offsite.usd_t,
        }
        if not offsite.complete():
            return Store(
                stored,
                None,
                week,
                areas,
                {name: areas[name] * f.usd_m2 for name, f in FORMS.items()},
                baling,
                False,
                flag="off-site stock without a named holder, dated deliveries and a price: "
                "flagged, not ranked as complete",
                offsite=record,
                week_shares=dict(shares or {}),
            )
        held = offsite.usd_t * burnt_kwh_year * kg_per_kwh / 1000.0 if offsite.usd_t else 0.0
        return Store(
            stored,
            None,
            week,
            areas,
            {name: areas[name] * f.usd_m2 for name, f in FORMS.items()},
            baling,
            True,
            held_usd_year=held,
            offsite=record,
            week_shares=dict(shares or {}),
        )
    peak = peak_volume(crops, stock_kwh, kg_per_kwh, stored, densities)
    volume = max(peak.volume_m3, week)
    areas = {name: area_m2(volume, f) for name, f in FORMS.items()}
    return Store(
        stored,
        peak,
        week,
        areas,
        {name: areas[name] * f.usd_m2 for name, f in FORMS.items()},
        baling,
        True,
        week_shares=dict(shares or {}),
    )


# the gasifier route's labels: why biomass built or did not
LABELS: dict[str, str] = {
    "no_fuel": "no fuel: the reading has no usable residue, or it reads not evaluated",
    "fails_before_storage": "fails before storage: on present costs the plant does not win even "
    "with no store",
    "fails_on_storage": "fails on storage in either form: it wins with no store and loses with "
    "the baled store",
    "fails_only_on_loose": "fails only on the loose store: it wins with the baled store and loses "
    "with the loose one",
    "built": "built: it wins with the loose store",
    "not_evaluated": "not evaluated: a density, a cost or the full year's dispatch is missing, so "
    "the comparison cannot be made",
}
BEFORE_STORAGE_REASONS: dict[str, str] = {
    "lp_zero": "the LP leaves the route at zero, and its bound rules out every positive size",
    "zero_wins": "a fully priced zero beats every candidate's complete cost with no store",
}
# why the gasifier reads "not evaluated" with the seasonal residue limit off: the fuel is an annual
# budget with no harvest dates, so no ledger sizes its store, and a store is never a default
NOT_EVALUATED_REASONS: dict[str, str] = {
    "no_ledger": "with the seasonal residue limit off, the fuel has no harvest dates, so the "
    "size of the gasifier's fuel store cannot be worked out. The full-year sizing then builds no "
    "gasifier, while the quick sizing on representative days, which leaves the store out, can "
    "choose one. Turn the seasonal residue limit on to size the store",
    # E3's clock: the pages choose on the representative days, and the comparison with each
    # candidate's store runs after them
    "after_pages": "until it reports, the run builds the gasifier the quick search chose and "
    "prices its store from the run's own dispatch",
}
# the label's own text when the pages left the store comparison to the check (E3's clock): the
# label stays "not evaluated", but nothing is missing, the comparison is only still to come
AFTER_PAGES_TEXT = (
    "not evaluated yet: the comparison with its fuel store needs the full year, which runs "
    "after these pages"
)
REASONS: dict[str, str] = {**BEFORE_STORAGE_REASONS, **NOT_EVALUATED_REASONS}
# a full-year candidate's store with no ledger to size it, as its row prints it
NO_LEDGER = "not sized: the seasonal residue limit is off, so the fuel has no harvest dates"
BALED_CAVEAT = (
    "a baled win is certain and a baled loss may not be: baling raises the fuel's price, so a "
    "re-solve would burn less, and repricing this dispatch can overstate the baled cost"
)
BIOGAS_LABELS = ("no_fuel", "fails_before_storage", "built", "not_evaluated")


def label(
    zero_usd: float,
    no_store_usd: float | None,
    baled_usd: float | None,
    loose_usd: float | None,
    has_fuel: bool,
    lp_zero: bool,
) -> tuple[str, str | None]:
    """The route's label and, for "fails before storage", its reason. Each cost is the best
    candidate's complete cost under that pricing of its own dispatch (no store, the baled store
    and baling, the loose store), against a fully priced zero; None where it cannot be made."""
    if not has_fuel:
        return "no_fuel", None
    if no_store_usd is None:
        return ("fails_before_storage", "lp_zero") if lp_zero else ("not_evaluated", None)
    if not no_store_usd < zero_usd:
        return "fails_before_storage", "zero_wins"
    if baled_usd is None or loose_usd is None:
        return "not_evaluated", None
    if not baled_usd < zero_usd:
        return "fails_on_storage", None
    if not loose_usd < zero_usd:
        return "fails_only_on_loose", None
    return "built", None
