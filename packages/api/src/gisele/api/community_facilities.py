"""Community ratios and nearby facilities from the saved twin and its facility layer."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import shapely

from gisele.core.block2.official import PARAMS as OFFICIAL_PARAMS
from gisele.core.block2.twin import LAYER_CLIP_M
from gisele.core.geometry import WGS84, project
from gisele.core.types import AOI
from gisele.data.sources import SOURCES

SCHOOLS = {"school", "primary_school", "secondary_school", "high_school", "college", "university"}
LARGER_SCHOOLS = {"secondary_school", "high_school", "college", "university"}
CLINICS = {"clinic", "medical_clinic", "health_center", "health_centre"}
OFFICIAL = {"official:misau": "misau-health-facilities", "official:ingd": "ingd-schools"}
LAYER = "block2/layers/facilities.json"
# what an empty answer names, kind by kind
NOUNS = {"school": "school", "health": "health facility", "clinic": "clinic"}
LARGER_NOUNS = {"school": "secondary, technical or higher school", "health": "hospital"}


def _km(metres: float) -> str:
    """A distance in km as a sentence says it: 1, 1.5, 2.25."""
    return f"{metres / 1000:.2f}".rstrip("0").rstrip(".")


def searched(block: Mapping[str, Any], aoi: AOI) -> dict[str, Any]:
    """How far around the outline block 2 keeps facility points, so an empty answer can
    say what was searched: mapped places within the larger of the site's buffer and
    `LAYER_CLIP_M` (block 2's twin), the official lists' points within the run's own
    `official_match_m` (block 2's parameters)."""
    ring_m = max(float(aoi.buffer_m), LAYER_CLIP_M)
    stored = (block.get("parameters") or {}).get("official_match_m")
    official_m = stored.get("value") if isinstance(stored, Mapping) else stored
    if not isinstance(official_m, int | float):
        official_m = OFFICIAL_PARAMS["official_match_m"].value
    return {
        "mapped_places_m": ring_m,
        "official_lists_m": float(official_m),
        "basis": "block 2 keeps mapped places within the larger of the site's buffer and "
        f"{_km(LAYER_CLIP_M)} km of the outline, and the official lists' points only within "
        "the official match distance, so a facility farther out is not in the saved layer",
        "source": [
            "block2.twin.LAYER_CLIP_M",
            "aoi.buffer_m",
            "block2.parameters.official_match_m",
        ],
    }


def _classify(props: Mapping[str, Any]) -> tuple[str | None, str | None, bool]:
    category = str(props.get("category") or "").strip().lower().replace(" ", "_")
    level = str(props.get("class") or "").strip().casefold()
    if category in SCHOOLS:
        return "school", None, category in LARGER_SCHOOLS or level in {"secondary", "technical"}
    hospital = category == "hospital" or level.startswith("hospital ")
    if category in CLINICS or level.startswith("centro de saúde "):
        return "health", "clinic", False
    if category in {"health", "health_facility", "hospital", "health_post"} or hospital:
        return "health", None, hospital
    return None, None, False


def _ratio(people: Any, count: int | None, unit: str, source: str) -> dict[str, Any]:
    return {
        "mapped_facilities": {
            "value": count,
            "unit": "facilities",
            "source": source,
            "tag": "proxy",
        },
        "people_per_facility": {
            "value": people / count
            if isinstance(people, int | float) and isinstance(count, int) and count > 0
            else None,
            "unit": f"people/{unit}",
            "source": ["block2.summary.persons", source],
            "tag": "proxy",
        },
    }


def answer(
    block: Mapping[str, Any],
    layer: Mapping[str, Any] | None,
    aoi: AOI | None,
    editions: Mapping[str, str],
) -> dict[str, Any]:
    summary = block.get("summary") or {}
    raw_pop = summary.get("persons")
    pop = raw_pop if isinstance(raw_pop, dict) else {"value": raw_pop}
    people = pop.get("value")
    known = summary.get("by_subtype")
    ratios = {}
    for subtype_key, unit in (("school", "school"), ("health", "health unit")):
        key = f"public/{subtype_key}"
        count = known.get(key, 0) if isinstance(known, dict) else None
        ratios[subtype_key] = _ratio(people, count, unit, f"block2.summary.by_subtype[{key}]")

    site = aoi.shape() if aoi is not None else None
    site_m = project(site, WGS84, aoi.crs) if aoi is not None else None
    nearest: dict[str, tuple[float, str, dict[str, Any]]] = {}
    larger: dict[str, tuple[float, str, dict[str, Any]]] = {}
    clinics: set[str] = set()
    unclassified_health = False
    official = block.get("official") or []
    vintages = {row.get("source"): row.get("vintage") for row in official}
    use_official_clinics = any(r.get("kind") == "health" and r.get("available") for r in official)
    have_layer = layer is not None and isinstance(layer.get("features"), list)
    for feature in (layer or {}).get("features") or []:
        props = feature.get("properties") or {}
        kind, subtype, higher = _classify(props)
        if kind is None or props.get("id") is None:
            continue
        fid = str(props["id"])
        if props.get("within_site") is True:
            if subtype == "clinic" and (
                not use_official_clinics or props.get("source") == "official:misau"
            ):
                clinics.add(fid)
            elif kind == "health" and not higher and not props.get("class"):
                unclassified_health = True
            continue
        if site is None or aoi is None or site_m is None or props.get("within_site") is not False:
            continue
        geom = feature.get("geometry") or {}
        if geom.get("type") != "Point":
            continue
        point = shapely.geometry.shape(geom)
        if not isinstance(point, shapely.Point) or point.is_empty or site.covers(point):
            continue
        d = float(site_m.distance(project(point, WGS84, aoi.crs)))
        src = props.get("source")
        if src is not None:
            dataset = OFFICIAL.get(src)
        else:
            dataset = "overture-buildings" if props.get("from") == "building" else "overture-places"
        authority = SOURCES.get(dataset) if dataset is not None else None
        row = {
            "id": fid,
            "name": props.get("name"),
            "category": props.get("category"),
            "level": props.get("class"),
            "distance_km": round(d / 1000, 3),
            "location": [point.x, point.y],
            "source": {
                "layer": LAYER,
                "dataset": dataset,
                "name": authority.title if authority else src,
                "url": authority.homepage if authority else None,
                "edition": editions.get(dataset) if dataset is not None else None,
                "vintage": vintages.get(src),
            },
            "tag": "proxy",
        }
        candidate = (d, fid, row)
        for group in (kind, subtype):
            if group is not None and (group not in nearest or candidate[:2] < nearest[group][:2]):
                nearest[group] = candidate
        if higher and (kind not in larger or candidate[:2] < larger[kind][:2]):
            larger[kind] = candidate

    clinic_source = f"{LAYER}, distinct in-site clinic or health centre IDs"
    if use_official_clinics:
        clinic_source += " in the official health list"
    ratios["clinic"] = _ratio(
        people,
        len(clinics) if have_layer and (clinics or not unclassified_health) else None,
        "clinic",
        clinic_source,
    )
    available = have_layer and aoi is not None
    ring = searched(block, aoi) if aoi is not None else None
    within = f"within {_km(ring['mapped_places_m'])} km of the outline" if ring else ""
    return {
        "population": {**pop, "unit": "people", "source": "block2.summary.persons"},
        "facilities": ratios,
        "outside": {
            "status": "available" if available else "unavailable",
            "nearest": {
                kind: nearest[kind][2] if kind in nearest else None
                for kind in ("school", "health", "clinic")
            },
            "nearest_larger": {
                kind: larger[kind][2] if kind in larger else None for kind in ("school", "health")
            },
            # what an empty answer searched, in words a page can show (option 2): never a
            # bare null where the ring was read and held nothing
            "searched": ring if available else None,
            "not_found": {
                kind: f"No {noun} found {within}." if available and kind not in nearest else None
                for kind, noun in NOUNS.items()
            },
            "not_found_larger": {
                kind: f"No {noun} found {within}." if available and kind not in larger else None
                for kind, noun in LARGER_NOUNS.items()
            },
            "basis": "straight-line distance from the site outline to a saved facility point",
            "larger_types": {
                "school": "secondary, technical or higher education",
                "health": "hospital",
            },
            "source": LAYER,
            "units": {"distance_km": "km", "location": "WGS84 degrees"},
        },
    }
