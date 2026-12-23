"""Helpers shared by the mirror jobs."""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable
from pathlib import Path

from gisele.core.types import Mode
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.sources import source
from gisele.data.storage import ObjectStore, S3Store

Log = Callable[[str], None]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(4 * 2**20), b""):
            h.update(block)
    return h.hexdigest()


def upload(store: ObjectStore, key: str, path: Path, content_type: str) -> None:
    if isinstance(store, S3Store):
        store.upload_file(key, path, content_type)
    else:
        store.put_bytes(key, path.read_bytes(), content_type)


def entry_for(
    dataset_id: str,
    version: str,
    iso3: str | None,
    store: ObjectStore,
    key: str,
    path: Path,
    fmt: str,
    crs: str | None,
    bbox: tuple[float, float, float, float] | None,
    released: str | None = None,
    notes: str | None = None,
    extra: dict[str, object] | None = None,
    mode: Mode = Mode.MIRROR,
) -> CatalogueEntry:
    src = source(dataset_id)
    return CatalogueEntry(
        dataset_id=dataset_id,
        version=version,
        iso3=iso3,
        released=released,
        retrieved=now_iso(),
        mode=mode,
        uri=store.uri(key),
        format=fmt,
        crs=crs,
        bbox=bbox,
        licence=src.licence,
        attribution=src.attribution,
        checksum=f"sha256:{sha256_file(path)}",
        size_bytes=path.stat().st_size,
        notes=notes,
        extra=extra or {},
    )


def workdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="gisele-mirror-"))
