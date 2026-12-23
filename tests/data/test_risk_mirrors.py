"""Block 10's hazard mirrors and their readers, offline: the IBTrACS winds kept by agency and read
on one 10-minute basis, the UCDP candidate events kept at their latest version, and UCDP's location
precision carried to the count."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.data import layout
from gisele.data import risks as dr
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue
from gisele.data.mirror import risks as mr
from gisele.data.mirror.common import entry_for
from gisele.data.storage import LocalStore

LON, LAT = 39.0, -15.0  # a point in northern Mozambique
HEAD = (
    "SID,SEASON,NUMBER,BASIN,SUBBASIN,NAME,ISO_TIME,NATURE,LAT,LON,WMO_WIND,WMO_PRES,"
    "WMO_AGENCY,TRACK_TYPE,DIST2LAND,LANDFALL,IFLAG,USA_AGENCY,USA_ATCF_ID,USA_LAT,USA_LON,"
    "USA_RECORD,USA_SSHS,USA_WIND,REUNION_LAT,REUNION_LON,REUNION_TYPE,REUNION_WIND"
)


def _ibtracs_csv(points: list[dict[str, str]]) -> str:
    cols = HEAD.split(",")
    lines = [HEAD, ",".join("" for _ in cols)]  # the units row
    for p in points:
        lines.append(",".join(p.get(c, "") for c in cols))
    return "\n".join(lines) + "\n"


def _point(sid: str, name: str, wmo: str, agency: str, usa: str, reunion: str) -> dict[str, str]:
    return {
        "SID": sid,
        "SEASON": "2022",
        "NAME": name,
        "ISO_TIME": "2022-03-11 00:00:00",
        "LAT": str(LAT + 0.3),
        "LON": str(LON + 0.3),
        "WMO_WIND": wmo,
        "WMO_AGENCY": agency,
        "TRACK_TYPE": "main",
        "USA_WIND": usa,
        "REUNION_WIND": reunion,
    }


POINTS = [
    _point("2022066S12049", "GOMBE", "", "", "70", "50"),
    _point("2019063S18038", "IDAI", "90", "reunion", "105", "90"),
]


def _publish_table(store: LocalStore, dataset: str, version: str, table: pa.Table) -> None:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    key = layout.extract("MOZ", dataset, version, f"{dataset}.parquet")
    store.put_bytes(key, sink.getvalue())
    path = store.root / key
    entry = entry_for(dataset, version, "MOZ", store, key, Path(path), "parquet", None, None)
    dr.publish(store, [entry])


@pytest.fixture
def store(tmp_path: Path) -> LocalStore:
    MEMO.clear()
    return LocalStore(tmp_path)


def _ctx(store: LocalStore) -> DataContext:
    return DataContext(public=store, catalogue=Catalogue())


def test_the_mirror_keeps_each_agency_wind_apart() -> None:
    """WMO_WIND with WMO_AGENCY, REUNION_WIND, USA_WIND and TRACK_TYPE, no merged wind."""
    rows = mr._ibtracs_rows(io.StringIO(_ibtracs_csv(POINTS)), (30.0, -30.0, 45.0, -5.0))
    gombe, idai = rows
    assert "wind_kt" not in gombe
    assert np.isnan(gombe["wmo_wind_kt"]) and gombe["wmo_agency"] == ""
    assert gombe["usa_wind_kt"] == 70.0 and gombe["reunion_wind_kt"] == 50.0
    assert gombe["track_type"] == "main"
    assert idai["wmo_wind_kt"] == 90.0 and idai["wmo_agency"] == "reunion"


def test_the_reader_reads_one_ten_minute_basis(store: LocalStore) -> None:
    """The WMO agency's wind, else La Réunion's; the USA 1-minute wind beside it."""
    rows = mr._ibtracs_rows(io.StringIO(_ibtracs_csv(POINTS)), (30.0, -30.0, 45.0, -5.0))
    _publish_table(store, "ibtracs-si", mr.IBTRACS_VERSION, pa.Table.from_pylist(rows))
    q = dr.cyclone_points(_ctx(store), "MOZ", LON, LAT, 100.0).payload
    assert q is not None and q["basis"] == dr.BASIS_10MIN
    assert q["wind_kt"].tolist() == [50.0, 90.0]  # Gombe: La Réunion's, not the USA 70 kt
    assert q["wind_1min_kt"].tolist() == [70.0, 105.0]
    assert q["track_type"].tolist() == ["main", "main"]


def test_a_wmo_wind_from_a_one_minute_agency_is_not_ten_minute() -> None:
    t = pa.table(
        {
            "wmo_wind_kt": [80.0, 80.0],
            "wmo_agency": ["hurdat_atl", "reunion"],
            "reunion_wind_kt": [np.nan, np.nan],
            "usa_wind_kt": [80.0, 85.0],
        }
    )
    wind10, wind1, basis = dr.ten_minute_wind(t)
    assert basis == dr.BASIS_10MIN
    assert np.isnan(wind10[0]) and wind10[1] == 80.0
    assert wind1.tolist() == [80.0, 85.0]


def test_only_reunion_wmo_winds_supply_the_tropical_basis() -> None:
    t = pa.table(
        {
            "wmo_wind_kt": [90.0, 90.0, np.nan, 0.0],
            "wmo_agency": ["tokyo", " REUNION ", "reunion", "reunion"],
            "reunion_wind_kt": [50.0, 50.0, 64.0, 50.0],
            "usa_wind_kt": [100.0] * 4,
        }
    )
    wind10, wind1, basis = dr.ten_minute_wind(t)
    assert wind10.tolist() == [50.0, 90.0, 64.0, 0.0]
    assert wind1.tolist() == [100.0] * 4 and basis == dr.BASIS_10MIN


def test_a_mirror_from_before_reads_as_mixed(store: LocalStore) -> None:
    old = pa.table(
        {
            "sid": ["2022066S12049"],
            "season": [2022],
            "name": ["GOMBE"],
            "iso_time": ["2022-03-11 00:00:00"],
            "lat": [LAT + 0.3],
            "lon": [LON + 0.3],
            "wind_kt": [70.0],
        }
    )
    _publish_table(store, "ibtracs-si", "v04r01", old)
    q = dr.cyclone_points(_ctx(store), "MOZ", LON, LAT, 100.0).payload
    assert q is not None and q["basis"] == dr.BASIS_MIXED
    assert q["wind_kt"].tolist() == [70.0] and np.isnan(q["wind_1min_kt"][0])


def _ev(i: str, day: str, deaths: int = 1, prec: int = 1) -> dict[str, Any]:
    return {
        "id": i,
        "type_of_violence": 1,
        "date_start": day,
        "latitude": LAT,
        "longitude": LON,
        "best": deaths,
        "country": "Mozambique",
        "where_prec": prec,
    }


def test_ucdp_keeps_the_latest_version_of_each_event() -> None:
    """A later candidate file's revision replaces an earlier copy; the release keeps its own row; an
    event only a later file carries is kept."""
    release = [_ev("100", "2025-12-30", deaths=3)]
    c1 = [_ev("200", "2026-01-05", deaths=1, prec=4), _ev("100", "2025-12-30", deaths=9)]
    c2 = [_ev("200", "2026-01-05", deaths=6, prec=2), _ev("300", "2026-02-01")]
    rows = mr.merge_ged(release, [c1, c2])
    by = {r["id"]: r for r in rows}
    assert [r["id"] for r in rows] == ["100", "200", "300"]
    assert by["200"]["best"] == 6 and by["200"]["where_prec"] == 2  # the revision, not the first
    assert by["100"]["best"] == 3  # the release's row


def test_the_conflict_reader_passes_the_location_precision(store: LocalStore) -> None:
    """Where_prec reaches the count."""
    rows = mr.merge_ged([], [[_ev("1", "2026-01-01", prec=1), _ev("2", "2026-02-01", prec=4)]])
    # a version with no "+", which a file URI would escape
    _publish_table(store, "ucdp-ged", "26.1-test", pa.Table.from_pylist(rows))
    q = dr.conflict_events(_ctx(store), "MOZ", LON, LAT, 50.0).payload
    assert q is not None
    assert q["where_prec"].tolist() == [1, 4]
    assert q["latest"] == "2026-02-01"


def test_the_ged_rows_keep_where_prec() -> None:
    text = (
        "id,type_of_violence,date_start,latitude,longitude,best,country,where_prec\n"
        f"7,1,2026-03-01 00:00:00.000,{LAT},{LON},2,Mozambique,3\n"
    )
    (row,) = mr._ged_rows(io.StringIO(text), (30.0, -30.0, 45.0, -5.0))
    assert row["where_prec"] == 3 and row["date_start"] == "2026-03-01"


def test_ucdp_mirror_uses_consolidated_then_later_revisions(
    store: LocalStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = [
        _ev("released", "2025-12-01", deaths=3),
        {**_ev("released-outside", "2025-12-02"), "longitude": 0.0},
    ]
    consolidated = [
        _ev("624127", "2026-06-01"),
        _ev("revised", "2026-06-02", prec=4),
        _ev("moved", "2026-06-03"),
        _ev("released", "2025-12-01", deaths=99),
        _ev("released-outside", "2025-12-02"),
    ]
    july = [_ev("revised", "2026-06-02", deaths=7, prec=2)]
    august = [{**_ev("moved", "2026-06-03"), "longitude": 0.0}]
    sources = [release, consolidated, july, august]
    downloaded: list[str] = []

    def get(url: str, path: Path, log: Any) -> Path:
        rows = sources[len(downloaded)]
        downloaded.append(url)
        text = ",".join(mr.GED_COLUMNS) + "\n"
        text += "".join(",".join(str(r[k]) for k in mr.GED_COLUMNS) + "\n" for r in rows)
        if url == mr.GED_URL:
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("ged.csv", text)
        else:
            path.write_text(text)
        return path

    monkeypatch.setattr(mr, "workdir", lambda: tmp_path)
    monkeypatch.setattr(mr, "_get", get)
    result = mr.mirror_ucdp(store, log=lambda _: None)
    rows = pq.read_table(tmp_path / "ucdp_ged.parquet").to_pylist()
    by = {r["id"]: r for r in rows}
    assert len(rows) == len(by) == 3
    assert set(by) == {"released", "624127", "revised"}
    assert by["released"]["best"] == 3
    assert by["revised"]["best"] == 7 and by["revised"]["where_prec"] == 2
    assert downloaded[1].endswith("GEDEvent_v26_01_26_06.csv")
    assert downloaded[2:] == [
        "https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_0_7.csv",
        "https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_0_8.csv",
    ]
    assert result["entries"][0]["version"] == mr.GED_VERSION


def test_an_empty_ucdp_mirror_is_not_a_zero_event_assessment(store: LocalStore) -> None:
    table = pa.table({"longitude": pa.array([], type=pa.float64())})
    _publish_table(store, "ucdp-ged", "empty", table)
    assert dr.conflict_events(_ctx(store), "MOZ", LON, LAT).payload is None
