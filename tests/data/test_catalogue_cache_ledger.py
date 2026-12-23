from __future__ import annotations

from pathlib import Path

import numpy as np
import shapely

from gisele.core.types import Artefact, FeatureSet, Mode, Provenance, RasterWindow, Tag
from gisele.data.cache import Cache, cache_key
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.ledger import Ledger
from gisele.data.storage import LocalStore


def _entry(version: str, released: str, iso3: str | None = "MOZ") -> CatalogueEntry:
    return CatalogueEntry(
        dataset_id="overture-buildings",
        version=version,
        iso3=iso3,
        released=released,
        mode=Mode.MIRROR,
        uri=f"store://gisele-data/extracts/MOZ/overture-buildings/{version}/buildings.parquet",
        format="geoparquet",
        licence="ODbL-1.0",
        attribution="OSM",
        bbox=(30.0, -27.0, 41.0, -10.0),
    )


def test_current_pinned_and_superseded(tmp_path: Path) -> None:
    cat = Catalogue([_entry("2026-08-19.0", "2026-08-19"), _entry("2026-09-23.0", "2026-09-23")])
    assert cat.current("overture-buildings", "MOZ").version == "2026-09-23.0"
    cat.supersede("overture-buildings", "2026-09-23.0", "2026-10-21.0", iso3="MOZ")
    assert cat.current("overture-buildings", "MOZ").version == "2026-08-19.0"
    pinned = cat.pinned("overture-buildings", "2026-09-23.0", "MOZ")
    assert pinned is not None and pinned.superseded_by == "2026-10-21.0"


def test_publish_load_and_rebuild(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    cat = Catalogue([_entry("2026-09-23.0", "2026-09-23")])
    cat.publish(store)
    loaded = Catalogue.load(store)
    assert loaded.current("overture-buildings", "MOZ") == cat.current("overture-buildings", "MOZ")
    rebuilt = Catalogue.rebuild(store)
    assert len(rebuilt) == 1
    assert rebuilt.entries[0].bbox == (30.0, -27.0, 41.0, -10.0)


def test_load_without_index_is_empty(tmp_path: Path) -> None:
    assert len(Catalogue.load(LocalStore(tmp_path))) == 0
    assert len(Catalogue.load(None)) == 0


def _prov() -> Provenance:
    return Provenance(
        dataset_id="d",
        version="1",
        mode=Mode.MIRROR,
        tag=Tag.PROXY,
        licence="CC-BY-4.0",
        attribution="x",
    )


def test_cache_roundtrip_features_and_raster(tmp_path: Path) -> None:
    cache = Cache(LocalStore(tmp_path))
    fs = FeatureSet(
        geometry=np.array([shapely.Point(1, 2), shapely.box(0, 0, 1, 1)], dtype=object),
        columns={"id": np.array(["a", "b"], dtype=object), "v": np.array([1.5, 2.5])},
    )
    key = cache_key("d", "1", "hash", "code/1")
    cache.put(key, Artefact(payload=fs, provenance=(_prov(),)))
    hit = cache.get(key)
    assert hit is not None
    assert list(hit.payload.columns["id"]) == ["a", "b"]
    assert shapely.equals(hit.payload.geometry[1], fs.geometry[1])
    win = RasterWindow(np.ones((2, 3), dtype=np.float32), (1, 0, 0, 0, -1, 0), "EPSG:4326", None)
    key2 = cache_key("r", "1", "hash", "code/1")
    cache.put(key2, Artefact(payload=win, provenance=(_prov(),)))
    back = cache.get(key2)
    assert back is not None and back.payload.data.shape == (2, 3) and back.payload.nodata is None
    assert cache.get("missing") is None


def test_cache_key_changes_with_each_part() -> None:
    base = cache_key("d", "1", "h", "c")
    assert (
        len(
            {
                base,
                cache_key("e", "1", "h", "c"),
                cache_key("d", "2", "h", "c"),
                cache_key("d", "1", "i", "c"),
                cache_key("d", "1", "h", "d"),
            }
        )
        == 5
    )


def test_cache_prune(tmp_path: Path) -> None:
    cache = Cache(LocalStore(tmp_path))
    for i in range(3):
        cache.put(f"k{i}", Artefact(payload={"x": "y" * 1000}, provenance=(_prov(),)))
    assert cache.prune(1500) >= 1


def test_ledger_dedupes() -> None:
    ledger = Ledger()
    ledger.record([_prov(), _prov()])
    assert len(ledger.rows()) == 1
    assert ledger.used() == {("d", "1")}
