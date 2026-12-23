"""Tests of hydro reading api."""

from __future__ import annotations

from concurrent.futures import Future
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.api import runner
from gisele.api.pipeline import make_site, new_pool
from gisele.api.runner import Orchestrator, RunParams, RunState
from gisele.api.sitedata import HYDRO_LAYERS
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.types import Artefact, FeatureSet, RasterWindow, Status
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic
from tests.fixtures.sources import SOURCES_OFF

BOX = shapely.box(
    synthetic.LON0 - 0.012, synthetic.LAT0 - 0.012, synthetic.LON0 + 0.012, synthetic.LAT0 + 0.012
)
# the other sources named off, so ON is the hydro reading alone and OFF a run without any of them
OFF = RunParams(assumptions=dict(SOURCES_OFF))
ON = {**SOURCES_OFF, "block5.hydro_option": True}


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("synthetic_hydro"))
    made = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="hydro"))
    assert made.ok and made.aoi and made.card
    return SimpleNamespace(ctx=ctx, aoi=made.aoi, card=made.card)


def _block5_of(
    site: Any, params: RunParams, fetched: dict[str, Future[Any]] | None = None
) -> tuple[RunState, Any]:
    host = SimpleNamespace(ctx=site.ctx, data_pool=new_pool())
    state = Orchestrator._state(host, "r_x", site.aoi, site.card, params, "")  # type: ignore[arg-type]
    # a layer's fetch as it came back, in place of the one the prefetch started
    state.data._futures.update(fetched or {})
    state.results["block2"] = runner._block2(state)
    return state, runner._block5(state)


def test_off_fetches_nothing_and_writes_mains_bytes(site: Any) -> None:
    state, out = _block5_of(site, OFF)
    assert not state.data.hydro
    assert not set(HYDRO_LAYERS) & set(state.data._futures)  # never fetched
    dumped = out.output.model_dump(mode="json")
    assert "hydro" not in dumped and "hydro_option" not in dumped["parameters"]


def test_on_fetches_the_radius_and_reads_the_streams(site: Any) -> None:
    state, out = _block5_of(site, RunParams(assumptions=ON))
    assert state.data.hydro and state.data.hydro_reach_m == 5000.0
    assert set(HYDRO_LAYERS) <= set(state.data._futures)
    reading = out.output.hydro
    assert reading is not None and reading.radius_km == 5.0
    # the synthetic site's one river line is marked intermittent: counted, not read
    assert reading.intermittent >= 1
    assert reading.flow.note and "input required" in reading.flow.note
    # hydro on, with the reach proposal on by default: the switch's words
    assert out.output.code_version == "block5/33"
    # the water lines were read and none in reach is read: a supported empty search
    assert reading.status == "no_stream" and reading.flag.value is False


def test_a_failed_water_read_and_an_all_nan_dem_are_not_evaluated_nor_cached(site: Any) -> None:
    """Block 5's other fields are as with the inputs read."""
    _, read = _block5_of(site, RunParams(assumptions=ON))
    failed: Future[Any] = Future()
    failed.set_exception(OSError("the water read failed"))
    blank = Artefact(
        payload=RasterWindow(
            data=np.full((4, 4), np.nan),
            transform=(1 / 3600, 0.0, 0.0, 0.0, -1 / 3600, 0.0),
            crs="EPSG:4326",
        ),
        provenance=(),
        status=Status.UNAVAILABLE,
        note="no DEM tile",
    )
    no_tile: Future[Any] = Future()
    no_tile.set_result(blank)
    # one stream through the site, not marked intermittent, so the DEM is needed
    line = shapely.LineString(
        [(synthetic.LON0 - 0.01, synthetic.LAT0), (synthetic.LON0 + 0.01, synthetic.LAT0)]
    )
    stream = FeatureSet(
        geometry=np.asarray([line], dtype=object),
        columns={
            "class": np.asarray(["stream"], dtype=object),
            "is_intermittent": np.asarray([False], dtype=object),
        },
    )
    lines: Future[Any] = Future()
    lines.set_result(Artefact(payload=stream, provenance=()))
    for fetched, said in (
        ({"water_hydro": failed}, "water lines were not read"),
        ({"water_hydro": lines, "dem_hydro": no_tile}, "no DEM tile"),
    ):
        _, out = _block5_of(site, RunParams(assumptions=ON), fetched)
        reading = out.output.hydro
        assert reading is not None and reading.status == "not_evaluated", fetched
        assert reading.flag.value is None and reading.flag.status == Status.UNAVAILABLE
        assert reading.reason is not None and said in reading.reason
        assert any("not evaluated" in w for w in out.output.warnings)
        assert out.cache is False and read.cache is True
        a, b = out.output.model_dump(mode="json"), read.output.model_dump(mode="json")
        for k in ("hydro", "warnings"):
            a.pop(k, None)
            b.pop(k, None)
        # the reaches reading names the DEM it read among its sources: the fixture's tile
        # was read for `read` and none for the blank window
        for d in (a, b):
            (d.get("hydro_reaches") or {}).pop("sources", None)
        assert a == b
