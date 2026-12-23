"""Where businesses could go, a score per 100 m cell.

Productive use v2 scores each activity once for the site. The cell score reads the same
criteria at the cell where their feature varies inside a site (the class of the roads within
100 m, the distances to fishable and perennial water) and the activity's placement rule at
the cell, from the site's worst cell (0) to its best (1). It adds no criterion.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.core.block4.v2 import surface
from gisele.core.block4.v2.placement import SiteGeometry
from gisele.core.block4.v2.scoring import Feature, score_activity
from gisele.core.block4.v2.tables import Catalogue, Criteria, load_catalogue, load_criteria
from gisele.data import adapters

ROOT = Path(__file__).resolve().parents[2]
SITES = json.loads((ROOT / "tests/fixtures/productive_v2_sites.json").read_text())["sites"]
SQUARE = shapely.box(0.0, 0.0, 1000.0, 1000.0)  # a 1 km square: 100 cells of 100 m


def _text(name: str) -> str:
    return next(a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == name).package_text()


@pytest.fixture(scope="module")
def cat() -> Catalogue:
    return load_catalogue(
        _text("productive_activities_v2.csv"),
        _text("productive_catalogue_v2.csv"),
        _text("productive_shapes_v2.csv"),
    )


@pytest.fixture(scope="module")
def crit() -> Criteria:
    return load_criteria(
        _text("productive_criteria_v2.csv"),
        _text("productive_weights_v2.csv"),
        _text("productive_placement_v2.csv"),
        _text("productive_archetypes_v2.csv"),
    )


def _feats(name: str = "beach_hamlet") -> dict[str, Feature]:
    return {k: Feature(**v) for k, v in SITES[name]["features"].items()}


def _site(
    road: Any = None,
    perennial: Any = None,
    fishable: Any = None,
    commercial_at: tuple[tuple[float, float], ...] = (),
    houses_at: tuple[tuple[float, float, int, float], ...] = (),
    nogo: Any = None,
) -> SiteGeometry:
    pts = [(x, y, 1, 30.0, True) for x, y in commercial_at] + [
        (x, y, h, a, False) for x, y, h, a in houses_at
    ]
    n = len(pts)
    return SiteGeometry(
        polygon=SQUARE,
        ids=np.array([f"b{i}" for i in range(n)], dtype=object),
        x=np.array([p[0] for p in pts], dtype=float),
        y=np.array([p[1] for p in pts], dtype=float),
        households=np.array([p[2] for p in pts], dtype=float),
        area_m2=np.array([p[3] for p in pts], dtype=float),
        commercial=np.array([p[4] for p in pts], dtype=bool),
        dist_main_road_m=np.full(n, np.inf),
        roads=road,
        fishable_water=fishable,
        perennial_water=perennial,
        landing_tags=None,
        nogo=nogo,
    )


def _roads(*segs: tuple[Any, str], surfaces: tuple[str, ...] = ()) -> surface.Roads:
    """Classed road segments, as the site reads them (no surface given reads "None")."""
    return surface.road_segments(
        [g for g, _ in segs],
        [c for _, c in segs],
        surfaces or ("None",) * len(segs),
        SQUARE,
    )


def _groups(cat: Catalogue, crit: Criteria) -> dict[str, str]:
    return {a: cat.activities[a].group for a in crit.scored if a in cat.activities}


def test_the_grid_is_100_m_cells_inside_the_outline() -> None:
    g = surface.grid(SQUARE)
    assert g.cell_m == 100.0 and len(g.xy) == 100
    assert {float(x) for x in g.xy[:, 0]} == {50.0 + 100 * i for i in range(10)}
    # a very large outline takes a coarser cell, so it never holds more than the cap
    big = shapely.box(0.0, 0.0, 30_000.0, 30_000.0)
    gb = surface.grid(big)
    assert gb.cell_m == 200.0 and len(gb.xy) <= surface.MAX_CELLS
    # an outline smaller than a cell still has one, at its inner point
    tiny = surface.grid(shapely.box(10.0, 10.0, 30.0, 30.0))
    assert len(tiny.xy) == 1 and shapely.box(10, 10, 30, 30).contains(shapely.Point(tiny.xy[0]))


def test_where_nothing_varies_the_criteria_factor_reads_the_site_score(
    cat: Catalogue, crit: Criteria
) -> None:
    """A residential street along every row (the site's road class) and no water in reach:
    each cell's criteria score is v2's own score for the site, activity by activity. That
    holds for the criteria factor only: the cell score is the site's score times the
    placement rule, so it is not flat where the rule varies, and it reaches the site's
    score at the rule's best cell."""
    lines = [shapely.LineString([(0, y), (1000, y)]) for y in range(50, 1000, 100)]
    rows = shapely.MultiLineString(lines)
    roads = _roads(*((ln, "residential") for ln in lines))
    f = _feats()
    f.pop("perennial_water_m")
    f.pop("fishable_water_km")
    groups = _groups(cat, crit)
    site_geom = _site(
        road=rows,
        commercial_at=((520.0, 520.0), (540.0, 560.0)),
        houses_at=((150.0, 150.0, 2, 60.0), (850.0, 850.0, 1, 20.0)),
    )
    _, out = surface.surfaces(site_geom, f, crit, groups, list(groups), roads=roads)
    assert len(out) == len(groups) >= 30
    shaped = 0
    for s in out:
        site = score_activity(s.activity_id, groups[s.activity_id], crit, f).score
        assert s.site_score == site
        assert np.allclose(s.criteria_score, site), s.activity_id
        assert np.allclose(s.score, site * s.location), s.activity_id
        if site > 0 and s.rule in ("market_cluster", "centre_of_gravity"):
            assert s.score.max() == pytest.approx(site) and s.score.min() == 0.0, s.activity_id
            shaped += 1
    assert shaped >= 10


def test_a_cell_past_100_m_of_a_road_reads_no_road_access(cat: Catalogue, crit: Criteria) -> None:
    """A shop scores road access on the roads within 100 m: a cell farther reads none."""
    road = shapely.LineString([(0, 0), (1000, 0)])
    roads = _roads((road, "residential"))  # unpaved all-weather: the site's 0.7
    f = _feats()
    g = surface.grid(SQUARE)
    cf = surface.cell_features(g, _site(road=road), f, roads)
    near = g.xy[:, 1] <= 100
    assert set(cf["road_access_score"][near]) == {f["road_access_score"].value}
    assert set(cf["road_access_score"][~near]) == {0.0}
    groups = _groups(cat, crit)
    grp = groups["shop"]
    _, (shop,) = surface.surfaces(_site(road=road), f, crit, groups, ["shop"], g=g, roads=roads)
    far = dict(f) | {"road_access_score": f["road_access_score"].model_copy(update={"value": 0.0})}
    assert np.allclose(shop.criteria_score[near], score_activity("shop", grp, crit, f).score)
    assert np.allclose(shop.criteria_score[~near], score_activity("shop", grp, crit, far).score)
    assert shop.criteria_score[near].min() > shop.criteria_score[~near].max()
    assert shop.varies == ["road_access_score"]


def test_water_distances_are_read_from_the_cell(cat: Catalogue, crit: Criteria) -> None:
    """A river 400 m east of the square: the site measures 400 m from its edge, a cell adds
    how much farther it is, and the irrigation pump's gate (1,000 m) closes past it."""
    river = shapely.LineString([(1400, -500), (1400, 1500)])
    f = _feats() | {"perennial_water_m": Feature(value=400.0, unit="m")}
    g = surface.grid(SQUARE)
    cf = surface.cell_features(g, _site(perennial=river), f, _roads())
    assert np.allclose(cf["perennial_water_m"], 1400.0 - g.xy[:, 0])
    _, (pump,) = surface.surfaces(
        _site(perennial=river),
        f,
        crit,
        _groups(cat, crit),
        ["irrigation_pump"],
        g=g,
        roads=_roads(),
    )
    assert pump.rule == "field_edge" and "perennial_water_m" in pump.varies
    # cells over 1,000 m from the river fail the gate; the field edge reads closest best
    assert set(pump.score[cf["perennial_water_m"] > 1000.0]) == {0.0}
    east = g.xy[:, 0] == 950.0
    assert pump.location[east].min() == 1.0
    assert pump.location[g.xy[:, 0] == 50.0].max() == 0.0


def test_each_placement_rule_reads_its_own_thing_at_the_cell() -> None:
    g = surface.grid(SQUARE)
    road = shapely.LineString([(0, 0), (1000, 0)])
    shops = ((520.0, 520.0), (540.0, 560.0), (580.0, 510.0), (90.0, 910.0))
    houses = ((150.0, 150.0, 1, 40.0), (160.0, 140.0, 2, 80.0), (850.0, 850.0, 1, 20.0))
    s = _site(road=road, commercial_at=shops, houses_at=houses)
    # market cluster: the cell with most commercial buildings within 150 m is the best
    loc, reads = surface.location("market_cluster", g, s)
    assert reads.startswith("commercial buildings within 150 m")
    at = {tuple(map(float, c)): float(v) for c, v in zip(g.xy, loc, strict=True)}
    assert at[(550.0, 550.0)] == 1.0 and loc.max() == 1.0
    assert at[(50.0, 950.0)] == pytest.approx(1 / 3)  # the lone shop: one of three
    assert at[(950.0, 50.0)] == 0.0
    # roadside: the cells along the road are the best, the far row the worst
    loc, _ = surface.location("roadside", g, s)
    assert set(loc[g.xy[:, 1] == 50.0]) == {1.0} and set(loc[g.xy[:, 1] == 950.0]) == {0.0}
    # centre of gravity: households weighted by footprint, in the cell
    loc, _ = surface.location("centre_of_gravity", g, s)
    best = tuple(g.xy[int(np.argmax(loc))])
    assert best == (150.0, 150.0)
    assert loc[(g.xy[:, 0] == 850.0) & (g.xy[:, 1] == 850.0)][0] == pytest.approx(20 / 200)
    # every building counts, as in v2's centroid: the three shops' cell (3 x 30) too
    assert loc.sum() == pytest.approx(1 + (20 + 90 + 30) / 200)


def test_each_rule_falls_back_when_what_it_reads_is_missing() -> None:
    """Market cluster falls back on roadside as `placement` does; roadside falls back on the
    centre of gravity with no road (`placement` does so with no building), landing site and
    field edge with no water, as `placement` does."""
    g = surface.grid(SQUARE)
    houses = ((150.0, 150.0, 1, 40.0),)
    s = _site(road=shapely.LineString([(0, 0), (1000, 0)]), houses_at=houses)
    loc, reads = surface.location("market_cluster", g, s)
    assert reads.startswith("no commercial building: distance to a road")
    assert np.array_equal(loc, surface.location("roadside", g, s)[0])
    s = _site(houses_at=houses)
    for rule in ("roadside", "landing_site", "field_edge"):
        loc, reads = surface.location(rule, g, s)
        assert reads.endswith("households weighted by building footprint in the cell"), rule
        assert np.array_equal(loc, surface.location("centre_of_gravity", g, s)[0])


def test_a_no_go_area_reads_zero_and_every_score_is_a_share(cat: Catalogue, crit: Criteria) -> None:
    park = shapely.box(0.0, 500.0, 1000.0, 1000.0)
    road = shapely.LineString([(0, 0), (1000, 0)])
    s = _site(
        road=road,
        commercial_at=((500.0, 200.0),),
        houses_at=((300.0, 300.0, 3, 50.0),),
        nogo=park,
    )
    g, out = surface.surfaces(
        s,
        _feats(),
        crit,
        _groups(cat, crit),
        ["shop", "hammer_mill"],
        roads=_roads((road, "residential")),
    )
    north = g.xy[:, 1] > 500.0
    for x in out:
        assert set(x.score[north]) == {0.0} and x.notes
        assert np.allclose(x.score, x.criteria_score * x.location)
        assert x.score.min() >= 0.0 and x.score.max() <= 1.0


def test_the_road_segments_take_the_site_classes() -> None:
    """Each segment within 100 m of the outline scores as the site scores it: through
    traffic by class, road access by surface, else by class; a farther one is not read."""
    near = [shapely.LineString([(0, y), (1000, y)]) for y in (50.0, 250.0, 450.0, 650.0)]
    far = shapely.LineString([(0, 1150), (1000, 1150)])
    r = _roads(
        *zip([*near, far], ["primary", "track", "footway", "secondary", "primary"], strict=True),
        surfaces=("None", "asphalt", "None", "None", "None"),
    )
    assert len(r.geoms) == 4
    assert r.through.tolist() == [1.0, 0.0, 0.0, 0.7]
    assert r.access.tolist() == [1.0, 1.0, 0.0, 0.7]


def test_a_cell_reads_the_road_class_of_the_segments_within_100_m(
    cat: Catalogue, crit: Criteria
) -> None:
    """A primary road on the south edge, a track on the north edge: the site's best road is
    the primary (through traffic and road access 1.0), but a cell beside the track reads the
    track (through traffic 0, road access 0.3), and a cell with neither within 100 m reads
    0. The merged rule gave every cell within 100 m of any road the site's 1.0."""
    primary = shapely.LineString([(0, 0), (1000, 0)])
    track = shapely.LineString([(0, 1000), (1000, 1000)])
    roads = _roads((primary, "primary"), (track, "track"))
    f = _feats() | {
        "road_class_score": Feature(value=1.0, unit="score"),
        "road_access_score": Feature(value=1.0, unit="score"),
    }
    g = surface.grid(SQUARE)
    s = _site(road=shapely.MultiLineString([primary, track]))
    cf = surface.cell_features(g, s, f, roads)
    south, north = g.xy[:, 1] == 50.0, g.xy[:, 1] == 950.0
    middle = ~(south | north)
    assert set(cf["road_class_score"][south]) == {1.0}
    assert set(cf["road_access_score"][south]) == {1.0}
    assert set(cf["road_class_score"][north]) == {0.0}
    assert set(cf["road_access_score"][north]) == {0.3}
    assert set(cf["road_class_score"][middle]) == {0.0}
    assert set(cf["road_access_score"][middle]) == {0.0}
    # the guest house reads through traffic: beside the track it scores below the primary
    _, (gh,) = surface.surfaces(s, f, crit, _groups(cat, crit), ["guest_house"], g=g, roads=roads)
    assert gh.varies == ["road_class_score"]
    assert gh.criteria_score[north].max() < gh.criteria_score[south].min()


def test_the_fishable_water_distance_stays_on_one_source(cat: Catalogue, crit: Criteria) -> None:
    """Overture's fishable water lies 7 km east of the outline. When WorldCover's 5 km ring
    set the site's value (5 km), every cell keeps it, and the cold room passes its 5 km gate
    at every cell as at the site; the merged rule added Overture's offsets to the ring's
    value (5.05 to 5.95 km), so no cell passed. When Overture set it (7 km), each cell reads
    its own distance to that water."""
    lake = shapely.LineString([(8000, -500), (8000, 1500)])
    g = surface.grid(SQUARE)
    groups = _groups(cat, crit)
    ring = _feats() | {"fishable_water_km": Feature(value=5.0, unit="km")}
    cf = surface.cell_features(g, _site(fishable=lake), ring, _roads())
    assert set(cf["fishable_water_km"]) == {5.0}
    site = score_activity("cold_room", groups["cold_room"], crit, ring).score
    assert site > 0
    _, (cold,) = surface.surfaces(
        _site(fishable=lake), ring, crit, groups, ["cold_room"], g=g, roads=_roads()
    )
    assert np.allclose(cold.criteria_score, site)
    overture = _feats() | {"fishable_water_km": Feature(value=7.0, unit="km")}
    cf = surface.cell_features(g, _site(fishable=lake), overture, _roads())
    assert np.allclose(cf["fishable_water_km"], (8000.0 - g.xy[:, 0]) / 1000.0)


def test_the_gates_read_the_exact_distance(cat: Catalogue, crit: Criteria) -> None:
    """Fishable water 4.0504 km east of the outline: the west column's cells sit 5.0004 km
    from it and fail the cold room's 5 km gate; the next column (4.9004 km) passes. The
    merged rule rounded to 5.000 km before scoring and passed the gate there."""
    lake = shapely.LineString([(5050.4, -500), (5050.4, 1500)])
    f = _feats() | {"fishable_water_km": Feature(value=4.0504, unit="km")}
    g = surface.grid(SQUARE)
    west, next_ = g.xy[:, 0] == 50.0, g.xy[:, 0] == 150.0
    cf = surface.cell_features(g, _site(fishable=lake), f, _roads())
    assert np.allclose(cf["fishable_water_km"][west], 5.0004)
    _, (cold,) = surface.surfaces(
        _site(fishable=lake), f, crit, _groups(cat, crit), ["cold_room"], g=g, roads=_roads()
    )
    assert set(cold.criteria_score[west]) == {0.0}
    assert cold.criteria_score[next_].min() > 0.0


def test_the_cell_cap_holds_before_the_grid_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    """A synthetic outline of 62,500 small squares, one around each centre of a 25 km grid
    of 100 m cells: its area is 2,500 cells' worth, so the merged rule kept the 100 m cell,
    built a grid of 62,500 and kept all 62,500 cells. The cap now reads the grid over the
    bounds before building it."""
    c = np.arange(250) * 100.0 + 50.0
    xx, yy = (a.ravel() for a in np.meshgrid(c, c))
    lattice = shapely.MultiPolygon(list(shapely.box(xx - 10, yy - 10, xx + 10, yy + 10)))
    assert lattice.area / 100.0**2 == pytest.approx(2500.0)
    built: list[int] = []
    meshgrid = np.meshgrid

    def spy(*a: Any, **k: Any) -> Any:
        built.append(int(np.prod([len(v) for v in a])))
        return meshgrid(*a, **k)

    monkeypatch.setattr(surface.np, "meshgrid", spy)
    g = surface.grid(lattice)
    assert g.cell_m == 200.0
    assert built == [125 * 125] and max(built) <= surface.MAX_CELLS
    assert len(g.xy) <= surface.MAX_CELLS
