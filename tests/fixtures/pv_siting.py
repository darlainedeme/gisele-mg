"""Small synthetic terrain at the demand golden's coordinates; no external data."""

from __future__ import annotations

import numpy as np
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import LineString, box, mapping
from shapely.ops import transform

from gisele.core.pv_siting import Capacity, Request, Source, Terrain
from gisele.core.types import RasterWindow
from tests.fixtures import synthetic


def inputs() -> tuple[Request, Terrain]:
    zone = int((synthetic.LON0 + 180) // 6) + 1
    crs = f"EPSG:{32700 + zone}"
    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    x, y = to_m(synthetic.LON0, synthetic.LAT0)
    x, y = round(x), round(y)
    affine = from_origin(x - 100, y + 140, 1, 1)
    dims = (240, 200)
    rasters = {}
    for name, value in (
        ("canopy", 0),
        ("dry_ndvi", 0.2),
        ("cover", 30),
        ("slope", 2),
        ("hand", 3.73),
        ("drainage", 0),
        ("wet_clear", 2),
        ("wet_count", 0),
        ("gradient_east", 0.02),
        ("gradient_north", 0),
    ):
        rasters[name] = RasterWindow(np.full(dims, value, dtype=float), tuple(affine)[:6], crs)
    # Bound the one open component below the prototype's 20,000 m2 window rule.
    canopy = rasters["canopy"].data
    canopy[:, :] = 3
    canopy[40:190, 40:160] = 0
    outline = transform(to_ll, box(x - 1, y - 1, x + 1, y + 1))
    road = transform(to_ll, LineString([(x - 90, y - 40), (x + 90, y - 40)]))
    request = Request(
        outline=mapping(outline),
        load_centre=(synthetic.LON0, synthetic.LAT0),
        capacities={
            "planner": Capacity(pv_kwp=22, battery_usable_kwh=44, peak_kw=10),
            "investor": Capacity(pv_kwp=11, battery_usable_kwh=22, peak_kw=8),
        },
        sources=(
            Source(
                dataset="synthetic",
                version="1",
                checksum="fixture",
                licence="CC BY 4.0",
                attribution="Generated test terrain",
            ),
        ),
    )
    return request, Terrain(rasters, (), (road,))


def three_plots() -> tuple[Request, Terrain]:
    """Three separated small openings, each with a road immediately south."""
    request, terrain = inputs()
    crs = terrain.rasters["canopy"].crs
    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    x, y = (round(v) for v in to_m(*request.load_centre))
    affine = from_origin(x - 510, y + 510, 1, 1)
    dims = (1020, 1020)
    rasters = {
        name: RasterWindow(np.full(dims, win.data[0, 0]), tuple(affine)[:6], crs)
        for name, win in terrain.rasters.items()
    }
    rasters["canopy"].data[:] = 3
    roads = []
    for dx, dy in ((-260, -180), (260, -180), (0, 260)):
        row, col = 510 - dy, 510 + dx
        rasters["canopy"].data[row - 70 : row + 70, col - 60 : col + 60] = 0
        roads.append(
            transform(to_ll, LineString([(x + dx - 55, y + dy - 55), (x + dx + 55, y + dy - 55)]))
        )
    return request.model_copy(update={"metric_crs": crs}), Terrain(rasters, (), tuple(roads))


def access_plots() -> tuple[Request, Terrain, dict[str, tuple[float, float]]]:
    """Four openings in woodland beside one cleared road, for the access-width screen.

    A touches the road's 10 m clearing; D reaches it by a 6 m free corridor and C by a
    2 m one, too narrow for a 3 m track; B is enclosed by trees. Returns each opening's
    centre in the metric CRS, to find its region.
    """
    request, terrain = inputs()
    crs = terrain.rasters["canopy"].crs
    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    x, y = (round(v) for v in to_m(*request.load_centre))
    half = 550
    affine = from_origin(x - half, y + half, 1, 1)
    dims = (2 * half, 2 * half)
    rasters = {
        name: RasterWindow(np.full(dims, win.data[0, 0]), tuple(affine)[:6], crs)
        for name, win in terrain.rasters.items()
    }
    canopy = rasters["canopy"].data
    canopy[:] = 3

    def clear(x0: int, x1: int, y0: int, y1: int) -> None:
        """Open the metric box [x0, x1] x [y0, y1], relative to the centre."""
        canopy[half - y1 : half - y0, half + x0 : half + x1] = 0

    clear(-400, 400, -305, -295)  # the road's clearing
    clear(-300, -180, -295, -175)  # A
    clear(-60, 60, 150, 270)  # B
    clear(-60, 60, -260, -140)  # C
    clear(-1, 1, -295, -260)  # C's 2 m corridor
    clear(180, 300, -260, -140)  # D
    clear(237, 243, -295, -260)  # D's 6 m corridor
    road = transform(to_ll, LineString([(x - 400, y - 300), (x + 400, y - 300)]))
    centres = {
        "A": (x - 240, y - 230),
        "B": (x, y + 210),
        "C": (x, y - 200),
        "D": (x + 240, y - 200),
    }
    return (
        request.model_copy(update={"metric_crs": crs}),
        Terrain(rasters, (), (road,)),
        centres,
    )


def river_plots(bridge: bool = True) -> tuple[Request, Terrain, tuple[float, float]]:
    """The three openings with a river 100 m wide across the search between the north
    opening and the load centre, and, with `bridge`, a mapped road crossing it 400 m east
    (pv-siting/6's river rule). Returns the north opening's centre in the metric CRS."""
    from shapely.geometry import Polygon

    request, terrain = three_plots()
    crs = terrain.rasters["canopy"].crs
    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    x, y = (round(v) for v in to_m(*request.load_centre))
    river = transform(
        to_ll,
        Polygon([(x - 510, y + 60), (x + 510, y + 60), (x + 510, y + 160), (x - 510, y + 160)]),
    )
    roads = list(terrain.roads)
    if bridge:
        roads.append(transform(to_ll, LineString([(x + 400, y + 300), (x + 400, y - 50)])))
    return request, Terrain(terrain.rasters, (), tuple(roads), (river,)), (float(x), float(y + 260))
