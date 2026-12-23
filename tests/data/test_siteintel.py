"""Tests of siteintel."""

from __future__ import annotations

import gzip
import importlib.util
import sys
from pathlib import Path
from typing import Any

import httpx
import pyarrow.parquet as pq
import pytest
from shapely.geometry import box

from gisele.data import siteintel as si
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue
from gisele.data.mirror import siteintel as ms
from gisele.data.storage import LocalStore

LON, LAT = 39.0, -13.0  # northern Mozambique
DEG_KM = 111.32  # km per degree of latitude, near enough for the test's rings
TOKEN = "t0k3n-not-real"


@pytest.fixture
def store(tmp_path: Path) -> LocalStore:
    MEMO.clear()
    return LocalStore(tmp_path / "bucket")


def _ctx(store: LocalStore) -> DataContext:
    return DataContext(public=store, catalogue=Catalogue())


def _cell(radio: str, cell: int, lon: float, lat: float) -> str:
    # radio,mcc,net,area,cell,unit,lon,lat,range,samples,changeable,created,updated,avg
    return f"{radio},643,4,100,{cell},0,{lon},{lat},1000,3,1,1482287973,1750756141,0"


def _ocid_file(tmp_path: Path, lines: list[str]) -> Path:
    path = tmp_path / "643.csv.gz"
    path.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), mtime=1793152206))
    return path


# cells north of the site's 0.01 degree box, at about 2, 4, 7 and 30 km from its edge, and
# one far outside Mozambique's box
CELLS = [
    _cell("GSM", 1, LON, LAT + 0.01 + 2 / DEG_KM),
    _cell("UMTS", 2, LON, LAT + 0.01 + 4 / DEG_KM),
    _cell("GSM", 3, LON, LAT + 0.01 + 7 / DEG_KM),
    _cell("LTE", 4, LON, LAT + 0.01 + 30 / DEG_KM),
    _cell("GSM", 5, 0.0, 0.0),
]


def _mirror(store: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    monkeypatch.setattr(ms, "workdir", lambda: work)
    return ms.mirror_opencellid(
        store, "MOZ", files={643: _ocid_file(tmp_path, CELLS)}, log=lambda _: None
    )


def test_the_rows_are_typed_and_the_box_drops_misplaced_cells(tmp_path: Path) -> None:
    raw = _ocid_file(tmp_path, ["radio,mcc,net", *CELLS]).read_bytes()
    rows, outside = ms.opencellid_rows(raw, (29.0, -28.1, 42.2, -9.2))
    assert outside == 1 and len(rows) == 4
    assert rows[0]["radio"] == "GSM" and rows[0]["range_m"] == 1000
    assert rows[0]["created"] == "2016-12-21" and rows[0]["updated"] == "2025-06-24"
    assert ms._gzip_day(raw) == "2026-10-28"


def test_the_mirror_publishes_to_its_own_namespace_only(
    store: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _mirror(store, tmp_path, monkeypatch)
    entry = result["entries"][0]
    assert entry["dataset_id"] == "opencellid" and entry["version"] == "2026-10-28"
    assert entry["licence"] == "CC-BY-SA-4.0" and "OpenCelliD" in entry["attribution"]
    assert entry["extra"]["cells"] == 4 and entry["extra"]["outside_box"] == 1
    assert "token=" not in entry["notes"] and "token withheld" in entry["notes"]
    # the shared catalogue a run reads never sees it
    assert len(Catalogue.load(store)) == 0
    assert si.load_catalogue(store).current("opencellid", "MOZ") is not None
    cells = pq.read_table(work_file(tmp_path)).to_pylist()
    assert [c["cell"] for c in cells] == [1, 3, 4, 2]  # sorted by radio, then ids


def work_file(tmp_path: Path) -> Path:
    return tmp_path / "work" / "opencellid_cells.parquet"


def test_the_namespace_refuses_other_datasets(store: LocalStore) -> None:
    from gisele.core.types import Mode
    from gisele.data.catalogue import CatalogueEntry

    e = CatalogueEntry(
        dataset_id="ucdp-ged", version="x", mode=Mode.MIRROR, uri="u", format="parquet",
        licence="l", attribution="a",
    )  # fmt: skip
    with pytest.raises(ValueError, match="not a site intelligence dataset"):
        si.publish(store, [e])


def test_the_reader_measures_the_rings_from_the_polygon_edge(
    store: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mirror(store, tmp_path, monkeypatch)
    site = box(LON - 0.01, LAT - 0.01, LON + 0.01, LAT + 0.01)
    art = si.towers(_ctx(store), "MOZ", site)
    q = art.payload
    assert art.available and q is not None
    assert q["nearest_radio"] == "GSM" and abs(q["nearest_km"] - 2.0) < 0.05
    assert q["within"] == {"5": 2, "10": 3}
    assert q["by_radio"]["5"] == {"GSM": 1, "LTE": 0, "UMTS": 1}
    assert q["by_radio"]["10"] == {"GSM": 2, "LTE": 0, "UMTS": 1}
    assert q["cells_in_country"] == 4 and q["version"] == "2026-10-28"
    prov = art.provenance[0]
    assert prov.dataset_id == "opencellid" and prov.tag.value == "proxy"
    # inside the polygon reads 0 km
    inside = box(LON - 0.01, LAT, LON + 0.01, LAT + 0.01 + 3 / DEG_KM)
    assert si.towers(_ctx(store), "MOZ", inside).payload["nearest_km"] == 0.0  # type: ignore[index]


def test_no_mirror_reads_unavailable(store: LocalStore) -> None:
    art = si.towers(_ctx(store), "MOZ", box(LON, LAT, LON + 0.01, LAT + 0.01))
    assert not art.available and art.payload is None
    assert "no opencellid mirror for MOZ" in (art.note or "")


def test_the_download_never_shows_the_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged: list[str] = []

    def refused(method: str, url: str, **kw: Any) -> Any:
        raise httpx.ConnectError(f"cannot reach {url}?token={kw['params']['token']}")

    monkeypatch.setattr(ms.httpx, "stream", refused)
    with pytest.raises(RuntimeError) as err:
        ms._download_opencellid(643, TOKEN, tmp_path / "x.gz", logged.append)
    assert TOKEN not in str(err.value) and err.value.__cause__ is None
    assert all(TOKEN not in line for line in logged)

    class Body:
        status_code = 200

        def __enter__(self) -> Body:
            return self

        def __exit__(self, *a: Any) -> None:
            return None

        def iter_bytes(self, n: int) -> list[bytes]:
            return [f"INVALID_TOKEN {TOKEN}".encode()]

    monkeypatch.setattr(ms.httpx, "stream", lambda *a, **k: Body())
    with pytest.raises(RuntimeError) as err:
        ms._download_opencellid(643, TOKEN, tmp_path / "y.gz", logged.append)
    assert TOKEN not in str(err.value) and "INVALID_TOKEN" in str(err.value)


def test_the_mirror_needs_the_token_only_to_download(
    store: LocalStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ms, "workdir", lambda: Path("/nonexistent"))
    with pytest.raises(RuntimeError, match="OPENCELLID_TOKEN is not set"):
        ms.mirror_opencellid(store, "MOZ", token=None, log=lambda _: None)


def _code_versions() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts" / "code_versions.py"
    spec = importlib.util.spec_from_file_location("code_versions", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["code_versions"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_no_step_of_a_run_reads_the_site_intelligence_layers() -> None:
    """A run's key and outputs cannot depend on these mirrors: no step's code reaches them."""
    steps = _code_versions().build()["steps"]
    assert steps
    for name, step in steps.items():
        reads = set(step["reads"])
        assert "gisele.data.siteintel" not in reads, name
        assert "gisele.data.mirror.siteintel" not in reads, name


# Travel time to health care. A 0.1 degree surface around the site whose minutes grow eastward by 10
# a column, with the sea (no data) in the last column
def _surface(path: Path, walking: bool) -> Path:
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    arr = np.tile(np.arange(10, dtype=np.float32) * 10.0, (10, 1)) * (3.0 if walking else 1.0)
    arr[:, -1] = -9999.0
    profile = {
        "driver": "GTiff", "height": 10, "width": 10, "count": 1, "dtype": "float32",
        "crs": "EPSG:4326", "transform": from_origin(LON - 0.5, LAT + 0.5, 0.1, 0.1),
        "nodata": -9999.0,
    }  # fmt: skip
    with rasterio.open(path, "w", **profile) as ds:
        ds.write(arr, 1)
    return path


def _mirror_health(store: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    work = tmp_path / "hwork"
    work.mkdir(exist_ok=True)
    asked: list[str] = []

    def wcs(coverage: str, bounds: Any, path: Path, log: Any) -> Path:
        asked.append(coverage)
        return _surface(path, "Walking" in coverage)

    monkeypatch.setattr(ms, "workdir", lambda: work)
    monkeypatch.setattr(ms, "_get_wcs", wcs)
    result = ms.mirror_map_health(store, "MOZ", log=lambda _: None)
    assert asked == list(ms.MAP_COVERAGES.values())
    return result


def test_the_wcs_request_asks_for_the_country_box() -> None:
    p = ms._wcs_params("cov", (29.8, -27.3, 41.4, -10.0))
    assert ("coverageId", "cov") in p and ("format", "image/geotiff") in p
    assert ("subset", "Long(29.8,41.4)") in p and ("subset", "Lat(-27.3,-10)") in p


def test_the_health_mirror_and_reader(
    store: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entries = _mirror_health(store, tmp_path, monkeypatch)["entries"]
    assert [e["dataset_id"] for e in entries] == ["map-health-motorised", "map-health-walking"]
    assert all(e["licence"] == "CC-BY-3.0" and e["version"] == "202001" for e in entries)
    assert entries[0]["extra"]["valid_cells"] == 90
    assert len(Catalogue.load(store)) == 0  # never the shared catalogue
    # a polygon over columns 5 and 6 (50 and 60 minutes motorised)
    site = box(LON + 0.01, LAT - 0.19, LON + 0.19, LAT + 0.19)
    art = si.health_travel(_ctx(store), "MOZ", site)
    q = art.payload
    assert art.available and q is not None
    assert q["motorised"]["min"] == 50.0 and q["motorised"]["max"] == 60.0
    assert q["walking"]["median"] == 165.0 and q["motorised"]["cells"] == 8
    assert {p.dataset_id for p in art.provenance} == set(si.HEALTH.values())
    # smaller than a cell: the cell under the centroid
    tiny = box(LON + 0.021, LAT + 0.021, LON + 0.022, LAT + 0.022)
    small = si.health_travel(_ctx(store), "MOZ", tiny).payload
    assert small is not None and small["motorised"] == {
        "median": 50.0, "min": 50.0, "max": 50.0, "cells": 1
    }  # fmt: skip
    # the sea reads no value, not 0 minutes
    sea = box(LON + 0.41, LAT - 0.1, LON + 0.49, LAT + 0.1)
    assert si.health_travel(_ctx(store), "MOZ", sea).payload["motorised"] is None  # type: ignore[index]


def test_no_health_mirror_reads_unavailable(store: LocalStore) -> None:
    art = si.health_travel(_ctx(store), "MOZ", box(LON, LAT, LON + 0.01, LAT + 0.01))
    assert not art.available and "no map-health mirror" in (art.note or "")


# Water points and projects
WPDX_CSV = (
    "row_id,lat_deg,lon_deg,report_date,status_id,status_clean,water_tech_category,"
    "install_year,source\n"
    f"3,{LAT + 0.01 + 0.5 / DEG_KM},{LON},2020-03-01T00:00:00.000,Yes,Non-Functional,"
    "Hand Pump,2015,Village Water\n"
    f"1,{LAT + 0.01 + 3 / DEG_KM},{LON},2019-01-01T00:00:00.000,Unknown,Non-Functional,"
    "Motorized Pump,,Cowater\n"
    f"2,{LAT + 0.01 + 30 / DEG_KM},{LON},2021-01-01T00:00:00.000,No,Non-Functional,,,OCHA\n"
    f"4,,{LON},2021-01-01T00:00:00.000,No,Non-Functional,,,OCHA\n"
)


def _iati_csvs() -> tuple[str, str]:
    near, far = LAT + 0.01 + 4 / DEG_KM, LAT + 0.01 + 20 / DEG_KM
    head = (
        '"aid","reporting","reporting_ref","title","status_code","day_start","day_end",'
        '"location_name","location_longitude","location_latitude","location_precision"\n'
    )
    rows = [
        f'"A1","Org A","XM-A","Road works",2,19358,20089,"Vila",{LON},{near},1',
        f'"A1","Org A","XM-A","Road works",2,19358,20089,"Vila",{LON},{near},1',  # repeat
        f'"A2","Org B","XM-B","School",4,16801,17896,null,{LON},{far},2',
        f'"A3","Org B","XM-B","Vague",2,16801,17896,null,{LON},{near + 0.001},null',
    ]
    # 25 activities on one point: a placeholder, left out
    rows += [f'"P{i}","Org C","XM-C","Office",2,1,2,null,{LON},{near + 0.002},1' for i in range(25)]
    sectors = (
        '"aid","sector_group","sector_code","sector_percent"\n'
        '"A1","210","21020",60\n"A1","430","43040",40\n"A2","111","11120",100\n'
    )
    return head + "\n".join(rows) + "\n", sectors


def test_wpdx_rows_are_typed_and_pointless_rows_dropped() -> None:
    rows = ms.wpdx_rows(WPDX_CSV)
    assert [r["row_id"] for r in rows] == [3, 1, 2]
    assert rows[0]["report_date"] == "2020-03-01" and rows[0]["install_year"] == 2015
    assert rows[1]["install_year"] is None and rows[2]["water_tech_category"] is None


def test_iati_rows_keep_one_row_per_activity_and_point() -> None:
    rows = ms.iati_rows(*_iati_csvs())
    a1 = [r for r in rows if r["aid"] == "A1"]
    assert len(a1) == 1 and a1[0]["sector_code"] == "21020" and a1[0]["shared_by"] == 1
    assert a1[0]["start"] == "2023-01-01" and a1[0]["status_code"] == 2
    a2 = next(r for r in rows if r["aid"] == "A2")
    assert a2["location_name"] is None and a2["precision"] == 2
    assert next(r for r in rows if r["aid"] == "A3")["precision"] is None
    assert next(r for r in rows if r["aid"] == "P0")["shared_by"] == 25


def test_the_water_and_projects_mirrors_and_readers(
    store: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "wwork"
    work.mkdir()
    locations, sectors = _iati_csvs()

    def text(url: str, params: dict[str, str], log: Any) -> str:
        if url == ms.WPDX_URL:
            assert params["$where"] == "clean_country_id='MOZ'"
            return WPDX_CSV
        return locations if params["from"].startswith("act,location") else sectors

    class Meta:
        def json(self) -> dict[str, Any]:
            return {"rowsUpdatedAt": 1793177519}

    monkeypatch.setattr(ms, "workdir", lambda: work)
    monkeypatch.setattr(ms, "_get_text", text)
    monkeypatch.setattr(ms.httpx, "get", lambda *a, **k: Meta())
    w = ms.mirror_wpdx(store, "MOZ", log=lambda _: None)["entries"][0]
    assert w["version"] == "2026-10-28" and w["extra"] == {"points": 3, "status_id_yes": 1}
    p = ms.mirror_iati(store, "MOZ", log=lambda _: None)["entries"][0]
    assert p["extra"] == {"activity_points": 28, "activities": 28}
    assert len(Catalogue.load(store)) == 0  # never the shared catalogue

    site = box(LON - 0.01, LAT - 0.01, LON + 0.01, LAT + 0.01)
    q = si.water_points(_ctx(store), "MOZ", site).payload
    assert q is not None and abs(q["nearest_km"] - 0.5) < 0.05
    assert q["nearest_tech"] == "Hand Pump" and q["nearest_reported"] == "2020-03-01"
    assert q["rings"]["1"] == {"points": 1, "reported_working": 1, "by_tech": {"Hand Pump": 1}}
    assert q["rings"]["5"]["points"] == 2 and q["rings"]["5"]["reported_working"] == 1
    assert q["rings"]["5"]["by_tech"] == {"Hand Pump": 1, "Motorized Pump": 1}

    r = si.projects(_ctx(store), "MOZ", site).payload
    assert r is not None
    # A3 has no precision and the 25 P activities share a placeholder point: both left out
    assert r["rings"]["10"] == {"activities": 1, "by_status": {"implementation": 1}}
    assert r["rings"]["25"] == {
        "activities": 2, "by_status": {"closed": 1, "implementation": 1}
    }  # fmt: skip
    first = r["nearest"][0]
    assert first["aid"] == "A1" and first["status"] == "implementation"
    assert first["sector"] == "21020" and abs(first["km"] - 4.0) < 0.1
    assert first["link"].endswith("aid=A1") and [n["aid"] for n in r["nearest"]] == ["A1", "A2"]
    assert r["kept_rows"] == 2 and r["rows_in_box"] == 28


def test_no_water_or_projects_mirror_reads_unavailable(store: LocalStore) -> None:
    g = box(LON, LAT, LON + 0.01, LAT + 0.01)
    assert not si.water_points(_ctx(store), "MOZ", g).available
    assert not si.projects(_ctx(store), "MOZ", g).available
