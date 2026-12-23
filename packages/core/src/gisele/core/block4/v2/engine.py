"""Productive use v2, the whole preview for one site.

Layer one (what is there) is block 4's, read from its stored output and mapped to the v2 catalogue,
plus the user's productive pins (when the tags miss them). Layer two (what the place could support)
scores every catalogue activity on the criteria table and places each candidate. The archetypes read
the same features. Each candidate that passes its gates, and each pinned or found activity, gets a
business case at the run's tariff, with the payback at two reference tariffs beside it.

Deterministic: the only draws are the Dirichlet weights, on a fixed seed. No I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core import household_size as hsz
from gisele.core.block4.v2 import (
    CODE_VERSION,
    POTENTIAL,
    PRODUSE_COUNTERWEIGHT,
    PRODUSE_SENTENCE,
    business,
    fishing,
    placement,
)
from gisele.core.block4.v2 import archetypes as arch
from gisele.core.block4.v2.scoring import ActivityScore, Feature, rank_stability, score_activity
from gisele.core.block4.v2.tables import Catalogue, Criteria, Level, Triple
from gisele.core.geometry import project_xy
from gisele.core.pins import Pin
from gisele.core.types import Tag

# block 4's sixteen types (v0) to the v2 catalogue
V0_TO_V2 = {
    "retail_shop": "shop",
    "bar_restaurant": "bar_restaurant",
    "phone_charging": "phone_charging",
    "tailoring": "tailoring",
    "hair_salon": "hair_salon",
    "carpentry": "carpentry",
    "welding": "welding",
    "milling": "hammer_mill",
    "oil_pressing": "oil_expeller",
    "drying_threshing": "thresher_sheller",
    "cold_storage": "cold_room",
    "milk_chilling": "milk_chiller",
    "irrigation_pumping": "irrigation_pump",
    "water_pumping": "water_kiosk",
    "guest_house": "guest_house",
    "small_manufacturing": "bakery",
}


# pins that are evidence about the site, not activities: the sawmill's forest licence or concession;
# the endpoint reads them into features
SITE_EVIDENCE_PINS = ("forest_licence", "forest_concession")


@dataclass
class V2Inputs:
    site_id: str
    aoi_hash: str
    features: dict[str, Feature]
    site: placement.SiteGeometry
    crs: str  # the site's metric CRS, to give points back in lon and lat
    catalogue: Catalogue
    criteria: Criteria
    tariff_usd_kwh: float
    tariff_source: str
    reference_tariffs: dict[str, float] = field(default_factory=dict)
    existing: list[dict[str, Any]] = field(default_factory=list)  # block 4's loads
    pins: tuple[Pin, ...] = ()
    overrides: dict[str, float] = field(default_factory=dict)
    level: Level = "central"
    seed: int = 20260924
    sources: list[str] = field(default_factory=list)
    fallbacks: list[str] = field(default_factory=list)
    # the harvest window for seasonality: zone, harvest_months, planting_months, source,
    # and GGCMI's planting and maturity as the cross-check
    calendar: dict[str, Any] = field(default_factory=dict)
    # the national strengths of each archetype's triggering settlements, to rank the site
    strength_norms: dict[str, dict[str, Any]] = field(default_factory=dict)
    # the one persons per household block 2 resolved, in place of the catalogue's
    # _common.persons_per_household; None keeps the catalogue's
    household_size: hsz.PersonsPerHousehold | None = None
    # every load's hourly day within its rated power (block 4's productive_fixes_bp2): off, the day
    # as the shape gives it
    cap_at_rated: bool = False


class PlacedPoint(BaseModel):
    rule: str
    lon: float
    lat: float
    building_id: str | None
    note: str
    tag: str


class Candidate(BaseModel):
    activity_id: str
    name: str
    sector: str
    group: str
    rank: int
    score: float
    raw: float
    geometric: float | None  # surplus chains only
    components: dict[str, float | None]
    weights: dict[str, float]
    gates_passed: bool
    failed_gates: list[str]
    unknown_features: list[str]
    top_share: float | None  # share of Dirichlet draws in which it ranks first
    # the other activities with the same score and components: the criteria can't tell them apart on
    # this site, so the page shows them as a tie
    tied_with: list[str] = Field(default_factory=list)
    maturity: str
    placement: PlacedPoint | None
    criteria: list[dict[str, Any]]
    label: str = POTENTIAL


class Existing(BaseModel):
    id: str
    activity_id: str | None
    name: str
    status: str  # existing, pinned
    lon: float | None
    lat: float | None
    source: str
    tag: str
    business_case: str | None = None  # the activity whose case applies


class LoadShape(BaseModel):
    activity_id: str
    daily_kwh: float
    kw: list[float]  # 24 hourly values, the central business case's day
    shape_source: str
    label: str = POTENTIAL


def _shape(c: business.BusinessCase, cat: Catalogue, cap: bool) -> LoadShape:
    """A case's hourly day: its daily energy over the activity's RAMP shape; with `cap`, within
    its rated power, the excess moved into its other open hours (`bricks.capped`), any energy
    with no room dropped and said."""
    kw = c.daily_kwh * cat.shapes.get(c.activity_id, np.full(24, 1 / 24))
    source = f"RAMP (rampdemand 0.5.2), seed {cat.shape_seeds.get(c.activity_id, '')}"
    daily = c.daily_kwh
    if cap and c.peak_kw and float(np.max(kw)) > float(c.peak_kw):
        from gisele.core.block4.bricks import capped

        peak = float(np.max(kw))
        kw, dropped = capped(kw, float(c.peak_kw))
        daily = round(float(kw.sum()), 4)
        source += (
            f"; capped at its rated {float(c.peak_kw):g} kW (its shape peaked at {peak:.2f} kW), "
            "the excess moved into its other open hours"
            + (f", {dropped:.2f} kWh a day with no room dropped" if dropped > 1e-9 else "")
        )
    return LoadShape(
        activity_id=c.activity_id,
        daily_kwh=daily,
        kw=[round(float(v), 5) for v in kw],
        shape_source=source,
    )


class ProductiveV2Result(BaseModel):
    site_id: str
    aoi_hash: str
    code_version: str = CODE_VERSION
    catalogue_version: str
    criteria_version: str
    label: str = POTENTIAL
    produse: str = PRODUSE_SENTENCE
    produse_counterweight: str = PRODUSE_COUNTERWEIGHT
    tariff_usd_kwh: float
    tariff_source: str
    reference_tariffs: dict[str, float]
    calendar: dict[str, Any] = Field(default_factory=dict)
    features: dict[str, Feature]
    existing: list[Existing]
    candidates: list[Candidate]
    top_candidate_stability: float | None
    ranking_geometric: list[str]
    archetypes: list[arch.ArchetypeResult]
    business_cases: list[business.BusinessCase]
    loads: list[LoadShape]
    sources: list[str]
    fallbacks: list[str]
    warnings: list[str]
    placeholders: int  # parameters tagged ASSUMPTION the preview used
    notes: list[str] = Field(default_factory=list)


def derived(cat: Catalogue, feats: dict[str, Feature]) -> dict[str, Feature]:
    """The processed tonnages the criteria read: the catchment's production times each
    activity's share processed locally."""
    out = dict(feats)

    def raw(key: str) -> tuple[float | None, Feature | None]:
        f = feats.get(key)
        return (None if f is None or f.value is None else float(f.value)), f

    # the settlement's fishing boats: households x persons per household over the people a boat
    # supports in a landing community (catalogue _fish.people_per_vessel)
    hh, hf = raw("households")
    ppv = cat.f("_fish", "people_per_vessel", "central", 42.0)
    pph = cat.f("_common", "persons_per_household", "central", 4.4)
    out["fishing_vessels"] = Feature(
        value=None if hh is None else round(fishing.vessels(hh, pph, ppv), 3),
        unit="boats",
        tag=Tag.DEFAULT,
        sources=() if hf is None else hf.sources,
        note=f"households x {pph:g} persons over {ppv:g} people a boat",
    )
    for key, src, act in (
        ("staple_processed_t", "staple_t_10km", "hammer_mill"),
        ("maize_processed_t", "maize_t_10km", "thresher_sheller"),
        ("cereal_processed_t", "cereal_t_10km", "hammer_mill"),
        ("rice_processed_t", "rice_t_10km", "rice_huller"),
        ("cassava_processed_t", "cassava_t_10km", "cassava_grater"),
        ("oilseed_processed_t", "oilseed_t_5km", "oil_expeller"),
    ):
        v, f = raw(src)
        share = cat.f(act, "share_processed_locally", "central", 0.4)
        out[key] = Feature(
            value=None if v is None else round(v * share, 3),
            unit="t/yr",
            tag=Tag.DEFAULT if f is None else f.tag,
            sources=() if f is None else f.sources,
            note=f"{src} x {share:g}, {act}'s share processed locally",
            fallback=bool(f and f.fallback),
        )
    return out


def _lonlat(x: float, y: float, crs: str) -> tuple[float, float]:
    lon, lat = project_xy(np.array([x]), np.array([y]), crs, "EPSG:4326")
    return round(float(lon[0]), 7), round(float(lat[0]), 7)


def _point(p: placement.Placement, crs: str) -> PlacedPoint:
    lon, lat = _lonlat(p.x, p.y, crs)
    return PlacedPoint(
        rule=p.rule, lon=lon, lat=lat, building_id=p.building_id, note=p.note, tag=p.tag.value
    )


def _pin_activity(kind: str, cat: Catalogue) -> str | None:
    if kind in cat.activities:
        return kind
    return V0_TO_V2.get(kind)


def layer_one(inp: V2Inputs) -> tuple[list[Existing], list[str]]:
    """Layer one: block 4's loads mapped to v2, and the user's productive pins."""
    cat, crit = inp.catalogue, inp.criteria
    warnings: list[str] = []
    existing: list[Existing] = []
    for u in inp.existing:
        tid = str(u.get("type_id", ""))
        v2 = V0_TO_V2.get(tid)
        if u.get("status") in ("pinned",):
            continue  # the pins come below, from the run's parameters
        existing.append(
            Existing(
                id=str(u.get("id")),
                activity_id=v2,
                name=str(u.get("type_name", tid)),
                status="existing" if u.get("status") != "expected" else "expected",
                lon=u.get("lon"),
                lat=u.get("lat"),
                source=f"block 4 layer one: {u.get('rule', '')}",
                tag=str(u.get("tag", "proxy")),
                business_case=v2,
            )
        )
    for k, pin in enumerate(inp.pins):
        pact = _pin_activity(pin.kind, cat)
        if pact is None:
            if not pin.public and pin.kind not in SITE_EVIDENCE_PINS:
                warnings.append(f"pin '{pin.kind}' is not a v2 activity")
            continue
        rule = crit.placement.get(pact, ("centre_of_gravity", ""))[0]
        places = placement.place_many(rule, inp.site, pin.count) if not pin.placed else []
        for j in range(pin.count):
            if pin.placed:
                lon, lat, note = pin.lon, pin.lat, f"placed by the user: {pin.source}"
            else:
                p = _point(places[j], inp.crs)
                lon, lat, note = (
                    p.lon,
                    p.lat,
                    f"pinned without a point ({pin.source}); placed by the {rule} rule: {p.note}",
                )
            existing.append(
                Existing(
                    id=f"pin:{k}:{j}",
                    activity_id=pact,
                    name=pin.name or cat.activities[pact].name,
                    status="pinned",
                    lon=lon,
                    lat=lat,
                    source=note,
                    tag=Tag.USER.value,
                    business_case=pact,
                )
            )
    return existing, warnings


def market_room(
    cat: Catalogue, feats: dict[str, Feature], existing: list[Existing], level: Level
) -> dict[str, Feature]:
    """How much of each local service's market the existing units leave: 1 - existing / expected,
    expected = households x units per 1,000 households. The existing count is layer one (block 4's
    found businesses and the user's pins)."""
    out = dict(feats)
    hh_f = feats.get("households")
    hh = None if hh_f is None or hh_f.value is None else float(hh_f.value)
    counts: dict[str, int] = {}
    for e in existing:
        if e.activity_id and e.status in ("existing", "pinned"):
            counts[e.activity_id] = counts.get(e.activity_id, 0) + 1
    for (act, param), t in cat.params.items():
        if param != "units_per_1000_households":
            continue
        per = t.at(level)
        n = counts.get(act, 0)
        if hh is None or per is None:
            out[f"room_share.{act}"] = Feature(
                value=None, unit="share", tag=Tag.DEFAULT, note="households unknown"
            )
            continue
        expected = hh * float(per) / 1000.0
        room = 0.0 if expected <= 0 else max(0.0, 1.0 - n / expected)
        out[f"room_share.{act}"] = Feature(
            value=round(room, 4),
            unit="share",
            tag=Tag.PROXY if t.quality != "ASSUMPTION" else Tag.DEFAULT,
            sources=("block 4 layer one", "user pins"),
            note=f"{n} existing of {expected:.1f} expected ({float(per):g} per 1,000 households)",
        )
    return out


def with_household_size(cat: Catalogue, size: hsz.PersonsPerHousehold | None) -> Catalogue:
    """The catalogue with block 2's persons per household in place of its
    _common.persons_per_household (4.4, 4 to 5, an ASSUMPTION "until block 2's own figure is read"):
    one value at every level, with its source and tag."""
    if size is None:
        return cat
    key = ("_common", "persons_per_household")
    old = cat.params.get(key)
    params = dict(cat.params)
    params[key] = Triple(
        low=size.value,
        central=size.value,
        high=size.value,
        text=f"{size.value:g}",
        unit=old.unit if old is not None else "persons",
        source=f"block 2's persons per household: {size.describe()}",
        quality=size.tag.value,
    )
    return replace(cat, params=params)


def run_v2(inp: V2Inputs) -> ProductiveV2Result:
    cat, crit = with_household_size(inp.catalogue, inp.household_size), inp.criteria
    existing, warnings = layer_one(inp)
    feats = market_room(cat, derived(cat, inp.features), existing, inp.level)

    # layer two: score every scored activity
    scores: dict[str, ActivityScore] = {}
    for act in crit.scored:
        a = cat.activities.get(act)
        if a is None or a.pin_only:
            continue
        scores[act] = score_activity(act, a.group, crit, feats, inp.level, "central", inp.overrides)
    stability = rank_stability(list(scores.values()), crit, inp.seed)
    order = sorted(scores.values(), key=lambda s: (-s.score, -s.raw, s.activity_id))
    geo_order = [
        s.activity_id
        for s in sorted(scores.values(), key=lambda s: (-s.geometric, s.activity_id))
        if s.gates_passed
    ]
    candidates: list[Candidate] = []
    for rank, s in enumerate(order, start=1):
        a = cat.activities[s.activity_id]
        rule = crit.placement.get(s.activity_id, ("centre_of_gravity", ""))[0]
        pt = _point(placement.place(rule, inp.site), inp.crs) if s.gates_passed else None
        candidates.append(
            Candidate(
                activity_id=s.activity_id,
                name=a.name,
                sector=a.sector,
                group=a.group,
                rank=rank,
                score=s.score,
                raw=s.raw,
                geometric=s.geometric if a.group == "surplus" else None,
                components=s.components,
                weights=s.weights,
                gates_passed=s.gates_passed,
                failed_gates=s.failed_gates,
                unknown_features=s.unknown_features,
                top_share=stability.get(s.activity_id),
                maturity=cat.text(s.activity_id, "maturity"),
                placement=pt,
                criteria=[r.model_dump() for r in s.criteria],
            )
        )
    for c in candidates:
        if not c.gates_passed:
            continue
        c.tied_with = [
            o.activity_id
            for o in candidates
            if o.activity_id != c.activity_id
            and o.gates_passed
            and abs(o.score - c.score) < 1e-6
            and o.components == c.components
        ]
    passing = [c for c in candidates if c.gates_passed]
    top_stab = stability.get(passing[0].activity_id) if passing else None

    # business cases: passing candidates, then any activity found or pinned
    wanted: list[str] = [c.activity_id for c in passing]
    for e in existing:
        if e.business_case and e.business_case not in wanted and e.business_case in cat.activities:
            wanted.append(e.business_case)
    cases = [
        business.build(
            cat, act, feats, inp.tariff_usd_kwh, inp.level, inp.reference_tariffs, inp.calendar
        )
        for act in wanted
    ]
    loads = [
        _shape(c, cat, inp.cap_at_rated)
        for c in cases
        if c.status == "computed" and c.daily_kwh > 0
    ]
    archetypes = arch.evaluate(crit, feats, scores, inp.strength_norms)
    used = {ln.name for c in cases for ln in c.inputs if ln.quality == "ASSUMPTION"}
    unknown = sorted({f for s in scores.values() for f in s.unknown_features})
    if unknown:
        warnings.append(
            "unknown features score their declared default and are listed: " + ", ".join(unknown)
        )
    return ProductiveV2Result(
        site_id=inp.site_id,
        aoi_hash=inp.aoi_hash,
        catalogue_version=cat.version,
        criteria_version=crit.version,
        tariff_usd_kwh=inp.tariff_usd_kwh,
        tariff_source=inp.tariff_source,
        reference_tariffs=dict(inp.reference_tariffs),
        calendar=dict(inp.calendar),
        features=feats,
        existing=existing,
        candidates=candidates,
        top_candidate_stability=top_stab,
        ranking_geometric=geo_order,
        archetypes=archetypes,
        business_cases=cases,
        loads=loads,
        sources=sorted(set(inp.sources)),
        fallbacks=list(inp.fallbacks),
        warnings=warnings,
        placeholders=len(used),
    )
