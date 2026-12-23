"""Tests of block5 hydro."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.api.sitedata import SiteData
from gisele.core.block5 import hydro, siting
from gisele.core.params import resolve
from gisele.core.types import Artefact, FeatureSet, Mode, Provenance, RasterWindow, Status, Tag
from tests.core.test_block5 import _inputs, data  # noqa: F401  (the module's fixture)
from tests.fixtures.sources import SOURCES_OFF

# this source alone on, the others named off (all four are on by default)
ON = {**SOURCES_OFF, "block5.hydro_option": True}
LON0, LAT0 = 35.0, -15.0
UTM = "EPSG:32736"
CELL = 0.0003  # about 32 m


def _p(**edits: object) -> dict[str, object]:
    return resolve(siting.PARAMS, {f"block5.{k}": v for k, v in edits.items()}, "block5")


def _prov() -> Provenance:
    return Provenance(
        dataset_id="copernicus-glo30",
        version="test",
        mode=Mode.MIRROR,
        tag=Tag.MEASURED,
        licence="test",
        attribution="test",
        uri="memory://dem",
        retrieved_at="2026-11-04T00:00:00Z",
    )


def _dem(slope_per_m: float = 0.02, nan_cols: slice | None = None) -> Artefact[RasterWindow]:
    """A DEM over 0.12 degrees around (LON0, LAT0), falling eastward at `slope_per_m`."""
    n = 400
    lon0, lat_top = LON0 - n / 2 * CELL, LAT0 + n / 2 * CELL
    cols = np.arange(n)
    east_m = (cols + 0.5) * CELL * 111_320.0 * np.cos(np.radians(LAT0))
    z = np.tile(500.0 - slope_per_m * east_m, (n, 1))
    if nan_cols is not None:
        z[:, nan_cols] = np.nan
    win = RasterWindow(data=z, transform=(CELL, 0.0, lon0, 0.0, -CELL, lat_top), crs="EPSG:4326")
    return Artefact(payload=win, provenance=(_prov(),))


def _step_dem(drop: float) -> Artefact[RasterWindow]:
    """A DEM flat at 100 + `drop` m west of LON0 and at 100 m east of it: a line drawn east
    across it falls exactly `drop` m, which the running median keeps (a step stays a step)."""
    n = 400
    lon0, lat_top = LON0 - n / 2 * CELL, LAT0 + n / 2 * CELL
    z = np.full((n, n), 100.0)
    z[:, : n // 2] = 100.0 + drop
    win = RasterWindow(data=z, transform=(CELL, 0.0, lon0, 0.0, -CELL, lat_top), crs="EPSG:4326")
    return Artefact(payload=win, provenance=(_prov(),))


def _water(*rows: tuple[shapely.Geometry, str, bool]) -> FeatureSet:
    return FeatureSet(
        geometry=np.asarray([g for g, _, _ in rows], dtype=object),
        columns={
            "class": np.asarray([c for _, c, _ in rows], dtype=object),
            "subtype": np.asarray(["river" for _ in rows], dtype=object),
            "is_intermittent": np.asarray([i for _, _, i in rows], dtype=object),
            "name": np.asarray([f"s{k}" for k in range(len(rows))], dtype=object),
        },
    )


def _east(dx_deg: float = 0.02, dy: float = 0.0) -> shapely.LineString:
    """A line drawn from west to east (downstream on the falling DEM), about 2.1 km."""
    return shapely.LineString([(LON0 - dx_deg / 2, LAT0 + dy), (LON0 + dx_deg / 2, LAT0 + dy)])


OUTLINE = shapely.box(LON0 - 0.004, LAT0 - 0.004, LON0 + 0.004, LAT0 + 0.004)


def test_the_running_median_and_the_largest_fall() -> None:
    h = np.array([10.0, 10.0, 50.0, 10.0, 10.0])  # one spike the median removes
    assert hydro.running_median(h, 3)[2] == 10.0
    s = np.arange(6) * 100.0
    h = np.array([120.0, 115.0, 110.0, 105.0, 100.0, 100.0])
    drop, a, b = hydro.largest_fall(h, s, 1000.0)  # type: ignore[misc]
    assert (drop, a, b) == (20.0, 0, 4)
    # Reversing intake and tailrace gives no positive head
    drop_r, _, _ = hydro.largest_fall(h[::-1].copy(), s, 1000.0)  # type: ignore[misc]
    assert drop_r <= 0.0
    # the stretch is at most path_m long
    drop_short, _, _ = hydro.largest_fall(h, s, 200.0)  # type: ignore[misc]
    assert drop_short == 10.0
    # a sample with no elevation breaks the line: no head across it, and never a zero
    h_gap = np.array([120.0, 115.0, np.nan, 105.0, 100.0, 100.0])
    drop_g, a_g, b_g = hydro.largest_fall(h_gap, s, 1000.0)  # type: ignore[misc]
    assert drop_g == 5.0 and (a_g, b_g) in ((0, 1), (3, 4))
    assert hydro.largest_fall(np.array([np.nan, np.nan]), s[:2], 1000.0) is None


def test_a_stream_falling_20_m_over_1_km_passes_its_drawn_way_only() -> None:
    p = _p(hydro_option=True)
    down = _east()
    up = shapely.LineString(list(down.coords)[::-1])
    r, warnings = hydro.read_hydro(
        _water((down, "stream", False), (up, "river", False)), _dem(), OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    assert not warnings
    by = {s.name: s for s in r.streams}
    # 2% over at most 1 km: 20 m, within a cell's step of the ramp
    assert by["s0"].fall_m == pytest.approx(20.0, abs=0.8)
    assert by["s0"].passes and by["s0"].over_m is not None and by["s0"].over_m <= 1000.0
    assert by["s0"].top is not None and by["s0"].bottom is not None
    assert by["s0"].top["z_m"] > by["s0"].bottom["z_m"]
    # the same line drawn uphill reads no head
    assert by["s1"].fall_m == 0.0 and not by["s1"].passes
    assert r.flag.value is True and r.flag.tag == Tag.PROXY
    assert r.status == "flagged" and r.reason is None
    # 20 m is more than the 2.5 m band from 10 m: no near-threshold note
    assert r.near_threshold.value is False and r.near_threshold.note is None
    # no flow, no power: never the annual mean, never an invented kW
    assert r.flow.status == Status.UNAVAILABLE and "input required" in (r.flow.note or "")
    assert r.power.status == Status.UNAVAILABLE and r.power.value is None


def test_intermittent_lines_polygons_and_far_streams_are_not_read() -> None:
    p = _p(hydro_option=True)
    far = _east(dy=0.1)  # 11 km north of the outline
    pond = shapely.box(LON0 + 0.006, LAT0, LON0 + 0.008, LAT0 + 0.002)
    r, _ = hydro.read_hydro(
        _water(
            (_east(), "stream", True),
            (far, "stream", False),
            (pond, "river", False),
            (_east(dy=0.01), "canal", False),
        ),
        _dem(),
        OUTLINE,
        UTM,
        p,  # type: ignore[arg-type]
    )
    assert r.intermittent == 1 and r.polygons == 1
    assert r.streams_read == 0 and r.flag.value is False
    # the water lines were read and no line in reach is a river or stream not marked
    # intermittent: a supported empty search, never "not evaluated"
    assert r.status == "no_stream" and r.reason is None


def test_the_fall_is_read_within_the_radius_only() -> None:
    """A long stream that passes the site is read on its part within the radius: with a
    300 m radius, about 730 m of a 5.4 km line falling 2% eastward, so its fall is about 14.6
    m, not the 20 m a full 1 km stretch further out would give. The piece keeps the line's
    drawn direction."""
    p = _p(hydro_option=True, hydro_radius_km=0.3)
    down = shapely.LineString([(LON0, LAT0), (LON0 + 0.05, LAT0)])
    up = shapely.LineString(list(down.coords)[::-1])
    r, _ = hydro.read_hydro(
        _water((down, "stream", False), (up, "stream", False)), _dem(), OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    by = {s.name: s for s in r.streams}
    assert by["s0"].length_m == pytest.approx(730.0, abs=15.0)
    assert by["s0"].fall_m is not None and 13.0 < by["s0"].fall_m < 15.5
    assert by["s0"].over_m is not None and by["s0"].over_m <= by["s0"].length_m
    assert by["s1"].fall_m == 0.0
    # a clipped piece that comes back reversed is turned to the line's drawn way
    line = shapely.LineString([(0.0, 0.0), (10.0, 0.0)])
    back = hydro._drawn_way(shapely.LineString([(8.0, 0.0), (2.0, 0.0)]), line)
    assert list(back.coords) == [(2.0, 0.0), (8.0, 0.0)]


def test_two_tributaries_never_make_one_head() -> None:
    """Two short lines, each falling 4 m, with 40 m between their heads, read 4 m each."""
    p = _p(hydro_option=True)
    west = shapely.LineString([(LON0 - 0.010, LAT0), (LON0 - 0.008, LAT0)])
    east = shapely.LineString([(LON0 + 0.008, LAT0 + 0.001), (LON0 + 0.010, LAT0 + 0.001)])
    r, _ = hydro.read_hydro(
        _water((west, "stream", False), (east, "stream", False)), _dem(), OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    for s in r.streams:
        assert s.fall_m is not None and s.fall_m < 6.0 and not s.passes
    # both read, neither reaches 10 m: assessed below the threshold, a supported false
    assert r.status == "below_threshold" and r.flag.value is False and r.flag.tag == Tag.PROXY
    assert "were read and none falls 10 m" in (r.flag.note or "")


def test_nodata_on_the_line_is_a_gap_not_a_waterfall() -> None:
    p = _p(hydro_option=True)
    # a band of NaN columns across the line's middle: no stretch spans it
    r, _ = hydro.read_hydro(
        _water((_east(), "stream", False)), _dem(nan_cols=slice(195, 205)), OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    (s,) = r.streams
    assert s.fall_m is not None and s.fall_m <= 20.5
    flat = _dem(slope_per_m=0.0, nan_cols=slice(195, 205))
    r_flat, _ = hydro.read_hydro(_water((_east(), "stream", False)), flat, OUTLINE, UTM, p)  # type: ignore[arg-type]
    assert r_flat.streams[0].fall_m == 0.0


@pytest.mark.parametrize(("drop", "passes"), [(9.96, False), (10.0, True), (10.04, True)])
def test_the_threshold_is_tested_before_rounding(drop: float, passes: bool) -> None:
    """Only the shown fall is rounded."""
    p = _p(hydro_option=True)
    r, warnings = hydro.read_hydro(
        _water((_east(), "stream", False)), _step_dem(drop), OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    assert not warnings
    (s,) = r.streams
    assert s.fall_m == 10.0  # shown to 0.1 m in all three
    assert s.passes is passes and r.flag.value is passes
    assert r.status == ("flagged" if passes else "below_threshold")
    if not passes:
        assert "the largest 10.0 m (just under 10 m before rounding)" in (r.flag.note or "")
    assert hydro.shown_fall(9.96, 10.0) == "10.0 m (just under 10 m before rounding)"
    assert hydro.shown_fall(10.04, 10.0) == "10.0 m"


@pytest.mark.parametrize(
    ("drop", "near"),
    [
        (12.1, True),
        (9.7, True),
        (8.8, True),  # Westfield
        (8.1, True),  # Blackhill
        (7.5, True),  # the band's lower edge, 10 - 2.5
        (12.5, True),  # its upper edge
        (7.4, False),  # just outside it
        (12.6, False),
        (13.7, False),  # Oakfield
        (20.0, False),
    ],
)
def test_a_fall_near_the_threshold_says_survey_needed(drop: float, near: bool) -> None:
    p = _p(hydro_option=True)
    r, _ = hydro.read_hydro(_water((_east(), "stream", False)), _step_dem(drop), OUTLINE, UTM, p)  # type: ignore[arg-type]
    assert r.near_threshold.value is near and r.near_threshold.tag == Tag.DEFAULT
    note = r.near_threshold.note or ""
    if near:
        assert "near the threshold, survey needed" in note
        assert "placeholder (D)" in note and "not a confidence interval" in note
    else:
        assert note == ""
    # the flag itself still follows the threshold alone
    assert r.flag.value is (drop >= 10.0)


def test_the_near_threshold_band_is_a_setting() -> None:
    p = _p(hydro_option=True, hydro_near_threshold_m=0.0)
    r, _ = hydro.read_hydro(_water((_east(), "stream", False)), _step_dem(12.1), OUTLINE, UTM, p)  # type: ignore[arg-type]
    assert r.near_threshold.value is False and r.flag.value is True
    assert hydro.PARAMS["hydro_near_threshold_m"].value == 2.5
    assert "placeholder (D)" in hydro.PARAMS["hydro_near_threshold_m"].basis


def test_an_all_nan_dem_window_is_not_evaluated_never_no_stream() -> None:
    """Either, like no DEM at all, leaves the flag not evaluated with its reason, never 'no mapped
    stream'."""
    p = _p(hydro_option=True)
    water = _water((_east(), "stream", False))
    blank = _dem(nan_cols=slice(None))
    failed = Artefact(
        payload=blank.payload, provenance=(), status=Status.UNAVAILABLE, note="no DEM tile"
    )
    for dem in (blank, failed, None):
        r, warnings = hydro.read_hydro(water, dem, OUTLINE, UTM, p)  # type: ignore[arg-type]
        assert r.status == "not_evaluated"
        assert r.flag.value is None and r.flag.status == Status.UNAVAILABLE
        assert r.reason is not None and "DEM" in r.reason
        assert "no fall is read on the 1 stream(s) in reach" in r.reason
        assert (r.flag.note or "").startswith("not evaluated: ")
        assert "no mapped" not in (r.flag.note or "")
        assert any("not evaluated" in w and "DEM" in w for w in warnings)
        (s,) = r.streams
        assert s.fall_m is None and not s.passes
        assert r.near_threshold.value is False
    assert "holds no elevation" in (hydro.dem_missing(blank) or "")
    assert "no DEM tile" in (hydro.dem_missing(failed) or "")
    assert hydro.dem_missing(_dem()) is None


def test_missing_water_lines_are_not_evaluated() -> None:
    p = _p(hydro_option=True)
    r, warnings = hydro.read_hydro(None, _dem(), OUTLINE, UTM, p)  # type: ignore[arg-type]
    assert r.status == "not_evaluated" and r.flag.value is None
    assert r.flag.status == Status.UNAVAILABLE
    assert r.reason is not None and "water lines were not read" in r.reason
    assert any("not evaluated" in w and "water lines" in w for w in warnings)
    assert r.streams == [] and r.streams_read == 0


def test_an_empty_search_is_a_supported_false() -> None:
    p = _p(hydro_option=True)
    r, warnings = hydro.read_hydro(_water(), _dem(), OUTLINE, UTM, p)  # type: ignore[arg-type]
    assert r.status == "no_stream" and r.reason is None and not warnings
    assert r.flag.value is False and r.flag.tag == Tag.PROXY
    assert "no mapped river or stream line within 5 km" in (r.flag.note or "")
    # a search with nothing in reach needs no elevation: still supported, with a warning
    r2, w2 = hydro.read_hydro(_water((_east(dy=0.1), "stream", False)), None, OUTLINE, UTM, p)  # type: ignore[arg-type]
    assert r2.status == "no_stream" and r2.flag.value is False
    assert any("no DEM elevation" in w for w in w2)


def test_a_stream_with_no_elevation_leaves_a_false_unevaluated() -> None:
    """A stream in reach with no elevation along it could be the one that falls 10 m, so a
    false needs every stream read; a stream that reaches the threshold is a true whatever
    the others."""
    p = _p(hydro_option=True)
    dem = _dem(nan_cols=slice(250, 400))  # no elevation east of LON0 + 0.015
    short = shapely.LineString([(LON0 - 0.010, LAT0), (LON0 - 0.008, LAT0)])  # about 4 m
    dark = shapely.LineString([(LON0 + 0.02, LAT0), (LON0 + 0.03, LAT0)])  # 1.7 km out
    r, warnings = hydro.read_hydro(
        _water((short, "stream", False), (dark, "stream", False)), dem, OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    assert r.status == "not_evaluated" and r.flag.value is None
    assert r.reason is not None and "1 of the 2 stream(s) in reach" in r.reason
    assert any("not evaluated" in w for w in warnings)
    r2, _ = hydro.read_hydro(
        _water((_east(), "stream", False), (dark, "stream", False)), dem, OUTLINE, UTM, p
    )  # type: ignore[arg-type]
    assert r2.status == "flagged" and r2.flag.value is True


def test_off_is_mains_bytes(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    dumped = off.model_dump(mode="json")
    assert "hydro" not in dumped
    assert dumped["code_version"] == siting.UNSELECTED_OUTPUT_VERSION
    assert not any(k in dumped["parameters"] for k in hydro.PARAMS)
    # with the inputs handed in, off still reads nothing
    same = siting.run_siting(
        _inputs(
            data,
            assumptions=SOURCES_OFF,
            water_hydro=data.get("water").payload,
            dem_hydro=data.get("dem"),
        )
    )
    assert same.model_dump(mode="json") == dumped


def test_on_reads_the_streams_and_leaves_everything_else(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    on = siting.run_siting(
        _inputs(
            data,
            assumptions={**ON, "block5.hydro_propose": False},
            water_hydro=data.get("water").payload,
            dem_hydro=data.get("dem"),
        )
    )
    # the proposal off, the output prints the default's version (block5/22 and block5/23 are the
    # keys)
    assert on.code_version == siting.SOURCES_OUTPUT_VERSION == "block5/25"
    assert on.hydro is not None
    assert on.flags["hydro"] == off.flags["hydro"]
    assert set(hydro.PARAMS) <= set(on.parameters)
    a, b = on.model_dump(mode="json"), off.model_dump(mode="json")
    for k in ("hydro", "hydro_reaches", "code_version", "parameters", "warnings"):
        a.pop(k, None)
        b.pop(k, None)
    assert a == b
