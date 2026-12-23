"""Global Solar Atlas mirror: annual PVOUT and GHI for a country.

The Global Solar Atlas (World Bank Group, data by Solargis, CC BY 4.0) publishes
country GIS data as zipped GeoTIFFs. The archive with long-term annual and
monthly averages of daily totals (`LTAym_AvgDailyTotals`, about 100 MB for
Mozambique) holds one GeoTIFF per variable; the mirror keeps only the annual
PVOUT (kWh/kWp per day) and GHI (kWh/m2 per day), converted to COGs. Block 5
samples them at the plot as the sanity check printed beside PVGIS.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from typing import Any

from gisele.core.types import Mode
from gisele.data import layout
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log, sha256_file, upload, workdir
from gisele.data.mirror.rasters import _download, _to_cog
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import source
from gisele.data.storage import ObjectStore

DATASET = "global-solar-atlas"
VERSION = "v2-LTAym"
COUNTRY_NAMES = {
    "MOZ": "Mozambique",
    "UGA": "Uganda",
    "KEN": "Kenya",
    "RWA": "Rwanda",
    "NGA": "Nigeria",
    "TZA": "Tanzania",
}
URL = (
    "https://api.globalsolaratlas.info/download/{name}/"
    "{name}_GISdata_LTAym_AvgDailyTotals_GlobalSolarAtlas-v2_GEOTIFF.zip"
)
LAYERS = ("PVOUT", "GHI")


def _annual_member(names: list[str], layer: str) -> str:
    """The annual GeoTIFF of a variable (not the monthly ones)."""
    hits = [
        n
        for n in names
        if n.lower().endswith(".tif")
        and n.rsplit("/", 1)[-1].upper().startswith(layer)
        and "monthly" not in n.lower()
        and "_" not in n.rsplit("/", 1)[-1].removesuffix(".tif").removeprefix(layer)
    ]
    if not hits:
        raise KeyError(f"no annual {layer} GeoTIFF in the archive ({len(names)} files)")
    return sorted(hits, key=len)[0]


def run(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    name = COUNTRY_NAMES[iso3]
    url = URL.format(name=name)
    out = workdir()
    raw = out / "gsa.zip"
    _download(url, raw, log)
    with zipfile.ZipFile(raw) as z:
        names = z.namelist()
    keys: dict[str, str] = {}
    sums: dict[str, str] = {}
    info: dict[str, Any] = {}
    for layer in LAYERS:
        member = _annual_member(names, layer)
        cog = out / f"{iso3.lower()}_gsa_{layer.lower()}_ltay.tif"
        info[layer] = {**_to_cog(f"/vsizip/{raw}/{member}", cog, None), "member": member}
        key = layout.extract(iso3, DATASET, VERSION, cog.name)
        upload(store, key, cog, "image/tiff")
        keys[layer] = key
        sums[layer] = sha256_file(cog)
        log(f"{layer}: {member} -> {key} ({cog.stat().st_size / 1e6:.1f} MB)")
    src = source(DATASET)
    entry = CatalogueEntry(
        dataset_id=DATASET,
        version=VERSION,
        iso3=iso3,
        released="v2",
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(layout.extract(iso3, DATASET, VERSION, "")),
        format="cog-set",
        crs=str(info[LAYERS[0]]["crs"]),
        bbox=COUNTRY_BOUNDS[iso3],
        licence=src.licence,
        attribution=src.attribution,
        checksum="sha256:" + hashlib.sha256(json.dumps(sums, sort_keys=True).encode()).hexdigest(),
        size_bytes=None,
        notes="annual PVOUT and GHI (long-term averages of daily totals), converted to COG",
        extra={
            "layers": keys,
            "layer_sha256": sums,
            "per_day": True,
            "units": {"PVOUT": "kWh/kWp per day", "GHI": "kWh/m2 per day"},
            "source_url": url,
            "members": {k: v["member"] for k, v in info.items()},
        },
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {
            k: {kk: (list(vv) if isinstance(vv, tuple) else vv) for kk, vv in v.items()}
            for k, v in info.items()
        },
    }
