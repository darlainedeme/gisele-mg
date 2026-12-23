"""A synthetic site, written as extracts, rasters and a catalogue in a local store.

It stands in for the Mozambique mirrors in offline tests: about 400 buildings
around a road grid near 34.73 E, 23.06 S, a school, a church, a market and a
shop as places, one MV and one HV line a few kilometres away, and HREA and
WorldPop windows at their native resolutions. Everything is seeded, so the
fixture is identical on every run.
"""

from __future__ import annotations

import functools
from pathlib import Path

import numpy as np
import pyarrow as pa
import shapely

from gisele.core.types import FeatureSet, Mode
from gisele.data import geoparquet, layout, raster
from gisele.data.adapters import DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.storage import LocalStore

LON0, LAT0 = 34.73, -23.06
# the DRE Atlas points of the two settlements when `build(atlas_points=True)`: inside each
# outline, off its centre, so a distance read from them differs from one between centroids
ATLAS_POINTS = np.array([(LON0 + 0.003, LAT0 - 0.002), (LON0 - 0.0585, LAT0 + 0.001)])
RELEASE = "2026-09-23.0"
BOUNDS = (LON0 - 0.08, LAT0 - 0.08, LON0 + 0.08, LAT0 + 0.08)


def _square(lon: float, lat: float, side_m: float, aspect: float = 1.0) -> shapely.Polygon:
    dx = side_m * aspect / 2 / (111_320 * np.cos(np.radians(lat)))
    dy = side_m / 2 / 110_574
    return shapely.box(lon - dx, lat - dy, lon + dx, lat + dy)


def _table(fs: FeatureSet) -> pa.Table:
    return geoparquet.to_arrow(fs)


def build(
    root: Path,
    n_buildings: int = 420,
    spread_deg: float = 0.004,
    official: bool = False,
    atlas_points: bool = False,
) -> DataContext:
    """The synthetic site. `n_buildings` and `spread_deg` scale it up for speed tests; `official`
    adds Mozambique's official facility lists around it; `atlas_points` gives the DRE Atlas rows the
    release's own points (`lon`, `lat`), off their outlines' centres, as a release that publishes
    them does. Every option off builds the same files as before."""
    rng = np.random.default_rng(20260924)
    store = LocalStore(root)
    entries: list[CatalogueEntry] = []

    def put_parquet(dataset_id: str, filename: str, fs: FeatureSet, version: str = RELEASE) -> None:
        key = layout.extract("MOZ", dataset_id, version, filename)
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        geoparquet.write(_table(fs), path, row_group_size=64)
        entries.append(_entry(store, dataset_id, version, key, "geoparquet"))

    # buildings: a village of clusters, a few tagged
    n = n_buildings
    centres = np.array([(LON0, LAT0), (LON0 + 0.012, LAT0 + 0.006), (LON0 - 0.01, LAT0 - 0.008)])
    which = rng.integers(0, 3, n)
    lon = centres[which, 0] + rng.normal(0, spread_deg, n)
    lat = centres[which, 1] + rng.normal(0, spread_deg, n)
    side = np.exp(rng.normal(np.log(9.0), 0.6, n))
    aspect = np.where(rng.random(n) < 0.08, 3.0, 1.0)
    geoms = np.array(
        [_square(x, y, s, a) for x, y, s, a in zip(lon, lat, side, aspect, strict=True)],
        dtype=object,
    )
    subtype = np.full(n, None, dtype=object)
    klass = np.full(n, None, dtype=object)
    subtype[0], klass[0] = "education", "school"
    subtype[1], klass[1] = "religious", "church"
    geoms[0] = _square(LON0 + 0.001, LAT0 + 0.001, 25)
    geoms[1] = _square(LON0 - 0.002, LAT0 + 0.0015, 18)
    ids = np.array([f"b{i:04d}" for i in range(n)], dtype=object)
    buildings = FeatureSet(
        geometry=geoms,
        columns={
            "id": ids,
            "subtype": subtype,
            "class": klass,
            "name": np.full(n, None, dtype=object),
            "height": np.full(n, np.nan),
            "num_floors": np.full(n, np.nan),
            "roof_material": np.full(n, None, dtype=object),
            "is_underground": np.zeros(n, dtype=bool),
            "source": np.full(n, "Google Open Buildings", dtype=object),
            "source_confidence": np.full(n, 0.9),
        },
    )
    put_parquet("overture-buildings", "buildings.parquet", buildings)

    # roads: a grid, one main road through the centre
    segs, classes = [], []
    for k in range(-4, 5):
        segs.append(
            shapely.LineString([(LON0 - 0.05, LAT0 + k * 0.006), (LON0 + 0.05, LAT0 + k * 0.006)])
        )
        classes.append("primary" if k == 0 else "residential")
        segs.append(
            shapely.LineString([(LON0 + k * 0.006, LAT0 - 0.05), (LON0 + k * 0.006, LAT0 + 0.05)])
        )
        classes.append("track")
    m = len(segs)
    roads = FeatureSet(
        geometry=np.array(segs, dtype=object),
        columns={
            "id": np.array([f"s{i:03d}" for i in range(m)], dtype=object),
            "subtype": np.full(m, "road", dtype=object),
            "class": np.array(classes, dtype=object),
            "subclass": np.full(m, None, dtype=object),
            "name": np.full(m, None, dtype=object),
            "surface": np.full(m, None, dtype=object),
        },
    )
    put_parquet("overture-segments", "segments.parquet", roads)

    # places: inside two untagged buildings and next to the tagged school
    pts = [shapely.centroid(geoms[5]), shapely.centroid(geoms[6]), shapely.Point(LON0 + 0.02, LAT0)]
    places = FeatureSet(
        geometry=np.array(pts, dtype=object),
        columns={
            "id": np.array(["p1", "p2", "p3"], dtype=object),
            "name": np.array(["Mercado", "Loja", "Posto"], dtype=object),
            "basic_category": np.array(["market", "shop", "health_post"], dtype=object),
            "category": np.array(["marketplace", "convenience_store", "clinic"], dtype=object),
            "confidence": np.array([0.9, 0.8, 0.7]),
            "operating_status": np.full(3, None, dtype=object),
            "source": np.full(3, "meta", dtype=object),
        },
    )
    put_parquet("overture-places", "places.parquet", places)

    # grid lines: an MV line 3 km north, an HV line 12 km east
    lines = FeatureSet(
        geometry=np.array(
            [
                shapely.LineString([(LON0 - 0.3, LAT0 + 0.027), (LON0 + 0.3, LAT0 + 0.027)]),
                shapely.LineString([(LON0 + 0.12, LAT0 - 0.4), (LON0 + 0.12, LAT0 + 0.4)]),
                shapely.Point(LON0 + 0.12, LAT0 + 0.01),
            ],
            dtype=object,
        ),
        columns={
            "id": np.array(["osm:1", "osm:2", "osm:3"], dtype=object),
            "feature": np.array(["line", "line", "substation"], dtype=object),
            "source": np.array(["osm", "osm", "osm"], dtype=object),
            "line_class": np.array(["minor_line", "power_line", None], dtype=object),
            "voltage_kv": np.array([33.0, 110.0, 110.0]),
            "voltage_class": np.array(["MV", "HV", "HV"], dtype=object),
            "voltage_source": np.array(["tag", "tag", "tag"], dtype=object),
            "status": np.array(["existing", "existing", "existing"], dtype=object),
            "modelled": np.array([False, False, False]),
            "name": np.full(3, None, dtype=object),
            "operator": np.full(3, None, dtype=object),
            "country": np.array(["MOZ", "MOZ", "MOZ"], dtype=object),
        },
    )
    put_parquet("grid-lines", "grid_lines.parquet", lines, version="v1-test")

    # division areas: a country, a province and a district around the site
    country = shapely.box(LON0 - 3, LAT0 - 3, LON0 + 1, LAT0 + 3)
    province = shapely.box(LON0 - 1, LAT0 - 1, LON0 + 1, LAT0 + 1)
    district = shapely.box(LON0 - 0.3, LAT0 - 0.3, LON0 + 0.3, LAT0 + 0.3)
    areas = FeatureSet(
        geometry=np.array([country, province, district], dtype=object),
        columns={
            "id": np.array(["d0", "d1", "d2"], dtype=object),
            "subtype": np.array(["country", "region", "county"], dtype=object),
            "class": np.array(["land", "land", "land"], dtype=object),
            "country": np.array(["MZ", "MZ", "MZ"], dtype=object),
            "region": np.array([None, "MZ-I", "MZ-I"], dtype=object),
            "division_id": np.array(["div0", "div1", "div2"], dtype=object),
            "is_land": np.array([True, True, True]),
            "is_territorial": np.array([True, True, True]),
            "admin_level": np.array([0.0, 1.0, 2.0]),
            "name": np.array(["Mocambique", "Inhambane", "Funhalouro"], dtype=object),
        },
    )
    put_parquet("overture-division-areas", "division_areas.parquet", areas)
    border_key = layout.extract("MOZ", "overture-division-areas", RELEASE, "country.parquet")
    geoparquet.write(
        _table(
            FeatureSet(
                geometry=np.array([country], dtype=object),
                columns={"iso3": np.array(["MOZ"], dtype=object)},
            )
        ),
        root / border_key,
        hilbert=False,
    )

    # GHSL SMOD: a rural cluster (13) around the site, very low density rural (11) elsewhere
    res30 = 30 / 3600
    ws = round((BOUNDS[2] - BOUNDS[0]) / res30) + 2
    smod = np.full((ws, ws), 11, dtype=np.uint8)
    smod[ws // 2 - 2 : ws // 2 + 2, ws // 2 - 2 : ws // 2 + 2] = 13
    smod_key = layout.extract("MOZ", "ghsl-smod", "R2023A-E2020", "smod.tif")
    (root / smod_key).parent.mkdir(parents=True, exist_ok=True)
    raster.write_cog(
        str(root / smod_key),
        smod,
        (res30, 0, BOUNDS[0] - res30, 0, -res30, BOUNDS[3] + res30),
        "EPSG:4326",
        0.0,
        256,
    )
    entries.append(_entry(store, "ghsl-smod", "R2023A-E2020", smod_key, "cog"))

    # land use: a protected area 600 m east of the site's east edge in the tests
    reserve = shapely.box(LON0 + 0.026, LAT0 - 0.01, LON0 + 0.05, LAT0 + 0.01)
    land_use = FeatureSet(
        geometry=np.array([reserve], dtype=object),
        columns={
            "id": np.array(["lu1"], dtype=object),
            "subtype": np.array(["protected"], dtype=object),
            "class": np.array(["nature_reserve"], dtype=object),
            "name": np.array(["Reserva de teste"], dtype=object),
            "tag_boundary": np.array(["protected_area"], dtype=object),
            "tag_protect_class": np.array(["4"], dtype=object),
            "tag_leisure": np.full(1, None, dtype=object),
            "tag_designation": np.full(1, None, dtype=object),
            "tag_protection_title": np.full(1, None, dtype=object),
        },
    )
    put_parquet("overture-land-use", "land_use.parquet", land_use)

    # infrastructure (a power line crossing the lit cluster) and water (a stream)
    infra = FeatureSet(
        geometry=np.array(
            [
                shapely.LineString([(LON0 - 0.05, LAT0 + 0.0005), (LON0 + 0.05, LAT0 + 0.0005)]),
                shapely.Point(LON0 + 0.003, LAT0 - 0.003),
            ],
            dtype=object,
        ),
        columns={
            "id": np.array(["i1", "i2"], dtype=object),
            "subtype": np.array(["power", "water"], dtype=object),
            "class": np.array(["minor_line", "water_well"], dtype=object),
            "name": np.full(2, None, dtype=object),
            **{
                f"tag_{k}": np.array(["33000" if k == "voltage" else None, None], dtype=object)
                for k in ("power", "voltage", "operator", "line", "location", "cables", "frequency")
            },
        },
    )
    put_parquet("overture-infrastructure", "infrastructure.parquet", infra)
    water = FeatureSet(
        geometry=np.array(
            [shapely.LineString([(LON0 - 0.03, LAT0 - 0.03), (LON0 + 0.03, LAT0 + 0.03)])],
            dtype=object,
        ),
        columns={
            "id": np.array(["w1"], dtype=object),
            "subtype": np.array(["river"], dtype=object),
            "class": np.array(["stream"], dtype=object),
            "name": np.full(1, None, dtype=object),
            "is_intermittent": np.array([True]),
            "is_salt": np.array([False]),
        },
    )
    put_parquet("overture-water", "water.parquet", water)

    # HREA: 1 arc-second, high near the first cluster
    res = 1 / 3600
    x0, y1 = BOUNDS[0], BOUNDS[3]
    w = round((BOUNDS[2] - BOUNDS[0]) / res)
    h = round((BOUNDS[3] - BOUNDS[1]) / res)
    xs = x0 + (np.arange(w) + 0.5) * res
    ys = y1 - (np.arange(h) + 0.5) * res
    gx, gy = np.meshgrid(xs, ys)
    light = np.exp(-(((gx - LON0) ** 2 + (gy - LAT0) ** 2) / (2 * 0.004**2))).astype(np.float32)
    hrea_key = layout.extract("MOZ", "hrea-lightscore", "v1.1-2020", "hrea_2020.tif")
    (root / hrea_key).parent.mkdir(parents=True, exist_ok=True)
    raster.write_cog(
        str(root / hrea_key), light, (res, 0, x0, 0, -res, y1), "EPSG:4326", -999999.0, 256
    )
    entries.append(_entry(store, "hrea-lightscore", "v1.1-2020", hrea_key, "cog"))

    # WorldPop: 3 arc-seconds, people where the buildings are
    res3 = 3 / 3600
    w3 = round((BOUNDS[2] - BOUNDS[0]) / res3)
    h3_ = round((BOUNDS[3] - BOUNDS[1]) / res3)
    pop = np.zeros((h3_, w3), dtype=np.float32)
    col = ((lon - x0) / res3).astype(int)
    row = ((y1 - lat) / res3).astype(int)
    np.add.at(pop, (row, col), rng.uniform(2, 6, n).astype(np.float32))
    pop[pop == 0] = -99999.0
    wp_key = layout.extract("MOZ", "worldpop-pop-100m", "R2025A-2025", "pop.tif")
    (root / wp_key).parent.mkdir(parents=True, exist_ok=True)
    raster.write_cog(
        str(root / wp_key), pop, (res3, 0, x0, 0, -res3, y1), "EPSG:4326", -99999.0, 256
    )
    entries.append(_entry(store, "worldpop-pop-100m", "R2025A-2025", wp_key, "cog"))

    # DRE Atlas settlements (VIDA's schema, no mini-grid field, like Mozambique's release):
    # the first cluster, and a hamlet 6 km west
    dre = FeatureSet(
        geometry=np.array(
            [
                shapely.box(LON0 - 0.006, LAT0 - 0.006, LON0 + 0.006, LAT0 + 0.006),
                shapely.box(LON0 - 0.062, LAT0 - 0.002, LON0 - 0.058, LAT0 + 0.002),
            ],
            dtype=object,
        ),
        columns={
            "geohash": np.array(["kgbsufj9cb", "kgbsufjcv8"], dtype=object),
            "village_name": np.array(["Aldeia Teste", "Location #2"], dtype=object),
            "num_buildings": np.array([150, 12]),
            "population": np.array([700, 55]),
            "num_connections": np.array([150, 12]),
            "demand": np.array([51.0, 4.1]),
            "has_nightlight": np.array([True, False]),
            "overlap_percentage": np.array([35.0, 0.0]),
            "distance_to_existing_transmission_lines": np.array([2.9, 6.1]),
            "distance_to_planned_transmission_lines": np.array([12.0, 15.5]),
        },
    )
    if atlas_points:
        dre = FeatureSet(
            geometry=dre.geometry,
            columns={**dre.columns, "lon": ATLAS_POINTS[:, 0], "lat": ATLAS_POINTS[:, 1]},
        )
    put_parquet("dre-atlas-settlements", "settlements.parquet", dre, version="2025-06-10")

    if official:
        # the official lists: a school listed 15 m from the tagged school's footprint with
        # 8 classrooms, one listed in an empty corner of the site (no footprint within
        # 100 m), and a rural health centre on an untagged building of the first cluster
        health_at = geoms[10].centroid
        put_parquet(
            "misau-health-facilities",
            "health_facilities.parquet",
            FeatureSet(
                geometry=np.array([shapely.Point(health_at.x, health_at.y)], dtype=object),
                columns={
                    "id": np.array(["US-MOZ-TEST1"], dtype=object),
                    "name": np.array(["Aldeia Teste"], dtype=object),
                    "class_code": np.array([11], dtype=np.int32),
                    "classification": np.array(["Centro de Saúde Rural I"], dtype=object),
                    "province_code": np.array([9], dtype=np.int32),
                    "district_code": np.array([5], dtype=np.int32),
                },
            ),
            version="2019-03-21",
        )
        put_parquet(
            "ingd-schools",
            "schools.parquet",
            FeatureSet(
                geometry=np.array(
                    [
                        shapely.Point(LON0 + 0.00115, LAT0 + 0.001),
                        shapely.Point(LON0 - 0.0115, LAT0 + 0.0115),
                    ],
                    dtype=object,
                ),
                columns={
                    "id": np.array(["ingd-test00000001", "ingd-test00000002"], dtype=object),
                    "name": np.array(
                        ["Escola Primária Completa de Teste", "Escola Primária do 1º Grau"],
                        dtype=object,
                    ),
                    "level": np.array(
                        ["primary, complete (EP1 and EP2)", "primary, first cycle (EP1)"],
                        dtype=object,
                    ),
                    "classrooms": np.array([8, 3], dtype=np.int32),
                    "energy": np.array(["Painel Solar", "Nenhum"], dtype=object),
                    "province": np.array(["Inhambane", "Inhambane"], dtype=object),
                    "district": np.array(["Funhalouro", "Funhalouro"], dtype=object),
                    "locality": np.array(["Teste", "Teste"], dtype=object),
                    "village": np.array(["Aldeia Teste", "Aldeia Teste"], dtype=object),
                },
            ),
            version="2022-12-22",
        )

    # WorldCover: 10 m land cover on the global grid, as a mirrored tile (S24E033 holds
    # the site); grassland, cropland to the west, trees to the north, built-up where the
    # buildings are, water along the stream
    wres = 1 / 12000.0
    c0 = int(np.floor((BOUNDS[0] + 180) / wres))
    r0 = int(np.floor((90 - BOUNDS[3]) / wres))
    ww = int(np.ceil((BOUNDS[2] + 180) / wres)) - c0
    wh = int(np.ceil((90 - BOUNDS[1]) / wres)) - r0
    wx = (c0 + np.arange(ww) + 0.5) * wres - 180
    wy = 90 - (r0 + np.arange(wh) + 0.5) * wres
    gxw, gyw = np.meshgrid(wx, wy)
    cover = np.full((wh, ww), 30, dtype=np.uint8)
    cover[gxw < LON0 - 0.03] = 40
    cover[gyw > LAT0 + 0.035] = 10
    cover[np.abs((gyw - LAT0) - (gxw - LON0)) < 0.0003] = 80
    bcol = np.clip(((lon + 180) / wres).astype(int) - c0, 0, ww - 1)
    brow = np.clip(((90 - lat) / wres).astype(int) - r0, 0, wh - 1)
    cover[brow, bcol] = 50
    from gisele.data.mirror import worldcover as wc

    wc_path = wc.local_path(root, "MOZ", "S24E033")
    wc_path.parent.mkdir(parents=True, exist_ok=True)
    raster.write_cog(
        str(wc_path),
        cover,
        (wres, 0, c0 * wres - 180, 0, -wres, 90 - r0 * wres),
        "EPSG:4326",
        0.0,
        256,
    )
    wc_key = str(wc_path.relative_to(root))
    entries.append(
        _entry(
            store, "esa-worldcover", "v200-2021", wc_key.rsplit("/", 1)[0] + "/", "cog-tiles"
        ).model_copy(update={"extra": {"tiles": {"S24E033": wc_key}}})
    )

    # Copernicus DEM (1 arc-second), tile S24E034: a gentle slope rising to the west and
    # a steep hill 2 km north-east of the centre
    dres = 1 / 3600.0
    dc0 = int(np.floor(BOUNDS[0] / dres))
    dr0 = int(np.floor(-BOUNDS[3] / dres))
    dw = int(np.ceil(BOUNDS[2] / dres)) - dc0
    dh = int(np.ceil(-BOUNDS[1] / dres)) - dr0
    dxs = (dc0 + np.arange(dw) + 0.5) * dres
    dys = -(dr0 + np.arange(dh) + 0.5) * dres
    dgx, dgy = np.meshgrid(dxs, dys)
    east_m = (dgx - LON0) * 101_600
    north_m = (dgy - LAT0) * 110_600
    hill = 60.0 * np.exp(-(((east_m - 1_400) ** 2 + (north_m - 1_400) ** 2) / (2 * 150.0**2)))
    dem = (40.0 - 0.01 * east_m + hill).astype(np.float32)
    dem_key = layout.extract("MOZ", "copernicus-dem-glo30", "GLO-30-2023_1", "S24E034.tif")
    (root / dem_key).parent.mkdir(parents=True, exist_ok=True)
    raster.write_cog(
        str(root / dem_key),
        dem,
        (dres, 0, dc0 * dres, 0, -dres, -dr0 * dres),
        "EPSG:4326",
        None,
        256,
    )
    entries.append(
        _entry(
            store,
            "copernicus-dem-glo30",
            "GLO-30-2023_1",
            dem_key.rsplit("/", 1)[0] + "/",
            "cog-tiles",
            # the file reaches -22.98, into tile S23E034: the hydro reading's radius reads that
            # strip from it too, never from the network (the tile map is not in the catalogue
            # digest, so no key moves)
        ).model_copy(update={"extra": {"tiles": {"S24E034": dem_key, "S23E034": dem_key}}})
    )

    # Global Solar Atlas: annual PVOUT and GHI as daily averages, flat over the fixture
    gres = 30 / 3600
    gw = round((BOUNDS[2] - BOUNDS[0]) / gres) + 2
    layers = {}
    for layer, value in (("PVOUT", 4.35), ("GHI", 5.1)):
        g_key = layout.extract("MOZ", "global-solar-atlas", "v2-LTAym", f"{layer.lower()}.tif")
        (root / g_key).parent.mkdir(parents=True, exist_ok=True)
        raster.write_cog(
            str(root / g_key),
            np.full((gw, gw), value, dtype=np.float32),
            (gres, 0, BOUNDS[0] - gres, 0, -gres, BOUNDS[3] + gres),
            "EPSG:4326",
            None,
            256,
        )
        layers[layer] = g_key
    entries.append(
        _entry(store, "global-solar-atlas", "v2-LTAym", "", "cog-set").model_copy(
            update={"extra": {"layers": layers, "per_day": True}}
        )
    )

    entries.append(ramp_library(store, root))

    catalogue = Catalogue(entries)
    catalogue.publish(store)
    return DataContext(public=store, catalogue=Catalogue.load(store))


def ramp_series() -> dict[str, np.ndarray]:
    """Synthetic RAMP-like hourly series for every archetype column (W, 8760 h): an
    evening lighting peak that grows with the tier, a morning shoulder, daytime use
    from tier 3 up, midday cooling in the regime's months and quieter weekends."""
    from gisele.data.mirror import ramp

    rng = np.random.default_rng(20260918)
    hour = np.arange(8760) % 24
    day = np.arange(8760) // 24
    month = np.minimum(day // 30, 11)
    weekend = (day % 30) % 7 >= 5
    months = {"NC": set(), "AY": set(range(12)), "OM": {9, 10, 11, 0, 1, 2}, "AS": set(range(3, 9))}
    out: dict[str, np.ndarray] = {}
    for c in ramp.COOLING:
        cool = np.isin(month, sorted(months[c]))
        for z in ramp.ZONES:
            for t in range(1, 6):
                evening = np.exp(-0.5 * ((hour - 19.5) / 1.6) ** 2)
                morning = 0.35 * np.exp(-0.5 * ((hour - 6.0) / 1.0) ** 2)
                daytime = 0.15 * (t >= 3) * ((hour >= 9) & (hour <= 16))
                fan = 0.4 * (t >= 3) * cool * np.exp(-0.5 * ((hour - 14.0) / 2.5) ** 2)
                w = (evening + morning + daytime + fan + 0.05) * (0.9 + 0.1 * ~weekend)
                w = w * (1 + 0.05 * rng.standard_normal(8760))
                out[f"HH_{c}_{z}_T{t}"] = np.maximum(w, 0.0) * 400.0 * t**1.5
    open_hours = (hour >= 8) & (hour <= 17) & ~weekend
    for i, name in enumerate(ramp.FACILITIES):
        base = 30.0 * (i + 1) if name.startswith("HF") else 15.0
        out[name] = base * (0.3 + open_hours) * (1 + 0.05 * rng.standard_normal(8760)).clip(0.5)
    return out


@functools.cache
def _ramp_files() -> dict[str, bytes]:
    from gisele.data.mirror import ramp

    series = ramp_series()
    hh = pa.table({k: v for k, v in series.items() if k.startswith("HH_")})
    hf = pa.table({k: series[k] for k in ramp.FACILITIES[:5]})
    sch = pa.table({"SCH_T1": series["SCH_T1"]})
    return ramp.derived_files(
        {
            "households_hourly.csv": hh,
            "health_facilities_hourly.csv": hf,
            "school_hourly.csv": sch,
        }
    )


def ramp_library(store: LocalStore, root: Path) -> CatalogueEntry:
    """The synthetic library written as the mirror writes it, plus its catalogue entry."""
    from gisele.data.mirror import ramp

    for name, body in _ramp_files().items():
        path = root / layout.table(ramp.DATASET, ramp.VERSION, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return CatalogueEntry(
        dataset_id=ramp.DATASET,
        version=ramp.VERSION,
        iso3=None,
        released=ramp.RELEASED,
        mode=Mode.MIRROR,
        uri=store.uri(layout.table(ramp.DATASET, ramp.VERSION, "archetype_index.csv")),
        format="csv+parquet",
        licence="CC-BY-4.0",
        attribution="synthetic fixture",
        checksum="sha256:synthetic",
    )


def _entry(store: LocalStore, dataset_id: str, version: str, key: str, fmt: str) -> CatalogueEntry:
    return CatalogueEntry(
        dataset_id=dataset_id,
        version=version,
        iso3="MOZ",
        released=version[:10],
        mode=Mode.MIRROR,
        uri=store.uri(key),
        format=fmt,
        crs="EPSG:4326",
        bbox=BOUNDS,
        licence="test",
        attribution="synthetic fixture",
    )
