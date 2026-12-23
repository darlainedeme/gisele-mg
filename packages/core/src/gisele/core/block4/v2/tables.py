"""The v2 artefacts as typed tables: the catalogue (activities, parameters in long form,
RAMP shapes) and the criteria (criteria, component weights, placement, archetypes).

Every value keeps its source and its quality tag from the evidence tables. The loaders
take the CSV text the data layer hands over (the bucket copy or the package copy), so
the core never reads a file or a network.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

Level = Literal["low", "central", "high"]
LEVELS: tuple[Level, ...] = ("low", "central", "high")
ASSUMPTION = "ASSUMPTION"


def _num(x: str) -> float | None:
    x = x.strip()
    if x == "":
        return None
    try:
        return float(x)
    except ValueError:
        return None


@dataclass(frozen=True)
class Triple:
    """One catalogue parameter: low, central and high (numbers or a text in central)."""

    low: float | None
    central: float | None
    high: float | None
    text: str
    unit: str
    source: str
    quality: str

    def at(self, level: Level = "central") -> float | None:
        v = {"low": self.low, "central": self.central, "high": self.high}[level]
        if v is None:
            # a single value sits in central (how to read)
            return (
                self.central
                if self.central is not None
                else (self.low if level == "low" else self.high)
            )
        return v

    @property
    def assumption(self) -> bool:
        return self.quality == ASSUMPTION


@dataclass(frozen=True)
class Activity:
    activity_id: str
    name: str
    sector: str
    group: str
    model: str
    seasonality_id: str
    pin_only: bool


@dataclass
class Catalogue:
    version: str
    activities: dict[str, Activity]
    params: dict[tuple[str, str], Triple]
    shapes: dict[str, np.ndarray]
    shape_seeds: dict[str, int] = field(default_factory=dict)

    def get(self, act: str, param: str) -> Triple | None:
        return self.params.get((act, param))

    def v(
        self, act: str, param: str, level: Level = "central", default: float | None = None
    ) -> float | None:
        t = self.params.get((act, param))
        if t is None:
            return default
        x = t.at(level)
        return default if x is None else x

    def f(self, act: str, param: str, level: Level = "central", default: float = 0.0) -> float:
        x = self.v(act, param, level)
        return default if x is None else float(x)

    def text(self, act: str, param: str) -> str:
        t = self.params.get((act, param))
        return t.text if t is not None else ""


def load_catalogue(
    activities_csv: str, catalogue_csv: str, shapes_csv: str, version: str = "v2"
) -> Catalogue:
    acts: dict[str, Activity] = {}
    for r in csv.DictReader(io.StringIO(activities_csv)):
        acts[r["activity_id"]] = Activity(
            activity_id=r["activity_id"],
            name=r["name"],
            sector=r["sector"],
            group=r["group"],
            model=r["model"],
            seasonality_id=r["seasonality_id"],
            pin_only=r["pin_only"] == "true",
        )
    params: dict[tuple[str, str], Triple] = {}
    for r in csv.DictReader(io.StringIO(catalogue_csv)):
        c = r["central"]
        params[(r["activity_id"], r["parameter"])] = Triple(
            low=_num(r["low"]),
            central=_num(c),
            high=_num(r["high"]),
            text=c,
            unit=r["unit"],
            source=r["source"],
            quality=r["quality"],
        )
    shapes: dict[str, np.ndarray] = {}
    seeds: dict[str, int] = {}
    for r in csv.DictReader(io.StringIO(shapes_csv)):
        v = np.array([float(r[f"h{h:02d}"]) for h in range(24)], dtype=np.float64)
        s = v.sum()
        shapes[r["activity_id"]] = v / s if s > 0 else np.full(24, 1 / 24)
        seeds[r["activity_id"]] = int(r["seed"])
    return Catalogue(
        version=version, activities=acts, params=params, shapes=shapes, shape_seeds=seeds
    )


@dataclass(frozen=True)
class Criterion:
    activity_id: str
    criterion_id: str
    component: str  # resource, market, demand, constraint
    feature: str
    function: str  # ramp, decay, class, flag
    a: tuple[str, str, str]
    b: tuple[str, str, str]
    classes: str
    gate: str  # "", "min", "max"
    g: tuple[str, str, str]
    weight: float
    unknown_score: float
    unknown_gate: str  # pass or fail
    source: str
    quality: str

    @property
    def key(self) -> str:
        return f"{self.activity_id}.{self.criterion_id}"


@dataclass(frozen=True)
class GroupWeights:
    resource: float
    market: float
    demand: float
    source: str


@dataclass(frozen=True)
class ArchetypeClause:
    archetype_id: str
    name: str
    clause: int
    feature: str
    op: str  # min, max, true
    low: float | None
    central: float | None
    high: float | None
    members: tuple[str, ...]
    source: str
    quality: str

    def at(self, level: Level) -> float | None:
        v = {"low": self.low, "central": self.central, "high": self.high}[level]
        return self.central if v is None else v


@dataclass
class Criteria:
    version: str
    criteria: list[Criterion]
    weights: dict[tuple[str, str], GroupWeights]  # (group, set)
    placement: dict[str, tuple[str, str]]  # activity: (rule, source)
    archetypes: list[ArchetypeClause]

    def of(self, act: str) -> list[Criterion]:
        return [c for c in self.criteria if c.activity_id == act]

    @property
    def scored(self) -> list[str]:
        out: list[str] = []
        for c in self.criteria:
            if c.activity_id not in out:
                out.append(c.activity_id)
        return out


def load_criteria(
    criteria_csv: str,
    weights_csv: str,
    placement_csv: str,
    archetypes_csv: str,
    version: str = "v2",
) -> Criteria:
    crits = [
        Criterion(
            activity_id=r["activity_id"],
            criterion_id=r["criterion_id"],
            component=r["component"],
            feature=r["feature"],
            function=r["function"],
            a=(r["a_low"], r["a_central"], r["a_high"]),
            b=(r["b_low"], r["b_central"], r["b_high"]),
            classes=r["classes"],
            gate=r["gate"],
            g=(r["g_low"], r["g_central"], r["g_high"]),
            weight=float(r["weight"] or 1.0),
            unknown_score=float(r["unknown_score"] or 0.5),
            unknown_gate=r["unknown_gate"] or "pass",
            source=r["source"],
            quality=r["quality"],
        )
        for r in csv.DictReader(io.StringIO(criteria_csv))
    ]
    weights = {
        (r["group"], r["set"]): GroupWeights(
            resource=float(r["w_resource"]),
            market=float(r["w_market"]),
            demand=float(r["w_demand"]),
            source=r["source"],
        )
        for r in csv.DictReader(io.StringIO(weights_csv))
    }
    placement = {
        r["activity_id"]: (r["rule"], r["source"])
        for r in csv.DictReader(io.StringIO(placement_csv))
    }
    arch = [
        ArchetypeClause(
            archetype_id=r["archetype_id"],
            name=r["name"],
            clause=int(r["clause"]),
            feature=r["feature"],
            op=r["op"],
            low=_num(r["low"]),
            central=_num(r["central"]),
            high=_num(r["high"]),
            members=tuple(x for x in r["members"].split(";") if x),
            source=r["source"],
            quality=r["quality"],
        )
        for r in csv.DictReader(io.StringIO(archetypes_csv))
    ]
    return Criteria(
        version=version, criteria=crits, weights=weights, placement=placement, archetypes=arch
    )
