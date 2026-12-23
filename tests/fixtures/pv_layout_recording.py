"""Read only allowlisted geometry from the saved recording; never copy home attributes."""

from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image
from shapely.geometry import box, mapping, shape

from gisele.core.pv_layout.projection import LocalProjection
from tests.fixtures import example

ADDRESSES = {
    "outline": f"/api/sites/{example.SITE}",
    "siting": "blocks/block5",
    "chosen": "blocks/block5_pick",
    "plots": "layers/block5/plots",
    "points": "layers/block5_pick/points",
    "buildings": "layers/block2/buildings",
    "roads": "layers/block2/roads",
    "terrain_meta": "model3d",
    "terrain_png": "model3d/terrain.png",
}


def extract_recording():
    def read(name):
        return example.read(ADDRESSES[name])

    siting, pick = read("siting"), read("chosen")
    plot = pick["chosen"]["polygon"]
    projection = LocalProjection.for_plot(shape(plot))
    metric_plot = projection.project(shape(plot))
    # Immediately strip every input property. Buildings only become anonymous exclusions.
    building_geometries = [f["geometry"] for f in read("buildings")["features"]]
    nearby = [
        g
        for g in building_geometries
        if projection.project(shape(g)).intersects(metric_plot.buffer(500))
    ]
    roads = [f["geometry"] for f in read("roads")["features"]]
    road = min(roads, key=lambda g: projection.project(shape(g)).distance(metric_plot))
    points = read("points")["features"]
    recorded_house = next(f["geometry"] for f in points if f["properties"].get("kind") == "root")
    load = {
        "type": "Point",
        "coordinates": [siting["load_centre"]["lon"], siting["load_centre"]["lat"]],
    }
    terrain = read("terrain_meta")["terrain"]
    png = example.raw(ADDRESSES["terrain_png"])
    rgb = np.asarray(Image.open(BytesIO(png)).convert("RGB"), dtype=float)
    elevation = rgb[:, :, 0] * 256 + rgb[:, :, 1] + rgb[:, :, 2] / 256 - 32768
    flood = {
        "water": [],
        "water_source": "OSM water requested; no stream/wetland layer in the saved recording",
        ("water_unavailable_reason"): (
            "no drainage geometry is recorded for the example village: flood status unknown"
        ),
        "dem": {
            "bounds": terrain["bounds"],
            "elevation_m": elevation.tolist(),
            "source": terrain["dataset"],
            "vertical_accuracy_m": 4.0,
            ("note"): (
                "Decoded recorded Copernicus GLO-30 Terrarium pixels in true metres, "
                "with no 1.5x display exaggeration. Surface DEM includes "
                "vegetation/buildings. Original nodata mask cannot be recovered from "
                "this PNG; its writer filled nodata with the raster minimum. Copernicus "
                "absolute vertical accuracy specification is <4 m (90% linear error), "
                "not a local guarantee."
            ),
            "provenance": terrain["provenance"],
        },
        "threshold_m": 2.0,
    }
    request = {
        "plot": plot,
        "target_kwp": 119.3,
        "flood": flood,
        "latitude": projection.latitude,
        "battery_usable_kwh": 205,
        "road": road,
        "exclusions": nearby,
        "profile": "mini_grid",
        "load_side": load,
        "preferred_house_point": recorded_house,
        "spacing": {"track_width_m": 3, "max_offsite_track_m": 500},
        "mini_grid": {"slope_pct": pick["chosen"]["components"]["slope_pct"]},
    }
    context = []

    def add(geometry, role, **properties):
        context.append(
            {
                "type": "Feature",
                "geometry": geometry,
                "properties": {
                    "role": role,
                    "layer": role,
                    "asset_id": f"{role}_{sum(f['properties']['role'] == role for f in context)}",
                    "area_m2": projection.project(shape(geometry)).area,
                    **properties,
                },
            }
        )

    add(read("outline")["geometry"], "site_outline", source="saved site outline")
    add(
        plot,
        "recorded_chosen_plot",
        source="saved chosen candidate polygon",
        area_m2=metric_plot.area,
    )
    add(recorded_house, "recorded_power_house", source="saved power-house point, comparison only")
    for index, f in enumerate(read("plots")["features"], 1):
        geometry = f["geometry"]
        metric = projection.project(shape(geometry))
        add(
            geometry,
            "recorded_candidate_plots",
            candidate_number=index,
            area_m2=metric.area,
            source="saved candidate polygon, original attributes omitted",
        )
        cx, cy = metric.centroid.coords[0]
        add(
            mapping(projection.unproject(box(cx - 50, cy - 50, cx + 50, cy + 50))),
            "comparison_100m_squares",
            candidate_number=index,
            area_m2=10000,
            width_m=100,
            depth_m=100,
            source=(
                "derived comparison square at recorded polygon centre; not the saved plot boundary"
            ),
        )
    audit = {
        "source": "the recorded example village",
        "files": ADDRESSES,
        ("flood_input_status"): (
            "Recorded terrain decoded; OSM stream/wetland geometry unavailable, not a safe result"
        ),
        ("building_attribute_policy"): (
            "geometry only, anonymous exclusions; no original properties or IDs exported"
        ),
        "target_kwp": 119.3,
        "battery_usable_kwh": 205,
        "sizing_basis": "a chosen size, larger than the example's own",
        "recorded_plot_area_m2": metric_plot.area,
        "comparison_square_area_m2": 10000,
        "road_distance_m": projection.project(shape(road)).distance(metric_plot),
        ("note"): (
            "The saved candidate polygons are about 54 x 55 m. The requested 100 m "
            "squares are separate derived comparisons."
        ),
    }
    return request, context, audit
