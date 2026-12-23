"""Kenya's planned grid from its own file geodatabase.

Kenya's least-cost grid expansion projects (energydata.info record `kenya-grid-expansion`,
CC0-1.0, NRECA's planning work of 2017-18 for KOSAP and the 2018 KNES) are published only as
a file geodatabase. The repository has no GDAL, so this script reads it with pyogrio, added
for the run alone and never to the lock:

    uv run --extra hosted --with pyogrio==0.13.0 python scripts/kenya_grid_expansion.py

A provenance file next to it records the source's and the output's sha256, the GDAL and pyogrio
versions and this script. `gisele mirror grid-planned --iso3 KEN` then reads that GeoJSON as any
other planned-grid layer (`grid_planned.LAYERS`). Nothing is overwritten: the script refuses if the
output exists with other bytes.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

PREFIX = "sources/KEN/energydata-grid-20oct/"
SOURCE = PREFIX + "grid/potential-grid-expansion-projects_ke.gdb.zip"
OUTPUT = PREFIX + "grid/potential-grid-expansion-projects_ke.lines.geojson"
PROVENANCE = PREFIX + "grid/potential-grid-expansion-projects_ke.lines.provenance.json"
LAYER = "line"
KEEP = ("project_na", "gis_projec", "county", "substation", "feeder", "line_type")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def convert(gdb_zip: Path) -> tuple[dict[str, object], dict[str, object]]:
    """The `line` layer as a GeoJSON feature collection in WGS84, and its counts."""
    import pyogrio  # type: ignore[import-not-found,unused-ignore]
    import shapely

    from gisele.core.geometry import WGS84, project

    path = f"/vsizip/{gdb_zip}"
    info = pyogrio.read_info(path, layer=LAYER)
    meta, table = pyogrio.read_arrow(path, layer=LAYER)
    crs = str(info["crs"])
    geoms = project(
        shapely.from_wkb(table.column(meta["geometry_name"] or "wkb_geometry").to_numpy()),
        crs,
        WGS84,
    )
    features: list[dict[str, object]] = []
    volts: dict[str, int] = {}
    for i, g in enumerate(geoms):
        if g is None or g.is_empty:
            continue
        v = table.column("mv_voltage")[i].as_py()
        props: dict[str, object] = {k: table.column(k)[i].as_py() for k in KEEP}
        props["voltage_kv"] = None if v in (None, 0) else float(v) / 1000.0
        volts[str(v)] = volts.get(str(v), 0) + 1
        features.append(
            {"type": "Feature", "properties": props, "geometry": shapely.geometry.mapping(g)}
        )
    fc: dict[str, object] = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "features": features,
    }
    counts: dict[str, object] = {
        "layer": LAYER,
        "source_crs": crs,
        "features_in": int(info["features"]),
        "features_out": len(features),
        "mv_voltage_counts": volts,
        "gdal": pyogrio.__gdal_version_string__,
        "pyogrio": pyogrio.__version__,
    }
    return fc, counts


def main() -> int:
    from gisele.data.storage import private_store

    store = private_store()
    manifest = json.loads(store.get_bytes(PREFIX + "manifest.json"))
    want = next(f["sha256"] for f in manifest["files"] if f["key"] == SOURCE)
    raw = store.get_bytes(SOURCE)
    if sha256(raw) != want:
        print(f"the source's sha256 is not the manifest's: refusing ({SOURCE})")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "source.gdb.zip"
        src.write_bytes(raw)
        fc, counts = convert(src)
    body = (json.dumps(fc, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if store.exists(OUTPUT):
        if sha256(store.get_bytes(OUTPUT)) != sha256(body):
            print(f"{OUTPUT} exists with other bytes: refusing to overwrite")
            return 1
        print(f"{OUTPUT} exists with these bytes: nothing to write")
        return 0
    store.put_bytes(OUTPUT, body, "application/geo+json")
    prov = {
        "source": {
            "key": SOURCE,
            "sha256": want,
            "link": "https://energydata.info/dataset/kenya-grid-expansion",
            "licence": "CC0-1.0",
        },
        "output": {"key": OUTPUT, "sha256": sha256(body), "bytes": len(body)},
        "script": "scripts/kenya_grid_expansion.py",
        **counts,
    }
    store.put_bytes(
        PROVENANCE, (json.dumps(prov, indent=1, sort_keys=True) + "\n").encode(), "application/json"
    )
    print(json.dumps(prov, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
