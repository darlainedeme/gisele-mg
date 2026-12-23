"""The adapter cache.

Key: sha256(dataset_id, version, AOI hash, adapter code version). Hosted, entries live in the
private bucket under `cache/<key>/`, locally under `~/.gisele/cache/<key>/`. Block outputs are
cached separately, by the orchestrator, keyed on block, inputs, versions and code.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.ipc as ipc

from gisele.core.types import Artefact, FeatureSet, Provenance, RasterWindow, Status
from gisele.data import geoparquet, layout
from gisele.data.storage import LocalStore, NotFound, ObjectStore, StoreError

LOCAL_CAP_BYTES = 20 * 2**30


def cache_key(dataset_id: str, version: str, aoi_hash: str, code_version: str) -> str:
    raw = "|".join((dataset_id, version, aoi_hash, code_version))
    return hashlib.sha256(raw.encode()).hexdigest()


def _dump_payload(payload: Any) -> tuple[str, bytes]:
    if isinstance(payload, FeatureSet):
        table = geoparquet.to_arrow(payload)
        sink = io.BytesIO()
        with ipc.new_file(sink, table.schema) as writer:
            writer.write_table(table)
        return "features.arrow", sink.getvalue()
    if isinstance(payload, RasterWindow):
        sink = io.BytesIO()
        np.savez_compressed(
            sink,
            data=payload.data,
            transform=np.array(payload.transform),
            crs=np.array(payload.crs),
            nodata=np.array(np.nan if payload.nodata is None else payload.nodata),
        )
        return "raster.npz", sink.getvalue()
    return "payload.json", json.dumps(payload, sort_keys=True).encode()


def _load_payload(name: str, data: bytes) -> Any:
    if name == "features.arrow":
        table = ipc.open_file(pa.BufferReader(data)).read_all()
        return geoparquet.from_arrow(table)
    if name == "raster.npz":
        z = np.load(io.BytesIO(data), allow_pickle=False)
        nodata = float(z["nodata"])
        return RasterWindow(
            data=z["data"],
            transform=tuple(float(v) for v in z["transform"]),  # type: ignore[arg-type]
            crs=str(z["crs"]),
            nodata=None if np.isnan(nodata) else nodata,
        )
    return json.loads(data)


class Cache:
    def __init__(self, store: ObjectStore, cap_bytes: int | None = None) -> None:
        self.store = store
        self.cap_bytes = cap_bytes

    @classmethod
    def local(cls, root: Path | None = None) -> Cache:
        return cls(LocalStore(root or Path("~/.gisele").expanduser()), cap_bytes=LOCAL_CAP_BYTES)

    def get(self, key: str) -> Artefact[Any] | None:
        try:
            meta = json.loads(self.store.get_bytes(layout.cache_entry(key, "artefact.json")))
            data = self.store.get_bytes(layout.cache_entry(key, meta["payload"]))
        except (NotFound, StoreError, ValueError, KeyError):
            return None
        return Artefact(
            payload=_load_payload(meta["payload"], data),
            provenance=tuple(Provenance(**p) for p in meta["provenance"]),
            status=Status(meta["status"]),
            note=meta.get("note"),
        )

    def put(self, key: str, artefact: Artefact[Any]) -> None:
        name, data = _dump_payload(artefact.payload)
        meta = {
            "payload": name,
            "provenance": [p.model_dump(mode="json") for p in artefact.provenance],
            "status": artefact.status.value,
            "note": artefact.note,
            "stored_at": time.time(),
        }
        try:
            self.store.put_bytes(layout.cache_entry(key, name), data)
            self.store.put_bytes(
                layout.cache_entry(key, "artefact.json"), json.dumps(meta).encode()
            )
        except StoreError:
            return  # a cache that cannot write is a cache miss next time, not an error
        if self.cap_bytes and isinstance(self.store, LocalStore):
            self.prune(self.cap_bytes)

    def prune(self, cap_bytes: int) -> int:
        """Delete the oldest entries until the local cache is under `cap_bytes`."""
        if not isinstance(self.store, LocalStore):
            return 0
        root = self.store.root / layout.CACHE
        if not root.exists():
            return 0
        entries = []
        total = 0
        for d in root.iterdir():
            if d.is_dir():
                size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                entries.append((d.stat().st_mtime, size, d))
                total += size
        removed = 0
        for _mtime, size, d in sorted(entries):
            if total <= cap_bytes:
                break
            for f in sorted(d.rglob("*"), reverse=True):
                f.unlink() if f.is_file() else f.rmdir()
            d.rmdir()
            total -= size
            removed += 1
        return removed
