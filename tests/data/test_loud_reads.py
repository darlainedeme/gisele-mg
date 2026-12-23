"""A data source that fails to load fails the run loudly, naming it: HREA, the RAMP archetype
library, the history series and the relative wealth index raise `SourceUnreadable` on a read error,
where they used to return a quiet "unavailable". "No data here" (no catalogue entry, a point outside
the raster) keeps its status. Offline."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.core.types import Mode, Status
from gisele.data import adapters, raster, reads, wealth
from gisele.data import history as dh
from gisele.data import precompute as pc
from gisele.data.adapters import MEMO, DataContext
from gisele.data.archetypes import RAMP
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.reads import SourceUnreadable, read_or_fail
from gisele.data.storage import NotFound
from tests.fixtures import synthetic
from tests.fixtures.synthetic import LAT0, LON0


@pytest.fixture(autouse=True)
def no_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reads, "READ_BACKOFF_S", ())
    MEMO.clear()


@pytest.fixture
def ctx(tmp_path: Path) -> DataContext:
    return synthetic.build(tmp_path)


def _broken(*_: Any, **__: Any) -> Any:
    raise OSError("connection reset")


def test_a_read_is_asked_again_then_fails_naming_the_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reads, "READ_BACKOFF_S", (5.0, 15.0))
    waited: list[float] = []
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("timed out")
        return "read"

    assert read_or_fail("HREA MOZ 2020", flaky, sleep=waited.append) == "read"
    assert waited == [5.0, 15.0]
    calls["n"] = -10
    with pytest.raises(SourceUnreadable, match=r"^HREA MOZ 2020 could not be read: OSError"):
        read_or_fail("HREA MOZ 2020", flaky, sleep=waited.append)


def test_an_object_missing_from_the_store_fails_at_once() -> None:
    waited: list[float] = []

    def gone() -> None:
        raise NotFound("tables/ramp/x.parquet")

    with pytest.raises(SourceUnreadable, match="NotFound"):
        read_or_fail("the RAMP archetype library", gone, sleep=waited.append)
    assert waited == []


def test_hrea_fails_the_site_naming_hrea(ctx: DataContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """The live attributes of a site (and a precompute partition, the same `_windows`) fail
    when HREA cannot be read; before, every building read as dark."""
    monkeypatch.setattr(raster, "read_window", _broken)
    with pytest.raises(SourceUnreadable, match=r"^HREA MOZ 2020 could not be read"):
        adapters.HREA.fetch_bounds(ctx, (LON0, LAT0, LON0 + 0.01, LAT0 + 0.01), "MOZ", None)
    inputs = pc.load_inputs(ctx, "MOZ")
    poly = shapely.box(LON0 - 0.002, LAT0 - 0.002, LON0 + 0.002, LAT0 + 0.002)
    with pytest.raises(SourceUnreadable, match="HREA"):
        pc.live_attributes(inputs, poly)


def test_hrea_outside_its_coverage_is_no_data_not_an_error(ctx: DataContext) -> None:
    far = (LON0 + 5.0, LAT0 + 5.0, LON0 + 5.01, LAT0 + 5.01)  # off the fixture's raster
    art = adapters.HREA.fetch_bounds(ctx, far, "MOZ", None)
    assert art.status == Status.COMPUTED
    win = art.payload
    assert win.nodata is not None and np.all(win.data == win.nodata)


def test_ramp_in_the_catalogue_but_unreadable_fails(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(type(RAMP), "_read", lambda self, c, f: _broken())
    with pytest.raises(SourceUnreadable, match=r"^the RAMP archetype library .* could not be read"):
        RAMP.fetch(ctx, -23.357, 33.114, "MOZ")


def test_ramp_not_in_the_catalogue_is_still_unavailable(ctx: DataContext) -> None:
    bare = DataContext(public=ctx.public, catalogue=Catalogue())
    art = RAMP.fetch(bare, -23.357, 33.114, "MOZ")
    assert art.status == Status.UNAVAILABLE and art.payload is None


def _entry(dataset_id: str, version: str, uri: str) -> CatalogueEntry:
    return CatalogueEntry(
        dataset_id=dataset_id,
        version=version,
        iso3="MOZ",
        mode=Mode.MIRROR,
        uri=uri,
        format="cog",
        licence="CC-BY-4.0",
        attribution="test",
        checksum="sha256:" + "0" * 64,
    )


def test_a_history_series_that_cannot_be_read_fails(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    hctx = DataContext(
        public=ctx.public,
        catalogue=Catalogue([_entry("ghsl-built-s", "R2023A", "file:///no/such/series.tif")]),
    )
    with pytest.raises(SourceUnreadable, match=r"^ghsl-built-s MOZ could not be read"):
        dh.GHSL_BUILT.fetch(hctx, (LON0, LAT0, LON0 + 0.01, LAT0 + 0.01), "MOZ")
    # not mirrored for the country: no data, as before
    none = dh.GHSL_BUILT.fetch(
        DataContext(public=ctx.public, catalogue=Catalogue()), (0, 0, 1, 1), "MOZ"
    )
    assert none.status == Status.UNAVAILABLE


def test_a_history_year_of_hrea_that_cannot_be_read_fails(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before, a year that failed dropped out of the lit history without a word."""
    monkeypatch.setattr(raster, "read_window", _broken)
    lon, lat = np.array([LON0]), np.array([LAT0])
    with ThreadPoolExecutor(2) as pool, pytest.raises(SourceUnreadable, match=r"HREA MOZ 2020"):
        dh.hrea_scores(ctx, (LON0, LAT0, LON0 + 0.01, LAT0 + 0.01), "MOZ", lon, lat, pool)


def test_open_buildings_tiles_that_cannot_be_read_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both Open Buildings readers: a tile that fails no longer leaves its year empty."""
    import pyarrow as pa

    index = pa.table(
        {
            "url": ["gs://tile-2020.tif"],
            "year": [2020],
            "epsg": [32736],
            "x0": [600_000.0],
            "y0": [7_420_600.0],
            "x1": [600_200.0],
            "y1": [7_420_800.0],
            "lon0": [33.9],
            "lat0": [-23.4],
            "lon1": [34.2],
            "lat1": [-23.2],
        }
    )
    monkeypatch.setattr(
        dh, "ob_index", lambda c, iso3: (index, _entry("ob-temporal", "v1", "gs://index"))
    )
    monkeypatch.setattr(dh, "_ob_read", _broken)
    hctx = DataContext(public=None, catalogue=Catalogue())
    from pyproj import Transformer

    lon, lat = Transformer.from_crs(32736, 4326, always_xy=True).transform(600_100.0, 7_420_700.0)
    with ThreadPoolExecutor(2) as pool:
        with pytest.raises(SourceUnreadable, match=r"Open Buildings 2\.5D Temporal 2020 tile"):
            dh.ob_first_seen(hctx, np.array([lon]), np.array([lat]), "MOZ", pool, 0.5)
        poly = shapely.Point(lon, lat).buffer(0.0003)
        with pytest.raises(SourceUnreadable, match=r"Open Buildings 2\.5D Temporal 2020 tile"):
            dh.ob_counts(hctx, poly, "MOZ", pool)


def test_the_wealth_index_registered_but_unreadable_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    rctx = DataContext(
        public=None,
        catalogue=Catalogue([_entry(wealth.RWI_ID, "2021", "https://example.org/moz.csv")]),
    )
    monkeypatch.setattr(
        rctx, "entry", lambda dataset_id, iso3: rctx.catalogue.current(dataset_id, iso3)
    )
    import httpx

    monkeypatch.setattr(httpx, "get", _broken)
    with pytest.raises(
        SourceUnreadable, match=r"^the relative wealth index MOZ 2021 could not be read"
    ):
        wealth.read_rwi(rctx, "MOZ")
    # not registered for the country: no data, as before
    bare = DataContext(public=None, catalogue=Catalogue())
    assert wealth.read_rwi(bare, "MOZ").status == Status.UNAVAILABLE


def test_hdx_answering_with_an_empty_page_is_named_and_the_cache_is_read_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The run fails naming HDX, never claiming the file changed; a copy in the private cache with
    the registered hash is read without asking HDX; `cache_rwi` takes only the registered file."""
    import hashlib

    import httpx

    from gisele.data.cache import Cache
    from gisele.data.storage import LocalStore

    body = b"latitude,longitude,rwi,error\n-13.1,39.2,-0.42,0.51\n"
    sha = hashlib.sha256(body).hexdigest()
    entry = _entry(wealth.RWI_ID, "2021", "https://example.org/moz.csv").model_copy(
        update={"checksum": f"sha256:{sha}"}
    )
    store = LocalStore(root=tmp_path)
    rctx = DataContext(public=None, catalogue=Catalogue([entry]), point_cache=Cache(store))
    monkeypatch.setattr(
        rctx, "entry", lambda dataset_id, iso3: rctx.catalogue.current(dataset_id, iso3)
    )

    class _Challenge:
        status_code = 202
        content = b""

        def raise_for_status(self) -> None:
            return None

    calls: list[str] = []

    def _hdx(url: str, **_kw: Any) -> _Challenge:
        calls.append(url)
        return _Challenge()

    monkeypatch.setattr(httpx, "get", _hdx)
    adapters.MEMO.clear()
    with pytest.raises(SourceUnreadable, match=r"HDX did not serve the index file for MOZ"):
        wealth.read_rwi(rctx, "MOZ")
    assert calls == ["https://example.org/moz.csv"]
    # a copy with the registered hash in the private cache: HDX is never asked
    monkeypatch.setitem(wealth.RWI_FILES, "MOZ", ("2021", "https://example.org/moz.csv", sha))
    key = wealth.cache_rwi(store, "MOZ", body)
    assert key == wealth.rwi_cache_key("MOZ", "2021") == "cache/sources/meta-rwi/MOZ/2021.csv"
    adapters.MEMO.clear()
    calls.clear()
    got = wealth.read_rwi(rctx, "MOZ")
    assert got.payload is not None and calls == []
    # any other file is refused
    with pytest.raises(ValueError, match="not the registered index for MOZ"):
        wealth.cache_rwi(store, "MOZ", body + b"x")
