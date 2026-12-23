"""The wind reading's two reads. The atlas's 10 m and 50 m cells over a window, from the two mirrors
of one release, and the hourly wind of the solar typical year at a point: PVGIS's `WS10m` from the
solar year's own database, or NASA POWER's `WS50M` where the solar year is NASA POWER's, local
standard time, under its own cache key so the solar cache doesn't move."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from gisele.core.types import Mode
from gisele.data import layout, raster, resource
from gisele.data.adapters import DataContext
from gisele.data.cache import Cache
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.storage import LocalStore
from tests.fixtures.pvgis_fake import TMY_YEARS, FakeSolarApis, _tmy_hourly

LON0, LAT0 = 36.5, -15.2
CELL = 0.0025


def _atlas(root: Path, n: int = 40, release_50: str = "country_tifs_v4") -> DataContext:
    """Two atlas layers on the same 250 m grid: 10 m rising east, 50 m rising north."""
    store = LocalStore(root)
    west, north = LON0 - n / 2 * CELL, LAT0 + n / 2 * CELL
    transform = (CELL, 0.0, west, 0.0, -CELL, north)
    cols, rows = np.meshgrid(np.arange(n), np.arange(n))
    layers = {
        (resource.WIND_CELLS.id, 10): (2.0 + 0.01 * cols).astype(np.float32),
        (resource.WIND_ATLAS.id, 50): (3.5 + 0.02 * (n - rows)).astype(np.float32),
    }
    entries = []
    for (dataset, height), arr in layers.items():
        folder = release_50 if height == 50 else "country_tifs_v4"
        key = layout.extract("MOZ", dataset, folder, f"MOZ_wind-speed_{height}m.tif")
        (root / key).parent.mkdir(parents=True, exist_ok=True)
        raster.write_cog(str(root / key), arr, transform, "EPSG:4326", None, 256)
        entries.append(
            CatalogueEntry(
                dataset_id=dataset,
                version=folder,
                iso3="MOZ",
                released=folder,
                mode=Mode.MIRROR,
                uri=store.uri(key),
                format="cog",
                crs="EPSG:4326",
                licence="CC BY 4.0",
                attribution="Global Wind Atlas (test)",
                extra={"height_m": height},
            )
        )
    Catalogue(entries).publish(store)
    return DataContext(public=store, catalogue=Catalogue.load(store))


def test_the_cells_read_both_layers_at_each_10_m_cell(tmp_path: Path) -> None:
    ctx = _atlas(tmp_path)
    bounds = (LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
    a = resource.WIND_CELLS.fetch(ctx.for_run(), bounds, "MOZ")
    assert a.available
    c = a.payload
    assert c["cell_deg"] == pytest.approx(CELL)
    assert len(c["lon"]) == len(c["lat"]) == len(c["v10"]) == len(c["v50"]) > 0
    # each value is its layer's at the cell's centre
    west, north = LON0 - 20 * CELL, LAT0 + 20 * CELL
    col = np.floor((c["lon"] - west) / CELL).astype(int)
    row = np.floor((north - c["lat"]) / CELL).astype(int)
    assert np.allclose(c["v10"], 2.0 + 0.01 * col, atol=1e-5)
    assert np.allclose(c["v50"], 3.5 + 0.02 * (40 - row), atol=1e-5)
    assert {p.dataset_id for p in a.provenance} == {"global-wind-atlas-10m", "global-wind-atlas"}
    # the release each layer came from, for the reading to name
    assert c["releases"] == ["country_tifs_v4", "country_tifs_v4"]


def test_two_releases_are_never_read_together(tmp_path: Path) -> None:
    ctx = _atlas(tmp_path, release_50="country_tifs_v3")
    bounds = (LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
    a = resource.WIND_CELLS.fetch(ctx.for_run(), bounds, "MOZ")
    assert not a.available and "different releases" in (a.note or "")


def test_no_10_m_mirror_reads_unavailable(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    Catalogue([]).publish(store)
    ctx = DataContext(public=store, catalogue=Catalogue.load(store))
    a = resource.WIND_CELLS.fetch(ctx.for_run(), (LON0, LAT0, LON0 + 0.01, LAT0 + 0.01), "MOZ")
    assert not a.available and "10 m" in (a.note or "")


def test_the_hours_are_the_solar_years_months_local_time_and_cached_apart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.WIND_POINT, "http", fake)
    store = LocalStore(tmp_path)
    Catalogue([]).publish(store)
    ctx = DataContext(public=store, catalogue=Catalogue.load(store))
    ctx.point_cache = Cache(LocalStore(tmp_path / "points"))
    run = ctx.for_run()
    a = resource.WIND_POINT.fetch_point(run, LAT0, LON0, "MOZ", "PVGIS-SARAH3")
    assert a.available
    p = a.payload
    assert fake.params[-1]["raddatabase"] == "PVGIS-SARAH3"
    assert p["tmy_months"] == [{"month": m + 1, "year": y} for m, y in enumerate(TMY_YEARS)]
    # PVGIS's hours are UTC; shifted to local standard time as the PV year is
    utc = np.array([row["WS10m"] for row in _tmy_hourly(round(LAT0, 2), round(LON0, 2))])
    offset = resource.utc_offset("MOZ", LON0)
    assert p["utc_offset_h"] == offset == 2
    assert np.allclose(p["speed_ms"], np.roll(utc, offset), atol=1e-3)
    assert (p["height_m"], p["source"]) == (10, "pvgis")
    # cached under its own key, never the solar point's
    key = resource.WIND_POINT.key(LAT0, LON0, "PVGIS-SARAH3")
    assert key != resource.SOLAR.key("pvgis", *resource.point_key(LAT0, LON0))
    calls = len(fake.calls)
    again = resource.WIND_POINT.fetch_point(ctx.for_run(), LAT0, LON0, "MOZ", "PVGIS-SARAH3")
    assert len(fake.calls) == calls and again.payload == p


def test_nasa_powers_50_m_wind_is_the_fallback_with_a_missing_hour_kept_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.WIND_POINT, "http", fake)
    store = LocalStore(tmp_path)
    Catalogue([]).publish(store)
    ctx = DataContext(public=store, catalogue=Catalogue.load(store))
    ctx.point_cache = Cache(LocalStore(tmp_path / "points"))
    a = resource.WIND_POINT.fetch_power(ctx.for_run(), LAT0, LON0, "MOZ")
    p = a.payload
    assert "WS50M" in fake.params[-1]["parameters"]
    assert (p["height_m"], p["source"], p["year"]) == (50, "nasa-power", resource.POWER_YEAR)
    assert [x.dataset_id for x in a.provenance] == ["nasa-power"]
    # the -999 hour stays missing, shifted with the rest to local standard time
    assert p["speed_ms"][(5000 + p["utc_offset_h"]) % 8760] is None
    assert sum(v is None for v in p["speed_ms"]) == 1
    # its own key, apart from PVGIS's hours and the solar point's
    assert resource.WIND_POINT.key(LAT0, LON0, "nasa-power") != resource.WIND_POINT.key(
        LAT0, LON0, "PVGIS-SARAH3"
    )
    calls = len(fake.calls)
    resource.WIND_POINT.fetch_power(ctx.for_run(), LAT0, LON0, "MOZ")
    assert len(fake.calls) == calls


def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The atlas's terms forbid automatic access: any HTTP call from the mirror fails the test."""
    import httpx

    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("the wind mirror called the network")

    monkeypatch.setattr(httpx.Client, "get", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx, "get", refuse)


def _incoming(root: Path, folder: str, height: int, body: bytes) -> str:
    from gisele.data.mirror import wind as mirror

    key = f"{mirror.incoming_prefix('MOZ')}{folder}/{mirror.filename('MOZ', height)}"
    (root / key).parent.mkdir(parents=True, exist_ok=True)
    (root / key).write_bytes(body)
    return key


def test_the_10m_mirror_copies_the_hand_download_from_incoming_with_no_network_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from gisele.data.mirror import wind as mirror

    _no_network(monkeypatch)
    public, private = LocalStore(tmp_path / "public"), LocalStore(tmp_path / "private")
    incoming = _incoming(tmp_path / "private", "country_tifs_v4", 10, b"tif bytes, 10 m")
    out = mirror.run(public, "MOZ", log=lambda _m: None, height_m=10, private=private)
    key = layout.extract("MOZ", mirror.DATASET_10M, "country_tifs_v4", "MOZ_wind-speed_10m.tif")
    assert public.get_bytes(key) == b"tif bytes, 10 m"  # byte for byte
    entry = CatalogueEntry(**out["entries"][0])
    assert (entry.dataset_id, entry.version, entry.iso3) == (
        "global-wind-atlas-10m",
        "country_tifs_v4",
        "MOZ",
    )
    assert entry.checksum == "sha256:" + hashlib.sha256(b"tif bytes, 10 m").hexdigest()
    assert entry.extra["route"] == "hand download" and entry.extra["incoming_key"] == incoming
    assert entry.extra["source_url"] == "https://globalwindatlas.info/"
    assert "version 4.0" in entry.attribution and entry.licence == "CC-BY-4.0"
    assert "terms forbid automatic access" in (entry.notes or "")
    assert private.get_bytes(incoming) == b"tif bytes, 10 m"


def test_the_mirror_refuses_a_folder_of_another_release_or_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.data.mirror import wind as mirror

    _no_network(monkeypatch)
    public, private = LocalStore(tmp_path / "public"), LocalStore(tmp_path / "private")
    with pytest.raises(FileNotFoundError, match="downloaded by hand, never by script"):
        mirror.run(public, "MOZ", log=lambda _m: None, height_m=10, private=private)
    _incoming(tmp_path / "private", "country_tifs_v5", 10, b"tif")
    with pytest.raises(ValueError, match="not Global Wind Atlas release 4"):
        mirror.run(public, "MOZ", log=lambda _m: None, height_m=10, private=private)
    assert not any((tmp_path / "public").rglob("*.tif"))


def test_the_50m_layer_is_never_replaced_and_a_hand_download_is_checked_against_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from gisele.data.mirror import wind as mirror

    _no_network(monkeypatch)
    public, private = LocalStore(tmp_path / "public"), LocalStore(tmp_path / "private")
    with pytest.raises(ValueError, match="stays as stored"):
        mirror.run(public, "MOZ", log=lambda _m: None, height_m=50, private=private)
    stored = CatalogueEntry(
        dataset_id=mirror.DATASET,
        version="country_tifs_v4",
        iso3="MOZ",
        released="country_tifs_v4",
        retrieved="2026-09-25T16:06:42+00:00",
        mode=Mode.MIRROR,
        uri="store://x/extracts/MOZ/global-wind-atlas/country_tifs_v4/MOZ_wind-speed_50m.tif",
        format="cog",
        licence="CC-BY-4.0",
        attribution="Global Wind Atlas 3.0, ...",
        checksum="sha256:" + hashlib.sha256(b"the stored 50 m file").hexdigest(),
        size_bytes=20,
    )
    _incoming(tmp_path / "private", "country_tifs_v4", 50, b"the stored 50 m file")
    same = mirror.check_50m(private, stored, "MOZ", log=lambda _m: None)
    assert same["same"] is True and same["bytes"] == 20
    (tmp_path / "private" / same["incoming_key"]).write_bytes(b"another 50 m file")
    other = mirror.check_50m(private, stored, "MOZ", log=lambda _m: None)
    assert other["same"] is False
    assert not any((tmp_path / "public").rglob("*"))  # nothing written either way
