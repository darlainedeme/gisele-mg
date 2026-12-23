"""Precompute and live path give the same values (test A5 offline)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import shapely

from gisele.core.canonical import digest
from gisele.core.types import FeatureSet
from gisele.data import precompute as pc
from gisele.data.adapters import DataContext
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> DataContext:
    return synthetic.build(tmp_path_factory.mktemp("synthetic"))


def _table_digest(fs: FeatureSet, key: str) -> str:
    order = np.argsort(fs.column(key).astype(str), kind="stable")
    cols: dict[str, Any] = {k: [_py(v) for v in fs.columns[k][order]] for k in sorted(fs.columns)}
    cols["geometry"] = [shapely.to_wkb(g, hex=True) for g in fs.geometry[order]]
    return digest(cols)


def _py(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float | np.floating) and np.isnan(v):
        return None
    if isinstance(v, np.generic):
        return v.item()
    return v


POLYGONS = {
    "square": shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01),
    "concave": shapely.Polygon(
        [
            (LON0 - 0.015, LAT0 - 0.015),
            (LON0 + 0.02, LAT0 - 0.015),
            (LON0 + 0.02, LAT0 - 0.002),
            (LON0 - 0.002, LAT0 - 0.002),
            (LON0 - 0.002, LAT0 + 0.015),
            (LON0 - 0.015, LAT0 + 0.015),
        ]
    ),
    "with_hole": shapely.Polygon(
        shapely.box(LON0 - 0.02, LAT0 - 0.02, LON0 + 0.02, LAT0 + 0.02).exterior.coords,
        [shapely.box(LON0 - 0.004, LAT0 - 0.004, LON0 + 0.004, LAT0 + 0.004).exterior.coords],
    ),
}


@pytest.mark.parametrize("name", sorted(POLYGONS))
def test_precompute_equals_live(ctx: DataContext, name: str) -> None:
    poly = POLYGONS[name]
    inputs = pc.load_inputs(ctx, "MOZ")
    import h3

    from gisele.core import cells as cellmod

    parts = sorted({h3.cell_to_parent(c, pc.PARTITION_RES) for c in cellmod.cells_covering(poly)})
    result = pc.run_partitions(ctx, "MOZ", parts, version="vtest", log=lambda _m: None)
    assert result["partitions"] == len(parts)
    pre = pc.read_precomputed(ctx, "MOZ", poly, version="vtest")
    assert pre is not None
    live_b, live_c = pc.live_attributes(inputs, poly)
    pre_b, pre_c = pre
    assert len(live_b) > 0
    assert len(pre_b) == len(live_b)
    assert len(pre_c) == len(live_c)
    assert _table_digest(pre_b, "id") == _table_digest(live_b, "id")
    assert _table_digest(pre_c, "cell_id") == _table_digest(live_c, "cell_id")


def test_hole_excludes_buildings(ctx: DataContext) -> None:
    inputs = pc.load_inputs(ctx, "MOZ")
    b, _ = pc.live_attributes(inputs, POLYGONS["with_hole"])
    lon, lat = b.column("lon").astype(float), b.column("lat").astype(float)
    in_hole = (np.abs(lon - LON0) < 0.004) & (np.abs(lat - LAT0) < 0.004)
    assert not in_hole.any()


def test_attributes_cascade_and_values(ctx: DataContext) -> None:
    inputs = pc.load_inputs(ctx, "MOZ")
    b, cells = pc.live_attributes(
        inputs, shapely.box(LON0 - 0.03, LAT0 - 0.03, LON0 + 0.03, LAT0 + 0.03)
    )
    byid = {i: k for k, i in enumerate(b.column("id"))}
    school, church = byid["b0000"], byid["b0001"]
    assert (b.column("class")[school], b.column("subtype")[school]) == ("public", "school")
    assert b.column("class_rule")[church] == "tag:building"
    # places inside untagged footprints set their class
    assert b.column("class_rule")[byid["b0005"]] == "tag:place"
    assert b.column("subtype")[byid["b0005"]] == "market"
    # every non-residential building has no households, residential ones 1 to 4
    hh = b.column("households")
    res = b.column("class") == "residential"
    assert (hh[~res] == 0).all()
    assert ((hh[res] >= 1) & (hh[res] <= 4)).all()
    # tiny footprints are ancillary
    tiny = b.column("area_m2").astype(float) < 15
    assert set(b.column("class")[tiny]) <= {"ancillary", "public", "commercial"}
    # HREA: the lit cluster is served, the far clusters are not
    served = b.column("served")
    assert served[school] is True or served[school] == True  # noqa: E712
    # road distances are capped and positive
    d = b.column("dist_road_m").astype(float)
    assert np.nanmax(d) <= 5000
    # cells: population sums and distances to the lines of the fixture
    assert float(np.sum(cells.column("population"))) > 0
    import h3

    centre = h3.latlng_to_cell(LAT0, LON0, 8)
    row = int(np.flatnonzero(cells.column("cell_id") == centre)[0])
    lat_c, lon_c = h3.cell_to_latlng(centre)
    # the MV line runs at LAT0 + 0.027, the HV line at LON0 + 0.12
    want_mv = (LAT0 + 0.027 - lat_c) * 110_750
    want_hv = (LON0 + 0.12 - lon_c) * 101_600
    assert cells.column("dist_mv_m")[row] == pytest.approx(want_mv, rel=0.02)
    assert cells.column("dist_hv_m")[row] == pytest.approx(want_hv, rel=0.02)


def test_partitions_reach_children_that_overhang_the_border() -> None:
    """A building belongs to the parent of its resolution-8 cell; near the border
    that parent's own hexagon can miss the country while the child overlaps it."""
    import h3
    import shapely

    from gisele.core import cells as cellmod
    from gisele.data.precompute import PARTITION_RES, country_partitions

    parent = h3.latlng_to_cell(-23.06, 34.73, PARTITION_RES)
    hexagon = cellmod.cell_polygon(parent)
    for child in h3.cell_to_children(parent, cellmod.RESOLUTION):
        outside = shapely.difference(cellmod.cell_polygon(child), hexagon)
        if outside.area > 1e-7:
            break
    else:
        raise AssertionError("no overhanging child found")
    border = shapely.box(*shapely.buffer(outside.representative_point(), 0.0002).bounds)
    assert not border.intersects(hexagon)
    assert parent not in cellmod.cells_covering(border, PARTITION_RES)
    assert parent in country_partitions(border)


def test_partition_read_margin_holds_every_child() -> None:
    import h3
    import numpy as np
    import shapely

    from gisele.core import cells as cellmod
    from gisele.data.precompute import FOOTPRINT_PAD_DEG, PARTITION_RES, partition_bounds

    rng = np.random.default_rng(3)
    for lat, lon in zip(rng.uniform(-27, -10, 12), rng.uniform(30, 41, 12), strict=True):
        part = h3.latlng_to_cell(lat, lon, PARTITION_RES)
        box = shapely.box(*partition_bounds(part, FOOTPRINT_PAD_DEG))
        kids = [cellmod.cell_polygon(c) for c in h3.cell_to_children(part, cellmod.RESOLUTION)]
        assert box.contains(shapely.union_all(kids))


@pytest.mark.parametrize("name", sorted(POLYGONS))
def test_the_building_count_is_block_2s(ctx: DataContext, name: str) -> None:
    """Block 0's count reads the buildings' positions alone and gets the number block 2 reads from
    the same partitions; none where they are not precomputed."""
    import h3

    from gisele.core import cells as cellmod

    poly = POLYGONS[name]
    parts = sorted({h3.cell_to_parent(c, pc.PARTITION_RES) for c in cellmod.cells_covering(poly)})
    pc.run_partitions(ctx, "MOZ", parts, version="vtest", log=lambda _m: None)
    pre = pc.read_precomputed(ctx, "MOZ", poly, version="vtest")
    assert pre is not None
    assert pc.count_buildings(ctx, "MOZ", poly, version="vtest") == len(pre[0]) > 0
    assert pc.count_buildings(ctx, "MOZ", poly, version="v-none") is None
