"""Block 7's input guard. Before the network is designed, each connection's own load is checked
against what a low-voltage connection can carry: a single-phase connection above
`guard_1ph_max_kva`, or a three-phase one above `guard_3ph_max_kva`, needs a dedicated transformer
or a medium-voltage connection, neither of which block 7 designs. Where any connection breaks a
limit, block 7 designs nothing and answers `infeasible` with a message naming the building, the load
and the rule (the largest breach first), so the run ends with the no-feasible- network label and
this sentence, not with the feeder search's generic one.

A connection is one meter's load, as block 7 designs it:
- a productive user of block 4: its rated kW at the productive load factor, at the
  productive power factor, three-phase where block 4 says so;
- a public facility: its peak kW at the public power factor, single-phase (block 7 counts
  it on a single-phase meter);
- a household: its building's residential peak shared over its households, at the
  households' power factor, single-phase.

Both limits are placeholders, tagged D. The three-phase one is below the largest
pole-mounted transformer the catalogue holds (315 kVA at the 80% loading limit, 252 kVA), so
a load no pole transformer could carry breaks it too. A limit of 0 switches its check off.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.params import Param, param, resolve

KEY_1PH = "guard_1ph_max_kva"
KEY_3PH = "guard_3ph_max_kva"
PARAMS: dict[str, Param] = {
    KEY_1PH: param(
        15.0,
        "kVA",
        "the largest load one single-phase connection carries; placeholder: a 230 V service of "
        "about 65 A, before any country's connection rules are read. 0 switches the check off",
    ),
    KEY_3PH: param(
        100.0,
        "kVA",
        "the largest load one three-phase low-voltage connection carries, about 145 A at 400 V; "
        "above it a load is given its own transformer or a medium-voltage connection; "
        "placeholder, before any country's connection rules are read, below the largest "
        "pole-mounted transformer, 315 kVA at the 80% loading limit. 0 switches the check off",
    ),
}
REMEDY = "it needs a dedicated transformer or a medium-voltage connection"
RULE = (
    "before the network is designed, each connection's own load (kW over its class's power "
    "factor) is checked against what one low-voltage connection carries: single-phase up to "
    "block7.guard_1ph_max_kva, three-phase up to block7.guard_3ph_max_kva. A connection above "
    "its limit needs a dedicated transformer or a medium-voltage connection, which block 7 "
    "does not design, so nothing is designed"
)


def resolved(assumptions: Mapping[str, Any] | None) -> dict[str, Param]:
    """The two limits with the user's edits (`block7.guard_1ph_max_kva` and the other)."""
    return resolve(PARAMS, assumptions, "block7")


# the record lists this many breaches, the largest first; the count names them all
LISTED = 20


@dataclass(frozen=True)
class Breach:
    """One connection above its limit."""

    building: str  # the route's id of the building (or of the placed load) it is on
    on_building: bool  # False for a load block 4 placed on its own point
    load_id: str
    kind: str  # productive, public, household
    what: str  # the load in words, e.g. "irrigation pump"
    phases: int
    kw: float
    power_factor: float
    kva: float
    limit_key: str
    limit_kva: float

    def row(self) -> dict[str, Any]:
        return {
            "building": self.building,
            "load_id": self.load_id,
            "kind": self.kind,
            "load": self.what,
            "phases": self.phases,
            "kw": round(self.kw, 3),
            "power_factor": self.power_factor,
            "kva": round(self.kva, 3),
            "limit": f"block7.{self.limit_key}",
            "limit_kva": self.limit_kva,
        }


def breaches(
    ids: np.ndarray | Sequence[Any],
    placed: np.ndarray,
    kind: np.ndarray | Sequence[Any],
    peak_kw: np.ndarray,
    households: np.ndarray,
    productive_kw: np.ndarray | None,
    public_kw: np.ndarray | None,
    connections: Sequence[Mapping[str, Any]],
    limits: Mapping[str, Any],
    pf_house: float,
    pf_public: float,
    pf_productive: float,
) -> list[Breach]:
    """Every placed connection above its limit, the largest first (ties by building, then
    load id). `connections` are the meters that are one load each (block 4's productive
    users and the public facilities), with their building's index in the route; the
    households' come from each building's residential peak over its households."""
    max_1ph = float(limits[KEY_1PH])
    max_3ph = float(limits[KEY_3PH])
    placed = np.asarray(placed, dtype=bool)
    out: list[Breach] = []

    def check(
        i: int, load_id: str, kind_: str, what: str, three: bool, kw: float, pf: float
    ) -> None:
        key, limit = (KEY_3PH, max_3ph) if three else (KEY_1PH, max_1ph)
        if limit <= 0 or kw <= 0:
            return
        kva = kw / pf
        if kva > limit:
            bid = str(ids[i])
            out.append(
                Breach(
                    building=bid,
                    on_building=str(kind[i]) != "productive",
                    load_id=load_id,
                    kind=kind_,
                    what=what,
                    phases=3 if three else 1,
                    kw=kw,
                    power_factor=pf,
                    kva=kva,
                    limit_key=key,
                    limit_kva=limit,
                )
            )

    for c in connections:
        i = int(c["building"])
        if not placed[i]:
            continue
        kind_ = str(c["kind"])
        pf = pf_productive if kind_ == "productive" else pf_public
        what = str(c.get("type") or kind_)
        check(i, str(c["id"]), kind_, what, bool(c.get("three_phase")), float(c["kw"]), pf)
    total = np.asarray(peak_kw, dtype=float)
    prod = np.zeros_like(total) if productive_kw is None else np.asarray(productive_kw, float)
    pub = np.zeros_like(total) if public_kw is None else np.asarray(public_kw, float)
    house = np.clip(total - prod - pub, 0.0, None)
    hh = np.asarray(households, dtype=float)
    for j in np.flatnonzero(placed & (hh > 0) & (house > 0)).tolist():
        per = float(house[j] / hh[j])
        check(j, str(ids[j]), "household", "household", False, per, pf_house)
    out.sort(key=lambda b: (-b.kva, b.building, b.load_id))
    return out


def _words(name: str) -> str:
    """A load's name inside a sentence: "Irrigation pump" reads "irrigation pump"."""
    return name[:1].lower() + name[1:] if name[1:2].islower() else name


def message(found: Sequence[Breach]) -> str:
    """The sentence the run ends with: the largest breach in full, then how many more."""
    b = found[0]
    phase = "three-phase" if b.phases == 3 else "single-phase"
    if b.kind == "household":
        who = f"building {b.building}: a household's connection"
    elif b.on_building:
        who = f"building {b.building}: its {_words(b.what)} ({b.kind} load {b.load_id})"
    else:
        who = f"the {_words(b.what)} placed on its own point ({b.kind} load {b.load_id})"
    head = (
        f"{who} draws {b.kva:.1f} kVA ({b.kw:.1f} kW at power factor {b.power_factor:g}) on a "
        f"{phase} connection, above the {b.limit_kva:g} kVA a {phase} connection carries "
        f"(block7.{b.limit_key}, D); {REMEDY}"
    )
    more = len(found) - 1
    if more:
        head += f" ({more} more connection{'s' if more > 1 else ''} above a limit, in the record)"
    return head


def record(found: Sequence[Breach], limits: Mapping[str, Param]) -> dict[str, Any]:
    """Block 7's infeasibility record where the guard stops the design."""
    return {
        "case": "input guard",
        "rule": RULE,
        "binding": {"kind": "connection_limit", **found[0].row()},
        "breaches": [b.row() for b in found[:LISTED]],
        "breaches_count": len(found),
        "limits": {k: limits[k].as_value().model_dump(mode="json") for k in (KEY_1PH, KEY_3PH)},
        "remedies_tried": [],
        "remedies_pending": [
            "a dedicated transformer for the load (not designed by block 7)",
            "a medium-voltage connection for the load (not designed by block 7)",
        ],
    }
