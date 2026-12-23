"""Lever 3, the candidates realised (`block4.candidates_realised`).

On is a labelled top-k sensitivity:

- the uncommitted strong candidates are replaced, never added to, by a nested prefix of one
  deduplicated list ranked by v2's suitability score, ties broken by the stable activity id:
  none in the low bundle, the top one in central, the top two in high;
- a candidate is committed when the run already holds its activity as a found or pinned
  business: it stays in once as that business and is never kept a second time;
- each kept candidate runs at a retained throughput u (0.1, 0.3, 0.6 by bundle) of its
  variable energy in project years 1 to 3, then at reference throughput from year 4, a step
  with no ramp. Its fixed energy (holding, standby) is never multiplied by u.

The counts and factors are D scenario constants. They are not adoption
probabilities, and on-high is not an upper bound on the all-strong default. No I/O.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from gisele.core.params import Param, param, resolve

SWITCH = "block4.candidates_realised"
SOURCE = "docs/methods/05-productive-use.md"
KEPT = {"low": 0, "central": 1, "high": 2}
PARAMS: dict[str, Param] = {
    "candidates_realised": param(
        "off",
        "switch",
        "lever 3: on keeps only the top 0, 1 or 2 uncommitted strong v2 candidates (low, "
        "central, high), ranked by v2's score, at a retained throughput in the first years; off "
        "keeps every strong candidate, one unit each, in every bundle. " + SOURCE,
        sources=(SOURCE,),
        choices=(("off", "off"), ("on", "on")),
    ),
    "candidates_retained_throughput": param(
        {"low": 0.1, "central": 0.3, "high": 0.6},
        "share",
        "the share of a kept candidate's variable throughput in the first years, by bundle; D "
        "scenario constants, not measured utilisation (low has no effect: no candidate is kept)",
        sources=(SOURCE,),
    ),
    "candidates_first_years": param(
        3,
        "years",
        "length of the first years: a design choice, no source. The retained throughput holds in "
        "project years 1 to this, reference throughput after",
        sources=(SOURCE,),
    ),
    "candidates_fixed_share": param(
        {"cold_room": 1.0, "chest_freezer": 1.0, "milk_chiller": 1.0, "vaccine_fridge": 1.0},
        "share",
        "the share of a candidate's daily energy that is fixed (holding, standby) and never "
        "takes the retained throughput; a placeholder, D: the catalogue has no fixed and "
        "variable split, so refrigeration, which holds its temperature whatever the intake, is "
        "all fixed and every other activity all variable",
    ),
}
KEYS = tuple(f"block4.{k}" for k in PARAMS)


def resolved(assumptions: Mapping[str, Any] | None) -> dict[str, Param]:
    return resolve(PARAMS, assumptions, "block4")


def is_on(assumptions: Mapping[str, Any] | None) -> bool:
    return str(resolved(assumptions)["candidates_realised"].value) == "on"


def core_assumptions(edits: Mapping[str, Any]) -> dict[str, Any]:
    """Block 4's edits without lever 3's keys, for the core block: `candidates_realised` is
    also the name of block 4's scenario count, which the switch's word must not replace."""
    return {k: v for k, v in edits.items() if k not in KEYS}


@dataclass(frozen=True)
class Candidate:
    """A strong v2 candidate as lever 3 ranks it: its stable id (the activity), its score
    and its daily energy at reference throughput, variable and fixed."""

    id: str
    score: float
    variable: float
    fixed: float = 0.0


def ranked(cands: Iterable[Candidate], committed: Iterable[str] = ()) -> list[Candidate]:
    """One deduplicated list of the uncommitted candidates, by score, ties by id."""
    seen = set(committed)
    out: list[Candidate] = []
    for c in sorted(cands, key=lambda c: (-c.score, c.id)):
        if c.id in seen:
            continue
        seen.add(c.id)
        out.append(c)
    return out


def kept(cands: Iterable[Candidate], bundle: str, committed: Iterable[str] = ()) -> list[Candidate]:
    """The bundle's nested prefix: none, the top one or the top two."""
    return ranked(cands, committed)[: KEPT[bundle]]


def factor(year: int, u: float, first_years: int) -> float:
    """The share of variable throughput a kept candidate runs at in project `year`."""
    return u if year <= first_years else 1.0


def candidate_energy(c: Candidate, year: int, u: float, first_years: int) -> float:
    return c.fixed + factor(year, u, first_years) * c.variable


def total_energy(
    found: Mapping[str, float],
    cands: Iterable[Candidate],
    bundle: str,
    year: int,
    u: float,
    first_years: int,
    committed: Iterable[str] = (),
) -> float:
    """Found energy (one per stable id) plus the kept candidates' energy in `year`."""
    keep = kept(cands, bundle, committed)
    return sum(found.values()) + sum(candidate_energy(c, year, u, first_years) for c in keep)
