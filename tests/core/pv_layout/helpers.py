"""Helpers the PV layout tests share."""

from __future__ import annotations

from shapely.geometry import shape

from gisele.core.pv_layout.projection import LocalProjection


def metric_features(result, role):
    proj = LocalProjection(result.projection["origin_lon"], result.projection["origin_lat"])
    return [
        proj.project(shape(f["geometry"]))
        for f in result.geojson["features"]
        if f["properties"]["role"] == role
    ]
