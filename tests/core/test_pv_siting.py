"""Tests of pv siting."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from shapely.affinity import translate
from shapely.geometry import LineString, box, mapping, shape

from gisele.core import pv_siting as pv
from gisele.core.pv_plot_costs import connection_cost, lv_check, plot_cost
from gisele.data import pv_siting as data
from gisele.data.pv_siting import catalogue_rows
from tests.fixtures.pv_siting import inputs


def test_clouds_and_negative_reflectance_never_count_as_dry() -> None:
    valid, wet = pv.wet_observations(
        np.array([2, 2, 2, -1, 0, 1]), np.array([1, 1, 1, 1, 0, 1]), np.array([4, 6, 9, 4, 4, 7])
    )
    assert valid.tolist() == [True, True, False, False, False, True]
    assert wet.tolist() == [True, True, False, False, False, False]
    known, excluded = pv.wet_classes(np.array([2, 2, 1]), np.array([2, 3, 3]))
    assert known.tolist() == [False, True, True]
    assert excluded.tolist() == [False, True, False]
    with pytest.raises(ValueError, match="integer counts"):
        pv.wet_classes(np.array([4]), np.array([3]))


def candidate(identifier: str, x: float, cost: float, *, missing: bool = False) -> dict:
    return {
        "candidate_id": identifier,
        "region": mapping(box(x, 0, x + 10, 10)),
        "cost": {"total_usd": cost},
        "evidence": {
            "wet_season_evidence_missing": missing,
            "minimum_hand_m": 7,
            "drainage_distance_m": 100,
        },
    }


def test_first_complete_triple_looks_past_a_cheapest_blocker() -> None:
    # A blocks B and C. Only B/C/D form a complete separated triple.
    rows = [
        candidate("A", 155, 1),
        candidate("B", 0, 2),
        candidate("C", 310, 3),
        candidate("D", 620, 4),
    ]
    assert [c["candidate_id"] for c in pv.choose(rows)] == ["B", "C", "D"]
    assert [c["candidate_id"] for c in pv.choose(rows, "A")] == ["A", "D"]
    assert pv.choose([]) == []
    with pytest.raises(ValueError, match="does not fit"):
        pv.choose(rows, "absent")


@pytest.mark.parametrize(
    ("hand", "distance", "missing", "fires"),
    [
        (5, 30.01, False, False),
        (4.99, 100, False, True),
        (5, 30, False, True),
        (7, 100, True, True),
    ],
)
def test_waterlogging_check_and_cost_of_next_separated_plot(hand, distance, missing, fires) -> None:
    first = candidate("first", 0, 28609.08, missing=missing)
    first["evidence"].update(minimum_hand_m=hand, drainage_distance_m=distance)
    rows = [first, candidate("too_close", 20, 29000), candidate("next", 400, 37367.62)]
    check = pv.field_check(first, rows)
    assert bool(check) == fires
    if check:
        assert check["alternative"] == "next"
        assert check["effect_usd"] == pytest.approx(8758.54)
        assert pv.field_check(first, [first])["effect_usd"] is None


def test_lv_line_is_sized_by_its_current_on_block7s_rule() -> None:
    """pv-siting/6: Block 7's conductor rule, the head breaker above the current x 1.09, the
    smallest conductor rated for the breaker / 0.91, the next size up until within the thermal limit
    and Block 7's LV drop limit, MV past the largest; every value Block 7's own."""
    from gisele.core.block7.catalogue import BREAKERS
    from gisele.core.block7.engine import DesignParams
    from gisele.core.block7.network import PARAMS as B7

    rows = catalogue_rows()
    dp = DesignParams()
    assert (dp.breaker_margin, dp.conductor_margin) == (1.09, 0.91)
    # 42.76 kW: 68.6 A, x 1.09 is 74.8 A, so the 100 A breaker and 109.9 A of rating, which
    # ABC 4x35 carries, but at 449 m its drop is 11.0%; 4x50 gives 8.3% and 4x70 5.9%
    a = lv_check(42.76, 449.01, rows)
    assert a["current_a"] == pytest.approx(68.58, abs=0.01)
    assert a["breaker_a"] == 100 and 100 in BREAKERS
    assert a["sizing_current_a"] == pytest.approx(100 / 0.91)
    assert [t["conductor"] for t in a["sizes_tried"]] == ["ABC 4x35", "ABC 4x50", "ABC 4x70"]
    assert a["passes"] and a["conductor"] == "ABC 4x70" and a["voltage_drop_pct"] <= 6
    limit = 1 - max(B7["v_min_pu"].value, 1 - B7["lv_voltage_tolerance"].value)
    assert a["drop_limit_pct"] == pytest.approx(100 * limit) == pytest.approx(6)
    assert (a["power_factor"], a["line_voltage_v"]) == (B7["power_factor"].value, 400)
    # the LV reach is the largest conductor's: ABC 4x95 at 6%
    assert a["maximum_lv_distance_m"] == pytest.approx(609.36, abs=0.01)
    boundary = a["maximum_lv_distance_m"]
    assert lv_check(42.76, boundary, rows)["conductor"] == "ABC 4x95"
    assert not lv_check(42.76, boundary + 0.01, rows)["passes"]
    # the breaker step is Block 7's: 35 kW is 56.1 A, within ABC 4x16's 75 A at 80%, but its
    # 100 A breaker needs 109.9 A of conductor, so ABC 4x35
    assert lv_check(35, 10, rows)["conductor"] == "ABC 4x35"
    # a 2.6 kW plant takes the smallest cable (60 A breaker), not the 276 A one
    small = lv_check(2.564, 184.48, rows)
    assert small["conductor"] == "ABC 4x16" and small["passes"] and small["breaker_a"] == 60
    # past the largest conductor's rating: MV, whatever the length
    b = lv_check(150, 449.01, rows)
    assert not b["thermal_pass"] and not b["passes"] and b["sizes_tried"] == []
    # past the largest breaker
    huge = lv_check(500, 1, rows)
    assert huge["breaker_a"] is None and not huge["thermal_pass"] and not huge["passes"]
    assert connection_cost(1000, rows, load_kw=42.76)["transformer_count"] == 2
    # an underground design sizes the NAYY family and prices a trench
    ug = connection_cost(100, rows, load_kw=2.564, mode="underground")
    assert ug["conductor"] == "NAYY 4x50 SE" and set(ug["quantities"]) == {
        "lv_ug_nayy_4x50",
        "trenching",
    }
    with pytest.raises(ValueError, match="Positive power"):
        lv_check(float("nan"), 1, rows)


def test_the_cable_and_the_transformers_carry_the_villages_peak() -> None:
    """Block 7's breaker and cable steps, 80% loading and 6% drop on that current; the MV ends
    stay on the same peak."""
    rows = catalogue_rows()
    near = connection_cost(29.9, rows, load_kw=48.344)
    assert near["voltage"] == "LV 0.4 kV" and near["conductor"] == "ABC 4x35"
    assert near["lv_check"]["breaker_a"] == 100 and near["lv_check"]["load_kw"] == 48.344
    # at 439.6 m the drop takes ABC 4x95, still LV (its 6% reach at the peak is 539 m)
    far = connection_cost(439.6, rows, load_kw=48.344)
    assert far["voltage"] == "LV 0.4 kV" and far["conductor"] == "ABC 4x95"
    assert far["lv_check"]["maximum_lv_distance_m"] == pytest.approx(539.0, abs=0.1)
    # past the reach: MV, its transformers for the same peak
    mv = connection_cost(1000, rows, load_kw=48.344)
    assert mv["voltage"].startswith("MV") and mv["transformers"]["load_kva"] == pytest.approx(
        48.344 / 0.9
    )
    with pytest.raises(TypeError):
        connection_cost(29.9, rows, load_kw=48.344, export_kw=114.294)  # type: ignore[call-arg]


def test_site_works_exclude_the_ranking_connection_and_keep_exact_catalogue_rates() -> None:
    rows = catalogue_rows()
    cost = plot_cost(
        line_m=100,
        access_m=10,
        fence_m=50,
        area_m2=500,
        crop_m2=100,
        mean_slope_degrees=2,
        minimum_hand_m=3.73,
        crowns=0,
        canopy_m2=0,
        rows=rows,
        load_kw=42.76,
    )
    lines = cost["breakdown_usd"]
    # ABC 4x35 with its installation labour, and a wood pole with hardware every 45 m, as
    # Block 7 prices a metre of overhead LV route
    assert cost["connection"]["conductor"] == "ABC 4x35"
    assert lines["connection_line"] == pytest.approx(
        100 * 2.9146 * 1.171472 + 100 * (91.2145 + 40.0) / 45
    )
    assert lines["access_track"] == 190.88
    assert cost["total_usd"] == sum(lines.values())
    assert set(cost["site_works_usd"]) == set(lines) - {"connection_line", "transformers"}
    assert "ranking_only" in cost["connection_use"]


def test_cache_changes_for_capacity_scene_seed_source_and_actual_terrain() -> None:
    request, terrain = inputs()
    rows = catalogue_rows()
    before = data.cache_key(request, terrain, rows)
    source = request.sources[0].model_copy(update={"scenes": ("2025-01-16",)})
    assert (
        data.cache_key(request.model_copy(update={"sources": (source,)}), terrain, rows) != before
    )
    assert (
        data.cache_key(request.model_copy(update={"seed": request.seed + 1}), terrain, rows)
        != before
    )
    caps = {
        **request.capacities,
        "investor": pv.Capacity(pv_kwp=44, battery_usable_kwh=100, peak_kw=15),
    }
    changed = request.model_copy(update={"capacities": caps})
    assert changed.design()[0] == "investor"
    assert data.cache_key(changed, terrain, rows) != before
    terrain.rasters["canopy"].data[0, 0] += 1
    assert data.cache_key(request, terrain, rows) != before


def test_cache_preserves_road_order_and_direction_used_by_search() -> None:
    request, terrain = inputs()
    rows = catalogue_rows()
    road = terrain.roads[0]
    other = translate(road, xoff=0.001)
    terrain = replace(terrain, roads=(road, other))
    before = data.cache_key(request, terrain, rows)
    reordered = replace(terrain, roads=(other, road))
    reversed_line = LineString(list(road.coords)[::-1])
    reversed_direction = replace(terrain, roads=(reversed_line, other))
    assert data.cache_key(request, reordered, rows) != before
    assert data.cache_key(request, reversed_direction, rows) != before


def test_native_cell_touch_and_coverage_remain_conservative() -> None:
    request, terrain = inputs()
    window = terrain.rasters["hand"]
    a, _, c, _, e, f = window.transform
    fence = box(c + 40 * a, f + 60 * e, c + 50 * a, f + 50 * e)
    window.data[50, 50] = 1.9
    assert data.touched(window, fence, window.crs).min() == 1.9
    assert np.isnan(data.touched(window, box(c - 10, f - 10, c + 10, f), window.crs)).all()
    bad = replace(terrain, rasters={k: v for k, v in terrain.rasters.items() if k != "hand"})
    with pytest.raises(ValueError, match="Missing siting rasters: hand"):
        data.prepare(request, bad)


def test_real_fitter_keeps_missing_wet_evidence_and_physical_layout() -> None:
    request, terrain = inputs()
    prepared = data.prepare(request, terrain)
    regions = pv.regions(prepared)
    assert regions
    identifier, region = max(regions, key=lambda item: item[1].area)
    _, capacity = request.design()
    result = data.fit_candidate(identifier, region, prepared, terrain, capacity, catalogue_rows())
    assert result["status"] == "fits"
    assert result["fitted_kwp"] >= capacity.pv_kwp
    assert result["flags"] == ["wet-season evidence missing"]
    assert result["cost"]["breakdown_usd"]["seasonal_water_allowance"] == 0
    roles = {f["properties"]["role"] for f in result["layout"]["features"]}
    assert {"enclosure", "pv_table", "power_house", "access_track", "dc_trench"} <= roles
    assert result["fence_area_m2"] > 0 and result["dc_trench_m"] > 0
    assert pv.field_check(result, [result])["effect_usd"] is None
    # A real rerun uses the larger lens and reserves its equipment, rather than 8 m2/kWp.
    larger = pv.Capacity(pv_kwp=44, battery_usable_kwh=88, peak_kw=20)
    refit = data.fit_candidate(identifier, region, prepared, terrain, larger, catalogue_rows())
    assert refit["status"] == "fits"
    assert refit["fitted_kwp"] >= 44
    assert refit["fence_area_m2"] > result["fence_area_m2"]
    assert shape(refit["region"]).equals(shape(result["region"]))


def test_three_invented_plots_cost_what_is_pinned() -> None:
    import json
    from pathlib import Path

    fixture = json.loads((Path(__file__).parents[1] / "fixtures/pv_siting_costs.json").read_text())
    results = []
    rows = catalogue_rows()
    for case in fixture["cases"]:
        cost = plot_cost(**case["inputs"], rows=rows)
        assert cost["breakdown_usd"] == pytest.approx(case["breakdown_usd"])
        assert cost["total_usd"] == pytest.approx(sum(cost["breakdown_usd"].values()))
        line = connection_cost(case["inputs"]["line_m"], rows, load_kw=case["inputs"]["load_kw"])
        assert cost["breakdown_usd"]["connection_line"] == line["line_usd"]
        ends = cost["connection"].get("transformers")
        if line["voltage"].startswith("MV"):
            # 40 kW is 44.4 kVA at PF 0.9, which needs 55.6 kVA of rating at the 80% limit
            assert (ends["step_up_kva"], ends["step_down_kva"]) == (100, 100)
            assert cost["breakdown_usd"]["transformers"] == 100 * 100 + (100 * 80 + 2500)
        else:
            assert line["conductor"] == "ABC 4x70"
            assert cost["breakdown_usd"]["transformers"] == 0 and ends is None
        results.append((case["candidate_id"], cost["total_usd"]))
    # the longer the line, the dearer the plot
    assert [key for key, _ in sorted(results, key=lambda r: r[1])] == ["A", "B", "C"]


@pytest.mark.parametrize(
    ("load_kw", "up", "down"),
    [
        (5.0, 50, 10),
        (14.0, 50, 25),
        (28.8, 50, 50),
        (42.76, 100, 100),
        (48.344, 100, 100),
        (120.0, 250, 200),
    ],
)
def test_transformer_ends_follow_block7(load_kw: float, up: int, down: int) -> None:
    from gisele.core.block7.catalogue import STEP_UP_3PH_KVA, TX_3PH_KVA, smallest_rating
    from gisele.core.block7.network import PARAMS as B7
    from gisele.core.block7.pricing import transformer_cost

    rows = catalogue_rows()
    got = connection_cost(20000, rows, load_kw=load_kw)
    assert got["voltage"].startswith("MV")
    ends = got["transformers"]
    kva = load_kw / B7["power_factor"].value
    limit = B7["transformer_loading_limit"].value
    assert (ends["step_up_kva"], ends["step_down_kva"]) == (up, down)
    assert up == smallest_rating(kva, STEP_UP_3PH_KVA, limit)
    assert down == smallest_rating(kva, TX_3PH_KVA, limit)
    costs = {k: r["rate"] for k, r in rows.items()}
    assert got["transformers_usd"] == up * costs["step_up_transformer"] + transformer_cost(
        down, costs
    )


def test_selection_keeps_the_lowest_cost_first_plot_not_the_lowest_sum() -> None:
    rows = [
        candidate("A", 0, 1),
        candidate("D", -155, 2),
        candidate("E", 155, 3),
        candidate("F", 465, 4),
        candidate("C", 1000, 100),
    ]
    chosen = pv.choose(rows)
    assert [c["candidate_id"] for c in chosen] == ["A", "F", "C"]
    assert sum(c["cost"]["total_usd"] for c in chosen) == 105
    assert [c["candidate_id"] for c in pv.choose(rows[1:])] == ["D", "E", "F"]
    assert sum(c["cost"]["total_usd"] for c in pv.choose(rows[1:])) == 9


def _screen(region, track, extra_blocked=None):
    """The screen on one region whose only free space is a track's polygon and itself."""
    from shapely.ops import unary_union

    universe = box(-700, -700, 700, 700)
    blocked = universe.difference(unary_union([track, region]))
    if extra_blocked is not None:
        blocked = unary_union([blocked, extra_blocked])
    road = LineString([(-300, 0), (300, 0)])
    corridors = pv.access_corridors(universe, blocked, [road])
    return pv.reachable([("R", region)], corridors)[0]


@pytest.mark.parametrize("seed", range(40))
def test_access_screen_keeps_every_region_a_full_width_track_reaches(seed: int) -> None:
    """Necessary only: whatever bends a fitted 3 m track takes from the plot's door to the
    road, and with a pixel corner overlapping it by the port's 0.001 m2 tolerance, the
    region it serves is kept."""
    from shapely.affinity import rotate

    rng = np.random.default_rng(seed)
    # The fitter's track: door, a stage 1.52 m out, bends to an anchor, then a straight
    # connector of at least the 10 m road setback to a point on the road (y = 0).
    anchor = (float(rng.uniform(-50, 50)), float(rng.uniform(10, 40)))
    path = [anchor]
    for _ in range(int(rng.integers(0, 4))):
        x, y = path[-1]
        path.append((x + float(rng.uniform(-30, 30)), y + float(rng.uniform(1, 30))))
    stage = path[-1]
    angle = float(rng.uniform(0.2, np.pi - 0.2))
    door = (stage[0] + 1.52 * np.cos(angle), stage[1] + 1.52 * np.sin(angle))
    line = LineString([door, *reversed(path), (anchor[0], 0.0)])
    track = line.buffer(1.5, cap_style="flat", join_style="mitre")
    region = box(door[0] - 20, door[1], door[0] + 20, door[1] + 30)
    # A 1 m pixel turned 45 degrees, its corner 3.1 cm into the connector's side 3 m above
    # the road: 0.00096 m2 inside the track, which the port's check accepts.
    pixel = translate(rotate(box(0, 0, 1, 1), -45, origin=(0, 0)), anchor[0] + 1.5 - 0.031, 3)
    assert 0.0009 < pixel.intersection(track).area <= 0.001
    assert _screen(region, track, pixel)


def test_access_screen_removes_gaps_narrower_than_a_track() -> None:
    region = box(-20, 40, 20, 70)

    def corridor(width: float):
        return box(-width / 2, 0, width / 2, 40)

    assert _screen(region, corridor(3.0))
    # The slack keeps a gap down to 2 x (1.5 - 0.05) = 2.9 m; narrower ones cannot fit.
    assert _screen(region, corridor(2.92))
    assert not _screen(region, corridor(2.88))
    assert not _screen(region, corridor(2.0))
    # Free space that reaches the road but not the region, or the region but no road.
    assert not _screen(region, box(-1.5, 0, 1.5, 30))
    assert not pv.reachable([("R", region)], [])[0]
    universe = box(-700, -700, 700, 700)
    assert pv.access_corridors(universe, universe.difference(region), []) == []


def test_access_screen_lets_a_track_leave_the_search_window() -> None:
    """The port's blocked mask covers only its window: a track may leave through its edge
    to a road beyond it, so the free space is not clipped to the search area."""
    area = box(0, 0, 100, 100)
    window_blocked = area.difference(box(40, 60, 60, 100))  # a gap at the window's top edge
    region = box(40, 60, 60, 90)
    road = LineString([(-200, 150), (300, 150)])
    corridors = pv.access_corridors(area, window_blocked, [road])
    assert pv.reachable([("R", region)], corridors) == [True]


def test_each_road_or_path_crossing_is_a_field_check_and_a_span_is_not_yet_sourced() -> None:
    from shapely.geometry import box, mapping

    from gisele.core.pv_siting import crossing_checks

    def plot(pid: str, x: float, usd: float, connection: dict) -> dict:
        return {
            "candidate_id": pid,
            "region": mapping(box(x, 0, x + 50, 50)),
            "cost": {"total_usd": usd, "connection": connection},
        }

    routed = {
        "route": "lv_routed",
        "water": {"crosses": True, "straight_over_water_m": 160.5},
        "crossings": [
            {"over_water_m": 85.3, "at": [36.1, -16.2]},
            {"over_water_m": 12.0, "at": [36.2, -16.3]},
        ],
    }
    dry = plot("Pdry", 1000, 5000.0, {"route": "straight", "water": {"crosses": False}})
    checks = crossing_checks(plot("Pwet", 0, 4000.0, routed), [dry])
    assert [c["id"] for c in checks] == ["pv_connection_crossing_1", "pv_connection_crossing_2"]
    assert all(
        "a bridge, a ford or a culvert, and whether a line can follow it" in c["question"]
        for c in checks
    )
    assert [c["metres_over_water"] for c in checks] == [85.3, 12.0]
    assert checks[0]["alternative"] == "Pdry" and checks[0]["effect_usd"] == 1000.0
    span = {
        "route": "mv_long_span",
        "water": {"crosses": True, "straight_over_water_m": 161.0},
        "crossing_usd": 1492.48,
        "crossing_status": "placeholder, not yet sourced",
        "wide_crossings_m": [161.0],
    }
    (one,) = crossing_checks(plot("Pspan", 0, 4000.0, span), [dry])
    assert one["id"] == "pv_connection_crossing" and one["crossing_status"].endswith(
        "not yet sourced"
    )
    assert crossing_checks(dry, []) == []
