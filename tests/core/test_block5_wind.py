"""Block 5's wind reading behind `block5.wind_option`, off. The atlas sets the level by the power
law through its 10 m and 50 m means, for each turbine class's own tower; the solar year's hours set
the shape; the default reads the power-house plot's cell, the optimistic case the windiest cell
within 2 km clear of buildings, each class with the entry rule."""

from __future__ import annotations

import math

import numpy as np
import pytest
import shapely

from gisele.api.sitedata import SiteData
from gisele.core.block5 import siting, wind
from gisele.core.geometry import WGS84, project, project_xy
from gisele.core.params import resolve
from gisele.core.types import Artefact, FeatureSet, Mode, Provenance, Status, Tag
from tests.core.test_block5 import _inputs, data  # noqa: F401  (the module's fixture)
from tests.fixtures.sources import SOURCES_OFF

# this source alone on, the others named off (all four are on by default)
ON = {**SOURCES_OFF, "block5.wind_option": True}
CELL = 0.0025  # the atlas's 250 m grid, in degrees
PROV = Provenance(
    dataset_id="global-wind-atlas-10m",
    version="country_tifs_v4",
    mode=Mode.MIRROR,
    tag=Tag.PROXY,
    licence="CC BY 4.0",
    attribution="test",
    uri="memory://gwa",
    retrieved_at="2026-10-29T00:00:00Z",
)


def _p(**edits: object) -> dict[str, object]:
    return resolve(siting.PARAMS, {f"block5.{k}": v for k, v in edits.items()}, "block5")


def _grid(lon0: float, lat0: float, n: int, v10: float, v50: float) -> dict[str, np.ndarray]:
    """An n x n atlas grid centred on (lon0, lat0), the same means everywhere."""
    k = np.arange(n) - n // 2
    gx, gy = np.meshgrid(lon0 + k * CELL, lat0 + k * CELL)
    return {
        "lon": gx.ravel(),
        "lat": gy.ravel(),
        "v10": np.full(n * n, v10),
        "v50": np.full(n * n, v50),
    }


def _cells(g: dict[str, np.ndarray]) -> Artefact[dict[str, object]]:
    return Artefact(
        payload={**g, "cell_deg": CELL, "releases": ["country_tifs_v4", "country_tifs_v4"]},
        provenance=(PROV,),
    )


def _hours(mean: float = 3.0) -> Artefact[dict[str, object]]:
    rng = np.random.default_rng(4)
    ws = np.clip(rng.weibull(2.0, 8760) * mean / 0.886, 0, None)
    return Artefact(
        payload={
            "speed_ms": [float(v) for v in ws],
            "height_m": 10,
            "source": "pvgis",
            "tmy_months": [{"month": m, "year": 2010 + m} for m in range(1, 13)],
            "utc_offset_h": 2,
            "database": "PVGIS-SARAH3",
        },
        provenance=(PROV.model_copy(update={"dataset_id": "pvgis"}),),
    )


def _no_buildings() -> FeatureSet:
    return FeatureSet(geometry=np.array([], dtype=object), columns={})


CRS = "EPSG:32737"  # UTM 37 S, around the hand-built sites below
PLOT = (39.0, -15.0)


HUBS = {"5 kW": 18.0, "20 kW": 24.0, "50 kW": 36.0}


def _cls(pl: wind.WindPlacement, name: str = "20 kW") -> wind.ClassReading:
    return next(c for c in pl.classes if c.turbine_class == name)


def _read(
    cells: Artefact[dict[str, object]],
    hours: Artefact[dict[str, object]] | None = None,
    buildings: FeatureSet | None = None,
    **edits: object,
) -> tuple[wind.WindReading, dict[str, np.ndarray], list[str]]:
    reading, series, warnings = wind.read_wind(
        cells,
        _hours() if hours is None else hours,
        PLOT,
        _no_buildings() if buildings is None else buildings,
        CRS,
        _p(wind_option=True, **edits),
    )
    assert reading is not None
    return reading, series, warnings


# ------------------------------------------------------ The known answers (section 5)


def test_the_shear_through_two_heights_is_one_half_and_gives_2_root_2_at_20_m() -> None:
    assert wind.shear_alpha(2.0, 4.0, 10.0, 40.0) == pytest.approx(0.5, abs=1e-12)
    assert wind.at_height(2.0, 4.0, 20.0, 10.0, 40.0) == pytest.approx(2 * math.sqrt(2), abs=1e-12)
    # the reference heights return their own means
    assert wind.at_height(2.0, 4.0, 10.0, 10.0, 40.0) == pytest.approx(2.0, abs=1e-12)
    assert wind.at_height(2.0, 4.0, 40.0, 10.0, 40.0) == pytest.approx(4.0, abs=1e-12)


def test_the_power_law_returns_the_atlas_means_at_10_and_50_m() -> None:
    for v10, v50 in ((2.24, 3.64), (3.11, 4.98), (1.53, 4.16)):
        assert wind.at_height(v10, v50, 10.0) == pytest.approx(v10, abs=1e-12)
        assert wind.at_height(v10, v50, 50.0) == pytest.approx(v50, abs=1e-12)
        assert wind.shear_alpha(v10, v50) == pytest.approx(math.log(v50 / v10) / math.log(5))
    assert wind.at_height(2.24, 3.64, 24.0) == pytest.approx(2.92, abs=0.005)


def test_hours_1_and_3_scaled_to_a_mean_of_4_are_2_and_6() -> None:
    assert wind.scale_hours(np.array([1.0, 3.0]), 4.0).tolist() == [2.0, 6.0]


def test_the_generic_curve_at_the_known_points_and_shut_down_at_cut_out() -> None:
    f = wind.power_curve(np.array([1.0, 2.0, 3.0, 4.0, 6.0, 7.0]), 2.0, 4.0, 6.0)
    assert f.tolist() == pytest.approx([0.0, 0.0, 19 / 56, 1.0, 0.0, 0.0], abs=1e-15)
    # just under cut-out the turbine is at rated; at cut-out exactly it is shut down
    assert wind.power_curve(np.array([5.999, 6.0]), 2.0, 4.0, 6.0).tolist() == [1.0, 0.0]


def test_10_kw_at_half_share_kept_at_90_percent_for_2_hours_is_9_kwh() -> None:
    assert wind.net_energy_kwh(10.0, np.array([0.5]), 0.9, np.array([2.0])) == pytest.approx(9.0)


def test_each_class_reads_its_own_tower() -> None:
    reading, series, _ = _read(_cells(_grid(*PLOT, 5, 2.24, 3.64)))
    (pl,) = reading.placements
    assert [(c.turbine_class, c.hub_m) for c in pl.classes] == list(HUBS.items())
    for c in pl.classes:
        assert c.hub_mean_ms.value == round(wind.at_height(2.24, 3.64, c.hub_m), 3)
        assert c.height_basis == "interpolated"
        assert f"{c.hub_m:g} m hub" in (c.hub_mean_ms.note or "")
    means = [float(c.hub_mean_ms.value) for c in pl.classes]  # type: ignore[arg-type]
    assert means == sorted(means) and len(set(means)) == 3
    # one series per class, never the middle class's for all
    assert set(series) == {"wind_ms_plot_18m", "wind_ms_plot_24m", "wind_ms_plot_36m"}
    assert series["wind_ms_plot_18m"].mean() < series["wind_ms_plot_36m"].mean()


def test_a_tower_beyond_the_atlas_heights_is_marked_extrapolated() -> None:
    reading, _, _ = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)), wind_hub_50kw_m=60.0)
    assert _cls(reading.placements[0], "50 kW").height_basis == "extrapolated"
    reading, _, _ = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)), wind_hub_50kw_m=50.0)
    assert _cls(reading.placements[0], "50 kW").height_basis == "at a source height"


def test_a_tower_of_no_height_reads_nothing_for_its_class() -> None:
    reading, series, _ = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)), wind_hub_5kw_m=0.0)
    c = _cls(reading.placements[0], "5 kW")
    assert c.hub_mean_ms.status == Status.UNAVAILABLE and not c.entry.passes
    assert "wind_ms_plot_0m" not in series and "wind_ms_plot_24m" in series


# ------------------------------------------------------------- the hours


def test_the_hub_series_mean_is_the_atlas_hub_mean_and_its_hours_the_solar_years() -> None:
    hours = _hours(2.5)
    reading, series, _ = _read(_cells(_grid(*PLOT, 5, 2.24, 3.64)), hours)
    (pl,) = reading.placements
    ws = np.asarray(hours.payload["speed_ms"])
    for c in pl.classes:
        hub = wind.at_height(2.24, 3.64, c.hub_m)
        s = series[f"wind_ms_plot_{c.hub_m:g}m"]
        assert float(s.mean()) == pytest.approx(hub, abs=1e-9)
        # the hours are the point's, in its order (already local time), only scaled
        assert np.allclose(s / ws, hub / ws.mean())
    assert reading.hours.value == round(float(ws.mean()), 3) and reading.hours_height_m == 10
    assert "2011-01" in (reading.hours.note or "") and "UTC+2" in (reading.hours.note or "")


@pytest.mark.parametrize(
    ("bad", "why"),
    [(float("nan"), "missing or negative"), (-1.0, "missing or negative"), (None, "zero")],
)
def test_missing_or_negative_or_still_hours_give_no_hours_never_calm_ones(
    bad: float | None, why: str
) -> None:
    h = _hours()
    speeds = list(h.payload["speed_ms"])  # type: ignore[call-overload]
    if bad is None:
        speeds = [0.0] * len(speeds)
    else:
        speeds[100] = bad
    hours = Artefact(payload={**h.payload, "speed_ms": speeds}, provenance=h.provenance)
    reading, series, warnings = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)), hours)
    assert series == {} and reading.hours.status == Status.UNAVAILABLE
    assert why in (reading.hours.note or "")
    (pl,) = reading.placements
    # the means stand, and no class is run on invented calm hours
    assert all(c.hub_mean_ms.value is not None for c in pl.classes)
    assert all(c.capacity_factor.status == Status.UNAVAILABLE for c in pl.classes)
    assert any("no hours" in w for w in warnings)


def test_nasa_powers_50_m_hours_are_the_fallback_named_as_such() -> None:
    h = _hours(4.0)
    nasa = Artefact(
        payload={
            **h.payload,
            "source": "nasa-power",
            "height_m": 50,
            "year": 2023,
            "tmy_months": [],
        },
        provenance=(PROV.model_copy(update={"dataset_id": "nasa-power"}),),
    )
    reading, series, _ = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)), nasa)
    assert reading.hours_height_m == 50 and reading.hours.tag == Tag.PROXY
    assert "NASA POWER" in (reading.hours.note or "") and "WS50M" in (reading.hours.note or "")
    # the shape only: the level is still the atlas's
    assert float(series["wind_ms_plot_24m"].mean()) == pytest.approx(
        wind.at_height(2.24, 3.64, 24.0), abs=1e-9
    )


def test_no_hours_keeps_the_means_and_says_so() -> None:
    none = Artefact(payload={}, provenance=(), status=Status.UNAVAILABLE, note="PVGIS down")
    reading, series, warnings = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)), none)
    assert series == {}
    (pl,) = reading.placements
    assert _cls(pl).hub_mean_ms.value == pytest.approx(2.92, abs=0.005)
    assert _cls(pl).capacity_factor.status == Status.UNAVAILABLE
    assert any("PVGIS down" in w for w in warnings)


# ------------------------------------------------------------- the placements


def test_village_fails_the_entry_rule_and_says_why() -> None:
    reading, _, _ = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)))
    (pl,) = reading.placements
    assert pl.label == "default"
    assert not any(c.entry.passes for c in pl.classes)
    assert _cls(pl).entry.note == "2.92 m/s at 24 m is under 4.5 m/s: no 20 kW class in the sizing"


def test_a_windy_cell_away_from_the_plot_passes() -> None:
    # a cell whose 24 m hub mean is 7.78 m/s, with the plot's shear
    alpha = math.log(4.98 / 3.11) / math.log(5)
    v10 = 7.78 / 2.4**alpha
    v50 = v10 * 5**alpha
    g = _grid(*PLOT, 9, 3.11, 4.98)
    far = int(np.argmax(np.hypot(g["lon"] - PLOT[0], g["lat"] - PLOT[1])))
    g["v10"][far], g["v50"][far] = v10, v50
    reading, _, _ = _read(_cells(g))
    plot, best = reading.placements
    assert not _cls(plot).entry.passes
    assert best.placement == "windiest" and best.label == "optimistic case"
    assert _cls(best).hub_mean_ms.value == pytest.approx(7.78, abs=1e-3)
    assert all(c.entry.passes for c in best.classes)
    assert _cls(best).entry.note.endswith("(optimistic case)")


def test_a_failing_plot_and_a_passing_windiest_cell_add_wind_only_to_the_optimistic_case() -> None:
    g = _grid(*PLOT, 21, 2.5, 4.0)
    # a ridge six cells east, about 1.6 km: windier than the plot, past the entry rule
    ridge = (np.abs(g["lon"] - (PLOT[0] + 6 * CELL)) < 1e-9) & (np.abs(g["lat"] - PLOT[1]) < 1e-9)
    g["v10"][ridge], g["v50"][ridge] = 4.6, 7.2
    reading, series, _ = _read(_cells(g))
    plot, best = reading.placements
    assert (plot.placement, plot.label) == ("plot", "default")
    assert not any(c.entry.passes for c in plot.classes)
    assert (best.placement, best.label) == ("windiest", "optimistic case")
    assert all(c.entry.passes for c in best.classes)
    assert all("optimistic case" in (c.hub_mean_ms.note or "") for c in best.classes)
    assert best.distance_m == pytest.approx(
        6 * CELL * 111_320 * math.cos(math.radians(15)), rel=0.02
    )
    assert {k.rsplit("_", 1)[0] for k in series} == {"wind_ms_plot", "wind_ms_windiest"}
    assert float(_cls(best).capacity_factor.value) > float(_cls(plot).capacity_factor.value)  # type: ignore[arg-type]


def test_absent_default_data_never_makes_the_optimistic_case_the_default() -> None:
    g = _grid(*PLOT, 21, 2.5, 4.0)
    home = int(np.argmin(np.hypot(g["lon"] - PLOT[0], g["lat"] - PLOT[1])))
    ridge = (np.abs(g["lon"] - (PLOT[0] + 6 * CELL)) < 1e-9) & (np.abs(g["lat"] - PLOT[1]) < 1e-9)
    g["v10"][ridge], g["v50"][ridge] = 4.6, 7.2
    # the plot's own cell has no valid means (the adapter drops such cells)
    keep = np.arange(len(g["lon"])) != home
    reading, _, warnings = _read(_cells({k: v[keep] for k, v in g.items()}))
    (only,) = reading.placements
    assert (only.placement, only.label) == ("windiest", "optimistic case")
    assert any("no valid 10 m and 50 m means at the power-house plot" in w for w in warnings)
    # The note says there is no default, never "the default at the plot"
    assert "so there is no default" in reading.note
    assert "the default at the plot" not in reading.note


def test_one_case_where_the_windiest_cell_is_the_plots() -> None:
    g = _grid(*PLOT, 9, 2.5, 4.0)
    home = int(np.argmin(np.hypot(g["lon"] - PLOT[0], g["lat"] - PLOT[1])))
    g["v10"][home], g["v50"][home] = 3.0, 5.0
    reading, series, _ = _read(_cells(g))
    assert [pl.placement for pl in reading.placements] == ["plot"]
    assert {k.rsplit("_", 1)[0] for k in series} == {"wind_ms_plot"}
    assert "the default is the only case" in reading.note


def test_equal_cells_resolve_by_distance_then_position_whatever_the_files_order() -> None:
    g = _grid(*PLOT, 21, 2.5, 4.0)
    # two equally windy cells, one 3 cells east, one 5 cells west: the nearer wins
    for k in (3, -5):
        c = (np.abs(g["lon"] - (PLOT[0] + k * CELL)) < 1e-9) & (np.abs(g["lat"] - PLOT[1]) < 1e-9)
        g["v10"][c], g["v50"][c] = 4.6, 7.2
    picks = set()
    for seed in range(4):
        order = np.random.default_rng(seed).permutation(len(g["lon"]))
        reading, _, _ = _read(_cells({k: v[order] for k, v in g.items()}))
        best = reading.placements[-1]
        picks.add((best.lon, best.lat))
    assert picks == {(round(PLOT[0] + 3 * CELL, 6), round(PLOT[1], 6))}


def test_the_windiest_cell_is_never_within_150_m_of_a_building() -> None:
    g = _grid(*PLOT, 21, 2.5, 4.0)
    rng = np.random.default_rng(10)
    g["v50"] = g["v50"] + rng.uniform(0, 2, len(g["v50"]))
    # a building beside each of the twenty windiest cells
    top = np.argsort(-g["v50"])[:20]
    x, y = project_xy(g["lon"][top] + 0.0004, g["lat"][top], WGS84, CRS)
    boxes = shapely.box(x - 5, y - 5, x + 5, y + 5)
    buildings = FeatureSet(geometry=project(boxes, CRS, WGS84), columns={})
    reading, _, _ = _read(_cells(g), buildings=buildings)
    best = reading.placements[-1]
    assert best.placement == "windiest"
    assert best.nearest_building_m is not None and best.nearest_building_m >= 150.0
    bx, by = project_xy(np.array([best.lon]), np.array([best.lat]), WGS84, CRS)
    gap = shapely.distance(shapely.Point(bx[0], by[0]), boxes).min()
    assert gap >= 150.0
    # none of the twenty beside a building, and the windiest at 24 m of the cells that are clear
    at = int(
        np.flatnonzero((np.abs(g["lon"] - best.lon) < 1e-6) & (np.abs(g["lat"] - best.lat) < 1e-6))[
            0
        ]
    )
    assert at not in set(top.tolist())
    hubs = g["v10"] * 2.4 ** (np.log(g["v50"] / g["v10"]) / np.log(5))
    clear = np.ones(len(hubs), dtype=bool)
    clear[top] = False
    assert _cls(best).hub_mean_ms.value == pytest.approx(
        round(float(hubs[clear].max()), 3), abs=1e-3
    )


def test_the_atlas_release_is_named_from_the_mirrored_folder() -> None:
    assert wind.atlas_release(["country_tifs_v4", "country_tifs_v4"]) == "Global Wind Atlas 4"
    assert wind.atlas_release(["country_tifs_v3"]) == "Global Wind Atlas 3"
    reading, _, _ = _read(_cells(_grid(*PLOT, 3, 2.24, 3.64)))
    assert reading.atlas == "Global Wind Atlas 4"
    assert "Global Wind Atlas 4" in (_cls(reading.placements[0]).hub_mean_ms.note or "")


def test_the_capacity_factor_is_labelled_a_generic_turbine_scenario_and_never_firm() -> None:
    reading, _, _ = _read(_cells(_grid(*PLOT, 3, 3.5, 5.5)))
    c = _cls(reading.placements[0])
    assert c.capacity_factor.tag == Tag.DEFAULT
    assert "generic turbine scenario" in (c.capacity_factor.note or "")
    assert "generic turbine scenario" in reading.curve and "shut down from cut-out" in reading.curve
    assert "never counts as firm" in reading.note


def test_a_curve_out_of_order_gives_no_factor() -> None:
    reading, _, warnings = _read(_cells(_grid(*PLOT, 3, 3.5, 5.5)), wind_rated_ms=2.0)
    assert all(
        c.capacity_factor.status == Status.UNAVAILABLE for c in reading.placements[0].classes
    )
    assert any("cut-in < rated < cut-out" in w for w in warnings)


# --------------------------------------------------------------------------- in block 5


def _site_cells(sd: SiteData, v10: float = 2.24, v50: float = 3.64) -> Artefact[dict[str, object]]:
    lon0, lat0 = sd.lon, sd.lat
    return _cells(_grid(round(lon0 / CELL) * CELL, round(lat0 / CELL) * CELL, 31, v10, v50))


def test_off_is_mains_bytes(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    dumped = off.model_dump(mode="json")
    assert "wind" not in dumped
    assert dumped["code_version"] == siting.UNSELECTED_OUTPUT_VERSION
    assert not any(k in dumped["parameters"] for k in wind.PARAMS)
    assert not any(k.startswith("wind_ms") for k in off.series)
    # with inputs handed in, off still reads nothing
    same = siting.run_siting(
        _inputs(data, assumptions=SOURCES_OFF, wind_cells=_site_cells(data), wind_point=_hours())
    ).model_dump(mode="json")
    assert same == dumped


def test_on_reads_both_placements_and_leaves_the_50_m_flag(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    on = siting.run_siting(
        _inputs(data, assumptions=ON, wind_cells=_site_cells(data), wind_point=_hours())
    )
    assert on.code_version == siting.SOURCES_OUTPUT_VERSION == "block5/25"
    assert on.flags["wind"] == off.flags["wind"]
    assert on.wind is not None and on.wind.placements[0].placement == "plot"
    assert on.chosen is not None
    assert on.wind.placements[0].distance_m <= CELL * 111_000
    assert set(wind.PARAMS) <= set(on.parameters)
    assert {"wind_ms_plot_18m", "wind_ms_plot_24m", "wind_ms_plot_36m"} <= set(on.series)
    # every other field is the switch-off run's
    a, b = on.model_dump(mode="json"), off.model_dump(mode="json")
    for k in ("wind", "code_version", "parameters", "warnings"):
        a.pop(k, None)
        b.pop(k, None)
    assert a == b
