"""The catalogue: one STAC-style JSON per dataset version plus a Parquet index, in the public bucket
under `catalogue/`.

A version is never deleted, only marked superseded, so a run's manifest can
always be replayed. The local profile downloads the index on first start and
refreshes it when online. Without an index (offline, or a bucket not yet
populated) the catalogue is empty and adapters use their live paths.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict

from gisele.core.types import Mode
from gisele.data import layout
from gisele.data.storage import NotFound, ObjectStore, StoreError

INDEX_COLUMNS = (
    "dataset_id",
    "version",
    "iso3",
    "released",
    "retrieved",
    "mode",
    "uri",
    "format",
    "crs",
    "bbox",
    "licence",
    "attribution",
    "needs_key",
    "checksum",
    "size_bytes",
    "superseded_by",
    "notes",
)


class CatalogueEntry(BaseModel):
    """One dataset version. `iso3` scopes per-country mirrors, None means global."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    version: str
    iso3: str | None = None
    released: str | None = None
    retrieved: str | None = None
    mode: Mode
    uri: str
    format: str
    crs: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    licence: str
    attribution: str
    needs_key: bool = False
    checksum: str | None = None
    size_bytes: int | None = None
    superseded_by: str | None = None
    notes: str | None = None
    extra: dict[str, Any] = {}

    def stac(self) -> dict[str, Any]:
        """The STAC-style item written to catalogue/<dataset_id>/<version>.json."""
        item: dict[str, Any] = {
            "type": "Feature",
            "stac_version": "1.0.0",
            "id": f"{self.dataset_id}/{self.version}",
            "bbox": list(self.bbox) if self.bbox else None,
            "geometry": None,
            "properties": self.model_dump(mode="json", exclude={"extra"}) | self.extra,
            "assets": {"data": {"href": self.uri, "type": self.format}},
            "links": [],
        }
        return item


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Catalogue:
    def __init__(self, entries: Iterable[CatalogueEntry] = ()) -> None:
        self._entries: list[CatalogueEntry] = list(entries)
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def entries(self) -> list[CatalogueEntry]:
        return list(self._entries)

    @classmethod
    def load(cls, store: ObjectStore | None, prefix: str = layout.CATALOGUE) -> Catalogue:
        """The index under `prefix`: the shared catalogue, or productive use v2's own."""
        if store is None:
            return cls()
        try:
            data = store.get_bytes(f"{prefix}/index.parquet")
        except (NotFound, StoreError):
            return cls()
        table = pq.read_table(pa.BufferReader(data))
        entries = []
        for row in table.to_pylist():
            row["bbox"] = tuple(row["bbox"]) if row.get("bbox") else None
            row["extra"] = json.loads(row.pop("extra_json", None) or "{}")
            entries.append(CatalogueEntry(**{k: v for k, v in row.items() if v is not None}))
        return cls(entries)

    def _matching(self, dataset_id: str, iso3: str | None) -> list[CatalogueEntry]:
        rows = [e for e in self._entries if e.dataset_id == dataset_id]
        if iso3 is not None:
            scoped = [e for e in rows if e.iso3 == iso3.upper()]
            return scoped or [e for e in rows if e.iso3 is None]
        return rows

    def current(self, dataset_id: str, iso3: str | None = None) -> CatalogueEntry | None:
        rows = [e for e in self._matching(dataset_id, iso3) if not e.superseded_by]
        if not rows:
            return None
        return max(rows, key=lambda e: (e.released or "", e.retrieved or "", e.version))

    def pinned(
        self, dataset_id: str, version: str, iso3: str | None = None
    ) -> CatalogueEntry | None:
        for e in self._matching(dataset_id, iso3):
            if e.version == version:
                return e
        return None

    def add(self, entry: CatalogueEntry) -> None:
        with self._lock:
            self._entries = [
                e
                for e in self._entries
                if not (
                    e.dataset_id == entry.dataset_id
                    and e.version == entry.version
                    and e.iso3 == entry.iso3
                )
            ]
            self._entries.append(entry)

    def supersede(self, dataset_id: str, old: str, new: str, iso3: str | None = None) -> None:
        with self._lock:
            self._entries = [
                e.model_copy(update={"superseded_by": new})
                if (e.dataset_id == dataset_id and e.version == old and e.iso3 == iso3)
                else e
                for e in self._entries
            ]

    def index_table(self) -> pa.Table:
        rows = []
        for e in sorted(self._entries, key=lambda e: (e.dataset_id, e.iso3 or "", e.version)):
            row = e.model_dump(mode="json", exclude={"extra"})
            row["bbox"] = list(e.bbox) if e.bbox else None
            row["extra_json"] = json.dumps(e.extra, sort_keys=True)
            rows.append(row)
        schema = pa.schema(
            [
                ("dataset_id", pa.string()),
                ("version", pa.string()),
                ("iso3", pa.string()),
                ("released", pa.string()),
                ("retrieved", pa.string()),
                ("mode", pa.string()),
                ("uri", pa.string()),
                ("format", pa.string()),
                ("crs", pa.string()),
                ("bbox", pa.list_(pa.float64())),
                ("licence", pa.string()),
                ("attribution", pa.string()),
                ("needs_key", pa.bool_()),
                ("checksum", pa.string()),
                ("size_bytes", pa.int64()),
                ("superseded_by", pa.string()),
                ("notes", pa.string()),
                ("extra_json", pa.string()),
            ]
        )
        return pa.Table.from_pylist(rows, schema=schema)

    def publish(
        self,
        store: ObjectStore,
        entries: Iterable[CatalogueEntry] | None = None,
        prefix: str = layout.CATALOGUE,
    ) -> None:
        """Write the per-version JSON of `entries` (default all) and the index."""
        for e in entries if entries is not None else self._entries:
            version = e.version + (f"-{e.iso3}" if e.iso3 else "")
            store.put_bytes(
                f"{prefix}/{e.dataset_id}/{version}.json",
                json.dumps(e.stac(), indent=2, sort_keys=True).encode(),
                "application/json",
            )
        sink = pa.BufferOutputStream()
        pq.write_table(self.index_table(), sink, compression="zstd")
        store.put_bytes(
            f"{prefix}/index.parquet", sink.getvalue().to_pybytes(), "application/octet-stream"
        )

    @classmethod
    def rebuild(cls, store: ObjectStore) -> Catalogue:
        """Rebuild the index from the per-version JSON entries and publish it.

        The entries are the source of truth, so jobs that published in parallel
        (and may have overwritten each other's index) converge here.
        """
        entries = []
        for key in store.list(f"{layout.CATALOGUE}/"):
            if not key.endswith(".json"):
                continue
            item = json.loads(store.get_bytes(key))
            props = dict(item.get("properties", {}))
            fields = set(CatalogueEntry.model_fields)
            extra = {k: v for k, v in props.items() if k not in fields}
            clean = {k: v for k, v in props.items() if k in fields and v is not None}
            if clean.get("bbox"):
                clean["bbox"] = tuple(clean["bbox"])
            entries.append(CatalogueEntry(**clean, extra=extra))
        catalogue = cls(entries)
        sink = pa.BufferOutputStream()
        pq.write_table(catalogue.index_table(), sink, compression="zstd")
        store.put_bytes(
            layout.catalogue_index(), sink.getvalue().to_pybytes(), "application/octet-stream"
        )
        return catalogue

    def snapshot(self, used: Iterable[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
        """Rows for a run manifest: the entries a run used, or all current ones."""
        keys = set(used) if used is not None else None
        rows = []
        for e in self._entries:
            if keys is None and e.superseded_by:
                continue
            if keys is not None and (e.dataset_id, e.version) not in keys:
                continue
            rows.append(e.model_dump(mode="json"))
        return sorted(rows, key=lambda r: (r["dataset_id"], r.get("iso3") or "", r["version"]))
