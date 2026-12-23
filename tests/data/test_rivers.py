"""The private river tables reader (its first part): checked against each manifest's sha256, joined
by reach ID in one order, queried by box, never from the public bucket."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.types import Status
from gisele.data import rivers
from gisele.data.adapters import DataContext
from gisele.data.cache import Cache
from gisele.data.catalogue import Catalogue
from gisele.data.storage import LocalStore


def _parquet(table: pa.Table) -> bytes:
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def _seed(store: LocalStore, iso3: str = "MOZ", atlas_ids: list[int] | None = None) -> None:
    lines = [
        shapely.LineString([(36.29, -16.23), (36.30, -16.24)]),  # near the site
        shapely.LineString([(33.0, -20.0), (33.1, -20.1)]),  # far away
        shapely.LineString([(36.25, -16.20), (36.35, -16.30)]),  # crosses the box
    ]
    ids = [11315195, 2, 11315303]
    rivers_t = pa.table(
        {
            "HYRIV_ID": pa.array(ids, pa.int64()),
            "NEXT_DOWN": pa.array([0, 0, 11315195], pa.int64()),
            "MAIN_RIV": pa.array([11371100, 2, 11371100], pa.int64()),
            "LENGTH_KM": [1.5, 2.0, 3.1],
            "UPLAND_SKM": [3851.7, 12.0, 13.4],
            "ORD_STRA": pa.array([5, 1, 1], pa.int16()),
            "DIS_AV_CMS": [0.0, 0.1, 0.119],
            "geometry": shapely.to_wkb(lines),
        }
    )
    atlas_t = pa.table(
        {
            "HYRIV_ID": pa.array(atlas_ids or ids, pa.int32()),
            "dis_m3_pyr": pa.array([0.0, 0.1, 0.119], pa.float32()),
            "dis_m3_pmn": pa.array([0.0, 0.01, 0.014], pa.float32()),
            "dis_m3_pmx": pa.array([48.221, 0.3, 0.354], pa.float32()),
            "sgr_dk_rav": pa.array([10, 50, 120], pa.int16()),
        }
    )
    for ds, table in ((rivers.HYDRORIVERS, rivers_t), (rivers.RIVERATLAS, atlas_t)):
        body = _parquet(table)
        store.put_bytes(rivers.key(ds, iso3, f"{ds}.parquet"), body)
        manifest = {"version": rivers.VERSION, "sha256": hashlib.sha256(body).hexdigest()}
        store.put_bytes(rivers.key(ds, iso3, "manifest.json"), json.dumps(manifest).encode())


def _ctx(store: LocalStore | None) -> DataContext:
    return DataContext(
        public=None, catalogue=Catalogue(), point_cache=Cache(store) if store else None
    )


def test_the_reaches_in_a_box_come_with_both_tables_and_their_provenance(tmp_path: Path) -> None:
    rivers._MEMO.clear()
    store = LocalStore(root=tmp_path)
    _seed(store)
    got = rivers.reaches_in(_ctx(store), "moz", (36.28, -16.25, 36.31, -16.22))
    assert got.status == Status.COMPUTED and got.payload is not None
    fs = got.payload
    assert fs.column("HYRIV_ID").tolist() == [11315195, 11315303]
    assert fs.column("dis_m3_pmx").tolist()[0] == float(__import__("numpy").float32(48.221))
    assert fs.column("UPLAND_SKM").tolist() == [3851.7, 13.4]
    assert {p.dataset_id for p in got.provenance} == {"hydrorivers", "riveratlas"}
    assert all(p.checksum and p.checksum.startswith("sha256:") for p in got.provenance)
    assert all("cache/sources/" in (p.uri or "") for p in got.provenance)
    d = rivers.digest(_ctx(store), "MOZ")
    assert d is not None and len(d) == 64


def test_a_file_that_fails_its_manifest_is_unavailable_and_says_so(tmp_path: Path) -> None:
    rivers._MEMO.clear()
    store = LocalStore(root=tmp_path)
    _seed(store)
    store.put_bytes(rivers.key("riveratlas", "MOZ", "riveratlas.parquet"), b"not the file")
    got = rivers.reaches_in(_ctx(store), "MOZ", (35.0, -17.0, 36.0, -16.0))
    assert got.status == Status.UNAVAILABLE and got.payload is None
    assert "riveratlas for MOZ" in (got.note or "") and "not read" in (got.note or "")
    assert rivers.digest(_ctx(store), "MOZ") is None


def test_tables_that_list_other_reaches_are_never_joined(tmp_path: Path) -> None:
    rivers._MEMO.clear()
    store = LocalStore(root=tmp_path)
    _seed(store, atlas_ids=[11315195, 11315303, 2])
    got = rivers.reaches_in(_ctx(store), "MOZ", (35.0, -17.0, 36.0, -16.0))
    assert got.status == Status.UNAVAILABLE and "same reaches" in (got.note or "")


def test_a_country_without_a_cut_or_a_profile_without_a_store_is_unavailable(
    tmp_path: Path,
) -> None:
    rivers._MEMO.clear()
    store = LocalStore(root=tmp_path)
    _seed(store)
    ken = rivers.reaches_in(_ctx(store), "KEN", (37.0, 0.0, 38.0, 1.0))
    assert ken.status == Status.UNAVAILABLE and "could not be read" in (ken.note or "")
    bare = rivers.reaches_in(_ctx(None), "MOZ", (35.0, -17.0, 36.0, -16.0))
    assert bare.status == Status.UNAVAILABLE and "no private store" in (bare.note or "")


def test_the_reader_never_names_the_public_bucket() -> None:
    src = Path(rivers.__file__).read_text(encoding="utf-8")
    assert "ctx.public" not in src and "public_store" not in src
