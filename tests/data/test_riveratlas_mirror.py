"""RiverATLAS's discharge (H01) and gradient (P03) columns joined to the country's HydroRIVERS cut
by reach ID, and kept in the private bucket only. Offline: the geodatabase's reader is replaced by a
hand-built table, and the reaches are the 10.8a test's hand-built cut."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.data.mirror import hydrorivers as hr
from gisele.data.mirror import riveratlas as ra
from gisele.data.sources import HYDROSHEDS_ATTRIBUTION, RIVERATLAS_ATTRIBUTION, source
from gisele.data.storage import LocalStore
from tests.data.test_hydrorivers_mirror import ZIP

RULED = ["HYRIV_ID", "dis_m3_pyr", "dis_m3_pmn", "dis_m3_pmx", "sgr_dk_rav"]


def _atlas(ids: list[int]) -> pa.Table:
    """A RiverATLAS-shaped table: the ruled columns at the file's types, and two columns the
    lead ruled out (an ODbL soil column and an elevation)."""
    n = len(ids)
    return pa.table(
        {
            "HYRIV_ID": pa.array(ids, type=pa.int32()),
            "NEXT_DOWN": pa.array([0] * n, type=pa.int32()),
            "dis_m3_pyr": pa.array([10.0 * i for i in ids], type=pa.float32()),
            "dis_m3_pmn": pa.array([1.0 * i for i in ids], type=pa.float32()),
            "dis_m3_pmx": pa.array([30.0 * i for i in ids], type=pa.float32()),
            "snd_pc_cav": pa.array([40] * n, type=pa.int16()),
            "ele_mt_cav": pa.array([300] * n, type=pa.int16()),
            "sgr_dk_rav": pa.array([5 * i for i in ids], type=pa.int16()),
        }
    )


def _reader(ids: list[int]) -> ra.Reader:
    def read(_path: Path) -> tuple[pa.Table, dict[str, Any]]:
        return _atlas(ids), {"layer": ra.LAYER, "layer_features": len(ids), "fake": True}

    return read


@pytest.fixture
def stores(tmp_path: Path) -> tuple[LocalStore, Path]:
    """A private store holding the 10.8a cut of the hand-built zip (reaches 1, 2 and 4), and a
    stand-in for the upload on disk."""
    private = LocalStore(tmp_path / "private")
    hr.run(private, "MOZ", log=lambda _m: None, zip_bytes=ZIP)
    upload = tmp_path / "RiverATLAS_Data_v10.gdb.zip"
    upload.write_bytes(b"a stand-in for the geodatabase zip")
    return private, upload


def test_only_the_ruled_columns_come_in() -> None:
    assert list(ra.COLUMNS) == RULED[1:]
    assert {c["group"] for c in ra.COLUMNS.values()} == {"H01", "P03"}
    assert set(ra.GROUPS) == {"H01", "P03"}
    assert {g["licence"] for g in ra.GROUPS.values()} == {"CC-BY-4.0"}
    assert "(semi-)arid" in ra.GROUPS["H01"]["note"]


def test_the_join_keeps_the_ruled_columns_in_the_reaches_order() -> None:
    out = ra.join(_atlas([99, 4, 3, 1, 2]), np.asarray([4, 1, 2]))
    assert out.column_names == RULED
    assert out.column("HYRIV_ID").to_pylist() == [4, 1, 2]
    assert out.schema.field("HYRIV_ID").type == pa.int64()
    assert out.column("dis_m3_pmn").to_pylist() == [4.0, 1.0, 2.0]
    assert out.column("sgr_dk_rav").to_pylist() == [20, 5, 10]
    # the file's own types otherwise, never a ruled-out column
    assert out.schema.field("dis_m3_pyr").type == pa.float32()
    assert out.schema.field("sgr_dk_rav").type == pa.int16()


def test_the_join_refuses_a_reach_it_cannot_find_once() -> None:
    with pytest.raises(ValueError, match="lacks 1 of the cut's 3 reaches"):
        ra.join(_atlas([1, 2]), np.asarray([1, 2, 4]))
    with pytest.raises(ValueError, match="repeats 1 of the cut's reach IDs"):
        ra.join(_atlas([1, 2, 2, 4]), np.asarray([1, 2, 4]))
    with pytest.raises(ValueError, match="the HydroRIVERS cut repeats a reach ID"):
        ra.join(_atlas([1, 2, 4]), np.asarray([1, 2, 2]))
    with pytest.raises(ValueError, match="RiverATLAS has no sgr_dk_rav"):
        ra.join(_atlas([1, 2, 4]).drop_columns(["sgr_dk_rav"]), np.asarray([1, 2, 4]))


def test_the_table_and_its_manifest_go_to_the_private_store_only(
    stores: tuple[LocalStore, Path],
) -> None:
    private, upload = stores
    m = ra.run(private, "MOZ", zip_path=upload, log=lambda _m: None, read=_reader([4, 3, 2, 1]))
    keys = sorted(
        p.relative_to(private.root).as_posix() for p in private.root.rglob("*") if p.is_file()
    )
    assert keys == [
        "cache/sources/hydrorivers/MOZ/v10/hydrorivers.parquet",
        "cache/sources/hydrorivers/MOZ/v10/manifest.json",
        "cache/sources/riveratlas/MOZ/v10/manifest.json",
        "cache/sources/riveratlas/MOZ/v10/riveratlas.parquet",
    ]
    assert json.loads(private.get_bytes(ra.private_key("MOZ", "manifest.json"))) == json.loads(
        json.dumps(m)
    )
    body = private.get_bytes(ra.private_key("MOZ"))
    assert hashlib.sha256(body).hexdigest() == m["sha256"] and len(body) == m["bytes"]
    back = pq.read_table(pa.BufferReader(body))
    # in the stored cut's own (Hilbert) order, reach for reach
    cut = pq.read_table(pa.BufferReader(private.get_bytes(hr.private_key("MOZ"))))
    assert back.column_names == RULED
    assert back.column("HYRIV_ID").to_pylist() == cut.column("HYRIV_ID").to_pylist()
    assert sorted(back.column("HYRIV_ID").to_pylist()) == [1, 2, 4]
    # joined to the 10.8a cut, named by its digest
    reaches = json.loads(private.get_bytes(hr.private_key("MOZ", "manifest.json")))
    assert m["joined_to"]["sha256"] == reaches["sha256"] and m["joined_to"]["reaches"] == 3
    assert m["reaches"] == 3 and set(m["columns"]) == set(RULED)
    # the source as it came: The upload, by hand, from HydroATLAS's figshare record
    raw = upload.read_bytes()
    assert m["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert m["source_md5"] == hashlib.md5(raw, usedforsecurity=False).hexdigest()
    assert m["source_bytes"] == len(raw) and m["incoming"] == ra.INCOMING
    assert m["retrieved"] == "2026-11-04" and "by hand" in m["retrieved_how"]
    assert m["source_record"] == "https://doi.org/10.6084/m9.figshare.9890531"
    assert m["private"] is True and m["tag"] == "proxy"
    assert m["licence"].startswith("CC-BY-4.0") and "HydroSHEDS" in m["licence_note"]
    assert m["attribution"] == RIVERATLAS_ATTRIBUTION and "Linke" in m["citation"]


def test_nothing_is_overwritten(stores: tuple[LocalStore, Path]) -> None:
    private, upload = stores
    logs: list[str] = []
    first = ra.run(private, "MOZ", zip_path=upload, log=logs.append, read=_reader([1, 2, 4]))
    again = ra.run(private, "MOZ", zip_path=upload, log=logs.append, read=_reader([4, 2, 1]))
    assert again["sha256"] == first["sha256"] and "nothing written" in logs[-1]
    other = _atlas([1, 2, 4]).set_column(
        2, "dis_m3_pyr", pa.array([0.0, 0.0, 0.0], type=pa.float32())
    )
    with pytest.raises(ValueError, match="nothing is overwritten"):
        ra.run(private, "MOZ", zip_path=upload, log=lambda _m: None, read=lambda _p: (other, {}))


def test_without_a_zip_the_upload_is_copied_from_the_private_bucket(
    stores: tuple[LocalStore, Path],
) -> None:
    private, upload = stores
    private.put_bytes(ra.INCOMING, upload.read_bytes())
    m = ra.run(private, "MOZ", log=lambda _m: None, write=False, read=_reader([1, 2, 4]))
    assert m["source_sha256"] == hashlib.sha256(upload.read_bytes()).hexdigest()
    assert not private.exists(ra.private_key("MOZ"))


def test_it_refuses_the_public_bucket(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class Bucket:
        bucket = "gisele-data"

        def put_bytes(self, *a: object) -> None:  # pragma: no cover - never reached
            raise AssertionError("wrote to the public bucket")

    monkeypatch.setenv("GISELE_S3_PUBLIC_BUCKET", "gisele-data")
    with pytest.raises(ValueError, match="never written to the public bucket"):
        ra.run(Bucket(), "MOZ", zip_path=tmp_path / "x.zip", read=_reader([1]))


def test_a_bucket_is_refused_when_the_public_name_is_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Bucket:
        bucket = "gisele-runs"

        def put_bytes(self, *a: object) -> None:  # pragma: no cover - never reached
            raise AssertionError("wrote to a bucket that could be the public one")

    monkeypatch.delenv("GISELE_S3_PUBLIC_BUCKET", raising=False)
    with pytest.raises(ValueError, match="GISELE_S3_PUBLIC_BUCKET is unset"):
        ra.run(Bucket(), "MOZ", zip_path=tmp_path / "x.zip", read=_reader([1]))


def test_a_rerun_writes_the_manifest_a_failed_run_left_out(
    stores: tuple[LocalStore, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table lands, the manifest's write fails; the rerun finds the same bytes and writes the
    manifest it lacks."""
    private, upload = stores
    put = LocalStore.put_bytes

    def manifest_fails(self: LocalStore, key: str, *a: Any) -> None:
        if key == ra.private_key("MOZ", "manifest.json"):
            raise OSError("the manifest's write failed")
        put(self, key, *a)

    monkeypatch.setattr(LocalStore, "put_bytes", manifest_fails)
    with pytest.raises(OSError, match="manifest's write failed"):
        ra.run(private, "MOZ", zip_path=upload, log=lambda _m: None, read=_reader([1, 2, 4]))
    assert private.exists(ra.private_key("MOZ"))
    assert not private.exists(ra.private_key("MOZ", "manifest.json"))
    monkeypatch.setattr(LocalStore, "put_bytes", put)
    logs: list[str] = []
    m = ra.run(private, "MOZ", zip_path=upload, log=logs.append, read=_reader([4, 2, 1]))
    stored = json.loads(private.get_bytes(ra.private_key("MOZ", "manifest.json")))
    assert stored["sha256"] == m["sha256"] and "nothing written" not in logs[-1]
    # a third run finds both and writes nothing
    ra.run(private, "MOZ", zip_path=upload, log=logs.append, read=_reader([1, 2, 4]))
    assert "nothing written" in logs[-1]


def test_the_source_carries_each_group_and_the_reaches_licence() -> None:
    src = source("riveratlas")
    assert src.attribution == RIVERATLAS_ATTRIBUTION
    for name in ("WaterGAP v2.2", "EarthEnv-DEM90", "RiverATLAS v1.0 (Linke et al. 2019)"):
        assert name in src.attribution
    assert src.licence.startswith("CC-BY-4.0") and "H01" in src.licence and "P03" in src.licence
    assert "HydroSHEDS v1 licence" in src.licence
    notice = (Path(__file__).parents[2] / "NOTICE").read_text()
    assert "RiverATLAS v1.0" in notice and "H01" in notice and "P03" in notice
    # the reaches the columns join to still carry Exhibit B's statement
    assert source("hydrorivers").attribution == HYDROSHEDS_ATTRIBUTION
