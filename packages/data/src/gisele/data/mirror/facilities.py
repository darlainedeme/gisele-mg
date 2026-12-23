"""Mozambique's official facility lists: the Ministry of Health's master health facility list and
INGD's national school network, both on OCHA's HDX.

- The MISAU master health facility list (`misau-health-facilities`): SIS-MA, the
  Ministério da Saúde's health information system, published by OCHA Mozambique on HDX
  (`mozambique-health-facilities`, CC0), reference date end 2017. 1,590 health units as
  points with the unit's code (`CUUS`), name and class code (`CC`). The list's
  spreadsheet names the fourteen classes, from Hospital Central to Posto de Saúde; the
  table `CLASSES` repeats it.
- INGD's national school network (`ingd-schools`): the Rede Escolar of INGD-CENOE,
  published by OCHA Mozambique on HDX (`mozambique-school-data`, CC BY), 2022. 13,028
  schools as points with their classrooms (`TotalSala`), energy source and the locality
  they serve. The level (primary, first cycle or complete, secondary, technical) is read
  from the school's name, which states it.

Both are small (0.1 and 2.2 MB zipped shapefiles). The copy in the public bucket is one
GeoParquet each, Hilbert-sorted in row groups of about 256 KiB, read by bbox per site.
The shapefiles' text was written from a cp850 source through latin-1 into UTF-8, so
"Primária" reads "Prim\\xa0ria"; `fix_text` undoes that.
"""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Any

import httpx
import numpy as np
import pyarrow.parquet as pq
import shapefile  # pyshp
import shapely

from gisele.core.types import FeatureSet, Mode
from gisele.data import geoparquet, layout
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log
from gisele.data.mirror.relayout import write_grouped
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import source
from gisele.data.storage import ObjectStore

HDX = "https://data.humdata.org/dataset/{dataset}/resource/{resource}/download/{file}"


@dataclass(frozen=True)
class Release:
    dataset_id: str
    hdx_dataset: str  # HDX's dataset id
    hdx_name: str
    resource: str  # the shapefile's resource id
    file: str
    shapefile: str  # the shapefile's path in the zip, without extension
    version: str  # the resource's last modification on HDX
    reference: str  # the date the list describes
    filename: str

    @property
    def url(self) -> str:
        return HDX.format(dataset=self.hdx_dataset, resource=self.resource, file=self.file)


MISAU = Release(
    "misau-health-facilities",
    "96a9e919-e09a-465c-8783-a5102cb6986d",
    "mozambique-health-facilities",
    "54afcdd1-9c5a-47d3-bb74-2491b025809e",
    "mozambique-health-facilities.zip",
    "Mozambique-health-facilities/mozambique-healthfacilities",
    "2019-03-21",
    "2017-12-31",
    "health_facilities.parquet",
)
INGD = Release(
    "ingd-schools",
    "6fb93ebf-8496-4ab5-9878-90ceff0259c0",
    "mozambique-school-data",
    "51e7ca2b-221f-4a58-997c-411d60e6b422",
    "schools-facilities-1.zip",
    "Escolas/Escolas",
    "2022-12-22",
    "2022-12-01",
    "schools.parquet",
)

# the master list's fourteen classes, by code (its spreadsheet's CLASSIFICATION column)
CLASSES: dict[int, str] = {
    1: "Hospital Central",
    2: "Hospital Psiquiátrico",
    3: "Hospital Provincial",
    4: "Hospital Geral",
    5: "Hospital Rural",
    6: "Hospital Distrital",
    7: "Hospital Militar",
    8: "Centro de Saúde Urbano A",
    9: "Centro de Saúde Urbano B",
    10: "Centro de Saúde Urbano C",
    11: "Centro de Saúde Rural I",
    12: "Centro de Saúde Rural II",
    13: "Posto de Saúde",
    14: "Centro de Saúde Mental",
}

# a school's level, from the words of its name (Mozambique's system: EP1 grades 1 to 5,
# EP2 grades 6 and 7, EPC both, ESG secondary), the first rule that matches wins
LEVELS: tuple[tuple[str, str], ...] = (
    (r"\b(tecnic|profission|industrial|agrari|comercial|instituto|artes e oficios)", "technical"),
    (r"\b(secundari|esg\d?|es\b)", "secondary"),
    (r"(completa|\bepc\b|1\W{0,2}o?\s*e\s*2\W{0,2}o?\s*gra)", "primary, complete (EP1 and EP2)"),
    (r"(\bep1\b|1\W{0,2}o?\s*grau)", "primary, first cycle (EP1)"),
    (r"(\bep2\b|2\W{0,2}o?\s*grau)", "primary, second cycle (EP2)"),
    (r"(primari|\bep\b)", "primary"),
)


def fix_text(value: Any) -> str:
    """A shapefile string as the source wrote it: text that went cp850 to latin-1 to
    UTF-8 comes back; plain text is unchanged."""
    s = str(value or "").strip()
    try:
        fixed = s.encode("latin-1").decode("cp850")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return " ".join(s.split())
    return " ".join(fixed.split())


def _plain(s: str) -> str:
    """Lower case without accents, ordinal marks read as letters."""
    s = s.replace("º", "o").replace("°", "o").replace("ª", "a")
    return "".join(
        c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c)
    )


def school_level(name: str) -> str:
    """A school's level from its name, "not stated" when the name does not say."""
    plain = _plain(name)
    for pattern, level in LEVELS:
        if re.search(pattern, plain):
            return level
    return "not stated"


def _reader(data: bytes, base: str) -> shapefile.Reader:
    zf = zipfile.ZipFile(io.BytesIO(data))
    return shapefile.Reader(
        shp=io.BytesIO(zf.read(base + ".shp")),
        dbf=io.BytesIO(zf.read(base + ".dbf")),
        shx=io.BytesIO(zf.read(base + ".shx")),
        encoding="utf-8",
        encodingErrors="replace",
    )


def _points(reader: shapefile.Reader) -> tuple[list[dict[str, Any]], np.ndarray]:
    recs, xs, ys = [], [], []
    for rec, shp in zip(reader.iterRecords(), reader.iterShapes(), strict=True):
        if not shp.points:
            continue
        x, y = shp.points[0][:2]
        if not (np.isfinite(x) and np.isfinite(y)) or (x == 0 and y == 0):
            continue
        recs.append(rec.as_dict())
        xs.append(float(x))
        ys.append(float(y))
    return recs, np.asarray(shapely.points(np.array(xs), np.array(ys)), dtype=object)


def parse_misau(data: bytes, base: str = MISAU.shapefile) -> FeatureSet:
    """The master list's health units: id (the unit's code), name, class and its code."""
    recs, geoms = _points(_reader(data, base))
    codes = np.array([int(r.get("CC") or 0) for r in recs], dtype=np.int32)
    return FeatureSet(
        geometry=geoms,
        columns={
            "id": np.array([str(r["CUUS"]).strip() for r in recs], dtype=object),
            "name": np.array([fix_text(r.get("US")) for r in recs], dtype=object),
            "class_code": codes,
            "classification": np.array(
                [CLASSES.get(int(c), "not classified") for c in codes], dtype=object
            ),
            "province_code": np.array([int(r.get("CP") or 0) for r in recs], dtype=np.int32),
            "district_code": np.array([int(r.get("CD") or 0) for r in recs], dtype=np.int32),
        },
    )


def _school_id(name: str, lon: float, lat: float, seen: dict[str, int]) -> str:
    base = "ingd-" + hashlib.sha1(f"{name}|{lon:.7f}|{lat:.7f}".encode()).hexdigest()[:12]
    k = seen.get(base, 0)
    seen[base] = k + 1
    return base if k == 0 else f"{base}-{k}"


def parse_ingd(data: bytes, base: str = INGD.shapefile) -> FeatureSet:
    """The school network: id (from the name and place, the list has no code), name,
    level (from the name), classrooms, the energy source, and the place it serves."""
    recs, geoms = _points(_reader(data, base))
    names = [fix_text(r.get("NomeEsco_1")) for r in recs]
    xs, ys = shapely.get_x(geoms), shapely.get_y(geoms)
    seen: dict[str, int] = {}
    return FeatureSet(
        geometry=geoms,
        columns={
            "id": np.array(
                [
                    _school_id(n, float(x), float(y), seen)
                    for n, x, y in zip(names, xs, ys, strict=True)
                ],
                dtype=object,
            ),
            "name": np.array(names, dtype=object),
            "level": np.array([school_level(n) for n in names], dtype=object),
            "classrooms": np.array([int(r.get("TotalSala") or 0) for r in recs], dtype=np.int32),
            "energy": np.array([fix_text(r.get("TipoEnergi")) for r in recs], dtype=object),
            "province": np.array([fix_text(r.get("Provincia")) for r in recs], dtype=object),
            "district": np.array([fix_text(r.get("Distrito")) for r in recs], dtype=object),
            "locality": np.array([fix_text(r.get("Localidade")) for r in recs], dtype=object),
            "village": np.array([fix_text(r.get("Povoado")) for r in recs], dtype=object),
        },
    )


def _mirror(store: ObjectStore, rel: Release, fs_of: Any, iso3: str, log: Log) -> dict[str, Any]:
    with httpx.Client(timeout=300, follow_redirects=True) as client:
        resp = client.get(rel.url).raise_for_status()
    raw = resp.content
    fs: FeatureSet = fs_of(raw)
    table = geoparquet.to_arrow(fs)
    log(f"{iso3}: {len(fs)} rows from {rel.hdx_name} ({len(raw) / 1e6:.2f} MB zipped)")
    body = write_grouped(
        table,
        COUNTRY_BOUNDS.get(iso3),
        {
            "gisele:source": rel.url,
            "gisele:release": rel.version,
            "gisele:reference": rel.reference,
            "gisele:iso3": iso3,
        },
    )
    key = layout.extract(iso3, rel.dataset_id, rel.version, rel.filename)
    store.put_bytes(key, body, "application/vnd.apache.parquet")
    groups = pq.ParquetFile(io.BytesIO(body)).metadata.num_row_groups
    log(f"  -> {key} ({len(body) / 1e6:.2f} MB, {groups} row groups)")
    src = source(rel.dataset_id)
    x0, y0, x1, y1 = (float(v) for v in shapely.total_bounds(fs.geometry))
    entry = CatalogueEntry(
        dataset_id=rel.dataset_id,
        version=rel.version,
        iso3=iso3,
        released=rel.version,
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(key),
        format="geoparquet",
        crs="EPSG:4326",
        bbox=(x0, y0, x1, y1),
        licence=src.licence,
        attribution=src.attribution,
        checksum="sha256:" + hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        notes=(
            f"{src.title}: the HDX shapefile's points and fields as a GeoParquet, "
            "Hilbert-sorted in 256 KiB row groups; the list describes "
            f"{rel.reference}"
        ),
        extra={
            "source_url": rel.url,
            "hdx_dataset": rel.hdx_name,
            "source_etag": resp.headers.get("etag", "").strip('"'),
            "source_last_modified": resp.headers.get("last-modified"),
            "source_sha256": hashlib.sha256(raw).hexdigest(),
            "reference_date": rel.reference,
            "rows": len(fs),
            "columns": sorted(fs.columns),
        },
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {"rows": len(fs), "row_groups": groups, "release": rel.version},
    }


def run_misau(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    if iso3 != "MOZ":
        raise ValueError("the MISAU master health facility list is Mozambique's")
    return _mirror(store, MISAU, parse_misau, iso3, log)


def run_ingd(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    if iso3 != "MOZ":
        raise ValueError("the INGD school network is Mozambique's")
    return _mirror(store, INGD, parse_ingd, iso3, log)
