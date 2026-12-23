"""Already served in three evidence tiers."""

from __future__ import annotations

import numpy as np
import shapely

from gisele.core.block1 import served as srv
from gisele.core.types import AOI, FeatureSet, Tag

LON0, LAT0 = 34.73, -23.06
M = 1 / 111_000  # about a metre in degrees here (latitude)


def _aoi() -> AOI:
    box = shapely.box(LON0 - 0.005, LAT0 - 0.005, LON0 + 0.005, LAT0 + 0.005)
    return AOI(
        geometry=shapely.geometry.mapping(box),
        buffer_m=200.0,
        crs="EPSG:32736",
        iso3="MOZ",
        hash="h",
    )


def _buildings(xs_m: list[float], light: list[float]) -> FeatureSet:
    """Small footprints on a west-east row through the centre, at x metres east."""
    geoms = [
        shapely.box(LON0 + x * M - 4 * M, LAT0 - 4 * M, LON0 + x * M + 4 * M, LAT0 + 4 * M)
        for x in xs_m
    ]
    return FeatureSet(
        geometry=np.array(geoms, dtype=object),
        columns={
            "id": np.array([f"b{i}" for i in range(len(xs_m))], dtype=object),
            "hrea_lightscore": np.array(light, dtype=float),
        },
    )


def _vclass(kv: float | None, line_class: str | None) -> str:
    """The grid layer's voltage class (`gisele.data.mirror.grid.voltage_class`)."""
    from gisele.data.mirror.grid import voltage_class

    return voltage_class(kv, line_class)[0]


def _grid(
    lines: list[tuple[str, float]], kinds: list[tuple[str | None, float | None]] | None = None
) -> FeatureSet:
    """North-south lines at x metres east of the centre, each from a source, with the grid
    layer's columns: an OSM line is an untagged minor line unless `kinds` gives its class and
    voltage (kV); a gridfinder line is MV."""
    geoms = [
        shapely.LineString([(LON0 + x * M, LAT0 - 0.02), (LON0 + x * M, LAT0 + 0.02)])
        for _, x in lines
    ]
    kinds = kinds or [("minor_line", None)] * len(lines)
    vclass = [
        "MV" if s == "gridfinder" else _vclass(kv, c)
        for (s, _), (c, kv) in zip(lines, kinds, strict=True)
    ]
    return FeatureSet(
        geometry=np.array(geoms, dtype=object),
        columns={
            "source": np.array([s for s, _ in lines], dtype=object),
            "feature": np.array(["line"] * len(lines), dtype=object),
            "line_class": np.array([c for c, _ in kinds], dtype=object),
            "voltage_kv": np.array([np.nan if kv is None else kv for _, kv in kinds]),
            "voltage_class": np.array(vclass, dtype=object),
        },
    )


def test_osm_line_serves_lit_buildings_within_the_drop_distance() -> None:
    b = _buildings([0, 60, 150, 20], [0.9, 0.9, 0.9, 0.1])
    ev = srv.served_evidence(b, _grid([("osm", 0.0)]), _aoi())
    # lit and within 100 m of the line: b0 (on it), b1 (60 m); b2 is 150 m away; b3 is dark
    assert ev.served.tolist() == [True, True, False, False]
    assert ev.evident.tolist() == [True, True, False, False]
    assert ev.tier.tolist() == [srv.TIER_OSM, srv.TIER_OSM, None, None]
    assert ev.site[srv.TIER_OSM] is True
    assert ev.tag == Tag.PROXY  # a public dataset: proxy, whatever the tier


def test_a_gridfinder_line_alone_is_evidence_and_serves_no_building() -> None:
    """A gridfinder line is a model, so it flags the buildings as evidence and never marks one
    served."""
    b = _buildings([0, 40], [0.8, 0.7])
    ev = srv.served_evidence(b, _grid([("gridfinder", 30.0)]), _aoi())
    assert ev.evident.all()
    assert not ev.served.any()
    assert set(ev.tier.tolist()) == {srv.TIER_GRIDFINDER}
    assert ev.site[srv.TIER_OSM] is False
    assert ev.site[srv.TIER_GRIDFINDER] is True
    assert ev.tag == Tag.PROXY


def test_each_building_keeps_its_strongest_tier_and_the_count_the_weakest() -> None:
    # an OSM line at 0 m and a gridfinder line at 400 m east
    b = _buildings([10, 390], [0.9, 0.9])
    ev = srv.served_evidence(b, _grid([("osm", 0.0), ("gridfinder", 400.0)]), _aoi())
    assert ev.tier.tolist() == [srv.TIER_OSM, srv.TIER_GRIDFINDER]
    assert ev.counts[srv.TIER_OSM] == 1
    assert ev.counts[srv.TIER_GRIDFINDER] == 1
    assert ev.tag == Tag.PROXY  # the weakest tier used
    assert srv.tag_of_tiers(ev.tier[ev.served]) == Tag.PROXY
    assert srv.tag_of_tiers(np.array([srv.TIER_OSM], dtype=object)) == Tag.PROXY


def test_a_mini_grid_record_flags_the_site_and_excludes_no_building() -> None:
    """A DRE Atlas record flags the site; the lit buildings carry it as evidence, and none is served
    by it alone."""
    b = _buildings([0, 300], [0.9, 0.2])
    ev = srv.served_evidence(b, _grid([]), _aoi(), dre_inside=True)
    assert ev.evident.tolist() == [True, False]
    assert not ev.served.any()
    assert ev.site[srv.TIER_DRE] is True
    assert ev.tier.tolist() == [srv.TIER_DRE, None]
    assert ev.tag == Tag.PROXY
    none = srv.served_evidence(b, _grid([]), _aoi())
    assert not none.served.any()
    assert none.site[srv.TIER_DRE] is None  # not computed without the Atlas mirror


def test_osm_evidence_also_comes_from_the_site_infrastructure_read() -> None:
    """Without a grid-lines extract (live path), Overture's power lines still count."""
    b = _buildings([0], [0.9])
    infra = FeatureSet(
        geometry=np.array(
            [shapely.LineString([(LON0 + 20 * M, LAT0 - 0.01), (LON0 + 20 * M, LAT0 + 0.01)])],
            dtype=object,
        ),
        columns={
            "subtype": np.array(["power"], dtype=object),
            "class": np.array(["minor_line"], dtype=object),
        },
    )
    ev = srv.served_evidence(b, FeatureSet.empty(), _aoi(), infrastructure=infra)
    assert ev.tier.tolist() == [srv.TIER_OSM]


def test_the_switch_leaves_nobody_out_by_default() -> None:
    """'Treat the whole community as unelectrified', on by default, excludes no building; off, a lit
    building with a mapped line within the drop distance is served, and its homestead with it."""
    from gisele.core.block2 import served_rule as sr

    assert sr.PARAMS["whole_community_unelectrified"].value == sr.ON
    assert sr.switch("on") == (True, None) and sr.switch(False) == (False, None)
    assert sr.switch("off")[0] is False and sr.switch("maybe")[0] is True
    assert "unknown value" in str(sr.switch("maybe")[1])
    b = _buildings([0, 60, 150, 20], [0.9, 0.9, 0.9, 0.1])
    ev = srv.served_evidence(b, _grid([("osm", 0.0)]), _aoi())
    homes = np.array(["h1", "h2", "h1", ""], dtype=object)
    on = sr.excluded(ev.served, homes, True)
    assert not on.served.any() and on.buildings == 2 and on.homesteads == 2
    off = sr.excluded(ev.served, homes, False)
    # b0 and b1 are served; b2, 150 m away and lit, is b0's homestead's and goes with it
    assert off.served.tolist() == [True, True, True, False]
    assert sr.excluded(ev.served, None, False).served.tolist() == [True, True, False, False]


def test_a_transmission_line_is_context_not_evidence() -> None:
    """A service drop cannot hang from a transmission line, so a 220 kV line across the lit
    buildings gives no tier and serves none; it is reported as context. So is a 66 kV line,
    sub-transmission. A tagged 33 kV line at the ceiling, a 22 kV line and an untagged minor line or
    cable still count."""
    b = _buildings([0, 60], [0.9, 0.9])
    hv = srv.served_evidence(b, _grid([("osm", 0.0)], [("power_line", 220.0)]), _aoi())
    assert hv.tier.tolist() == [None, None]
    assert not hv.served.any() and not hv.evident.any()
    assert hv.site[srv.TIER_OSM] is False and hv.site_tier is None
    assert hv.other_line_near is True and hv.other_line_lit == 2
    # an untagged power line is of unknown class: context too
    unknown = srv.served_evidence(b, _grid([("osm", 0.0)], [("power_line", None)]), _aoi())
    assert not unknown.served.any() and unknown.other_line_near is True
    sub = srv.served_evidence(b, _grid([("osm", 0.0)], [("power_line", 66.0)]), _aoi())
    assert not sub.served.any() and sub.other_line_near is True
    for kind in (("power_line", 33.0), ("minor_line", None), ("cable", None), ("x", 22.0)):
        ev = srv.served_evidence(b, _grid([("osm", 0.0)], [kind]), _aoi())
        assert ev.served.all() and ev.site[srv.TIER_OSM] is True, kind
        assert ev.other_line_near is False, kind
    # the ceiling is block 1's edit: at 30 kV the 33 kV line becomes context
    low = srv.served_evidence(
        b, _grid([("osm", 0.0)], [("power_line", 33.0)]), _aoi(), mv_max_kv=30.0
    )
    assert not low.served.any() and low.other_line_near is True


def test_the_site_read_lines_are_split_by_their_voltage_tag() -> None:
    """Overture's power lines, by their OSM voltage tag."""
    b = _buildings([0], [0.9])

    def infra(cls: str, voltage: str | None) -> FeatureSet:
        return FeatureSet(
            geometry=np.array(
                [shapely.LineString([(LON0 + 20 * M, LAT0 - 0.01), (LON0 + 20 * M, LAT0 + 0.01)])],
                dtype=object,
            ),
            columns={
                "subtype": np.array(["power"], dtype=object),
                "class": np.array([cls], dtype=object),
                "tag_voltage": np.array([voltage], dtype=object),
            },
        )

    for cls, voltage, counts in (
        ("power_line", "220000", False),
        ("power_line", "110 kV", False),
        ("power_line", None, False),
        ("power_line", "33000;11000", True),
        ("minor_line", None, True),
        ("minor_line", "400000", False),
    ):
        ev = srv.served_evidence(b, FeatureSet.empty(), _aoi(), infrastructure=infra(cls, voltage))
        assert bool(ev.served[0]) is counts, (cls, voltage)
        assert ev.other_line_near is (not counts), (cls, voltage)


def test_the_voltage_tag_reads_as_the_grid_layer_reads_it() -> None:
    from gisele.data.mirror.grid import parse_voltage_kv

    for tag in ("33000", "33000;11000", "110 kV", "0.4kV", "medium", "", None, "6600/400"):
        assert srv.tag_kv(tag) == parse_voltage_kv(tag), tag
