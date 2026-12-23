"""A back-cast dated the nearest mapped connection points nearest first and stopped at the first
mapped by the as-of year, so the back-cast's grid held at most one connection point; and it read
block 1's built-in MV ceiling and candidate count, not the run's. It now dates every candidate,
under the run's edits, and passes the run's ceiling to the dating and to the HV corridor's
lookup."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.api import pipeline
from gisele.api.pipeline import make_site, new_pool
from gisele.api.sitedata import SiteData
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block1.context import (
    OUTPUT_CODE_VERSION,
    PRINTED_VERSION,
    ContextInputs,
    compute_context,
)
from gisele.core.block2 import household_rule as hrule
from gisele.core.types import FeatureSet
from gisele.data import osm_dates
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
BOX = shapely.box(LON0 - 0.02, LAT0 - 0.02, LON0 + 0.02, LAT0 + 0.02)
KM = 1 / 111.0  # about a km of latitude, in degrees
AS_OF = 2015

# id, km north of the site, voltage (kV), when the way was mapped
LINES = [
    ("osm:a", 10.0, 11.0, "2010-05-01T00:00:00Z"),
    # behind the nearest MV line, so no HV corridor's lookup dates it either
    ("osm:66kv", 15.0, 66.0, "2009-03-01T00:00:00Z"),
    ("osm:b", 20.0, 11.0, "2012-01-01T00:00:00Z"),
    ("osm:c", 30.0, 11.0, "2019-01-01T00:00:00Z"),
    ("osm:d", 40.0, 11.0, "2008-01-01T00:00:00Z"),
]


def _y(km: float) -> float:
    return LAT0 + 0.02 + km * KM


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> SiteData:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("asof_dates"))
    site = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="asof"))
    assert site.ok and site.aoi and site.card
    sd = SiteData(ctx.for_run(), site.aoi, site.card, new_pool())
    sd.prefetch()
    return sd


@pytest.fixture
def grid(data: SiteData) -> Any:
    n = len(LINES)
    return dataclasses.replace(
        data.get("grid"),
        payload=FeatureSet(
            geometry=np.array(
                [
                    shapely.LineString([(LON0 - 0.3, _y(km)), (LON0 + 0.3, _y(km))])
                    for _, km, _, _ in LINES
                ],
                dtype=object,
            ),
            columns={
                "id": np.array([i for i, _, _, _ in LINES], dtype=object),
                "feature": np.array(["line"] * n, dtype=object),
                "source": np.array(["osm"] * n, dtype=object),
                "voltage_class": np.array(
                    ["HV" if kv > 50 else "MV" for _, _, kv, _ in LINES], dtype=object
                ),
                "voltage_kv": np.array([kv for _, _, kv, _ in LINES]),
                "name": np.array(["None"] * n, dtype=object),
                "status": np.array(["existing"] * n, dtype=object),
            },
        ),
    )


@pytest.fixture
def osm(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The OSM history at a point: the line at that latitude, with its voltage tag and
    the date it was mapped. Returns the ids asked for, in order."""
    asked: list[str] = []

    def at(_ctx: Any, _lon: float, lat: float, pad: float = 0.0015) -> Any:
        line = min(LINES, key=lambda r: abs(_y(r[1]) - lat))
        asked.append(line[0])
        way = {"power": "line", "voltage": str(int(line[2] * 1000)), "created": line[3]}
        return SimpleNamespace(available=True, payload={"ways": [way]}, note=None)

    monkeypatch.setattr(osm_dates.OSM_WAY_DATES, "at", at)
    return asked


def _targets(data: SiteData, grid: Any, dates: Any, assumptions: Any = None) -> Any:
    row, prov = data.get("country")
    sheet = compute_context(
        ContextInputs(
            aoi=data.aoi,
            card=data.card,
            grid=grid,
            infrastructure=data.get("infrastructure"),
            buildings=data.get("attributes")[0],
            worldpop=data.get("worldpop"),
            worldcover=data.get("worldcover"),
            protected=data.get("protected"),
            country=row,
            country_source=f"{prov.dataset_id}@{prov.version}",
            hrea_year=None,
            as_of_year=AS_OF,
            line_dates=dates,
            assumptions=assumptions,
        )
    )
    return sheet


def test_every_candidate_is_dated_and_the_back_cast_holds_every_point_of_its_year(
    data: SiteData, grid: Any, osm: list[str]
) -> None:
    """An earlier version stopped at osm:a, the first mapped by 2015, so the back-cast held osm:a
    alone. Every candidate is now dated, and the back-cast holds a, b and d, each mapped by 2015; c,
    mapped in 2019, stays out."""
    assert int(data.card.run_year) > AS_OF
    dates, note = pipeline._mapped_line_dates(data, grid, AS_OF)
    assert note is None and dates is not None
    assert list(dates) == ["osm:a", "osm:b", "osm:c", "osm:d"]
    assert osm == ["osm:a", "osm:b", "osm:c", "osm:d"]
    sheet = _targets(data, grid, dates)
    assert sheet.grid_targets["as_of"] == ["osm:a", "osm:b", "osm:d"]
    # the as-of distance is still the nearest of them, osm:a's
    as_of = next(i.value for i in sheet.indicators if i.key == "grid.mapped_asof.edge_km")
    current = next(i.value for i in sheet.indicators if i.key == "grid.mapped.edge_km")
    assert as_of.value is not None and current.value is not None
    assert as_of.value == pytest.approx(current.value)
    # 66 kV is above the default 33 kV ceiling and no nearer than the connection point: not a
    # candidate, not an HV corridor, never dated
    assert "osm:66kv" not in dates and "hv_corridor" not in sheet.grid_targets
    assert sheet.code_version == "block1/22"


def test_the_run_s_candidate_count_is_the_one_dated(
    data: SiteData, grid: Any, osm: list[str]
) -> None:
    edits = {"block1.asof_candidates": 2}
    dates, _ = pipeline._mapped_line_dates(data, grid, AS_OF, edits)
    assert dates is not None
    assert list(dates) == ["osm:a", "osm:b"]
    assert _targets(data, grid, dates, edits).grid_targets["as_of"] == ["osm:a", "osm:b"]


def test_the_run_s_ceiling_dates_a_66_kv_line_as_a_connection_point(
    data: SiteData, grid: Any, osm: list[str]
) -> None:
    """With the ceiling edited to 66 kV, the 66 kV line is a connection point, dated by
    the elements of its kind under that ceiling, and it is in the back-cast's grid. An earlier
    version dated the built-in 33 kV ceiling's candidates, so block 1, reading 66 kV, found the line
    undated and left it out of the year's grid."""
    edits = {"block1.mv_max_kv": 66.0}
    dates, _ = pipeline._mapped_line_dates(data, grid, AS_OF, edits)
    assert dates is not None
    assert list(dates) == ["osm:a", "osm:66kv", "osm:b", "osm:c", "osm:d"]
    assert dates["osm:66kv"] == "2009-03-01T00:00:00Z"
    sheet = _targets(data, grid, dates, edits)
    assert sheet.grid_targets["as_of"] == ["osm:a", "osm:66kv", "osm:b", "osm:d"]


def test_a_run_about_today_reads_no_dates_and_prints_17(
    data: SiteData, grid: Any, osm: list[str]
) -> None:
    year = int(data.card.run_year)
    assert pipeline._mapped_line_dates(data, grid, year) == (None, None)
    assert osm == []
    sheet = compute_context(
        ContextInputs(
            aoi=data.aoi,
            card=data.card,
            grid=grid,
            infrastructure=data.get("infrastructure"),
            buildings=data.get("attributes")[0],
            worldpop=data.get("worldpop"),
            worldcover=data.get("worldcover"),
            protected=data.get("protected"),
            country=data.get("country")[0],
            country_source="x@1",
            hrea_year=None,
            as_of_year=year,
            line_dates=None,
        )
    )
    # no dates read, so nothing is printed for them: the run prints 17, or 22 where the
    # people rows apply (a site counted by block 2's rule before homesteads, as this one).
    # block1/23 moves the key only, so 22 is what such a run prints (PRINTED_VERSION)
    counted = hrule.precomputed(data.get("attributes")[0].payload, None)
    want = PRINTED_VERSION if counted.rule == hrule.BUILDINGS else OUTPUT_CODE_VERSION
    assert sheet.code_version == want
