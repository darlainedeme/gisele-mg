"""The geography engine's scoring.

Each criterion reads one site feature and normalises it to 0 to 1 with a declared
function: `ramp(a, b)`, `decay(a)` (a the half-distance) or a step table (`class`,
`flag`). Inside a component (resource, market, demand) the criteria average by their
weights; the three components add by the value-chain group's weights,
renormalised over the components an activity has. A gate that fails sets the score to
zero and the raw score stays beside it. A criterion weighted zero is skipped whole,
its gate too, so it has exactly no effect. Constraints only gate.

The gated weighted sum is the default; the weighted geometric mean runs beside it as the
sensitivity suited to surplus chains. Weights are also drawn from a Dirichlet
around the defaults (concentration 20) with a fixed seed, so the page can say how often
the top candidate keeps its rank.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

import numpy as np
from pydantic import BaseModel, ConfigDict

from gisele.core.block4.v2.tables import Criteria, Criterion, GroupWeights, Level
from gisele.core.types import Tag

COMPONENTS = ("resource", "market", "demand")
DIRICHLET_CONCENTRATION = 20.0
DIRICHLET_DRAWS = 200


class Feature(BaseModel):
    """One site feature the engine reads, with where it came from."""

    model_config = ConfigDict(frozen=True)

    value: float | bool | None
    unit: str | None = None
    tag: Tag | None = None
    sources: tuple[str, ...] = ()
    note: str | None = None
    fallback: bool = False  # computed by the tagged backup because a source was down

    @property
    def known(self) -> bool:
        return self.value is not None


Features = Mapping[str, Feature]


class CriterionResult(BaseModel):
    criterion_id: str
    component: str
    feature: str
    value: float | bool | None
    function: str
    score: float
    weight: float
    gate: str
    threshold: float | None
    passed: bool | None  # None: no gate
    unknown: bool
    source: str
    quality: str


class ActivityScore(BaseModel):
    activity_id: str
    group: str
    score: float  # gated weighted sum
    raw: float  # before gates
    geometric: float  # the weighted geometric mean, gated
    components: dict[str, float | None]
    weights: dict[str, float]
    gates_passed: bool
    failed_gates: list[str]
    unknown_features: list[str]
    criteria: list[CriterionResult]


def ramp(x: float, a: float, b: float) -> float:
    if a == b:
        return 1.0 if x >= a else 0.0
    if a < b:
        return float(min(1.0, max(0.0, (x - a) / (b - a))))
    return float(min(1.0, max(0.0, (a - x) / (a - b))))


def decay(x: float, half: float) -> float:
    if half <= 0:
        return 0.0
    return float(0.5 ** (max(x, 0.0) / half))


def step(x: float | bool, classes: str) -> float:
    """ "50:1;100:0.8;inf:0.2" (at or below the threshold scores the score) or
    "true:1;false:0.5"."""
    pairs = [p.split(":") for p in classes.split(";") if p]
    if isinstance(x, bool) or all(k in ("true", "false") for k, _ in pairs):
        want = "true" if bool(x) else "false"
        for k, v in pairs:
            if k == want:
                return float(v)
        return 0.0
    for k, v in pairs:
        if float(x) <= (math.inf if k == "inf" else float(k)):
            return float(v)
    return 0.0


def _param(
    raw: tuple[str, str, str], level: Level, c: Criterion, feats: Features, which: str
) -> float | None:
    s = raw[{"low": 0, "central": 1, "high": 2}[level]] or raw[1]
    if s == "":
        return None
    if s.startswith("p") and s[1:].isdigit():
        n = feats.get(f"norm.{c.feature}.{s}")
        return None if n is None or n.value is None else float(n.value)
    return float(s)


def evaluate(
    c: Criterion,
    feats: Features,
    level: Level = "central",
    overrides: Mapping[str, float] | None = None,
) -> CriterionResult:
    ov = overrides or {}
    weight = float(ov.get(f"criteria.{c.key}.weight", c.weight))
    f = feats.get(c.feature)
    x = None if f is None else f.value
    a = _param(c.a, level, c, feats, "a")
    b = _param(c.b, level, c, feats, "b")
    thr = ov.get(f"criteria.{c.key}.gate")
    threshold = float(thr) if thr is not None else _param(c.g, level, c, feats, "g")
    unknown = x is None or (c.function in ("ramp",) and (a is None or b is None))
    if unknown:
        score = c.unknown_score
    elif c.function == "ramp":
        score = ramp(float(x), float(a or 0.0), float(b or 0.0))  # type: ignore[arg-type]
    elif c.function == "decay":
        score = decay(float(x), float(a or 0.0))  # type: ignore[arg-type]
    elif c.function in ("class", "flag"):
        score = step(x, c.classes) if c.classes else 1.0  # type: ignore[arg-type]
    else:
        raise ValueError(f"unknown function {c.function} in {c.key}")
    passed: bool | None = None
    if c.gate:
        if x is None or threshold is None:
            passed = c.unknown_gate == "pass"
        elif c.gate == "min":
            passed = float(x) >= threshold
        elif c.gate == "max":
            passed = float(x) <= threshold
    return CriterionResult(
        criterion_id=c.criterion_id,
        component=c.component,
        feature=c.feature,
        value=x if not isinstance(x, float) else round(x, 6),
        function=_describe(c, a, b),
        score=round(float(score), 6),
        weight=weight,
        gate=c.gate,
        threshold=threshold,
        passed=passed,
        unknown=unknown,
        source=c.source,
        quality=c.quality,
    )


def _describe(c: Criterion, a: float | None, b: float | None) -> str:
    if c.function == "ramp":
        return f"ramp({a:g}, {b:g})" if a is not None and b is not None else "ramp(norms unknown)"
    if c.function == "decay":
        return f"decay(half {a:g})" if a is not None else "decay"
    return f"{c.function}{{{c.classes}}}" if c.classes else c.function


def group_weights(
    criteria: Criteria,
    group: str,
    wset: str = "central",
    overrides: Mapping[str, float] | None = None,
) -> dict[str, float]:
    gw: GroupWeights | None = criteria.weights.get((group, wset))
    base = (
        {"resource": 0.0, "market": 0.0, "demand": 0.0}
        if gw is None
        else {
            "resource": gw.resource,
            "market": gw.market,
            "demand": gw.demand,
        }
    )
    ov = overrides or {}
    return {k: float(ov.get(f"weights.{group}.{k}", v)) for k, v in base.items()}


def combine(
    results: list[CriterionResult], w: Mapping[str, float]
) -> tuple[dict[str, float | None], float, float]:
    comps: dict[str, float | None] = {}
    for comp in COMPONENTS:
        rs = [r for r in results if r.component == comp and r.weight > 0]
        tot = sum(r.weight for r in rs)
        comps[comp] = (sum(r.weight * r.score for r in rs) / tot) if tot > 0 else None
    present = {k: w[k] for k, v in comps.items() if v is not None and w.get(k, 0.0) > 0}
    wt = sum(present.values())
    if wt <= 0:
        return comps, 0.0, 0.0
    raw = sum(present[k] * float(comps[k] or 0.0) for k in present) / wt
    geo = math.exp(
        sum(present[k] * math.log(max(float(comps[k] or 0.0), 1e-9)) for k in present) / wt
    )
    return comps, raw, geo


def score_activity(
    act: str,
    group: str,
    criteria: Criteria,
    feats: Features,
    level: Level = "central",
    wset: str = "central",
    overrides: Mapping[str, float] | None = None,
) -> ActivityScore:
    results = [evaluate(c, feats, level, overrides) for c in criteria.of(act)]
    live = [r for r in results if r.weight > 0]
    w = group_weights(criteria, group, wset, overrides)
    comps, raw, geo = combine(live, w)
    failed = [r.criterion_id for r in live if r.passed is False]
    ok = not failed
    return ActivityScore(
        activity_id=act,
        group=group,
        score=round(raw if ok else 0.0, 6),
        raw=round(raw, 6),
        geometric=round(geo if ok else 0.0, 6),
        components={k: (None if v is None else round(v, 6)) for k, v in comps.items()},
        weights=w,
        gates_passed=ok,
        failed_gates=failed,
        unknown_features=sorted({r.feature for r in live if r.unknown}),
        criteria=results,
    )


def rank_stability(
    scores: list[ActivityScore], criteria: Criteria, seed: int, draws: int = DIRICHLET_DRAWS
) -> dict[str, float]:
    """The share of Dirichlet weight draws in which each activity ranks first among the
    candidates that pass their gates."""
    passing = [s for s in scores if s.gates_passed]
    if not passing:
        return {}
    rng = np.random.default_rng([seed, 42])
    comps = np.array(
        [
            [
                np.nan if s.components[k] is None else float(s.components[k] or 0.0)
                for k in COMPONENTS
            ]
            for s in passing
        ]
    )
    groups = sorted({s.group for s in passing})
    wins = np.zeros(len(passing))
    for _ in range(draws):
        wmat = np.zeros((len(passing), 3))
        for g in groups:
            first = next(s for s in passing if s.group == g)
            base = np.array([first.weights[k] for k in COMPONENTS])
            alpha = np.maximum(base, 1e-3) * DIRICHLET_CONCENTRATION
            draw = rng.dirichlet(alpha)
            for i, s in enumerate(passing):
                if s.group == g:
                    wmat[i] = draw
        present = ~np.isnan(comps)
        w_ = np.where(present, wmat, 0.0)
        tot = w_.sum(axis=1)
        val = np.where(
            tot > 0, (np.nan_to_num(comps) * w_).sum(axis=1) / np.where(tot > 0, tot, 1.0), 0.0
        )
        order = sorted(
            range(len(passing)), key=lambda i: (-round(float(val[i]), 9), passing[i].activity_id)
        )
        wins[order[0]] += 1
    return {s.activity_id: round(float(wins[i] / draws), 4) for i, s in enumerate(passing)}
