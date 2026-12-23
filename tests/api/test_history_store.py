"""How this place has changed: computed once per polygon, kept in the site store, and read back by
any later run of the same polygon."""

from __future__ import annotations

from typing import Any

import pytest

from gisele.api import history as hist
from gisele.core.types import AOI
from gisele.data.adapters import DataContext
from gisele.data.catalogue import Catalogue
from gisele.data.storage import LocalStore

RING = [[33.1, -23.36], [33.12, -23.36], [33.12, -23.35], [33.1, -23.35], [33.1, -23.36]]


def aoi(ring: list[list[float]]) -> AOI:
    return AOI(
        geometry={"type": "Polygon", "coordinates": [ring]},
        buffer_m=0,
        crs="EPSG:32736",
        iso3="MOZ",
        hash="x",
    )


def test_second_run_of_the_same_polygon_reads_the_site_store(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def fake_compute(
        ctx: Any, a: AOI, b: Any, persons: Any, overrides: Any, thr: Any, pool: Any
    ) -> dict[str, Any]:
        calls.append(1)
        return {"night_lights": {"first_lit_year": 2024}, "persons": persons}

    monkeypatch.setattr(hist, "compute", fake_compute)
    ctx = DataContext(public=None, catalogue=Catalogue())
    store = LocalStore(root=tmp_path)
    reads: list[int] = []

    def buildings() -> bytes:
        reads.append(1)
        return b""

    body, hit = hist.site_history(ctx, store, aoi(RING), buildings, 100.0)
    assert not hit
    assert body["night_lights"]["first_lit_year"] == 2024
    # the same polygon, its ring started elsewhere and wound the other way: a hit, and the
    # buildings are not read again
    other = list(reversed(RING[1:] + RING[1:2]))
    body2, hit2 = hist.site_history(ctx, store, aoi(other), buildings, 100.0)
    assert hit2
    assert body2 == body
    assert len(calls) == 1
    assert len(reads) == 1
    assert body["site_hash"] in str(next(tmp_path.rglob("*.json")))


def test_a_changed_parameter_or_threshold_is_a_new_key(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hist, "compute", lambda *a, **k: {"x": 1})
    ctx = DataContext(public=None, catalogue=Catalogue())
    store = LocalStore(root=tmp_path)
    _, k0 = hist.cache_key(ctx, aoi(RING), {}, 0.5)
    _, k1 = hist.cache_key(ctx, aoi(RING), {"history.ntl_join_year": 2018}, 0.5)
    _, k2 = hist.cache_key(ctx, aoi(RING), {}, 0.6)
    _, k3 = hist.cache_key(ctx, aoi(RING), {"block3.anything": 1}, 0.5)
    assert len({k0, k1, k2}) == 3
    assert k3 == k0
    hist.site_history(ctx, store, aoi(RING), b"", None, {"block9.x": 2})
    _, hit = hist.site_history(ctx, store, aoi(RING), b"", None, {})
    assert hit  # an edit of another block's input does not recompute the history
