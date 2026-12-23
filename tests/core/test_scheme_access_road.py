"""It is drawn only: the bill's access stays the user's, and no number moves."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core.block5 import hydro_reaches as hr
from gisele.core.block5 import siting
from gisele.core.geometry import WGS84, project
from tests.core.test_hydro_reaches import GOOD, LAT0, LON0, OUTLINE, UTM, _p, _reaches, _step_dem

CAP = 5000.0
M_PER_DEG_LAT = 110_574.0
# roads read everywhere these tests look: the coverage tests below draw their own box
EVERYWHERE = shapely.box(-1e8, -1e8, 1e8, 1e8)


def _roads(*lines: shapely.LineString) -> np.ndarray:
    return np.asarray(project(list(lines), WGS84, UTM), dtype=object)


def _east_west(lat: float) -> shapely.LineString:
    return shapely.LineString([(LON0 - 0.05, lat), (LON0 + 0.05, lat)])


def test_the_nearest_road_is_its_closest_point_in_a_straight_line() -> None:
    house = {"lon": LON0, "lat": LAT0, "z": 100.0}
    near, far = _east_west(LAT0 + 300.0 / M_PER_DEG_LAT), _east_west(LAT0 - 900.0 / M_PER_DEG_LAT)
    road, note = hr.nearest_road(house, _roads(far, near), UTM, CAP, EVERYWHERE)
    assert note is None and road is not None
    assert road["distance_m"] == pytest.approx(300.0, abs=3.0)
    # the point is on the near road, due north of the powerhouse
    assert road["lon"] == pytest.approx(LON0, abs=1e-5)
    assert road["lat"] == pytest.approx(LAT0 + 300.0 / M_PER_DEG_LAT, abs=1e-5)
    # its distance is the straight line between the two points drawn
    a = project(shapely.Point(house["lon"], house["lat"]), WGS84, UTM)
    b = project(shapely.Point(road["lon"], road["lat"]), WGS84, UTM)
    assert a.distance(b) == pytest.approx(road["distance_m"], abs=0.5)


def test_no_road_within_the_search_or_no_location_draws_none_and_says_why() -> None:
    house = {"lon": LON0, "lat": LAT0, "z": 100.0}
    beyond = _east_west(LAT0 + 6000.0 / M_PER_DEG_LAT)
    road, note = hr.nearest_road(house, _roads(beyond), UTM, CAP, EVERYWHERE)
    assert road is None and note == "no mapped road within 5 km of the powerhouse"
    road, note = hr.nearest_road(house, np.empty(0, dtype=object), UTM, CAP, EVERYWHERE)
    assert road is None and note == "no mapped road within 5 km of the powerhouse"
    road, note = hr.nearest_road({"lon": None, "lat": None}, _roads(beyond), UTM, CAP, EVERYWHERE)
    assert road is None and note == "the powerhouse has no location, so no access road is drawn"
    road, note = hr.nearest_road(None, _roads(beyond), UTM, CAP, EVERYWHERE)
    assert road is None and note is not None


def test_each_scheme_gets_its_road_and_nothing_else_moves() -> None:
    p = _p(hydro_reach=1, hydro_head_m=36.3, hydro_natural_flow_m3s=2.2, hydro_efficiency=0.8)
    reading, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, p)
    (before,) = reading.schemes
    assert before.access_road is None and before.access_road_note is None
    house = before.powerhouse
    assert house is not None and house["lat"] is not None
    road_line = _east_west(float(house["lat"]) + 450.0 / M_PER_DEG_LAT)
    drawn = hr.with_access_roads(reading, _roads(road_line), UTM, CAP, EVERYWHERE)
    (after,) = drawn.schemes
    assert after.access_road is not None and after.access_road_note is None
    assert after.access_road["distance_m"] == pytest.approx(450.0, abs=5.0)
    # every other field of the scheme, and the reaches, are as they were
    keep = after.model_dump(exclude={"access_road", "access_road_note"})
    assert keep == before.model_dump(exclude={"access_road", "access_road_note"})
    assert drawn.reaches == reading.reaches
    # a reading with no scheme is handed back as it is
    none, _ = hr.read_reaches(_reaches(GOOD), _step_dem(), OUTLINE, UTM, _p())
    assert (
        not none.schemes
        and hr.with_access_roads(none, _roads(road_line), UTM, CAP, EVERYWHERE) is none
    )


def test_a_run_with_a_scheme_prints_e8s_version_and_every_other_its_own() -> None:
    assert siting.CODE_VERSION == "block5/33"
    assert siting.SOURCES_OUTPUT_VERSION == "block5/25"
    assert siting.UNSELECTED_OUTPUT_VERSION == "block5/25"


def test_a_powerhouse_beyond_the_roads_read_says_coverage_is_incomplete() -> None:
    """The fetch missed the road, and the panel said "no mapped road within 5 km", as if none were
    there."""
    house_m = project(shapely.Point(LON0, LAT0), WGS84, UTM)
    # the outline's edge 4.5 km south of the powerhouse, the box read to 5.5 km past it
    edge = house_m.y - 4500.0
    box = shapely.box(house_m.x - 20_000.0, edge - 20_000.0, house_m.x + 20_000.0, edge + 5500.0)
    house = {"lon": LON0, "lat": LAT0, "z": 100.0}
    # the road 1.1 km north of the powerhouse lies outside the box, so it was never read
    road, note = hr.nearest_road(house, np.empty(0, dtype=object), UTM, CAP, box)
    assert road is None and note == hr.COVERAGE_INCOMPLETE
    assert note != "no mapped road within 5 km of the powerhouse"
    # a road found 2 km away, with the box ending 1 km away: a nearer one may lie beyond it
    found = shapely.LineString(
        [(house_m.x - 5000.0, house_m.y - 2000.0), (house_m.x + 5000.0, house_m.y - 2000.0)]
    )
    road, note = hr.nearest_road(house, np.asarray([found], dtype=object), UTM, CAP, box)
    assert road is None and note == hr.COVERAGE_INCOMPLETE
    # read far enough around it, the same road is drawn
    wide = house_m.buffer(10_000.0)
    road, note = hr.nearest_road(house, np.asarray([found], dtype=object), UTM, CAP, wide)
    assert (
        note is None and road is not None and road["distance_m"] == pytest.approx(2000.0, abs=1.0)
    )
    # covered all round and no road within the search: the sentence it printed before
    road, note = hr.nearest_road(house, np.empty(0, dtype=object), UTM, CAP, wide)
    assert road is None and note == "no mapped road within 5 km of the powerhouse"
    # the area read not known: incomplete, never "no road"
    road, note = hr.nearest_road(house, np.asarray([found], dtype=object), UTM, CAP, None)
    assert road is None and note == hr.COVERAGE_INCOMPLETE


def test_siting_hands_the_area_the_roads_were_read_in() -> None:
    from gisele.core.types import FeatureSet

    inp = siting.SitingInputs.__new__(siting.SitingInputs)
    object.__setattr__(inp, "roads_access", FeatureSet.empty())
    object.__setattr__(inp, "roads_access_bounds", (LON0 - 0.1, LAT0 - 0.1, LON0 + 0.1, LAT0 + 0.1))
    area = siting.access_coverage(inp, UTM)
    assert area is not None
    here = project(shapely.Point(LON0, LAT0), WGS84, UTM)
    # 0.1 degree of latitude is about 11 km: the box holds a 10 km circle round its centre
    assert shapely.contains(area, here.buffer(10_000.0))
    object.__setattr__(inp, "roads_access_bounds", None)
    assert siting.access_coverage(inp, UTM) is None
