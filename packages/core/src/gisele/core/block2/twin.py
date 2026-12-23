"""Block 2, the community digital twin: layers, sections, audit and summary.

Buildings arrive with their precomputed (or live) attributes. This function adds
what depends on the site: the served flag (HREA and line evidence within the drop distance, the same
`served_evidence` block 1 uses), manual overrides (which always win and survive a re-run), sections,
and the map layers.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field

from gisele.core import household_size as hsz
from gisele.core.block0.site import SiteCard
from gisele.core.block1 import served as srv
from gisele.core.block2 import homesteads as hs
from gisele.core.block2 import household_rule as hrule
from gisele.core.block2 import institutions as instmod
from gisele.core.block2 import lone_small_homes as lone
from gisele.core.block2 import official as offmod
from gisele.core.block2 import sections as secmod
from gisele.core.block2 import served_rule as srule
from gisele.core.block2.attributes import PARAMS as ATTR_PARAMS
from gisele.core.block2.attributes import building_attributes
from gisele.core.block2.homesteads import (
    SiteHomes,
    homestead_layer,
    homestead_meters,
    homesteads_of,
)
from gisele.core.features import Feature
from gisele.core.geojson import Layer, feature_collection
from gisele.core.geometry import WGS84, project
from gisele.core.params import resolve, values
from gisele.core.types import AOI, Artefact, FeatureSet, RasterWindow, Tag, Value

CODE_VERSION = "block2/22"
OUTPUT_CODE_VERSION = "block2/14"

WATER_WORDS = ("water", "well", "borehole", "tap", "fountain", "pump")
LAYER_CLIP_M = 1000.0


class Override(BaseModel):
    """A user's edit of one building. Any field left None keeps the computed value."""

    klass: str | None = None
    subtype: str | None = None
    households: int | None = None


class TwinSummary(BaseModel):
    buildings: Value
    households: Value
    persons: Value
    lit_share: Value
    served_buildings: Value
    sections: Value
    by_class: dict[str, int]
    by_subtype: dict[str, int]
    roof_material: Value
    # the public facilities the country's official lists place
    official_facilities: Value | None = None


class Twin(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    site_id: str
    aoi_hash: str
    summary: TwinSummary
    audit: dict[str, int]
    layers: dict[str, Any]  # name -> Layer (canonical GeoJSON bytes)
    parameters: dict[str, Value]
    overrides_applied: int
    # each official list read, what it placed here and the year it describes
    official: list[dict[str, Any]] = Field(default_factory=list)
    # how households were counted, the user's choice of three, and for the two building rules the
    # national check the page and the report show
    household_rule: dict[str, Any] = Field(default_factory=dict)
    # the served rule's switch and what it left out
    served_rule: dict[str, Any] = Field(default_factory=dict)
    # the one persons per household blocks 2, 3 and 4 use, where it comes from and the switch that
    # chose it: `gisele.core.household_size.PersonsPerHousehold`
    household_size: dict[str, Any] = Field(default_factory=dict)
    code_version: str = OUTPUT_CODE_VERSION
    # the final building table (attributes after overrides, served flag, section),
    # which the runner writes as buildings.parquet for blocks 3 to 7; not serialised
    table: Any = Field(default=None, exclude=True)


@dataclass
class TwinInputs:
    aoi: AOI
    card: SiteCard
    buildings: Artefact[FeatureSet]
    roads: Artefact[FeatureSet]
    infrastructure: Artefact[FeatureSet]
    places: Artefact[FeatureSet]
    water: Artefact[FeatureSet]
    grid: Artefact[FeatureSet]  # the national grid layer (OSM and gridfinder lines)
    # the country table's persons per household (4.4 where it has none), block 2's own value where
    # neither the census nor the survey covers the country; tagged user or measured when the user
    # edited it, and then used by blocks 2, 3 and 4 alike
    persons_per_household: float
    overrides: dict[str, Override] = field(default_factory=dict)
    dre_inside: bool | None = None  # tier 3, the same value block 1 computes
    imagery_classifier: Callable[[FeatureSet], FeatureSet] | None = None
    # the user's edits: "block2.<name>" for the twin's own, and block 1's served
    # threshold and drop distance ("block1.hrea_threshold", "block1.drop_distance_m"),
    # which both blocks read so they agree
    assumptions: Mapping[str, Any] | None = None
    # the country's official facility lists, read before any tag or footprint rule
    official: tuple[offmod.OfficialList, ...] = ()
    # the country's national check of the household rules (`gisele.data.homesteads`):
    # households each rule implies across the country against the census; none elsewhere
    household_check: tuple[Mapping[str, Any], ...] = ()
    # the one household size: the census cells, the DHS 2022-23 read for the site, and the tag of
    # the country table's value (default, or user or measured when the user edited it)
    census: hsz.Census | None = None
    survey: Any = None  # gisele.core.wealth.HouseholdSize
    survey_sources: tuple[str, ...] = ()
    persons_per_household_tag: Tag = Tag.DEFAULT
    features: tuple[Feature, ...] = ()
    hrea: RasterWindow | None = None
    # the buildings in a ring around the site with their homestead columns, read only where the
    # run sets the homestead-distance override (`homesteads.override_distances`)
    ring_buildings: FeatureSet | None = None


PRECOMPUTE_PARAMS = (
    "road_search_m",
    "roadside_m",
    "size_min_m2",
    "size_medium_m2",
    "size_large_m2",
    "strip_elongation",
    "h3_resolution",
    "partition_resolution",
)


def _plain(v: Any) -> Any:
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and np.isnan(v):
        return None
    return v


def _fc(geoms: np.ndarray | list[Any], props: list[dict[str, Any]]) -> Layer:
    """A layer from per-feature property dicts (the small layers)."""
    keys = sorted({k for p in props for k in p})
    return feature_collection(
        np.asarray(geoms, dtype=object) if len(geoms) else np.empty(0, dtype=object),
        {k: [p.get(k) for p in props] for k in keys},
    )


def _outline(g: Any) -> Any:
    """A clipped section's outline. A section that touches the site's edge along a line or at a
    point clips to a collection, whose boundary shapely leaves undefined (None), so its polygons'
    outline."""
    if shapely.get_type_id(g) != 7:  # not a GeometryCollection
        return g.boundary
    polys = [p for p in shapely.get_parts(g) if shapely.get_type_id(p) in (3, 6)]
    return shapely.boundary(shapely.union_all(polys)) if polys else shapely.LineString()


def _snap_to_site(faces: list[Any], site: Any) -> list[Any]:
    """Clip sections to the exact site polygon and give leftover slivers to a neighbour,
    so the sections cover the site exactly (block 2 test 3)."""
    clipped = [shapely.intersection(f, site) for f in faces]
    rest = shapely.difference(site, shapely.union_all(clipped))
    for part in shapely.get_parts(rest):
        if part.is_empty:
            continue
        shared = [shapely.intersection(part.boundary, _outline(f)).length for f in clipped]
        k = (
            int(np.argmax(shared))
            if max(shared, default=0) > 0
            else int(np.argmin([shapely.distance(part, f) for f in clipped]))
        )
        clipped[k] = shapely.union(clipped[k], part)
    return clipped


def household_size(inp: TwinInputs, edits: Mapping[str, Any]) -> hsz.PersonsPerHousehold:
    """The site's one persons per household: the user's edit of the country table's value, else the
    census lookup (or the DHS 2022-23 under the named sensitivity) at the site card's district,
    province and stratum, else the country table's value as block 2's own."""
    card = inp.card

    def text(v: Value) -> str | None:
        return v.value if isinstance(v.value, str) else None

    source = resolve(hsz.PARAMS, edits, "block2")["household_size_source"].value
    residence = hsz.residence_of(text(card.stratum))
    tag = inp.persons_per_household_tag
    got = hsz.resolve(
        source,
        inp.census,
        inp.survey,
        text(card.district),
        text(card.province),
        residence,
        edit=(inp.persons_per_household, tag) if tag in (Tag.USER, Tag.MEASURED) else None,
        survey_sources=inp.survey_sources,
    )
    return got or hsz.own(inp.persons_per_household, "the country table", source, residence)


def _neutral(col: np.ndarray) -> Any:
    """A drawn building's value in a column it does not carry: 0 for a number or a flag, "" for
    text. The national side tables join their numbers as object arrays, so the column's values
    decide, not only its dtype."""
    if col.dtype.kind in "biuf":
        return 0
    first = next((v for v in col if v is not None and not isinstance(v, str)), None)
    return 0 if isinstance(first, (int, float, np.number, np.bool_)) else ""


def edited_buildings(inp: TwinInputs) -> tuple[FeatureSet, dict[str, Override]]:
    """Append live attributes for drawn footprints, then remove ids. Manual classes
    are applied after official and household rules, as existing overrides are."""
    b = inp.buildings.payload
    overrides = dict(inp.overrides)
    for f in inp.features:
        if f.kind != "building_added":
            continue
        raw = FeatureSet(
            geometry=np.array([shapely.geometry.shape(f.geometry)], dtype=object),
            columns={"id": np.array([f.id], dtype=object), "source": np.array(["user"])},
        )
        added = building_attributes(
            raw, inp.roads.payload, inp.places.payload, inp.hrea, inp.persons_per_household
        )
        columns = {}
        for k in sorted(b.columns.keys() | added.columns.keys()):
            # National homestead/institution columns are absent on a drawn building.
            # Give their typed columns neutral values so it stays outside every group.
            default = _neutral(b.columns[k] if k in b.columns else added.columns[k])
            columns[k] = np.concatenate([b.column(k, default), added.column(k, default)])
        b = FeatureSet(np.concatenate([b.geometry, added.geometry]), columns)
        props = f.properties
        klass = props.get("class", "residential")
        # A drawn household is a customer even when its footprint's size rule called
        # it an outbuilding. Explicit household counts keep the existing override rule.
        hh = props.get("households")
        if hh is None:
            hh = max(1, int(added.column("households")[0])) if klass == "residential" else 0
        overrides[f.id] = Override(
            klass=klass,
            subtype=props.get("subtype", "house" if klass == "residential" else None),
            households=hh,
        ).model_copy(update=inp.overrides.get(f.id, Override()).model_dump(exclude_none=True))
    removed = {f.properties["building_id"] for f in inp.features if f.kind == "building_removed"}
    if removed and len(b):
        b = b.take(np.flatnonzero(~np.isin(b.column("id"), sorted(removed))))
    return b, overrides


def build_twin(inp: TwinInputs) -> Twin:
    aoi_poly = inp.aoi.shape()
    crs = inp.aoi.crs
    b, overrides = edited_buildings(inp) if inp.features else (inp.buildings.payload, inp.overrides)
    n = len(b)
    bsrc = inp.buildings.sources

    klass = b.column("class").astype(object).copy() if n else np.empty(0, dtype=object)
    subtype = b.column("subtype").astype(object).copy() if n else np.empty(0, dtype=object)
    rule = b.column("class_rule").astype(object).copy() if n else np.empty(0, dtype=object)
    conf = b.column("class_confidence").astype(float).copy() if n else np.empty(0)
    hh = b.column("households").astype(np.int64).copy() if n else np.empty(0, dtype=np.int64)
    hh_rule = b.column("households_rule").astype(object).copy() if n else np.empty(0, dtype=object)
    ids = b.column("id") if n else np.empty(0, dtype=object)
    edits = dict(inp.assumptions or {})
    # one persons per household for blocks 2, 3 and 4
    size = household_size(inp, edits)
    # the household rule, the user's choice: homesteads by default, each residential building as
    # before them, or each building above a set area
    rule_in = resolve(hrule.PARAMS, edits, "block2")
    rule_chosen, rule_why = hrule.chosen(rule_in["household_rule"].value)
    at_least, area_why = hrule.min_area(rule_in["household_min_area_m2"].value)
    # the homesteads: a building the country's homestead tables reach takes their household (one per
    # homestead, at its head, unless the calibration dropped it)
    homes = homesteads_of(b) if rule_chosen == hrule.HOMESTEADS else SiteHomes.none(n)
    # the homestead-distance override, off unless the run sets it: the homesteads rebuilt live
    # at the user's distance (`homesteads.rechain`), compared with the tables' for the record
    hs_override = hs.override_distances(edits) if rule_chosen == hrule.HOMESTEADS else None
    hs_override_check: dict[str, Any] | None = None
    if hs_override is not None and homes.found.any():
        province = inp.card.province.value
        homes, hs_override_check = hs.rechain(
            b,
            homes,
            inp.ring_buildings,
            *hs_override,
            province=province if isinstance(province, str) else None,
            rule2=hrule.override_rule2_on(edits),
        )
    rule_used = rule_chosen
    if rule_chosen == hrule.HOMESTEADS and not homes.found.any():
        rule_used = hrule.BUILDINGS  # no homestead table reaches: the rule before them
    # households the draws take as they are: a homestead's, or a building's under the area rule
    fixed = np.zeros(n, dtype=bool)
    counted_n = ignored_n = 0
    if homes.found.any():
        hh = np.where(homes.found, homes.households, hh)
        hh_rule = np.where(
            homes.found,
            np.char.add("homestead:", homes.role.astype(str)).astype(object),
            hh_rule,
        )
        hh_rule[homes.found & homes.dropped] = "homestead:head, dropped by the calibration"
        fixed = homes.found.copy()
    elif rule_used == hrule.BUILDINGS_MIN_AREA and n:
        take, could = hrule.counted(klass, rule, b.column("area_m2").astype(float), at_least)
        hh = take.astype(np.int64)
        hh_rule = np.where(
            take,
            f"building:at-least-{at_least:g}m2, one household",
            np.where(could, f"building:under-{at_least:g}m2, not counted", "non-residential"),
        ).astype(object)
        # an untagged small building counted is a house now, not a store
        up = take & (klass == "ancillary")
        klass[up], subtype[up], conf[up] = "residential", "house", 0.6
        rule[up] = f"household rule:at-least-{at_least:g}m2"
        fixed = take.copy()
        counted_n, ignored_n = int(take.sum()), int((could & ~take).sum())

    if inp.imagery_classifier is not None:  # hook: AI classification where rules are unsure
        pass

    off_in = resolve(offmod.PARAMS, edits, "block2")
    area = b.column("area_m2").astype(float) if n else np.empty(0)
    size_class = b.column("size_class").astype(str) if n else np.empty(0, dtype=str)
    # the official lists first: a listed school or health unit is public whatever its
    # tags or footprint said (the user's edits below still win)
    placed = offmod.place(
        list(inp.official),
        b if n else FeatureSet.empty(),
        klass,
        subtype,
        area,
        size_class,
        aoi_poly,
        crs,
        float(values(off_in)["official_match_m"]),
    )
    for j in np.flatnonzero(placed.rule != ""):
        klass[j], subtype[j], rule[j] = "public", placed.kind[j], placed.rule[j]
        conf[j] = 0.95
        hh[j], hh_rule[j] = 0, "non-residential (official list)"

    # the institutional compounds, carved out before the homesteads: each is one customer on its
    # seed building, and the buildings that belong to it hold no household and are no customer of
    # their own. A listed facility, or its part, stays what its list says; the user's edits below
    # still win
    none = np.full(n, "", dtype=object)
    inst_id = homes.institution if homes.institution is not None else none
    inst_kind = homes.institution_kind if homes.institution_kind is not None else none
    inst_role = homes.institution_role if homes.institution_role is not None else none
    in_inst = homes.found & (inst_id != "") if n else np.zeros(0, dtype=bool)
    for j in np.flatnonzero(in_inst):
        kind = str(inst_kind[j])
        if placed.rule[j]:
            continue
        if inst_role[j] == "seed":
            if klass[j] not in instmod.CUSTOMER_CLASSES:
                klass[j], subtype[j] = instmod.SEED_CLASS.get(kind, ("public", kind))
                rule[j], conf[j] = f"institution:{kind}", 0.9
            hh[j], hh_rule[j] = 0, f"institution:{kind}"
        else:
            klass[j], subtype[j] = "ancillary", "institution"
            rule[j], conf[j] = f"institution:{kind}:member", 0.9
            hh[j], hh_rule[j] = 0, f"institution:{kind}:member"

    applied = 0
    index = {str(i): k for k, i in enumerate(ids)}
    for bid, ov in sorted(overrides.items()):
        k = index.get(bid)
        if k is None:
            continue
        if ov.klass is not None:
            klass[k], rule[k], conf[k] = ov.klass, "manual", 1.0
            if ov.klass != "residential" and ov.households is None:
                hh[k], hh_rule[k] = 0, "manual:non-residential"
        if ov.subtype is not None:
            subtype[k] = ov.subtype
        if ov.households is not None:
            hh[k], hh_rule[k] = int(ov.households), "manual"
        applied += 1

    served_p = values(resolve(srv.PARAMS, edits, "block1"))
    own_in = resolve(
        {k: v for k, v in {**ATTR_PARAMS, **secmod.PARAMS}.items() if k != "hrea_threshold"},
        edits,
        "block2",
    )
    own = values(own_in)
    # households per residential footprint, again where the user edits the rule (the rule
    # before homesteads, and a building no homestead table reaches; the area rule has none)
    if (
        n
        and rule_used != hrule.BUILDINGS_MIN_AREA
        and any(f"block2.{k}" in edits for k in ("household_area_m2", "max_households"))
    ):
        area_all = b.column("area_m2").astype(float)
        redo = (klass == "residential") & (hh_rule != "manual") & ~homes.found
        hh[redo] = np.clip(
            np.floor(area_all[redo] / float(own["household_area_m2"]) + 0.5),
            1,
            int(own["max_households"]),
        ).astype(np.int64)
        hh_rule[redo] = (
            f"footprint:1-per-{float(own['household_area_m2']):g}m2-cap"
            f"{int(own['max_households'])} (edited)"
        )

    meter = np.zeros(n, dtype=bool)
    small_homes = np.zeros(n, dtype=bool)
    if homes.found.any():
        if lone.on(edits):
            small_homes = homes.found & lone.homes(homes.role, klass, rule, hh)
            klass[small_homes], subtype[small_homes] = "residential", "house"
            rule[small_homes], conf[small_homes] = lone.RULE, lone.CONFIDENCE
        hh, meter = homestead_meters(homes, klass, hh, hh_rule, b)
    light = b.column("hrea_lightscore").astype(float) if n else np.empty(0)
    threshold = float(served_p["hrea_threshold"])
    ev = srv.served_evidence(
        b if n else FeatureSet.empty(),
        inp.grid.payload if inp.grid.available else FeatureSet.empty(),
        inp.aoi,
        drop_m=float(served_p["drop_distance_m"]),
        threshold=threshold,
        dre_inside=inp.dre_inside,
        infrastructure=inp.infrastructure.payload if inp.infrastructure.available else None,
        mv_max_kv=float(served_p["mv_max_kv"]),
    )
    # which buildings leave the customers as served: none by default, else the lit ones a mapped
    # line reaches and their homesteads
    unelectrified, served_why = srule.switch(
        resolve(srule.PARAMS, edits, "block2")["whole_community_unelectrified"].value
    )
    ex = srule.excluded(ev.served, homes.id if homes.found.any() else None, unelectrified)
    lit, served, served_by = ev.lit, ex.served, ev.tier

    # sections from roads and water lines, in the working CRS; the boundary is
    # densified first so edges survive the projection there and back
    aoi_m = project(shapely.segmentize(aoi_poly, 0.0001), WGS84, crs)
    roads = inp.roads.payload
    water = inp.water.payload
    cut_lines = []
    if len(roads):
        is_road = roads.column("subtype") == "road"
        cut_lines.extend(roads.geometry[is_road])
    if len(water):
        wl = [g for g in water.geometry if g.geom_type in ("LineString", "MultiLineString")]
        cut_lines.extend(wl)
    lines_m = (
        project(np.array(cut_lines, dtype=object), WGS84, crs)
        if cut_lines
        else np.empty(0, dtype=object)
    )
    cent_m = (
        project(
            shapely.points(b.column("lon").astype(float), b.column("lat").astype(float)), WGS84, crs
        )
        if n
        else np.empty(0, dtype=object)
    )
    faces_m, section = secmod.make_sections(aoi_m, lines_m, cent_m, own)
    faces = _snap_to_site([project(f, crs, WGS84) for f in faces_m], aoi_poly)

    # buildings layer, column by column. Overture's footprint `source_confidence` is not here: the
    # building table the twin reads, the per-building precompute (`block2.attributes`, national
    # tables v3) or its live twin, has no such column, so carrying it waits for a precompute that
    # keeps it
    source = b.column("footprint_source") if n else np.empty(0, dtype=object)
    rooms = [None if np.isnan(r) else int(r) for r in placed.classrooms]
    columns: dict[str, Any] = {
        "id": [str(i) for i in ids],
        "class": [str(k) for k in klass],
        "subtype": [str(k) for k in subtype],
        "households": hh.astype(np.int64),
        "lit": np.asarray(lit, dtype=bool),
        "served": np.asarray(served, dtype=bool),
        "served_by": list(served_by),
        "hrea": light,
        "area_m2": area,
        "size_class": list(size_class),
        "class_rule": [str(r) for r in rule],
        "class_confidence": conf,
        "households_rule": [str(r) for r in hh_rule],
        "section": np.asarray(section, dtype=np.int64),
        "roof_material": [None] * n,
        "footprint_source": [_plain(v) for v in source],
        "class_source": [_plain(v) for v in placed.source],
        "facility_name": [_plain(v) for v in placed.name],
        "facility_class": [_plain(v) for v in placed.facility_class],
        "classrooms": rooms,
        "homestead": [str(x) for x in homes.id],
        "homestead_role": [str(x) for x in homes.role],
        "institution": [str(x) for x in inst_id],
        "institution_kind": [str(x) for x in inst_kind],
        "institution_role": [str(x) for x in inst_role],
        "meter": meter,
    }
    layers: dict[str, Layer] = {
        "buildings": feature_collection(b.geometry if n else np.empty(0, dtype=object), columns),
        "homesteads": homestead_layer(homes, b.geometry if n else np.empty(0, dtype=object), hh),
        "institutions": instmod.institution_layer(
            np.asarray(inst_id, dtype=object),
            np.asarray(inst_kind, dtype=object),
            b.geometry if n else np.empty(0, dtype=object),
        ),
        # one meter per homestead, on the building the household sits on
        "meters": _fc(
            shapely.centroid(b.geometry[meter]) if n and meter.any() else np.empty(0),
            [
                {"id": str(ids[i]), "homestead": str(homes.id[i]), "households": int(hh[i])}
                for i in np.flatnonzero(meter)
            ],
        ),
    }
    table = FeatureSet(
        geometry=b.geometry if n else np.empty(0, dtype=object),
        columns={
            "id": np.array(columns["id"], dtype=object),
            "class": np.array(columns["class"], dtype=object),
            "subtype": np.array(columns["subtype"], dtype=object),
            "households": hh.astype(np.int64),
            "lit": np.asarray(lit, dtype=bool),
            "served": np.asarray(served, dtype=bool),
            "served_by": np.array([_plain(v) for v in served_by], dtype=object),
            "hrea": light.astype(np.float64),
            "area_m2": area.astype(np.float64),
            "size_class": np.array(columns["size_class"], dtype=object),
            "class_rule": np.array(columns["class_rule"], dtype=object),
            "class_source": np.array(columns["class_source"], dtype=object),
            "facility_id": np.array([_plain(v) for v in placed.facility_id], dtype=object),
            "facility_name": np.array(columns["facility_name"], dtype=object),
            "facility_class": np.array(columns["facility_class"], dtype=object),
            "classrooms": placed.classrooms.astype(np.float64),
            "facility_part": placed.part.astype(bool),
            "section": np.asarray(section, dtype=np.int64),
            "lon": b.column("lon").astype(np.float64) if n else np.empty(0),
            "lat": b.column("lat").astype(np.float64) if n else np.empty(0),
            "dist_road_m": (
                b.column("dist_road_m").astype(np.float64)
                if n and "dist_road_m" in b.columns
                else np.full(n, np.nan)
            ),
            "dist_main_road_m": (
                b.column("dist_main_road_m").astype(np.float64)
                if n and "dist_main_road_m" in b.columns
                else np.full(n, np.nan)
            ),
            "homestead": homes.id,
            "homestead_role": homes.role,
            "meter": meter,
            "households_fixed": fixed & (klass == "residential"),
            "homestead_buildings": homes.buildings.astype(np.int64),
            "homestead_area_m2": homes.area.astype(np.float64),
            "institution": np.asarray(inst_id, dtype=object),
            "institution_kind": np.asarray(inst_kind, dtype=object),
            "institution_role": np.asarray(inst_role, dtype=object),
            "institution_buildings": (
                homes.institution_buildings.astype(np.int64)
                if homes.institution_buildings is not None
                else np.zeros(n, dtype=np.int64)
            ),
            "institution_area_m2": (
                homes.institution_area.astype(np.float64)
                if homes.institution_area is not None
                else np.zeros(n)
            ),
        },
    )

    # sections layer
    sec_props = []
    for s in range(len(faces)):
        inside = section == s
        sec_props.append(
            {"section": s, "buildings": int(inside.sum()), "households": int(hh[inside].sum())}
        )
    layers["sections"] = _fc(np.array(faces, dtype=object), sec_props)

    # roads, lines, facilities and water points around the site
    clip = project(aoi_m.buffer(max(inp.aoi.buffer_m, LAYER_CLIP_M)), crs, WGS84)
    if len(roads):
        near = shapely.intersects(clip, roads.geometry)
        rg = shapely.intersection(roads.geometry[near], clip)
        layers["roads"] = _fc(
            rg,
            [
                {
                    "id": str(i),
                    "class": _plain(c),
                    "subtype": _plain(st),
                    "name": _plain(nm),
                    "surface": _plain(sf),
                }
                for i, c, st, nm, sf in zip(
                    roads.column("id")[near],
                    roads.column("class")[near],
                    roads.column("subtype")[near],
                    roads.column("name")[near],
                    roads.column("surface")[near],
                    strict=True,
                )
            ],
        )
    else:
        layers["roads"] = _fc(np.empty(0), [])
    infra = inp.infrastructure.payload
    if len(infra):
        is_power = (infra.column("subtype") == "power") & np.isin(
            infra.column("class"),
            ["power_line", "minor_line", "cable", "substation", "transformer", "plant"],
        )
        near = is_power & shapely.intersects(clip, infra.geometry)
        layers["existing_lines"] = _fc(
            shapely.intersection(infra.geometry[near], clip),
            [
                {"id": str(i), "class": _plain(c), "voltage": _plain(v), "name": _plain(nm)}
                for i, c, v, nm in zip(
                    infra.column("id")[near],
                    infra.column("class")[near],
                    infra.column("tag_voltage")[near],
                    infra.column("name")[near],
                    strict=True,
                )
            ],
        )
    else:
        layers["existing_lines"] = _fc(np.empty(0), [])

    places = inp.places.payload
    fac_geoms: list[Any] = []
    fac_props: list[dict[str, Any]] = []
    water_geoms: list[Any] = []
    water_props: list[dict[str, Any]] = []
    if len(places):
        inside = shapely.intersects(clip, places.geometry)
        basic = places.column("basic_category")
        category = places.column("category")
        for pi in np.flatnonzero(inside):
            text = f"{basic[pi] or ''} {category[pi] or ''}".lower()
            item = {
                "id": str(places.column("id")[pi]),
                "name": _plain(places.column("name")[pi]),
                "category": _plain(basic[pi]),
                "within_site": bool(aoi_poly.intersects(places.geometry[pi])),
            }
            if any(w in text for w in WATER_WORDS):
                water_geoms.append(places.geometry[pi])
                water_props.append(item)
            else:
                fac_geoms.append(places.geometry[pi])
                fac_props.append(item)
    if len(infra):
        is_water = np.array(
            [any(w in f"{c or ''}".lower() for w in WATER_WORDS) for c in infra.column("class")],
            dtype=bool,
        )
        for wi in np.flatnonzero(is_water & shapely.intersects(clip, infra.geometry)):
            water_geoms.append(shapely.centroid(infra.geometry[wi]))
            water_props.append(
                {
                    "id": str(infra.column("id")[wi]),
                    "name": _plain(infra.column("name")[wi]),
                    "category": _plain(infra.column("class")[wi]),
                    "within_site": bool(aoi_poly.intersects(infra.geometry[wi])),
                }
            )
    pub = np.flatnonzero(klass == "public") if n else np.empty(0, dtype=int)
    for bi in pub:
        if placed.part[bi]:
            continue  # a part of a listed facility, counted on its main building
        fac_geoms.append(shapely.centroid(b.geometry[bi]))
        fac_props.append(
            {
                "id": str(ids[bi]),
                "name": _plain(placed.name[bi]),
                "category": str(subtype[bi]),
                "within_site": True,
                "from": "official list" if placed.source[bi] else "building",
                "source": _plain(placed.source[bi]),
                "class": _plain(placed.facility_class[bi]),
            }
        )
    for pt in placed.points:
        if pt["placed_on"] is not None:
            continue  # on its building above
        fac_geoms.append(pt["geometry"])
        fac_props.append(
            {
                "id": pt["id"],
                "name": pt["name"],
                "category": pt["category"],
                "within_site": pt["within_site"],
                "from": "official list, no footprint",
                "source": pt["source"],
                "class": pt["class"],
            }
        )
    layers["facilities"] = _fc(np.array(fac_geoms, dtype=object), fac_props)
    layers["water_points"] = _fc(np.array(water_geoms, dtype=object), water_props)

    households = int(hh.sum())
    by_class = dict(sorted(Counter(str(k) for k in klass).items()))
    by_subtype = dict(
        sorted(Counter(f"{k}/{s}" for k, s in zip(klass, subtype, strict=True)).items())
    )
    audit = dict(sorted(Counter(str(r) for r in rule).items()))
    known = ~np.isnan(light)
    # how households were counted, in the words the pages and the report print
    area_rule = (
        f"one per {float(own['household_area_m2']):g} m2 of residential footprint, at most "
        f"{int(own['max_households'])} a building"
    )
    if rule_used == hrule.HOMESTEADS:
        hh_note = f"{hrule.LABELS[rule_used]}: {homes.summary(hh)}"
        seeds = in_inst & (inst_role == "seed") if n else np.zeros(0, dtype=bool)
        if in_inst.any():
            kinds = sorted({str(k) for k in inst_kind[in_inst]})
            hh_note += (
                f"; {len({str(x) for x in inst_id[in_inst]})} institutional compounds "
                f"({', '.join(kinds)}) carved out first: {int(in_inst.sum())} buildings, "
                f"{int(seeds.sum())} of them the customer, none a household"
            )
    elif rule_used == hrule.BUILDINGS_MIN_AREA:
        hh_note = (
            f"{hrule.LABELS[rule_used]}: {counted_n} buildings of at least {at_least:g} m2, "
            f"one household each, and {ignored_n} smaller ones not counted; no grouping, no "
            "calibration"
        )
    elif rule_chosen == hrule.HOMESTEADS:
        hh_note = (
            "no homestead table reaches this site, so households come from the rule before "
            f"homesteads: {area_rule}; at least 1 in each residential building, none in "
            "other buildings"
        )
    else:
        edited = any(f"block2.{k}" in edits for k in ("household_area_m2", "max_households"))
        hh_note = (
            hrule.LABELS[rule_used]
            + (f", edited to {area_rule}" if edited else "")
            + "; no grouping, no calibration"
        )
    area_used = at_least if rule_used == hrule.BUILDINGS_MIN_AREA else None
    check = hrule.national_check(inp.household_check, rule_used, area_used)
    warn = hrule.warning(rule_used, check, area_used, fallback=rule_chosen != rule_used)
    hh_tag = (
        Tag.PROXY
        if homes.found.any()
        else (rule_in["household_rule"].tag if rule_chosen != hrule.HOMESTEADS else Tag.DEFAULT)
    )
    summary = TwinSummary(
        buildings=Value(value=n, unit="buildings", tag=Tag.PROXY, sources=bsrc),
        households=Value(
            value=households,
            unit="households",
            tag=hh_tag,
            sources=bsrc,
            note=hh_note,
        ),
        persons=Value(
            value=round(households * size.value, 1),
            unit="people",
            tag=size.tag,
            sources=(*bsrc, *size.sources),
            note=f"households x {inp.persons_per_household} persons (country default)"
            if size.own
            else f"households x {size.value:.3f} persons per household: {size.note}",
        ),
        lit_share=(
            Value(
                value=round(float(lit[known].mean()), 4), unit="share", tag=Tag.PROXY, sources=bsrc
            )
            if known.any()
            else Value.unavailable("no HREA value at the buildings")
        ),
        served_buildings=Value(
            value=int(served.sum()),
            unit="buildings",
            tag=ev.tag,
            sources=(*bsrc, *inp.grid.sources),
            note=(
                (
                    "none excluded: the whole community is treated as unelectrified. "
                    if unelectrified
                    else f"excluded: {ex.buildings} lit with a mapped line within the drop "
                    f"distance, carried to {ex.homesteads} homesteads. "
                )
                + "Evidence, lit in HREA with a line within the "
                f"{int(served_p['drop_distance_m'])} m drop distance: "
                + (
                    ", ".join(
                        f"{ev.counts[t]} by {srv.TIER_TEXT[t]}"
                        for t in srv.TIERS
                        if ev.counts.get(t)
                    )
                    or "none"
                )
            ),
        ),
        sections=Value(
            value=len(faces),
            unit="sections",
            tag=Tag.DEFAULT,
            note="road faces merged to about 70 buildings each, at most eight",
        ),
        by_class=by_class,
        by_subtype=by_subtype,
        roof_material=Value.not_yet("roof material needs an imagery key (settings)"),
    )
    counts = []
    for lst in inp.official:
        mine = [pt for pt in placed.points if pt["source"] == lst.source]
        counts.append(
            {
                "list": lst.title,
                "kind": lst.kind,
                "source": lst.source,
                "vintage": lst.vintage,
                "available": bool(lst.artefact.available),
                "near_site": len(mine),
                "placed": sum(1 for pt in mine if pt["placed_on"] is not None),
                "no_footprint": sum(1 for pt in mine if pt["placed_on"] is None),
                "parts": int(
                    sum(1 for k in np.flatnonzero(placed.part) if placed.source[k] == lst.source)
                ),
                "note": f"describes {lst.vintage}: a facility built since is not in it"
                if lst.artefact.available
                else (lst.artefact.note or "not available here"),
            }
        )
    listed = [c for c in counts if c["available"]]
    summary.official_facilities = (
        Value(
            value=sum(c["placed"] for c in listed),
            unit="facilities",
            tag=Tag.PROXY,
            sources=tuple(c["source"] for c in listed),
            note="; ".join(
                f"{c['list']} ({c['vintage']}): {c['placed']} placed on footprints"
                + (
                    f", {c['no_footprint']} with no footprint within the distance"
                    if c["no_footprint"]
                    else ""
                )
                for c in listed
            )
            + ". A facility built since a list's year is not in it.",
        )
        if listed
        else Value.unavailable("no official facility list for this country")
    )
    served_in = resolve(srv.PARAMS, edits, "block1")
    served_rule_in = resolve(srule.PARAMS, edits, "block2")
    size_in = resolve(hsz.PARAMS, edits, "block2")
    used = {
        **own_in,
        "hrea_threshold": served_in["hrea_threshold"],
        **off_in,
        **rule_in,
        **served_rule_in,
        **size_in,
    }
    params = {
        k: used[k].as_value()
        for k in {
            **ATTR_PARAMS,
            **secmod.PARAMS,
            **offmod.PARAMS,
            **hrule.PARAMS,
            **srule.PARAMS,
            **hsz.PARAMS,
        }
    }
    if small_homes.any():  # only where a building changed: any other output is as before
        params[lone.KEY] = resolve(lone.PARAMS, edits, "block2")[lone.KEY].as_value()
    # what the served rule did, and what the switch off would do, for the pages and the business
    # page's sensitivity line
    served_rule = {
        "unelectrified": unelectrified,
        "label": srule.LABEL,
        "excluded": int(served.sum()),
        "excluded_households": int(hh[served].sum()) if n else 0,
        "served_by_mapped_line": ex.buildings,
        "homesteads_with_a_served_building": ex.homesteads,
        "evidence": {t: int(ev.counts.get(t, 0)) for t in srv.TIERS},
        "sensitivity": srule.SENSITIVITY,
        "problems": [served_why] if served_why else [],
    }
    household_rule = {
        "chosen": rule_chosen,
        "used": rule_used,
        "label": hrule.LABELS[rule_used],
        "chosen_label": hrule.LABELS[rule_chosen],
        "fallback": rule_chosen != rule_used,
        "min_area_m2": area_used,
        "counted": counted_n if area_used is not None else None,
        "ignored": ignored_n if area_used is not None else None,
        "households": households,
        "tag": hh_tag.value,
        "note": hh_note,
        "warning": warn,
        "national": check,
        "problems": [p for p in (rule_why, area_why) if p],
    }
    if hs_override is not None:  # only where the run sets it: an off run's output is as before
        household_rule["homestead_override"] = hs_override_check or {
            "distance_rural_m": hs_override[0],
            "distance_periurban_m": hs_override[1],
            "note": "set, but no building here is in the country's homestead tables: not used",
        }
        for name, d in zip(hs.OVERRIDE_KEYS, hs_override, strict=True):
            params[name] = Value(
                value=d,
                unit="m",
                tag=Tag.USER,
                note="the homestead distance set by the user for this run (override, off by "
                "default): the site's homesteads rebuilt live at it, no calibration draw",
            )
    return Twin(
        site_id=inp.card.site_id,
        aoi_hash=inp.aoi.hash,
        code_version=CODE_VERSION if rule_used == hrule.BUILDINGS else OUTPUT_CODE_VERSION,
        summary=summary,
        audit=audit,
        layers=layers,
        parameters=params,
        overrides_applied=applied,
        official=counts,
        household_rule=household_rule,
        served_rule=served_rule,
        household_size=size.model_dump(mode="json"),
        table=table,
    )
