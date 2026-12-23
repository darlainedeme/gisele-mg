"""Tests of risks unread."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import risks as ar
from gisele.api.app import create_app
from gisele.core.types import Artefact
from gisele.data import raster
from gisele.data.adapters import MEMO
from gisele.data.storage import StoreError
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
MIRRORED = "S24E033"  # the synthetic MOZ mirror's one WorldCover tile
OFFSHORE = (60.1, -29.9, 60.2, -29.8)  # tile S30E060, in no mirror: read from ESA's bucket


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("unread_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("unread_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return {"client": client, "run_id": run_id, "ctx": ctx}


def _opens(error: Exception | None) -> Any:
    @contextlib.contextmanager
    def open_raster(url: str) -> Iterator[None]:
        if error is not None:
            raise error
        yield None

    return open_raster


@pytest.mark.parametrize(
    ("error", "sea"),
    [
        (OSError("HTTP response code: 404 - Failure writing output to destination"), True),
        (OSError("CURL error: Recv failure: Connection reset by peer"), False),
        (OSError("CURL error: CONNECT tunnel failed, response 403"), False),
        (None, False),  # the tile is there: the window could not be read
    ],
)
def test_esa_s_404_is_open_sea_any_other_failure_unread(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: Exception | None, sea: bool
) -> None:
    monkeypatch.setattr(raster, "open_raster", _opens(error))
    none: Artefact[Any] = Artefact(payload=None, provenance=())
    unread, at_sea = ar.worldcover_gaps(env["ctx"], OFFSHORE, "MOZ", none)
    assert (unread, at_sea) == (([], ["S30E060"]) if sea else (["S30E060"], []))


def test_a_mirrored_tile_that_fails_is_unread_never_sea(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # the mirror holds only tiles ESA publishes, so its failure is never the sea
    monkeypatch.setattr(raster, "open_raster", _opens(OSError("HTTP response code: 404")))
    b = (LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
    none: Artefact[Any] = Artefact(payload=None, provenance=())
    assert ar.worldcover_gaps(env["ctx"], b, "MOZ", none) == ([MIRRORED], [])


def _count_registers(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    built = [0]
    real = ar.register

    def counted(*a: Any, **kw: Any) -> dict[str, Any]:
        built[0] += 1
        return real(*a, **kw)

    monkeypatch.setattr(ar, "register", counted)
    return built


def test_an_unread_tile_reads_not_assessed_and_is_not_kept(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, run_id = env["client"], env["run_id"]
    url = f"/api/runs/{run_id}/risks?t.wetland_near_m=2000"  # a key of its own
    real_read = raster.read_window

    def failing(u: str, *a: Any, **kw: Any) -> Any:
        if MIRRORED in u:
            raise OSError("CURL error: Recv failure: Connection reset by peer")
        return real_read(u, *a, **kw)

    with monkeypatch.context() as m:
        m.setattr(raster, "read_window", failing)
        body = c.get(url).json()
    by = {r["id"]: r for r in body["rows"]}
    for rid in ("wetland", "tree_cover"):
        assert by[rid]["level"] == "not_assessed", rid
        assert by[rid]["evidence"].startswith(f"WorldCover tile {MIRRORED} could not be read")
    assert body["sources_unread"] == [f"WorldCover tile {MIRRORED}"]
    # not kept: with the tile back, the same request reads it
    again = {r["id"]: r for r in c.get(url).json()["rows"]}
    assert again["wetland"]["level"] != "not_assessed"
    assert again["tree_cover"]["level"] != "not_assessed"
    assert c.get(url).json()["sources_unread"] == []


def test_the_hazard_editions_are_in_the_cache_key(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, run_id = env["client"], env["run_id"]
    url = f"/api/runs/{run_id}/risks?t.wetland_near_m=1500"
    built = _count_registers(monkeypatch)
    c.get(url)
    c.get(url)
    assert built[0] == 1  # kept
    editions = ar.editions(env["ctx"], "MOZ")
    assert [e[0] for e in editions] == [
        "jrc-flood-rp100",
        "ucdp-ged",
        "ibtracs-si",
        "esa-worldcover",
    ]
    # a flood mirror published for the country: the register is built again
    published = [["jrc-flood-rp100", "2024-1", "sha256:x"], *editions[1:]]
    monkeypatch.setattr(ar, "editions", lambda ctx, iso3: published)
    c.get(url)
    assert built[0] == 2


def test_a_layer_the_store_failed_to_give_is_not_kept(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, run_id = env["client"], env["run_id"]
    url = f"/api/runs/{run_id}/risks?t.wetland_near_m=1000"
    orch = c.app.state.services()[0]
    real = orch.read

    def read(rid: str, block: str, *parts: str) -> Any:
        if block == "block2" and parts[-1:] == ("roads.json",):
            raise StoreError("the store did not answer")
        return real(rid, block, *parts)

    monkeypatch.setattr(orch, "read", read)
    built = _count_registers(monkeypatch)
    c.get(url)
    c.get(url)
    assert built[0] == 2


def test_a_hazard_index_the_store_failed_to_give_is_unread_and_not_kept(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed read is now unread: never memoised, named in `sources_unread`, and the register is
    not kept."""
    from gisele.data import risks as dr

    c, run_id = env["client"], env["run_id"]
    url = f"/api/runs/{run_id}/risks?t.wetland_near_m=900"
    store = env["ctx"].public
    real = store.get_bytes

    def get_bytes(key: str, *a: Any, **kw: Any) -> Any:
        if key == f"{dr.NAMESPACE}/index.parquet":
            raise StoreError("the store did not answer")
        return real(key, *a, **kw)

    MEMO.clear()
    built = _count_registers(monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(store, "get_bytes", get_bytes)
        assert isinstance(dr.risks_catalogue(store), dr.UnreadCatalogue)
        body = c.get(url).json()
        assert "the hazard catalogue's index" in body["sources_unread"]
        c.get(url)
        assert built[0] == 2  # not kept
    # with the store back, the index is read, memoised, and the register kept
    cat = dr.risks_catalogue(store)
    assert not isinstance(cat, dr.UnreadCatalogue) and dr.risks_catalogue(store) is cat
    assert "the hazard catalogue's index" not in c.get(url).json()["sources_unread"]
    c.get(url)
    assert built[0] == 3


def test_a_missing_hazard_index_is_no_mirror_yet_not_unread() -> None:
    """No index in the namespace is "no mirror yet", as before: an empty catalogue, kept."""
    from gisele.data import risks as dr
    from gisele.data.storage import NotFound

    class Empty:
        def uri(self, key: str) -> str:
            return f"mem://empty/{key}"

        def get_bytes(self, key: str) -> bytes:
            raise NotFound(key)

    store: Any = Empty()
    MEMO.clear()
    cat = dr.risks_catalogue(store)
    assert not isinstance(cat, dr.UnreadCatalogue) and len(cat) == 0
    assert dr.risks_catalogue(store) is cat
