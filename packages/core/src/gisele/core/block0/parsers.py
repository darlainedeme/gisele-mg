"""Readers for every upload block 0 accepts: GeoJSON, KML, zipped shapefile,
GeoPackage and CSV of coordinates. Each returns polygonal geometry in EPSG:4326.

Pure Python plus shapely, pyproj and pyshp, so the core package needs no GDAL.
A shapefile without a .prj raises `CrsRequired` rather than guessing (block 0
spec, test 5). 3D coordinates are flattened, invalid rings repaired.
"""

from __future__ import annotations

import csv
import io
import json
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.geometry import WGS84, polygonal, project


class UploadError(ValueError):
    """The file could not be read as a study area. The message says why."""


class CrsRequired(UploadError):
    """The file has no coordinate reference system. Ask the user for one."""


def _polygons_only(geom: BaseGeometry, what: str) -> BaseGeometry:
    poly = polygonal(geom)
    if poly.is_empty:
        raise UploadError(f"the {what} holds no polygon with an area")
    return poly


def parse_geojson(data: bytes | str | dict[str, Any]) -> BaseGeometry:
    try:
        obj = json.loads(data) if isinstance(data, bytes | str) else data
    except json.JSONDecodeError as exc:
        raise UploadError(f"not valid JSON: {exc.msg}") from None
    crs = (
        (obj.get("crs") or {}).get("properties", {}).get("name") if isinstance(obj, dict) else None
    )
    geoms: list[BaseGeometry] = []
    kind = obj.get("type") if isinstance(obj, dict) else None
    if kind == "FeatureCollection":
        geoms = [
            shapely.geometry.shape(f["geometry"])
            for f in obj.get("features", [])
            if f.get("geometry")
        ]
    elif kind == "Feature":
        if obj.get("geometry"):
            geoms = [shapely.geometry.shape(obj["geometry"])]
    elif kind in {
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
        "LineString",
        "Point",
        "MultiPoint",
    }:
        geoms = [shapely.geometry.shape(obj)]
    else:
        raise UploadError("GeoJSON must be a Feature, a FeatureCollection or a geometry")
    if not geoms:
        raise UploadError("the GeoJSON has no geometry")
    geom = shapely.union_all([shapely.force_2d(g) for g in geoms])
    if crs and "CRS84" not in crs and "4326" not in crs:
        geom = project(geom, crs, WGS84)
    return _polygons_only(geom, "GeoJSON")


def _kml_coords(text: str | None) -> list[tuple[float, float]]:
    pts = []
    for token in (text or "").split():
        parts = token.split(",")
        if len(parts) >= 2:
            pts.append((float(parts[0]), float(parts[1])))
    return pts


def parse_kml(data: bytes | str) -> BaseGeometry:
    try:
        root = ET.fromstring(data if isinstance(data, bytes | str) else bytes(data))
    except ET.ParseError as exc:
        raise UploadError(f"not valid KML: {exc}") from None
    polys: list[shapely.Polygon] = []
    for el in root.iter():
        if not el.tag.endswith("Polygon"):
            continue
        outer, inners = None, []
        for child in el.iter():
            tag = child.tag.split("}")[-1]
            if tag in {"outerBoundaryIs", "innerBoundaryIs"}:
                coords = next((c.text for c in child.iter() if c.tag.endswith("coordinates")), None)
                ring = _kml_coords(coords)
                if len(ring) >= 3:
                    if tag == "outerBoundaryIs":
                        outer = ring
                    else:
                        inners.append(ring)
        if outer:
            polys.append(shapely.Polygon(outer, inners))
    if not polys:
        raise UploadError("the KML holds no Polygon")
    return _polygons_only(shapely.union_all(polys), "KML")


def parse_shapefile_zip(data: bytes, crs: str | None = None) -> BaseGeometry:
    import shapefile  # pyshp

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UploadError("not a zip file") from None
    names = {Path(n).suffix.lower(): n for n in z.namelist() if not n.startswith("__MACOSX")}
    if ".shp" not in names:
        raise UploadError("the zip holds no .shp file")
    prj = z.read(names[".prj"]).decode("utf-8", "replace") if ".prj" in names else None
    source_crs = crs or prj
    if not source_crs:
        raise CrsRequired("the shapefile has no .prj; say which coordinate system it uses")
    reader = shapefile.Reader(
        shp=io.BytesIO(z.read(names[".shp"])),
        shx=io.BytesIO(z.read(names[".shx"])) if ".shx" in names else None,
        dbf=io.BytesIO(z.read(names[".dbf"])) if ".dbf" in names else None,
    )
    geoms = [shapely.geometry.shape(s.__geo_interface__) for s in reader.shapes() if s.points]
    if not geoms:
        raise UploadError("the shapefile has no shapes")
    geom = shapely.force_2d(shapely.union_all(geoms))
    geom = project(geom, source_crs, WGS84)
    return _polygons_only(geom, "shapefile")


def parse_geopackage(data: bytes, crs: str | None = None) -> BaseGeometry:
    from gisele.core.formats import gpkg

    with tempfile.NamedTemporaryFile(suffix=".gpkg") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            tables = gpkg.feature_tables(tmp.name)
        except Exception:
            raise UploadError("not a GeoPackage") from None
        if not tables:
            raise UploadError("the GeoPackage has no feature table")
        geoms = []
        for table in tables:
            for batch, _cols in gpkg.read_table(tmp.name, table):
                g = shapely.union_all(batch[~shapely.is_missing(batch)])
                src = crs or table.crs
                if not src:
                    raise CrsRequired("the GeoPackage layer has no coordinate system")
                geoms.append(project(shapely.force_2d(g), src, WGS84))
    return _polygons_only(shapely.union_all(geoms), "GeoPackage")


def parse_csv(data: bytes | str) -> BaseGeometry:
    text = data.decode("utf-8-sig") if isinstance(data, bytes) else data
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise UploadError("the CSV is empty")
    keys = {k.lower().strip(): k for k in rows[0]}
    lon_key = next((keys[k] for k in ("lon", "lng", "longitude", "x") if k in keys), None)
    lat_key = next((keys[k] for k in ("lat", "latitude", "y") if k in keys), None)
    if not lon_key or not lat_key:
        raise UploadError(
            "the CSV needs lon and lat columns (or longitude and latitude, or x and y)"
        )
    pts = np.array([(float(r[lon_key]), float(r[lat_key])) for r in rows])
    if len(pts) < 3:
        raise UploadError("a polygon needs at least three points")
    return _polygons_only(shapely.Polygon(pts), "CSV")


def parse_upload(filename: str, data: bytes, crs: str | None = None) -> BaseGeometry:
    name = filename.lower()
    if name.endswith((".geojson", ".json")):
        return parse_geojson(data)
    if name.endswith(".kml"):
        return parse_kml(data)
    if name.endswith(".kmz"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            kml = next((n for n in z.namelist() if n.lower().endswith(".kml")), None)
            if kml is None:
                raise UploadError("the KMZ holds no KML")
            return parse_kml(z.read(kml))
    if name.endswith(".zip"):
        return parse_shapefile_zip(data, crs)
    if name.endswith(".gpkg"):
        return parse_geopackage(data, crs)
    if name.endswith((".csv", ".txt")):
        return parse_csv(data)
    raise UploadError("upload GeoJSON, KML or KMZ, a zipped shapefile, a GeoPackage or a CSV")
