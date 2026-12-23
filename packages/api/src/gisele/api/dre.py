"""The DRE Atlas entry mode on the API side: the settlements in view, the name search, the
settlements a polygon overlaps with their inside shares, and the "Built on the DRE Atlas" panel of a
run.

Reads the Atlas mirror in the public bucket (`dre-atlas-settlements`, one GeoParquet per
country, Hilbert-sorted, so a view reads a few hundred kilobytes). The name index of a
country (id, name, point, buildings) is read once per process, about 2 s for
Mozambique's 56,510 settlements, and kept in memory.
"""

from __future__ import annotations

import io
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import shapely
from pyproj import Geod
from shapely.geometry.base import BaseGeometry

from gisele.api import grid_layers
from gisele.core import dre as core
from gisele.core.block0.site import PARAMS as SITE_PARAMS
from gisele.core.block0.site import normalise
from gisele.core.geometry import WGS84, geodesic_area_km2, project, utm_epsg
from gisele.core.params import param
from gisele.core.types import AOI, Tag, Value
from gisele.data import adapters
from gisele.data.adapters import DataContext
from gisele.data.overture import COUNTRY_BOUNDS

# the Atlas selection's parameters: several settlements picked as one study area
PARAMS = {
    "atlas_combine_radius_km": param(
        5.0,
        "km",
        "picks within 5 km of the first pick merge into one study area, measured as the "
        "straight-line geodesic distance between Atlas points. The request's default and its "
        "upper bound",
    ),
}
COMBINE_RADIUS_KM = float(PARAMS["atlas_combine_radius_km"].value)
# block 7's routing area (`network_run.py`, `site.buffer(0.004)`): the site and 0.004 degrees
# around it. Mirrored here, not named there: the figure sits in a step's code, where a name
# would move block 7's code hash and its cache key. `test_block7_reach_is_tied_to_its_parts`
# reads network_run.py's syntax tree and keeps the two equal
ROUTE_BUFFER_DEG = 0.004
# why a part beyond block 7's reach is refused
GAP_REASON = (
    "Block 7 builds one low-voltage network and may not reach a part this far; linking "
    "settlements by MV line is a later feature."
)
# the most picks one selection takes: plenty for a 5 km circle, and each distinct id costs one read
# before the radius can refuse it
MAX_PICKS = 20

VIEW_LIMIT = 1500  # settlements drawn in one view; beyond it the page asks to zoom in
_INDEX: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()

CARD_FIELDS = (
    "geohash",
    "village_name",
    "num_buildings",
    "population",
    "distance_to_existing_transmission_lines",
    "demand",
    "has_nightlight",
    "mean_rwi",
)


def _aoi(geom: BaseGeometry, iso3: str) -> AOI:
    return AOI(
        geometry=shapely.geometry.mapping(geom), buffer_m=0, crs="EPSG:4326", iso3=iso3, hash="dre"
    )


def release(ctx: DataContext, iso3: str) -> str | None:
    entry = ctx.entry("dre-atlas-settlements", iso3)
    return entry.version if entry else None


# a site made from one Atlas settlement is labelled "DRE Atlas <release> <id> (<name>), outline
# as published" or "..., outline edited" (`_from_atlas` in app.py)
_SINGLE_LABEL = re.compile(r"DRE Atlas \S+ ([0-9a-z]+)")


def single_label(release: str | None, dre_id: str, name: str, edited: bool = False) -> str:
    """The source label of a site made from one Atlas settlement."""
    return f"DRE Atlas {release} {dre_id} ({name}), outline " + (
        "edited" if edited else "as published"
    )


# a site made from several Atlas settlements is labelled "Combined DRE Atlas outlines [<id>
# (<iso3> <release>), ...]", the anchor first (`combined_outline`)
COMBINED_LABEL = "Combined DRE Atlas outlines"
_COMBINED_ID = re.compile(r"([0-9a-z]+) \([A-Z]{3} ")


def combined_picks(card: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The picks of a site made from several Atlas settlements, the anchor first, each with its id
    and name: from the selection kept on the card, else the ids from its label with no name. None
    for any other site."""
    label = str(card.get("source_label") or "")
    if not label.startswith(COMBINED_LABEL + " ["):
        return None
    kept = (card.get("atlas_selection") or {}).get("settlements")
    if isinstance(kept, list) and kept:
        return [{"dre_id": str(k.get("dre_id")), "name": k.get("name")} for k in kept]
    ids = _COMBINED_ID.findall(label[len(COMBINED_LABEL) :])
    return [{"dre_id": i, "name": None} for i in ids] or None


def atlas_id_of(label: str | None) -> str | None:
    """The Atlas id of a site made from one settlement, read from its source label; None for any
    other site, a combined selection's included. The panel and the ranks both read it here. The
    label must start with it: every label the app writes for one settlement does."""
    m = _SINGLE_LABEL.match(label or "")
    return m.group(1) if m else None


def _plain(v: Any) -> Any:
    return v.item() if isinstance(v, np.generic) else v


def in_view(ctx: DataContext, iso3: str, bbox: tuple[float, float, float, float]) -> dict[str, Any]:
    """The settlements whose outlines touch the view, as GeoJSON with the hover card's
    fields; `truncated` when there are more than VIEW_LIMIT (the page asks to zoom in)."""
    fs = adapters.DRE_SETTLEMENTS.fetch(ctx, _aoi(shapely.box(*bbox), iso3)).payload
    n = len(fs)
    feats = []
    order = np.argsort(-fs.column("num_buildings").astype(float)) if n else np.array([], int)
    for i in order[:VIEW_LIMIT]:
        g = fs.geometry[i]
        if g is None:
            continue
        g = shapely.simplify(g, 0.00005, preserve_topology=True)
        props = {k: _plain(fs.column(k)[i]) for k in CARD_FIELDS if k in fs.columns}
        feats.append(
            {"type": "Feature", "geometry": shapely.geometry.mapping(g), "properties": props}
        )
    return {
        "type": "FeatureCollection",
        "features": feats,
        "release": release(ctx, iso3),
        "truncated": n > VIEW_LIMIT,
        "count": n,
        "attribution": "DRE Atlas, VIDA for ESMAP, the World Bank and IFC, CC BY 4.0",
    }


def _coord(fs: Any, col: str) -> np.ndarray:
    """A settlement's point: the release's own, else its outline's centroid."""
    if col in fs.columns:
        return np.asarray(fs.column(col), dtype=float)
    c = shapely.centroid(np.asarray(fs.geometry))
    return np.asarray(shapely.get_x(c) if col == "lon" else shapely.get_y(c), dtype=float)


def _index(ctx: DataContext, iso3: str) -> dict[str, Any]:
    with _LOCK:
        if iso3 in _INDEX:
            return _INDEX[iso3]
    bounds = COUNTRY_BOUNDS.get(iso3)
    if bounds is None:
        return {
            "ids": np.array([]),
            "names": np.array([]),
            "lon": np.array([]),
            "lat": np.array([]),
            "n": np.array([]),
        }
    fs = adapters.DRE_SETTLEMENTS.fetch(ctx, _aoi(shapely.box(*bounds), iso3)).payload
    idx = {
        "ids": fs.column("geohash").astype(str),
        "names": fs.column("village_name").astype(str),
        "lon": _coord(fs, "lon"),
        "lat": _coord(fs, "lat"),
        "n": fs.column("num_buildings").astype(int),
        "district": fs.column("admin_cgaz_2").astype(str) if "admin_cgaz_2" in fs.columns else None,
    }
    with _LOCK:
        _INDEX[iso3] = idx
    return idx


def is_atlas_query(q: str) -> bool:
    """A query only the Atlas answers."""
    t = q.strip().lower()
    return bool(
        re.fullmatch(r"(?:location\s*)?#\s*\d+", t)
        or re.fullmatch(r"[0-9bcdefghjkmnpqrstuvwxyz]{6,12}", t)
    )


def search(ctx: DataContext, q: str, iso3s: list[str], limit: int = 8) -> list[dict[str, Any]]:
    """Atlas settlements by id (a geohash, or its first 6 characters or more) or name, largest
    first."""
    text = q.strip().lower()
    num = re.fullmatch(r"(?:location\s*)?#\s*(\d+)", text)
    if len(text) < 3 and not num:
        return []
    hits: list[dict[str, Any]] = []
    for iso3 in iso3s:
        idx = _index(ctx, iso3)
        if not len(idx["ids"]):
            continue
        ids, names = idx["ids"], idx["names"]
        if num:
            mask = np.char.lower(names.astype(str)) == f"location #{num.group(1)}"
        elif re.fullmatch(r"[0-9bcdefghjkmnpqrstuvwxyz]{6,12}", text):
            mask = np.char.startswith(ids.astype(str), text)
        else:
            mask = np.char.find(np.char.lower(names.astype(str)), text) >= 0
        for i in np.flatnonzero(mask)[np.argsort(-idx["n"][np.flatnonzero(mask)])][:limit]:
            district = idx["district"][i] if idx["district"] is not None else None
            hits.append(
                {
                    "kind": "dre",
                    "name": str(names[i]),
                    "display_name": f"{names[i]} (DRE Atlas), {int(idx['n'][i])} buildings"
                    + (f", {district}" if district else ""),
                    "osm": f"dre:{ids[i]}",
                    "bbox": None,
                    "category": "dre",
                    "type": "settlement",
                    "country_code": None,
                    "geojson": None,
                    "label": f"{names[i]}, {int(idx['n'][i])} buildings"
                    + (f", {district}" if district else ""),
                    "lon": float(idx["lon"][i]),
                    "lat": float(idx["lat"][i]),
                    "zoom": 15,
                    "dre_id": str(ids[i]),
                    "iso3": iso3,
                }
            )
    return hits[:limit]


def settlement(
    ctx: DataContext, iso3: str, dre_id: str, near: tuple[float, float] | None = None
) -> dict[str, Any] | None:
    """One settlement's row and outline by its id."""
    idx = _index(ctx, iso3)
    where: Any = np.flatnonzero(idx["ids"] == dre_id) if len(idx["ids"]) else []
    if len(where) == 0:
        return None
    lon, lat = float(idx["lon"][where[0]]), float(idx["lat"][where[0]])
    fs = adapters.DRE_SETTLEMENTS.fetch(
        ctx, _aoi(shapely.Point(lon, lat).buffer(0.02), iso3)
    ).payload
    ids = fs.column("geohash").astype(str)
    hit = np.flatnonzero(ids == dre_id)
    if not len(hit):
        return None
    i = int(hit[0])
    row = {k: _plain(fs.column(k)[i]) for k in fs.columns}
    return {"row": row, "geometry": fs.geometry[i]}


def block7_reach(lon: float, lat: float) -> dict[str, Any]:
    """How far apart two parts of a study area may be for block 7 to join them: twice its routing
    buffer plus its longest off-road link (`block7.max_offroad_m`, at its default: no run's edits
    exist yet). The buffer is 0.004 degrees around the site; in metres it is taken at the parts'
    centre, geodesically, along its longer axis (north-south away from the equator), so the reach is
    the most the buffer gives in any direction and no study the network could join is refused."""
    from gisele.core.block7.network import PARAMS as BLOCK7_PARAMS

    geod = Geod(ellps="WGS84")
    half = ROUTE_BUFFER_DEG / 2
    east_m = float(geod.inv(lon - half, lat, lon + half, lat)[2])
    north_m = float(geod.inv(lon, lat - half, lon, lat + half)[2])
    buffer_m = max(east_m, north_m)
    offroad_m = float(BLOCK7_PARAMS["max_offroad_m"].value)
    reach_m = 2 * buffer_m + offroad_m
    return {
        "reach_m": reach_m,
        "buffer_m": buffer_m,
        "max_offroad_m": offroad_m,
        "value": Value(
            value=round(reach_m),
            unit="m",
            tag=Tag.DEFAULT,
            note=(
                f"block 7's reach: twice its routing buffer ({ROUTE_BUFFER_DEG:g} degrees around "
                f"the site, network_run.py; {buffer_m:.0f} m here along its longer axis) plus "
                f"its longest off-road link (block7.max_offroad_m, {offroad_m:g} m). A study "
                "whose parts are farther apart is refused"
            ),
        ),
    }


def parts_and_gaps(
    combined: BaseGeometry, outlines: Sequence[BaseGeometry], picked: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int, list[str]]:
    """The study area's parts, each with the picks it holds and its nearest distance to the rest,
    and the widest gap that joining every part needs: the longest link of the minimum spanning tree
    over the parts, grown from the anchor's part. That link is the closest approach between the
    parts on either side of it, so the picks beyond it from the anchor are the ones "that far from
    the rest". Distances are between outlines, in metres in the local UTM zone. One part: no gap."""
    pieces = list(getattr(combined, "geoms", [combined]))
    centre = combined.centroid
    crs = f"EPSG:{utm_epsg(float(centre.x), float(centre.y))}"
    metric = project(np.asarray(pieces, dtype=object), WGS84, crs)
    n = len(pieces)
    dist = shapely.distance(metric[:, None], metric[None, :]).astype(float)
    np.fill_diagonal(dist, np.inf)
    holds = [
        [
            p["dre_id"]
            for p, o in zip(picked, outlines, strict=True)
            if shapely.area(shapely.intersection(o, piece)) > 0
        ]
        for piece in pieces
    ]
    parts = [
        {
            "part": i + 1,
            "dre_ids": holds[i],
            "area_km2": round(geodesic_area_km2(piece), 4),
            "nearest_m": round(float(dist[i].min())) if n > 1 else None,
        }
        for i, piece in enumerate(pieces)
    ]
    if n == 1:
        return parts, 0, []
    anchor = picked[0]["dre_id"]
    root = next((i for i in range(n) if anchor in holds[i]), 0)
    # Prim's tree from the anchor's part: each part's link to the part that joined it
    joined = np.zeros(n, dtype=bool)
    joined[root] = True
    best, via = dist[root].copy(), np.full(n, root)
    parent: dict[int, int] = {}
    length: dict[int, float] = {}
    for _ in range(n - 1):
        k = int(np.argmin(np.where(joined, np.inf, best)))
        parent[k], length[k] = int(via[k]), float(best[k])
        joined[k] = True
        closer = ~joined & (dist[k] < best)
        best[closer], via[closer] = dist[k][closer], k
    widest = max(length, key=lambda k: length[k])

    def beyond(i: int) -> bool:
        while i != root:
            if i == widest:
                return True
            i = parent[i]
        return False

    far = {d for i in range(n) if beyond(i) for d in holds[i]}
    return parts, round(length[widest]), [p["dre_id"] for p in picked if p["dre_id"] in far]


def combined_outline(
    ctx: DataContext, countries: list[str], ids: list[str], radius_km: float
) -> dict[str, Any]:
    """The union of the original atlas outlines, within the first pick's geodesic radius."""
    names = list(dict.fromkeys(ids))
    shapes: list[BaseGeometry] = []
    picked: list[dict[str, Any]] = []
    anchor: tuple[float, float] | None = None
    geod = Geod(ellps="WGS84")
    for dre_id in names:
        for iso3 in countries:
            found = settlement(ctx, iso3, dre_id)
            if found is not None:
                break
        else:
            raise KeyError(dre_id)
        outline = normalise(found["geometry"])
        if outline.is_empty:
            raise ValueError(f"DRE Atlas settlement {dre_id} has no polygonal outline")
        row = found["row"]
        center = outline.centroid
        lon = float(row["lon"]) if row.get("lon") is not None else center.x
        lat = float(row["lat"]) if row.get("lat") is not None else center.y
        if not np.isfinite([lon, lat]).all() or not (-180 <= lon <= 180 and -90 <= lat <= 90):
            lon, lat = center.x, center.y
        if anchor is None:
            anchor = lon, lat
        distance_m = float(geod.inv(*anchor, lon, lat)[2])
        if distance_m > radius_km * 1000:
            raise ValueError(
                f"DRE Atlas settlement {dre_id} is {distance_m / 1000:.2f} km from {names[0]}, "
                f"outside the {radius_km:g} km radius"
            )
        shapes.append(outline)
        picked.append(
            {
                "dre_id": dre_id,
                "name": str(row.get("village_name") or dre_id),
                "iso3": iso3,
                "release": release(ctx, iso3),
                "distance_km": round(distance_m / 1000, 3),
            }
        )
    # one pick is its own outline, as the single-settlement entry makes it
    combined = shapes[0] if len(shapes) == 1 else normalise(shapely.union_all(shapes))
    if combined.is_empty:
        raise ValueError("choose at least one settlement with an outline")
    area = geodesic_area_km2(combined)
    limit = float(SITE_PARAMS["area_refuse_km2"].value)
    if area > limit:
        raise ValueError(f"the combined area is {area:.1f} km², above the {limit:g} km² limit")
    editions = ", ".join(
        f"{s['dre_id']} ({s['iso3']} {s['release'] or 'edition unavailable'})" for s in picked
    )
    parts, gap_m, far = parts_and_gaps(combined, shapes, picked)
    centre = combined.centroid
    reach = block7_reach(float(centre.x), float(centre.y))
    if gap_m > reach["reach_m"]:
        # beyond what block 7 can join: refused, not warned
        named = [str(p["name"]) for p in picked if p["dre_id"] in far]
        who = " and ".join(named) if named else "A part of the study area"
        verb = "is" if len(named) <= 1 else "are"
        raise ValueError(
            f"{who} {verb} {gap_m / 1000:.1f} km from the rest, more than the "
            f"{reach['reach_m'] / 1000:.1f} km Block 7 can join. {GAP_REASON}"
        )
    first = picked[0]
    label = (
        f"{COMBINED_LABEL} [{editions}]"
        if len(picked) > 1
        else single_label(first["release"], first["dre_id"], first["name"])
    )
    return {
        "geometry": shapely.geometry.mapping(combined),
        "name": first["name"],
        "combined": len(picked) > 1,
        "anchor_id": names[0],
        "dre_ids": names,
        "settlements": picked,
        "area_km2": round(area, 4),
        "parts": parts,
        "largest_gap_m": gap_m,
        "radius_km": radius_km,
        "parameters": {
            **{k: v.as_value().model_dump(mode="json") for k, v in PARAMS.items()},
            "block7_reach_m": reach["value"].model_dump(mode="json"),
        },
        "distance_basis": "straight-line geodesic distance from the first pick's Atlas point",
        "source_label": label,
        "source": "DRE Atlas, VIDA for ESMAP, the World Bank and IFC, CC BY 4.0",
        "units": {
            "geometry": "WGS84 degrees",
            "area_km2": "km²",
            "radius_km": "km",
            "distance_km": "km",
            "nearest_m": "m",
            "largest_gap_m": "m",
        },
    }


def overlaps(ctx: DataContext, poly: BaseGeometry, iso3: str) -> list[dict[str, Any]]:
    """The settlements a polygon overlaps, each with the share of its buildings
    inside: the site at 50% or more, a neighbour below. Buildings are the Overture footprints of the
    Atlas outline, counted by centroid."""
    fs = adapters.DRE_SETTLEMENTS.fetch(ctx, _aoi(poly, iso3)).payload
    people = fs.columns.get("population")
    out: list[dict[str, Any]] = []
    for i, g in enumerate(fs.geometry):
        if g is None or not g.intersects(poly):
            continue
        b = adapters.BUILDINGS.fetch(ctx, _aoi(g, iso3)).payload
        cents = shapely.centroid(np.asarray(b.geometry)) if len(b) else np.array([])
        in_hull = shapely.contains(g, cents) if len(cents) else np.array([], bool)
        n_hull = int(in_hull.sum())
        n_in = int((in_hull & shapely.contains(poly, cents)).sum()) if n_hull else 0
        share = n_in / n_hull if n_hull else float(shapely.intersection(g, poly).area / g.area)
        out.append(
            {
                "dre_id": str(fs.column("geohash")[i]),
                "name": str(fs.column("village_name")[i]),
                "atlas_buildings": int(fs.column("num_buildings")[i]),
                # the Atlas's own estimate, for "Your area contains N" (request 14)
                "atlas_population": None if people is None else _number(people[i]),
                "buildings_in_outline": n_hull,
                "buildings_inside": n_in,
                "inside_share": round(share, 4),
                "role": "site" if share >= 0.5 else "neighbour",
            }
        )
    out.sort(key=lambda r: (-float(r["inside_share"]), -int(r["buildings_inside"])))
    return out


def _number(v: Any) -> float | None:
    """A column's value as a float, None where the release leaves it blank."""
    v = _plain(v)
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def contained(ovl: list[dict[str, Any]]) -> dict[str, Any]:
    """The Atlas settlements the outline contains (for "Built on the
    DRE Atlas"): those with at least half of their buildings inside it, the overlaps' "site"
    role, each with its id, name, the Atlas's buildings and population and its inside share,
    largest share first, and their count."""
    rows = [
        {
            "dre_id": o["dre_id"],
            "name": o["name"],
            "buildings": o["atlas_buildings"],
            "population": o.get("atlas_population"),
            "inside_share": o["inside_share"],
        }
        for o in ovl
        if o["role"] == "site"
    ]
    return {
        "count": len(rows),
        "settlements": rows,
        "rule": "at least half of its buildings inside",
    }


def panel(
    ctx: DataContext,
    iso3: str,
    poly: BaseGeometry,
    card: Mapping[str, Any],
    read: Callable[[str], dict[str, Any] | None],
    buildings_parquet: bytes | None,
) -> dict[str, Any]:
    """The "Built on the DRE Atlas" panel for a run's site."""
    import pyarrow.parquet as pq

    rel = release(ctx, iso3)
    if rel is None:
        return {
            "status": "unavailable",
            "note": f"no DRE Atlas release for {iso3} in the catalogue",
        }
    ovl = overlaps(ctx, poly, iso3)
    src = str(card.get("source_label") or "")
    single = atlas_id_of(src)
    # several picks combined: the anchor is the settlement the study is named after
    picks = None if single else combined_picks(card)
    chosen = (
        single
        or (picks[0]["dre_id"] if picks else None)
        or (ovl[0]["dre_id"] if ovl and ovl[0]["role"] == "site" else None)
    )
    edited = "edited" in src
    entry = "dre_atlas" if single else "dre_atlas_combined" if picks else None
    out: dict[str, Any] = {
        "status": "computed",
        "release": rel,
        "entry": entry or str(card.get("entry_mode") or ""),
        # the combined outline is the union of the outlines as published
        "edited": edited if single else False if picks else None,
        "overlaps": ovl,
        "contained": contained(ovl),
        "settlement": None,
    }
    if picks:
        out["picks"] = picks
    # the Atlas rule on the run's own buildings
    areas = np.array([])
    if buildings_parquet:
        t = pq.read_table(io.BytesIO(buildings_parquet), columns=["area_m2"])
        areas = t.column("area_m2").to_numpy(zero_copy_only=False).astype(float)
    rule = core.atlas_demand(areas)
    out["atlas_rule_here"] = {
        **rule,
        "tag": "proxy",
        "sources": [f"DRE Atlas {rel} (rule)", "gisele twin (block 2's footprints)"],
    }
    if chosen is None:
        out["note"] = "no DRE Atlas settlement is half inside this site"
        return out
    s = settlement(ctx, iso3, chosen)
    if s is None:
        out["note"] = f"settlement {chosen} not found in the {rel} release"
        return out
    row = s["row"]
    b2 = read("block2") or {}
    b3 = read("block3") or {}
    b1 = read("block1") or {}
    b5 = read("block5") or {}

    def val(o: Any, *path: str) -> float | None:
        cur = o
        for k in path:
            cur = cur.get(k) if isinstance(cur, Mapping) else None
        if isinstance(cur, Mapping):
            cur = cur.get("value")
        return float(cur) if isinstance(cur, int | float) and not isinstance(cur, bool) else None

    ind = {
        r.get("key"): r.get("value") for r in (b1.get("indicators") or []) if isinstance(r, Mapping)
    }
    central = (b3.get("bundles") or {}).get("central") or {}
    conn = val(central, "connected_households")
    kwh_conn = val(central, "kwh_per_connection_month")
    public = val(central, "public_kwh_day") or 0.0
    demand = conn * kwh_conn / 30.4 + public if conn is not None and kwh_conn is not None else None
    lit_share = val(b2, "summary", "lit_share")
    by_class = (b2.get("summary") or {}).get("by_subtype") or {}
    ours = {
        # like with like: the Atlas counts buildings of 15 m2 and more (its very small
        # structures apart), so ours are counted the same way on the twin's footprints
        "buildings": float(rule["buildings"]) if len(areas) else val(b2, "summary", "buildings"),
        "population": val(b2, "summary", "persons"),
        "grid_km": val(ind.get("grid.mapped.edge_km")),
        "pv": val(b5, "resource", "annual_kwh_per_kwp_longterm"),
        "lit": None if lit_share is None else lit_share > 0,
        "connections": conn,
        "demand_kwh_day": None if demand is None else round(demand, 1),
        "education": float(by_class.get("public/school", 0)),
        "health": float(by_class.get("public/health", 0)),
    }
    # a site holding several settlements compares with their sum, not with one of them
    sites = [o for o in ovl if o["role"] == "site"]
    basis = dict(row)
    if not single and len(sites) > 1:
        rows = [settlement(ctx, iso3, o["dre_id"]) for o in sites]
        for f in ("num_buildings", "population", "num_connections", "demand",
                  "num_education_facilities", "num_health_facilities"):  # fmt: skip
            basis[f] = round(sum(float((r or {"row": {}})["row"].get(f) or 0) for r in rows), 3)
        basis["has_nightlight"] = any(
            bool((r or {"row": {}})["row"].get("has_nightlight")) for r in rows
        )
        out["summed"] = [o["name"] for o in sites]
    cmp = core.compare(basis, ours)
    out["settlement"] = {
        "dre_id": chosen,
        "name": row.get("village_name"),
        "attributes": core.attributes(row, rel),
        "compare": cmp,
        "callouts": [
            f"{c['label']}: the Atlas says {c['atlas']}, this run {c['ours']} ({c['flag']}); the "
            "run uses its own figure, measured on this polygon's footprints and layers"
            # why the run's grid distance can differ from the Atlas's: the line layer each measures
            # to
            + (grid_layers.dre_why(ind) if c["figure"] == "grid_km" else "")
            for c in cmp
            if c["flag"]
        ],
        "adds": core.adds(ours),
        "published_demand_kwh_day": row.get("demand"),
        "published_matches_rule": None
        if edited or not single
        else abs(float(row.get("demand") or 0) - rule["kwh_day"])
        <= 0.01 * float(row.get("demand") or 1),
    }
    return out
