"""Height above nearest mapped stream/wetland, using a supplied WGS84 DEM.

This is a geometric nearest-drainage screen, not hydrologically routed HAND or
an inundation model. Missing water, elevations or coverage never imply safety.
"""

from __future__ import annotations

import math

import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points, unary_union

from .hydrology import derive_drainage
from .models import InputError, number
from .projection import read_geometry


def _grid(dem):
    try:
        bounds = np.asarray(dem["bounds"], dtype=float)
        values = np.asarray(dem["elevation_m"], dtype=float)
    except (KeyError, TypeError, ValueError) as exc:
        raise InputError(
            "DEM requires bounds [west,south,east,north] and a north-first elevation_m grid."
        ) from exc
    if (
        bounds.shape != (4,)
        or not np.isfinite(bounds).all()
        or bounds[0] >= bounds[2]
        or bounds[1] >= bounds[3]
    ):
        raise InputError("DEM bounds must be finite and ordered west,south,east,north.")
    if (
        values.ndim != 2
        or min(values.shape) < 2
        or max(values.shape) > 2000
        or values.size > 4_000_000
    ):
        raise InputError("DEM must contain 2..2000 rows/columns and at most four million cells.")
    nodata = dem.get("nodata")
    if nodata is not None:
        values = np.where(values == nodata, np.nan, values)
    return bounds, values


def _elevation(point, bounds, values):
    west, south, east, north = bounds
    lon, lat = point.x, point.y
    if not west <= lon <= east or not south <= lat <= north:
        return None
    height, width = values.shape
    x = np.clip((lon - west) / (east - west) * width - 0.5, 0, width - 1)
    y = np.clip((north - lat) / (north - south) * height - 0.5, 0, height - 1)
    ix, iy = math.floor(x), math.floor(y)
    jx, jy = min(ix + 1, width - 1), min(iy + 1, height - 1)
    corners = values[np.ix_([iy, jy], [ix, jx])]
    if not np.isfinite(corners).all():
        return None
    dx, dy = x - ix, y - iy
    return float(
        (1 - dy) * ((1 - dx) * corners[0, 0] + dx * corners[0, 1])
        + dy * ((1 - dx) * corners[1, 0] + dx * corners[1, 1])
    )


def flood_screen(site, projection, inputs=None):
    """Return report and anonymous metric diagnostic geometries for the caller."""
    inputs = {} if inputs is None else inputs
    if not isinstance(inputs, dict):
        raise InputError("flood must be an object containing DEM and water inputs.")
    threshold = inputs.get("threshold_m", 2.0)
    number("flood.threshold_m", threshold, strict=True)
    dem = inputs.get("dem")
    if dem is not None and not isinstance(dem, dict):
        raise InputError("flood.dem must be an object or null.")
    report = {
        "status": "unknown",
        "flag_below_threshold": None,
        "threshold_m": threshold,
        "minimum_height_above_nearest_drainage_m": None,
        "method": "DEM height above geometrically nearest mapped stream or wetland; not flow-routed HAND",
        "water_source": inputs.get("water_source", "not supplied"),
        "dem_source": (dem or {}).get("source", "not supplied"),
        "threshold_basis": "Owner-requested screening threshold, pending design rulebook",
        "note": inputs.get("note", ""),
    }
    features = []
    dem = inputs.get("dem")
    if dem is None:
        report["reason"] = "No DEM supplied; the flood screen is unknown."
        return report, features
    bounds, values = _grid(dem)
    minx, miny, maxx, maxy = site.bounds
    samples = [
        Point(x, y) for x in np.linspace(minx, maxx, 17) for y in np.linspace(miny, maxy, 17)
    ]
    samples.extend(Point(x, y) for x, y in site.exterior.coords)
    samples.append(site.representative_point())
    samples = [p for p in samples if site.covers(p)]
    elevations = [_elevation(projection.unproject(p), bounds, values) for p in samples]
    finite = [z for z in elevations if z is not None]
    report["plot_dem_min_m"] = min(finite) if finite else None
    report["plot_dem_max_m"] = max(finite) if finite else None
    report["dem_grid_shape"] = list(values.shape)
    report["dem_vertical_accuracy_m"] = dem.get("vertical_accuracy_m")
    report["dem_note"] = dem.get("note", "")
    if inputs.get("drainage_mode") == "dem_d8":
        return _dem_hand(site, projection, inputs, report, bounds, values, samples)
    if not inputs.get("water"):
        report["reason"] = inputs.get(
            "water_unavailable_reason",
            "No mapped stream/wetland geometry supplied; missing water cannot establish safety.",
        )
        return report, features
    water = []
    for geometry in inputs["water"]:
        water.append(
            projection.project(
                read_geometry(
                    geometry,
                    ("LineString", "MultiLineString", "Polygon", "MultiPolygon"),
                    "flood.water",
                )
            )
        )
    nearest = min(water, key=lambda g: g.distance(site))
    features.append((nearest, "nearest_drainage", {"source": report["water_source"]}))
    combined = unary_union(water)
    results = []
    missing = 0
    for point, elevation in zip(samples, elevations, strict=False):
        drainage = nearest_points(point, combined)[1]
        reference = _elevation(projection.unproject(drainage), bounds, values)
        if elevation is None or reference is None:
            missing += 1
            continue
        results.append((elevation - reference, point, drainage, elevation, reference))
    report["sample_count"] = len(samples)
    report["valid_sample_count"] = len(results)
    if not results:
        report["reason"] = "DEM has no valid paired plot/drainage elevations."
        return report, features
    height, point, drainage, elevation, reference = min(results, key=lambda x: x[0])
    # Ignore sub-nanometre round-off at the strict 2 m boundary.
    flagged = height < threshold - 1e-9
    report.update(
        {
            "status": "flagged" if flagged else "unknown" if missing else "above_threshold",
            "flag_below_threshold": True if flagged else None if missing else False,
            "minimum_height_above_nearest_drainage_m": height,
            "nearest_drainage_distance_m": nearest.distance(site),
            "lowest_sample_elevation_m": elevation,
            "reference_drainage_elevation_m": reference,
            "reason": f"Minimum sampled elevation difference is {height:.2f} m; flag threshold is strictly below {threshold:g} m.",
            "coverage_note": f"{missing} paired samples lack DEM coverage."
            if missing
            else "All sampled plot/drainage pairs have DEM values.",
            "interpretation": "A coarse surface DEM, incomplete OSM water mapping and a 2 m threshold do not establish a flood level, return period or safe finished-floor level.",
        }
    )
    features.extend(
        [
            (
                point,
                "flood_lowest_sample",
                {"height_above_drainage_m": height, "elevation_m": elevation},
            ),
            (drainage, "drainage_reference", {"elevation_m": reference}),
            (
                Point(point.x, point.y).buffer(0.4),
                "flood_flag" if flagged else "flood_sample",
                {"height_above_drainage_m": height},
            ),
        ]
    )
    return report, features


def _dem_hand(site, projection, inputs, report, bounds, values, samples):
    west, south, east, north = bounds
    h, w = values.shape
    dx = (east - west) * 111_195.08 * math.cos(math.radians((south + north) / 2)) / w
    dy = (north - south) * 111_195.08 / h
    threshold_area = inputs.get("drainage_threshold_area_m2", 250_000.0)
    hydro = derive_drainage(values, dx, dy, threshold_area)
    report.update(
        method="Priority-flood filled DEM, D8 accumulation, height above first downstream drainage cell (flow-connected HAND)",
        water_source="DEM-derived drainage; OSM water retained as an additional screen when supplied",
        drainage_threshold_area_m2=threshold_area,
        drainage_threshold_basis="Explicit screening assumption: 0.25 km2 upstream area; not calibrated to local channel initiation",
        drainage_cell_count=int(hydro["drainage_mask"].sum()),
        dem_pixel_size_m=[dx, dy],
        depression_fill_max_m=hydro["depression_fill_max_m"],
        boundary_note="Finite DEM tile truncates contributing catchments. Paths exiting before a derived channel have unknown HAND. A 30 m surface DEM and its vertical errors cannot certify the 2 m flood criterion.",
    )

    def ll(index):
        row, col = divmod(int(index), w)
        return Point(
            west + (col + 0.5) * (east - west) / w, north - (row + 0.5) * (north - south) / h
        )

    lines = []
    for index in np.flatnonzero(hydro["drainage_mask"]):
        downstream = hydro["downstream_index"].ravel()[index]
        if downstream >= 0:
            line = projection.project(LineString([ll(index), ll(downstream)]))
            lines.append(line)
    channel = unary_union(lines)
    features = [
        (
            channel,
            "dem_drainage",
            {"threshold_area_m2": threshold_area, "source": report["dem_source"]},
        )
    ]
    results = []
    for point in samples:
        p = projection.unproject(point)
        row = int((north - p.y) / (north - south) * h)
        col = int((p.x - west) / (east - west) * w)
        if not 0 <= row < h or not 0 <= col < w:
            continue
        value = hydro["hand_m"][row, col]
        if np.isfinite(value):
            results.append((float(value), point, row * w + col))
    report.update(sample_count=len(samples), valid_sample_count=len(results))
    if results:
        height, point, index = min(results, key=lambda t: t[0])
        reference = int(hydro["reference_index"].ravel()[index])
        flag = height < report["threshold_m"] - 1e-9
        complete = len(results) == len(samples)
        report.update(
            status="flagged" if flag else "above_threshold" if complete else "unknown",
            flag_below_threshold=True if flag else False if complete else None,
            minimum_height_above_nearest_drainage_m=height,
            minimum_flow_connected_hand_m=height,
            nearest_drainage_distance_m=site.distance(channel) if not channel.is_empty else None,
            lowest_sample_elevation_m=float(values.ravel()[index]),
            reference_drainage_elevation_m=float(values.ravel()[reference]),
            reason=f"Minimum sampled flow-connected HAND is {height:.2f} m; flag below {report['threshold_m']:g} m. {len(results)}/{len(samples)} samples drain to a channel within the tile.",
        )
        features.extend(
            [
                (point, "flood_flag" if flag else "flood_sample", {"hand_m": height}),
                (
                    projection.project(ll(reference)),
                    "drainage_reference",
                    {"elevation_m": float(values.ravel()[reference])},
                ),
            ]
        )
    else:
        report["reason"] = (
            "No sampled flow path reaches a derived channel inside this DEM tile; increase catchment coverage or review the channel threshold."
        )
    if inputs.get("water"):
        mapped, mapped_features = flood_screen(
            site, projection, {**inputs, "drainage_mode": "mapped"}
        )
        report["additional_osm_screen"] = mapped
        features.extend(mapped_features)
        if mapped["status"] == "flagged":
            report.update(status="flagged", flag_below_threshold=True)
            report["reason"] += " The additional mapped-water elevation screen is also flagged."
    return report, features
