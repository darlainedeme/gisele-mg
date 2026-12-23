"""HydroRIVERS cut to a country and kept in the private bucket only, with Exhibit B's statement
beside it. Offline: a hand-built shapefile in the shape of HydroRIVERS' Africa zip."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import shapefile
import shapely

from gisele.data import geoparquet
from gisele.data.mirror import hydrorivers as hr
from gisele.data.sources import HYDROSHEDS_ATTRIBUTION, source
from gisele.data.storage import LocalStore

X0, Y0, X1, Y1 = hr.box("MOZ")


def _zip(lines: list[tuple[int, list[list[tuple[float, float]]], float]]) -> bytes:
    """A zip holding HydroRIVERS_v10_af.{shp,shx,dbf}: (HYRIV_ID, parts, DIS_AV_CMS) each."""
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYLINE)
    w.field("HYRIV_ID", "N", 10)
    w.field("NEXT_DOWN", "N", 10)
    w.field("LENGTH_KM", "N", 12, 2)
    w.field("DIS_AV_CMS", "N", 14, 3)
    w.field("ORD_STRA", "N", 3)
    for rid, parts, dis in lines:
        w.line(parts)
        w.record(rid, 0, 1.5, dis, 3)
    w.close()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for ext, buf in (("shp", shp), ("shx", shx), ("dbf", dbf)):
            zf.writestr(f"HydroRIVERS_v10_af_shp/HydroRIVERS_v10_af.{ext}", buf.getvalue())
        zf.writestr("HydroRIVERS_v10_af_shp/HydroRIVERS_TechDoc_v10.pdf", b"%PDF")
    return out.getvalue()


INSIDE = (1, [[(35.0, -18.0), (35.1, -18.05), (35.2, -18.1)]], 12.5)
ACROSS = (2, [[(X1 - 0.05, -15.0), (X1 + 0.5, -15.0)]], 3.25)
OUTSIDE = (3, [[(X1 + 1.0, -15.0), (X1 + 2.0, -15.0)]], 0.75)
TWO_PARTS = (4, [[(33.0, -20.0), (33.1, -20.0)], [(33.2, -20.0), (33.3, -20.1)]], 1.0)
ZIP = _zip([INSIDE, ACROSS, OUTSIDE, TWO_PARTS])


def test_the_cut_keeps_the_reaches_that_meet_the_box_with_every_column() -> None:
    fs = hr.cut(ZIP, hr.box("MOZ"))
    assert fs.columns["HYRIV_ID"].tolist() == [1, 2, 4]
    assert set(fs.columns) == {"HYRIV_ID", "NEXT_DOWN", "LENGTH_KM", "DIS_AV_CMS", "ORD_STRA"}
    assert np.allclose(fs.columns["DIS_AV_CMS"].astype(float), [12.5, 3.25, 1.0])
    # the geometry as drawn, a reach of two parts kept as two lines
    assert shapely.equals(fs.geometry[0], shapely.LineString(INSIDE[1][0]))
    assert fs.geometry[2].geom_type == "MultiLineString" and len(fs.geometry[2].geoms) == 2


def test_the_box_reaches_ten_km_past_the_country() -> None:
    x0, y0, x1, y1 = hr.box("MOZ")
    assert (x0, y0, x1, y1) == pytest.approx((29.9, -27.2, 41.3, -10.1))
    # 0.1 degree of longitude at Mozambique's southern edge is about 9.9 km; of latitude 11.1
    assert 0.1 * 111.32 * np.cos(np.radians(27.2)) == pytest.approx(9.9, abs=0.05)


def test_the_cut_and_its_manifest_go_to_the_private_store_only(tmp_path: Path) -> None:
    private = LocalStore(tmp_path / "private")
    m = hr.run(private, "MOZ", log=lambda _m: None, zip_bytes=ZIP)
    keys = sorted(
        p.relative_to(tmp_path / "private").as_posix()
        for p in (tmp_path / "private").rglob("*")
        if p.is_file()
    )
    assert keys == [
        "cache/sources/hydrorivers/MOZ/v10/hydrorivers.parquet",
        "cache/sources/hydrorivers/MOZ/v10/manifest.json",
    ]
    stored = json.loads(private.get_bytes(hr.private_key("MOZ", "manifest.json")))
    assert stored == json.loads(json.dumps(m))
    assert m["reaches"] == 3 and m["private"] is True and m["tag"] == "proxy"
    assert m["attribution"] == HYDROSHEDS_ATTRIBUTION
    assert "World Wildlife Fund" in m["attribution"] and "GISEle-L" in m["attribution"]
    assert "stand-alone" in m["licence"] and "2.1.2" in m["licence_note"]
    # the file reads back as the cut, its hash in the manifest
    body = private.get_bytes(hr.private_key("MOZ"))
    import hashlib

    assert hashlib.sha256(body).hexdigest() == m["sha256"]
    back = geoparquet.from_arrow(geoparquet.open_parquet(private, hr.private_key("MOZ")).read())
    assert sorted(back.columns["HYRIV_ID"].tolist()) == [1, 2, 4]


def test_it_refuses_the_public_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    class Bucket:
        bucket = "gisele-data"

        def put_bytes(self, *a: object) -> None:  # pragma: no cover - never reached
            raise AssertionError("wrote to the public bucket")

    monkeypatch.setenv("GISELE_S3_PUBLIC_BUCKET", "gisele-data")
    with pytest.raises(ValueError, match="never written to the public bucket"):
        hr.run(Bucket(), "MOZ", log=lambda _m: None, zip_bytes=ZIP)


def test_a_bucket_is_refused_when_the_public_name_is_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With GISELE_S3_PUBLIC_BUCKET unset no bucket can be shown not to be the public one, so a
    bucket store is refused; a store with no bucket (a local folder) still takes the cut."""

    class Bucket:
        bucket = "gisele-runs"

        def put_bytes(self, *a: object) -> None:  # pragma: no cover - never reached
            raise AssertionError("wrote to a bucket that could be the public one")

    monkeypatch.delenv("GISELE_S3_PUBLIC_BUCKET", raising=False)
    with pytest.raises(ValueError, match="GISELE_S3_PUBLIC_BUCKET is unset"):
        hr.run(Bucket(), "MOZ", log=lambda _m: None, zip_bytes=ZIP)
    local = LocalStore(tmp_path / "private")
    assert hr.run(local, "MOZ", log=lambda _m: None, zip_bytes=ZIP)["reaches"] == 3


def test_without_a_zip_nothing_is_downloaded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import httpx

    def no_download(*a: object, **k: object) -> None:  # pragma: no cover - never reached
        raise AssertionError("downloaded HydroRIVERS")

    monkeypatch.setattr(httpx.Client, "get", no_download)
    with pytest.raises(ValueError, match="fetched by hand: pass it with --zip"):
        hr.run(LocalStore(tmp_path), "MOZ", log=lambda _m: None)
    assert not any(tmp_path.iterdir())


def test_a_zip_without_the_shapefile_is_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("README.txt", b"no shapefile here")
    with pytest.raises(ValueError, match="has no HydroRIVERS_v10_af"):
        hr.cut(out.getvalue(), hr.box("MOZ"))


def test_the_source_carries_exhibit_b_and_the_licence() -> None:
    src = source("hydrorivers")
    assert src.attribution == HYDROSHEDS_ATTRIBUTION
    assert src.attribution.startswith("This product GISEle-L incorporates data from the HydroSHEDS")
    assert "no stand-alone distribution" in src.licence
    notice = (Path(__file__).parents[2] / "NOTICE").read_text()
    assert "HydroRIVERS v1.0" in notice and "This product GISEle-L incorporates data" in notice
