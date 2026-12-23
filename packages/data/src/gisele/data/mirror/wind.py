"""Global Wind Atlas mirror: mean wind speed at 50 m for a country, and at 10 m beside it, its own
dataset so the 50 m entry stays as it was.

The Global Wind Atlas (DTU with the World Bank Group) publishes its data under CC BY 4.0, but its
terms of use separately forbid automatic access to the site, "including monitoring or copying any of
the material". The licence does not lift that clause, so the mirror never calls
`globalwindatlas.info` or its download host.

    incoming/global-wind-atlas/{ISO3}/{release folder}/{ISO3}_wind-speed_{height}m.tif

The release folder is the download link's own folder (`country_tifs_v4` for release 4); the mirror
refuses another release, since the attribution names the release. The file is already tiled with
overviews (250 m cells, zstd), so it is copied byte for byte to the public bucket's extracts. Block
5 samples the 50 m layer at the site for the screening flag; with the switch `block5.wind_option` on
it reads both layers for the hub-height mean (`gisele.core.block5.wind`).

Its stored file stays: the licence covers the file, only the route is in question. A hand download
of the 50 m file is checked against it (`check_50m`) and never replaces it, since a new 50 m file
would move every run's key.

    gisele mirror run wind10 --country MOZ --local     # cut the 10 m file from incoming/
    gisele mirror run wind --country MOZ --local       # check the 50 m hand download
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from gisele.core.types import Mode
from gisele.data import layout
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import GWA_RELEASE, source
from gisele.data.storage import ObjectStore

DATASET = "global-wind-atlas"
DATASET_10M = "global-wind-atlas-10m"
HEIGHT_M = 50
DATASETS = {50: DATASET, 10: DATASET_10M}
SITE = "https://globalwindatlas.info/"
ROUTE = (
    "downloaded by hand from the Global Wind Atlas's country download and placed in the private "
    "bucket's incoming/ (the atlas's terms forbid automatic access)"
)


def incoming_prefix(iso3: str) -> str:
    """Where a country's hand-downloaded files go, in the private bucket."""
    return f"incoming/{DATASET}/{iso3.upper()}/"


def filename(iso3: str, height_m: int) -> str:
    """The atlas's own name for a country's file at a height."""
    return f"{iso3.upper()}_wind-speed_{height_m}m.tif"


def find_incoming(private: ObjectStore, iso3: str, height_m: int) -> tuple[str, str]:
    """The incoming file for a height, and its release folder. Exactly one is expected, and
    its folder must be the release the attribution names; anything else is refused."""
    name = filename(iso3, height_m)
    keys = [k for k in private.list(incoming_prefix(iso3)) if k.rsplit("/", 1)[-1] == name]
    if not keys:
        raise FileNotFoundError(
            f"{iso3}: no {name} under {incoming_prefix(iso3)} in the private bucket; "
            "the file is downloaded by hand, never by script"
        )
    if len(keys) > 1:
        raise ValueError(f"{iso3}: {len(keys)} copies of {name} in incoming/: {sorted(keys)}")
    key = keys[0]
    folder = key.removeprefix(incoming_prefix(iso3)).rsplit("/", 1)[0]
    release = re.fullmatch(r"country_tifs_v(\d+)", folder)
    if release is None or release.group(1) != GWA_RELEASE:
        # the attribution names the release; a folder of another one is never relabelled: the
        # attribution moves first
        raise ValueError(
            f"{iso3}: the incoming folder {folder!r} is not Global Wind Atlas release "
            f"{GWA_RELEASE} (country_tifs_v{GWA_RELEASE}), which the attribution names; "
            "nothing written"
        )
    return key, folder


def run(
    store: ObjectStore,
    iso3: str = "MOZ",
    log: Log = print,
    height_m: int = HEIGHT_M,
    private: ObjectStore | None = None,
) -> dict[str, Any]:
    """Copy the country's hand-downloaded file for `height_m` from the private bucket's
    incoming/ to the public extracts, with its catalogue entry. No network call to the atlas.
    The 50 m layer is never replaced here: `check_50m` compares a hand download with it."""
    if height_m not in DATASETS:
        raise ValueError(f"no Global Wind Atlas dataset for {height_m} m")
    if height_m == HEIGHT_M:
        raise ValueError(
            "the 50 m layer stays as stored; check a hand download against it with check_50m"
        )
    if private is None:
        from gisele.data.storage import private_store

        private = private_store()
    iso3 = iso3.upper()
    dataset = DATASETS[height_m]
    incoming, folder = find_incoming(private, iso3, height_m)
    body = private.get_bytes(incoming)
    name = filename(iso3, height_m)
    key = layout.extract(iso3, dataset, folder, name)
    store.put_bytes(key, body, "image/tiff")
    log(f"{iso3}: {name} from incoming/ ({len(body) / 1e6:.1f} MB) -> {key}")
    src = source(dataset)
    entry = CatalogueEntry(
        dataset_id=dataset,
        version=folder,
        iso3=iso3,
        released=folder,
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(key),
        format="cog",
        crs="EPSG:4326",
        bbox=COUNTRY_BOUNDS.get(iso3),
        licence=src.licence,
        attribution=src.attribution,
        checksum="sha256:" + hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        notes=f"mean wind speed at {height_m} m, 250 m cells, copied byte for byte; {ROUTE}",
        extra={
            "height_m": height_m,
            "units": "m/s",
            "source_url": SITE,
            "route": "hand download",
            "incoming_key": incoming,
        },
    )
    return {"entries": [entry.model_dump(mode="json")], "info": {"bytes": len(body)}}


def check_50m(
    private: ObjectStore, stored: CatalogueEntry, iso3: str = "MOZ", log: Log = print
) -> dict[str, Any]:
    """Compare the hand-downloaded 50 m file with the stored entry's checksum. Writes nothing: the
    result goes in `wind-10m-dataset.md`."""
    incoming, folder = find_incoming(private, iso3, HEIGHT_M)
    body = private.get_bytes(incoming)
    got = "sha256:" + hashlib.sha256(body).hexdigest()
    same = got == stored.checksum and folder == stored.version
    log(
        f"{iso3}: 50 m hand download {got[:19]} ({len(body):,} bytes, {folder}); stored "
        f"{(stored.checksum or '')[:19]} ({stored.size_bytes or 0:,} bytes, {stored.version}): "
        + ("the same file" if same else "NOT the same file")
    )
    return {
        "iso3": iso3,
        "incoming_key": incoming,
        "folder": folder,
        "checksum": got,
        "bytes": len(body),
        "stored_checksum": stored.checksum,
        "stored_bytes": stored.size_bytes,
        "stored_version": stored.version,
        "same": same,
    }
