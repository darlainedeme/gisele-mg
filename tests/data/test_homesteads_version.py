"""The catalogue's homestead entry, not the code's version, decides which tables a run reads: code
that writes new tables (h2, the institutional compounds) changes no run until its entry is published
on the word."""

from __future__ import annotations

import io

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.types import FeatureSet
from gisele.data import homesteads, layout, storage
from gisele.data.adapters import DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.precompute import PRECOMPUTE_VERSION


def _side(store: storage.LocalStore, rule: str, households: int) -> None:
    t = pa.table(
        {
            "id": ["a", "b"],
            "homestead": ["h1", "h1"],
            "role": ["head", "member"],
            "households": pa.array([households, 0], type=pa.int16()),
        }
    )
    buf = io.BytesIO()
    pq.write_table(t, buf)
    store.put_bytes(
        layout.precompute("MOZ", PRECOMPUTE_VERSION, f"homesteads-{rule}", "p0"), buf.getvalue()
    )


def _ctx(store: storage.LocalStore, version: str | None) -> DataContext:
    entries = []
    if version is not None:
        entries.append(
            CatalogueEntry(
                dataset_id=homesteads.HOMESTEADS_ID,
                version=version,
                iso3="MOZ",
                mode="precompute",
                uri="local://x/calibration.json",
                format="parquet",
                licence="ODbL-1.0",
                attribution="GISEle-L",
            )
        )
    return DataContext(public=store, catalogue=Catalogue(entries))


def test_the_catalogue_entry_picks_the_tables(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = storage.LocalStore(root=tmp_path)
    _side(store, "h1", 1)
    _side(store, "h2", 3)
    b = FeatureSet(
        geometry=np.array([shapely.Point(0, 0), shapely.Point(1, 0)], dtype=object),
        columns={
            "id": np.array(["a", "b"], dtype=object),
            "h3_r5": np.array(["p0", "p0"], dtype=object),
        },
    )
    h1 = f"h1-{PRECOMPUTE_VERSION}"
    assert homesteads.current_version(_ctx(store, h1), "MOZ") == h1
    got = homesteads.site_columns(_ctx(store, h1), "MOZ", b)
    assert got.column("homestead_households").tolist() == [1, 0]  # h1's, whatever the code's
    assert got.column("institution").tolist() == ["", ""]  # h1 has no institutions
    h2 = homesteads.site_columns(_ctx(store, f"h2-{PRECOMPUTE_VERSION}"), "MOZ", b)
    assert h2.column("homestead_households").tolist() == [3, 0]
    # no entry, or one for another precompute: the buildings as they came
    assert homesteads.site_columns(_ctx(store, None), "MOZ", b) is b
    assert homesteads.site_columns(_ctx(store, "h1-v2-old"), "MOZ", b) is b
    # an explicit version reads its tables whatever the catalogue says
    explicit = homesteads.site_columns(_ctx(store, None), "MOZ", b, rule_version="h1")
    assert explicit.column("homestead_households").tolist() == [1, 0]
