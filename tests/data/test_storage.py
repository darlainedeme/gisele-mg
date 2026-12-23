from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gisele.data import layout
from gisele.data.storage import LocalStore, NotFound, StoreError


def test_local_store_roundtrip(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    store.put_bytes("runs/r1/manifest.json", b'{"a": 1}')
    assert store.exists("runs/r1/manifest.json")
    assert store.get_bytes("runs/r1/manifest.json") == b'{"a": 1}'
    assert store.get_range("runs/r1/manifest.json", 1, 4) == b'"a":'
    assert store.size("runs/r1/manifest.json") == 8
    assert store.list("runs/") == ["runs/r1/manifest.json"]
    store.delete("runs/r1/manifest.json")
    assert not store.exists("runs/r1/manifest.json")


def test_local_store_missing_key(tmp_path: Path) -> None:
    with pytest.raises(NotFound):
        LocalStore(tmp_path).get_bytes("nope")


def test_local_store_refuses_escaping_keys(tmp_path: Path) -> None:
    with pytest.raises(StoreError):
        LocalStore(tmp_path / "root").put_bytes("../outside", b"x")


def test_layout_keys() -> None:
    assert layout.catalogue_index() == "catalogue/index.parquet"
    assert (
        layout.extract("moz", "worldpop", "R2025A", "a.tif") == "extracts/MOZ/worldpop/R2025A/a.tif"
    )
    assert layout.precompute("MOZ", "v1", "buildings", "85abc") == (
        "precompute/MOZ/v1/buildings/85abc.parquet"
    )
    assert layout.run_file("r1", "block2", "twin.json") == "runs/r1/block2/twin.json"
    assert set(layout.LAYOUT_README) >= set(layout.PUBLIC_PREFIXES + layout.PRIVATE_PREFIXES)


class _Body:
    def __init__(self, data: bytes, stall: bool) -> None:
        self.data, self.stall = data, stall

    def read(self) -> bytes:
        if self.stall:
            from botocore.exceptions import ReadTimeoutError

            raise ReadTimeoutError(endpoint_url="https://r2.test")
        return self.data


class _StallingClient:
    """An S3 client whose first answers' bodies stop arriving (a page request and a site's creation
    held a minute each)."""

    def __init__(self, stalls: int) -> None:
        self.stalls = stalls
        self.calls = 0

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls += 1
        return {"Body": _Body(b"payload", self.calls <= self.stalls), "ContentRange": "bytes 0-6/7"}


def test_a_read_whose_body_stops_is_sent_again() -> None:
    from gisele.data.storage import BODY_ATTEMPTS, READ_TIMEOUT_S, S3Store

    assert READ_TIMEOUT_S == 5  # a request that hears nothing for 5 s is sent again
    store = S3Store(bucket="gisele-test")
    store._shared = _StallingClient(stalls=BODY_ATTEMPTS - 1)
    assert store.get_bytes("k") == b"payload"
    assert store._shared.calls == BODY_ATTEMPTS
    store._shared = _StallingClient(stalls=1)
    assert store.get_tail("k", 7) == (b"payload", 7)
    stuck = S3Store(bucket="gisele-test")
    stuck._shared = _StallingClient(stalls=10)
    with pytest.raises(StoreError, match="the body stopped"):
        stuck.get_range("k", 0, 7)
    assert stuck._shared.calls == BODY_ATTEMPTS
