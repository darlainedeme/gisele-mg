"""The seven community archetypes.

An archetype is a bundle of activities with a demand pattern and a business-case set, triggered by
geography: it is how the page says "this reads as a fishing landing site" and proposes the bundle at
once. It fires when every clause holds; inside a clause the alternatives are ORed (a marketplace tag
or ten commercial buildings). Its strength is the weighted mean of its strength terms in the
criteria table ("archetype.<id>"), or, for an archetype without terms, the mean score of its member
activities. Where the country's settlements have been ranked on the same terms, the result says
where the site sits among those the trigger fires on (the fishing trigger fires on 85% of the
settlements within 1 km of fishable water, so a strong fishing village has to look different from
one that is merely by the water).

How they differ from the RAMP archetypes of Stevanato et al. (2020) and MicroGridsPy's
endogenous load archetypes: those are demand-side load profiles by user class, chosen
by the modeller. These are triggered by the place's geography, place their loads on the
map, and carry a business case per activity. What is borrowed: the hourly shapes of each
activity come from RAMP (the catalogue's generator), and the idea of a reusable bundle of
users with a daily pattern is the archetype idea both of them use.

A mine only triggers once the user confirms an industrial mine (a pin); quarries and
artisanal sites within reach become a prompt (Kotsadam and Tolonen 2016 is on industrial
mines).
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel

from gisele.core.block4.v2.scoring import ActivityScore, Feature
from gisele.core.block4.v2.scoring import evaluate as eval_criterion
from gisele.core.block4.v2.tables import LEVELS, ArchetypeClause, Criteria, Level


class ClauseResult(BaseModel):
    clause: int
    feature: str
    op: str
    threshold: float | None
    value: float | bool | None
    holds: bool | None  # None: the feature is unknown
    source: str
    quality: str


class ArchetypeResult(BaseModel):
    archetype_id: str
    name: str
    triggered: bool
    triggered_at: dict[str, bool]  # low, central, high thresholds
    unknown: bool  # a clause could not be decided for lack of data
    prompt: str | None = None
    strength: float | None
    strength_basis: str = "the mean score of its member activities"
    strength_terms: list[dict[str, object]] = []
    # where the site's strength sits among the country's settlements the trigger fires
    # on: n, share_below, band (weak, moderate, strong by national terciles), source
    national: dict[str, object] | None = None
    members: list[str]
    clauses: list[ClauseResult]
    note: str


def _holds(c: ArchetypeClause, feats: Mapping[str, Feature], level: Level) -> ClauseResult:
    f = feats.get(c.feature)
    x = None if f is None else f.value
    thr = c.at(level)
    if x is None:
        holds = None
    elif c.op == "true":
        holds = bool(x)
    elif thr is None:
        holds = None
    elif c.op == "min":
        holds = float(x) >= thr
    else:
        holds = float(x) <= thr
    return ClauseResult(
        clause=c.clause,
        feature=c.feature,
        op=c.op,
        threshold=thr,
        value=x if not isinstance(x, float) else round(x, 4),
        holds=holds,
        source=c.source,
        quality=c.quality,
    )


def _fires(clauses: list[ClauseResult]) -> tuple[bool, bool]:
    fired, unknown = True, False
    for k in sorted({c.clause for c in clauses}):
        alts = [c for c in clauses if c.clause == k]
        if any(c.holds for c in alts):
            continue
        fired = False
        if any(c.holds is None for c in alts):
            unknown = True
    return fired, unknown


NOTES = {
    "fishing": "ice maker, cold room, freezing, battery charging for boat lights, electric drying; "
    "evidence PRODUSE's Lake Victoria cases (Kiyindi, Ssenyi) and Jumeme's Lake Victoria sites",
    "agro_hub": "mills, expeller, dryer, feed mill, storage with ventilation",
    "trading_centre": "shops, bars, charging, salon, tailoring, guest house, mobile-money agent",
    "dairy": "milk chiller, feed mill, water pumping, veterinary fridge",
    "irrigation": "pumps, vegetable cold storage",
    "peri_urban": "welding, carpentry, digital services, bakery",
    "mining": "welding, restaurants, guest houses, an anchor the user confirms",
}


def strength_of(
    criteria: Criteria, aid: str, feats: Mapping[str, Feature], level: Level = "central"
) -> tuple[float | None, list[dict[str, object]]]:
    """The weighted mean of the archetype's strength terms, and the terms, or None when it
    has none."""
    terms = [c for c in criteria.of(f"archetype.{aid}") if c.weight > 0]
    if not terms:
        return None, []
    rs = [eval_criterion(c, feats, level) for c in terms]
    tot = sum(r.weight for r in rs)
    value = sum(r.weight * r.score for r in rs) / tot if tot > 0 else None
    return (None if value is None else round(value, 4)), [r.model_dump() for r in rs]


def national_rank(value: float, norms: Mapping[str, object]) -> dict[str, object]:
    """The share of the country's triggering settlements below this strength, and its
    band by the national terciles."""
    vals = sorted(float(v) for v in norms.get("strengths", []))  # type: ignore[attr-defined]
    n = len(vals)
    if n == 0:
        return {}
    below = sum(1 for v in vals if v < value) / n
    t1, t2 = vals[int(n / 3)], vals[int(2 * n / 3)]
    band = "strong" if value >= t2 else ("moderate" if value >= t1 else "weak")
    return {
        "n": n,
        "share_below": round(below, 4),
        "band": band,
        "terciles": [round(t1, 4), round(t2, 4)],
        "source": norms.get("source", ""),
    }


def evaluate(
    criteria: Criteria,
    feats: Mapping[str, Feature],
    scores: Mapping[str, ActivityScore],
    norms: Mapping[str, Mapping[str, object]] | None = None,
) -> list[ArchetypeResult]:
    out: list[ArchetypeResult] = []
    ids: list[str] = []
    for c in criteria.archetypes:
        if c.archetype_id not in ids:
            ids.append(c.archetype_id)
    for aid in ids:
        cls = [c for c in criteria.archetypes if c.archetype_id == aid]
        at: dict[str, bool] = {}
        central: list[ClauseResult] = []
        unknown = False
        for level in LEVELS:
            res = [_holds(c, feats, level) for c in cls]
            fired, unk = _fires(res)
            at[level] = fired
            if level == "central":
                central, unknown = res, unk
        members = list(cls[0].members)
        ms = [scores[m].score for m in members if m in scores]
        strength, terms = strength_of(criteria, aid, feats)
        basis = "the weighted mean of its strength terms (criteria table)"
        if strength is None:
            strength = round(sum(ms) / len(ms), 4) if ms else None
            basis = "the mean score of its member activities"
        nat = None
        if strength is not None and norms and aid in norms and terms:
            nat = national_rank(strength, norms[aid]) or None
        prompt = None
        if aid == "mining" and not at["central"]:
            q = feats.get("quarry_km")
            if q is not None and q.value is not None and float(q.value) <= 20.0:
                prompt = (
                    f"a quarry or extraction site lies {float(q.value):.1f} km away: if it is "
                    "an industrial "
                    "mine, pin it as an anchor and the mining-adjacent bundle applies"
                )
        out.append(
            ArchetypeResult(
                archetype_id=aid,
                name=cls[0].name,
                triggered=at["central"],
                triggered_at=at,
                unknown=unknown,
                prompt=prompt,
                strength=strength,
                strength_basis=basis,
                strength_terms=terms,
                national=nat,
                members=members,
                clauses=central,
                note=NOTES.get(aid, ""),
            )
        )
    return out
