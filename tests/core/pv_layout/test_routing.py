import pytest
from shapely.geometry import Point, Polygon, box

from gisele.core.pv_layout import SearchLimitError
from gisele.core.pv_layout.infrastructure import shortest_path


def test_visibility_path_detours_around_hole_with_full_width_clearance():
    site = box(0, 0, 40, 30)
    obstacle = box(15, 5, 25, 25)
    half_width = 1.5
    core = site.buffer(-half_width, join_style="mitre").difference(
        obstacle.buffer(half_width, join_style="mitre")
    )
    path = shortest_path(core, Point(5, 15), Point(35, 15), max_vertices=100)
    assert path is not None
    assert path.length > 30
    track = path.buffer(half_width, cap_style="flat", join_style="mitre")
    assert track.intersection(obstacle).area < 1e-6
    assert site.buffer(1e-6).covers(track)
    assert len(path.coords) >= 4


def test_visibility_path_stays_inside_concave_site():
    domain = Polygon([(0, 0), (30, 0), (30, 8), (8, 8), (8, 30), (0, 30)])
    path = shortest_path(domain, Point(25, 4), Point(4, 25), 100)
    assert path is not None
    assert domain.buffer(1e-6).covers(path)
    assert path.length > Point(25, 4).distance(Point(4, 25))


def test_disconnected_domain_has_no_path():
    domain = box(0, 0, 10, 10).union(box(20, 0, 30, 10))
    assert shortest_path(domain, Point(5, 5), Point(25, 5), 100) is None


def test_narrow_neck_loses_access_when_vehicle_width_is_applied():
    site = box(0, 0, 10, 10).union(box(10, 4.5, 20, 5.5)).union(box(20, 0, 30, 10))
    core = site.buffer(-1, join_style="mitre")
    assert shortest_path(core, Point(5, 5), Point(25, 5), 100) is None


def test_visibility_limit_is_not_reported_as_physical_infeasibility():
    domain = box(0, 0, 30, 30).difference(box(10, 5, 20, 25))
    with pytest.raises(SearchLimitError, match="max_visibility_vertices"):
        shortest_path(domain, Point(5, 15), Point(25, 15), 3)
