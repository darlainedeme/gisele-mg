"""Block 1's arrival evidence on the synthetic site. The rows
are inputs to the class T.2 will compute; none of them is a class, a year of arrival or a chance."""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.api.pipeline import make_site, new_pool, run_context
from gisele.api.sitedata import SiteData
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block1.context import ContextInputs, ContextSheet, compute_context
from gisele.core.types import Artefact, FeatureSet, Status, Tag
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
BOX = shapely.box(LON0 - 0.02, LAT0 - 0.02, LON0 + 0.02, LAT0 + 0.02)
KM = 1 / 111.0  # a degree of latitude, near enough for placing test lines


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> SiteData:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("arrival"))
    site = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="test"))
    assert site.ok and site.aoi and site.card
    sd = SiteData(ctx.for_run(), site.aoi, site.card, new_pool())
    sd.prefetch()
    return sd


def plan(*features: dict[str, Any]) -> Artefact[FeatureSet]:
    """A grid-planned layer of the given features, with the layer's columns."""
    cols = (
        "id",
        "feature",
        "status",
        "voltage_kv",
        "voltage_class",
        "name",
        "source",
        "source_date",
        "year_end",
    )
    rows = [
        {"name": None, "year_end": None, "source": "test plan", "source_date": "2017", **f}
        for f in features
    ]
    return Artefact(
        payload=FeatureSet(
            geometry=np.array([f["geometry"] for f in rows], dtype=object),
            columns={c: np.array([r.get(c) for r in rows], dtype=object) for c in cols},
        ),
        provenance=(),
    )


def line_north(km: float) -> shapely.LineString:
    """An east-west line `km` north of the site's northern edge."""
    y = LAT0 + 0.02 + km * KM
    return shapely.LineString([(LON0 - 0.3, y), (LON0 + 0.3, y)])


def sheet(
    data: SiteData, planned: Artefact[FeatureSet] | None, empty_grid: bool = False
) -> ContextSheet:
    base = run_context(data)[0]
    row, row_prov = data.get("country")
    grid = data.get("grid")
    if empty_grid:
        grid = dataclasses.replace(
            grid, payload=FeatureSet.empty(("feature", "source", "voltage_class"))
        )
    return compute_context(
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
            country_source=f"{row_prov.dataset_id}@{row_prov.version}",
            hrea_year=base.hrea_year,
            as_of_year=base.as_of_year,
            grid_planned=planned,
        )
    )


def ind(s: ContextSheet, key: str) -> Any:
    return next(i for i in s.indicators if i.key == key)


def test_an_under_construction_mv_line_reads_its_distance_end_year_and_source(
    data: SiteData,
) -> None:
    s = sheet(
        data,
        plan(
            {
                "id": "p1",
                "feature": "line",
                "status": "under_construction",
                "voltage_kv": 33.0,
                "voltage_class": "MV",
                "geometry": line_north(5.0),
                "year_end": 2028,
            }
        ),
    )
    year = ind(s, "grid_arrival.under_construction.mv.year_end")
    assert year.section == "3.4 Grid-arrival risk"
    assert year.value.value == 2028 and year.value.tag == Tag.PROXY
    assert (
        "under construction 33 kV line" in year.value.note and "test plan, 2017" in year.value.note
    )
    dist = ind(s, "grid.under_construction.mv.edge_km")
    assert dist.value.value == pytest.approx(5.0, abs=0.1)
    # a line its source gives no end year reads so, never a year
    s = sheet(
        data,
        plan(
            {
                "id": "p2",
                "feature": "line",
                "status": "planned",
                "voltage_kv": 33.0,
                "voltage_class": "MV",
                "geometry": line_north(5.0),
            }
        ),
    )
    y = ind(s, "grid_arrival.planned.mv.year_end").value
    assert y.status == Status.UNAVAILABLE and "its source gives no end year" in y.note
    # the plan's three placeholder rows give way to its distances
    assert not any(i.key == "grid.planned.centroid_km" for i in s.indicators)


def test_a_planned_transmission_line_counts_only_with_a_substation_in_reach(data: SiteData) -> None:
    hv = {
        "id": "t1",
        "feature": "line",
        "status": "planned",
        "voltage_kv": 400.0,
        "voltage_class": "HV",
        "geometry": line_north(3.0),
    }
    s = sheet(data, plan(hv), empty_grid=True)
    rule = ind(s, "grid_arrival.transmission_rule").value
    assert rule.value == "context only" and "no substation within 10 km of the site" in rule.note
    sub = ind(s, "grid_arrival.substation_km").value
    assert sub.status == Status.UNAVAILABLE and "no substation" in sub.note
    near = {
        "id": "s1",
        "feature": "substation",
        "status": "planned",
        "voltage_kv": 400.0,
        "voltage_class": "HV",
        "geometry": shapely.Point(LON0, LAT0 + 0.02 + 4.0 * KM),
    }
    s = sheet(data, plan(hv, near), empty_grid=True)
    rule = ind(s, "grid_arrival.transmission_rule").value
    assert rule.value == "counts" and "within 10 km" in rule.note
    assert ind(s, "grid_arrival.substation_km").value.value == pytest.approx(4.0, abs=0.1)


def test_a_country_without_the_layer_keeps_every_row_as_it_was(data: SiteData) -> None:
    """Kenya today: no grid-planned layer. Block 1's rows are the default's, row for row."""
    missing = Artefact(
        payload=FeatureSet(geometry=np.array([], dtype=object)),
        provenance=(),
        status=Status.UNAVAILABLE,
        note="no grid-planned layer for KEN",
    )
    before = sheet(data, None)
    after = sheet(data, missing)
    assert [i.model_dump() for i in after.indicators] == [i.model_dump() for i in before.indicators]
    # a layer published with no feature reads the same
    empty = plan()
    assert [i.model_dump() for i in sheet(data, empty).indicators] == [
        i.model_dump() for i in before.indicators
    ]
    # the synthetic site's own run reads no layer either: the placeholders stay, and 3.4
    # holds only its two class rows
    assert not data.get("grid_planned").available
    keys = [i.key for i in run_context(data)[0].indicators]
    assert "grid.planned.centroid_km" in keys
    assert [k for k in keys if k.startswith("grid_arrival.")] == [
        "grid_arrival.class_5y",
        "grid_arrival.class_10y",
    ]
