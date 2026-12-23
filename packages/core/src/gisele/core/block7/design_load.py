"""The network's design load, with the productive loads at their value in the design hour
(`block7.coincident_design_load`, on by default).

Off, every business and machine stands at 70% of its rated power on top of every household's own
evening peak. On, two hours of block 4's own hourly year are read:

- **the design hour**, the year's highest total load: each productive load enters at its own
  value then, from its activity's daily profile;
- **the daytime hour**, the year's highest productive load: the same, with the households at the
  share of their own highest hour they draw then. It sizes nothing at most sites; it keeps a
  feeder or a transformer that mostly serves machines from being sized on an hour they are shut.

In the daytime hour a transformer also carries its largest machine at its running power (70% of
rating), since the mean of an hour hides a machine that runs for part of it. The motor-start
check, the service drops and the connection limits stay on each load's own rated power.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

ENTREPRENEURS = "household businesses"
RULE = (
    "each productive load at its value in the hour of the year's highest load, from its own "
    "daily profile; a second case, the hour of the highest productive load, with the households "
    "at their share of their own highest hour then"
)
# a load that is shut in the design hour keeps its place on its feeder at a watt
FLOOR_KW = 0.001


def group_of(load: Mapping[str, Any]) -> str:
    """The row of block 4's day by activity (`daily_by_activity_kw`) a load belongs to."""
    status = str(load.get("status") or "")
    if status == "candidate_v2":
        return f"candidate, {load.get('type_id')}"
    if status == "existing_untyped":
        return "found, activity not typed"
    if status == "anchor":
        return f"anchor, {load.get('type_name')}"
    if status == "expected":
        return "expected from the density target"
    return f"found, {load.get('type_id')}"


@dataclass(frozen=True)
class DesignHours:
    hour: int  # of the day, at the year's highest load
    daytime_hour: int  # of the day, at the year's highest productive load
    at_hour: dict[str, float]  # productive load id -> kW in the design hour
    at_daytime: dict[str, float]
    entrepreneurs_hour: float  # block 4's household businesses (no address), in total
    entrepreneurs_daytime: float
    household_share: float  # the households' load in the daytime hour over their own highest
    record: dict[str, Any] = field(default_factory=dict)


def _split(
    loads: Sequence[Mapping[str, Any]],
    groups: Mapping[str, Sequence[float]],
    hour: int,
    total: float,
) -> tuple[dict[str, float], float]:
    """Each load's kW, and the household businesses' together, in one hour of the day: its share
    of its activity's day, the whole scaled to `total`, the site's productive load in the hour of
    the year it stands for; no load above the rating of the businesses it stands for."""
    by_group: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for ld in loads:
        by_group[group_of(ld)].append(ld)
    out = {str(ld["id"]): 0.0 for ld in loads}
    ent = 0.0
    for name, day in groups.items():
        kw = float(day[hour])
        if name == ENTREPRENEURS:
            ent += kw
            continue
        members = by_group.get(name) or []
        if kw <= 0 or not members:
            continue
        # a candidate's units share one shape; the found shops share theirs by daily energy
        w = np.array([float(ld.get("daily_kwh_year1") or 0.0) for ld in members])
        if name.startswith("candidate, ") or w.sum() <= 0:
            w = np.ones(len(members))
        for ld, x in zip(members, kw * w / w.sum(), strict=True):
            out[str(ld["id"])] += float(x)
    found = sum(out.values()) + ent
    if total <= 0:
        return dict.fromkeys(out, 0.0), 0.0
    rated = {str(ld["id"]): float(ld["rated_kw"]) * float(ld.get("units") or 1.0) for ld in loads}
    if found > 0:
        k = total / found
        out = {i: v * k for i, v in out.items()}
        ent *= k
    elif rated and sum(rated.values()) > 0:
        # an hour the stored day does not cover: the loads by their rating
        s = sum(rated.values())
        out = {i: total * v / s for i, v in rated.items()}
    else:
        ent = total
    return {i: min(v, rated[i]) for i, v in out.items()}, ent


def design_hours(
    residential_public: np.ndarray,
    productive: np.ndarray,
    groups: Mapping[str, Sequence[float]],
    loads: Sequence[Mapping[str, Any]],
) -> DesignHours:
    """The design hour and the daytime hour of one year of block 4's hourly load, with each
    productive load's kW in both. `loads` are the year's active ones (id, type_id, status,
    rated_kw, daily_kwh_year1; `units`, the businesses each stands for under population
    growth), `groups` block 4's day by activity."""
    res = np.asarray(residential_public, dtype=np.float64)
    prod = np.asarray(productive, dtype=np.float64)
    t = int(np.argmax(res + prod))
    td = int(np.argmax(prod)) if prod.size and float(prod.max()) > 0 else t
    at_hour, ent_h = _split(loads, groups, t % 24, float(prod[t]))
    at_day, ent_d = _split(loads, groups, td % 24, float(prod[td]))
    top = float(res.max()) if res.size else 0.0
    share = float(res[td]) / top if top > 0 else 0.0
    return DesignHours(
        t % 24,
        td % 24,
        at_hour,
        at_day,
        ent_h,
        ent_d,
        share,
        {
            "rule": RULE,
            "hour": t % 24,
            "productive_kw": round(float(prod[t]), 3),
            "residential_public_kw": round(float(res[t]), 3),
            "daytime_hour": td % 24,
            "productive_daytime_kw": round(float(prod[td]), 3),
            "residential_public_daytime_kw": round(float(res[td]), 3),
        },
    )


@dataclass(frozen=True)
class DayCase:
    """The daytime hour's load case at each route node, beside the design hour's."""

    load: np.ndarray  # kW at each node, before the peak multiplier
    cust: np.ndarray  # meters
    tan: np.ndarray | None  # reactive over active load at each node; None: the single factor
    # each node's largest machine: its running kW above its own value in the hour
    run_extra: np.ndarray
    pf_machine: float

    def masked(self, mask: np.ndarray) -> DayCase:
        return replace(
            self,
            load=np.where(mask, self.load, 0.0),
            cust=np.where(mask, self.cust, 0.0),
            run_extra=np.where(mask, self.run_extra, 0.0),
        )

    def kva(self, coincidence: Any, pf: float) -> float:
        """The kVA a transformer carries: the case's load at the peak multiplier, with its
        largest machine at its running power."""
        p = float(self.load.sum())
        c = float(coincidence(max(round(float(self.cust.sum())), 1)))
        q = p * float(np.tan(np.arccos(pf)))
        if self.tan is not None:
            q = float((self.load * self.tan).sum())
        extra = float(self.run_extra.max()) if self.run_extra.size else 0.0
        return c * float(np.hypot(p, q)) + extra / self.pf_machine
