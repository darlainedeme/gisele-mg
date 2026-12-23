"""Tests of edit features."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
import shapely

from gisele.core.block5.siting import PARAMS, SitingInputs, find_plots
from gisele.core.block7.graph import Route, RouteInputs, RouteParams, route
from gisele.core.features import Feature
from gisele.core.types import AOI, Artefact, FeatureSet, RasterWindow


def feature(fid: str, kind: str, geometry: object, **props: object) -> Feature:
    return Feature.model_validate(
        {
            "id": fid,
            "kind": kind,
            "geometry": shapely.geometry.mapping(geometry),
            "properties": props,
        }
    )


def siting_inputs() -> SitingInputs:
    x, y, d = 34.0, -20.0, 0.0001
    box = shapely.box(x, y, x + 0.008, y + 0.008)
    aoi = AOI(
        geometry=shapely.geometry.mapping(box),
        hash="synthetic",
        crs="EPSG:32736",
        iso3="MOZ",
        buffer_m=0,
    )
    lc = RasterWindow(np.full((80, 80), 30), (d, 0, x, 0, -d, y + 0.008), "EPSG:4326", None)
    dem = RasterWindow(np.zeros((80, 80)), lc.transform, lc.crs, None)
    roads = FeatureSet(
        np.array([shapely.LineString([(x, y), (x, y + 0.008)])], object),
        {"subtype": np.array(["road"])},
    )
    return SitingInputs(
        "test",
        aoi,
        FeatureSet.empty(),
        roads,
        FeatureSet.empty(),
        FeatureSet.empty(),
        Artefact(lc, ()),
        Artefact(dem, ()),
        Artefact({}, ()),
        Artefact({}, ()),
    )


@pytest.mark.parametrize("land_class", ["no_go_pv", "water"])
def test_exclusions_move_the_chosen_plot(land_class: str) -> None:
    inp = siting_inputs()
    before = find_plots(inp, PARAMS, 300)["candidates"][0]
    exclusion = shapely.geometry.shape(before.polygon)
    edit = feature("exclude", "land_class", exclusion, land_class=land_class)
    after = find_plots(replace(inp, features=(edit,)), PARAMS, 300)["candidates"]
    assert after and after[0].polygon != before.polygon
    assert all(not shapely.geometry.shape(p.polygon).intersects(exclusion) for p in after)


def test_pv_area_contains_whole_plots_and_multiple_areas_are_a_union() -> None:
    inp = siting_inputs()
    one = shapely.box(34.0002, -19.998, 34.001, -19.997)
    two = shapely.box(34.0002, -19.996, 34.001, -19.995)
    edits = (feature("one", "pv_area", one), feature("two", "pv_area", two))
    found = find_plots(replace(inp, features=edits), PARAMS, 300)["candidates"]
    assert found
    assert all(one.union(two).covers(shapely.geometry.shape(p.polygon)) for p in found)


def test_pv_area_exactly_matching_a_plot_keeps_it() -> None:
    inp = siting_inputs()
    before = find_plots(inp, PARAMS, 300)["candidates"][0]
    area = feature("area", "pv_area", shapely.geometry.shape(before.polygon))
    found = find_plots(replace(inp, features=(area,)), PARAMS, 300)["candidates"]
    assert found and found[0].polygon == before.polygon


@pytest.mark.parametrize("reason", ["too small", "slope", "setback"])
def test_pv_area_fails_with_the_reason(reason: str) -> None:
    inp = siting_inputs()
    area = shapely.box(34.0002, -19.998, 34.001, -19.997)
    if reason == "too small":
        area = shapely.box(34.00021, -19.99801, 34.00022, -19.99802)
    elif reason == "slope":
        dem = replace(inp.dem.payload, data=np.indices((80, 80))[1] * 20.0)
        inp = replace(inp, dem=Artefact(dem, ()))
    else:
        b = FeatureSet(
            np.array([area.centroid], object),
            {
                "lon": np.array([area.centroid.x]),
                "lat": np.array([area.centroid.y]),
                "class": np.array(["residential"]),
                "households": np.array([1]),
                "area_m2": np.array([100]),
            },
        )
        inp = replace(inp, buildings=b)
    with pytest.raises(ValueError, match=f"pv_area.*{reason}"):
        find_plots(replace(inp, features=(feature("area", "pv_area", area),)), PARAMS, 300)


def routing_inputs() -> RouteInputs:
    # A direct road and a longer road around the north of an exclusion.
    return RouteInputs(
        root_xy=(0, 0),
        building_ids=np.array(["a", "b"]),
        building_xy=np.array([[200, 0], [100, 0]]),
        roads=[
            shapely.LineString([(0, 0), (200, 0)]),
            shapely.LineString([(0, 0), (0, 100), (200, 100), (200, 0)]),
        ],
        params=RouteParams(max_drop_m=1, drop_target_m=0, min_drop_m=0),
    )


def segments(r: Route) -> list[object]:
    return [shapely.LineString([r.xy[n], r.xy[r.parent[n]]]) for n in r.depth_order[1:]]


def test_no_go_grid_drops_road_edges_nodes_and_service_drops() -> None:
    inp = routing_inputs()
    barrier = shapely.box(90, -20, 110, 60)
    before = route(inp)
    after = route(replace(inp, exclusions=[barrier]))
    assert after.stats["tree_length_m"] > before.stats["tree_length_m"]
    assert after.building_node[0] >= 0 and after.building_node[1] == -1
    assert not any(barrier.intersects(g) for g in segments(after))
    assert not shapely.intersects(shapely.points(after.xy[after.in_tree]), barrier).any()
    assert after.stats["graph_nodes"] < len(after.xy)
    assert after.stats["road_nodes"] < before.stats["road_nodes"]
    # A customer across a thin barrier may be close enough for a drop, but cannot
    # receive one through it. Nor can it select a pole inside the barrier.
    crossing = replace(
        inp,
        building_ids=np.array(["c"]),
        building_xy=np.array([[105, 0]]),
        params=RouteParams(max_drop_m=100, drop_target_m=40),
        exclusions=[barrier],
    )
    assert route(crossing).building_node[0] == -1
    with pytest.raises(ValueError, match="power house inside no_go_grid"):
        route(replace(inp, root_xy=(100, 0), exclusions=[barrier]))


def test_a_drawn_road_shortcut_makes_a_cheaper_tree() -> None:
    inp = replace(routing_inputs(), building_ids=np.array(["a"]), building_xy=np.array([[200, 0]]))
    before = route(replace(inp, roads=inp.roads[1:]))
    after = route(inp)

    def cost(r: Route) -> float:
        return sum(
            r.parent_len[n] * (0.05 if r.parent_kind[n] == "road" else 0.5)
            for n in r.depth_order[1:]
        )

    assert cost(after) < cost(before)


def test_vectorised_barrier_tests_match_one_segment_at_a_time() -> None:
    """The review's speed-up (prepared barrier, one `shapely.linestrings` call) keeps the
    answer of the LineString-per-drop loop it replaced, pair for pair and in order."""
    from scipy.spatial import cKDTree

    from gisele.core.block7.graph import _cover, _crosses

    rng = np.random.default_rng(7)
    cand, b = rng.uniform(0, 200, (60, 2)), rng.uniform(0, 200, (80, 2))

    def shape() -> shapely.Geometry:
        return shapely.box(80, 0, 100, 150).union(shapely.Point(40, 160).buffer(15))

    plain, prepared = shape(), shape()
    shapely.prepare(prepared)
    hits = cKDTree(b).query_ball_point(cand, r=40.0)
    want = [
        [
            j
            for j in h
            if not plain.intersects(shapely.LineString([cand[i], b[j]]))
            and not plain.intersects(shapely.Point(*cand[i]))
        ]
        for i, h in enumerate(hits)
    ]
    got = [list(c) for c in _cover(cand, b, 40.0, prepared)]
    assert got == want
    assert sum(map(len, want)) < sum(map(len, hits))
    assert any(h and not w for h, w in zip(hits, want, strict=True))
    a, z = rng.uniform(0, 200, (500, 2)), rng.uniform(0, 200, (500, 2))
    per_segment = [plain.intersects(shapely.LineString([p, q])) for p, q in zip(a, z, strict=True)]
    assert _crosses(prepared, a, z).tolist() == per_segment
    assert _crosses(prepared, a[:0], z[:0]).shape == (0,)


def test_drawn_building_joins_object_typed_homestead_columns() -> None:
    # A real site's national homestead columns join from the side table as object arrays: a drawn
    # house must still read as outside every homestead.
    from types import SimpleNamespace

    from gisele.core.block2.homesteads import homesteads_of
    from gisele.core.block2.twin import edited_buildings

    x, y = 36.7794, -13.6746
    live = [shapely.box(x + i * 0.0002, y, x + i * 0.0002 + 0.0001, y + 0.0001) for i in range(2)]
    obj = lambda *v: np.array(v, dtype=object)  # noqa: E731
    b = FeatureSet(
        np.array(live, dtype=object),
        {
            "id": obj("b1", "b2"),
            "homestead_found": obj(True, True),
            "homestead": obj("h1", "h1"),
            "homestead_role": obj("head", "member"),
            "homestead_households": obj(1, 1),
            "homestead_dropped": obj(False, False),
            "homestead_buildings": obj(2, 2),
            "homestead_area_m2": obj(150.0, 150.0),
            "homestead_d_m": obj(12.5, 12.5),
        },
    )
    house = shapely.box(x + 0.002, y, x + 0.0021, y + 0.00008)
    inp = SimpleNamespace(
        buildings=Artefact(b, ()),
        roads=Artefact(FeatureSet.empty(), ()),
        places=Artefact(FeatureSet.empty(), ()),
        hrea=None,
        persons_per_household=4.0,
        overrides={},
        features=(feature("e_add", "building_added", house, households=2),),
    )
    out, overrides = edited_buildings(inp)  # type: ignore[arg-type]
    homes = homesteads_of(out)
    i = list(out.column("id")).index("e_add")
    assert len(out) == 3 and overrides["e_add"].households == 2
    assert not homes.found[i] and homes.id[i] == "" and homes.households[i] == 0
    assert homes.d_m[i] == 0.0 and list(homes.households[:2]) == [1, 1]
