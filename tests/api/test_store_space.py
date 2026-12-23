"""Two copies of the app on one registry and one private bucket keep apart: a trial copy's site
rows, runs, step cache, point cache, site store and batch folders are its own, so its runs never
feed the main copy's, the main copy's outputs never stand in for its own, and each lists and opens
only its own studies, runs and batches. The main copy's keys, paths and rows are the plain ones."""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import portfolio_zip as pz
from gisele.api.app import create_app
from gisele.api.runner import RunParams, aoi_of
from gisele.core.types import Artefact, Mode, Provenance, Status, Tag
from gisele.data import layout, scope
from gisele.data.adapters import MEMO
from gisele.data.cache import Cache
from gisele.data.storage import LocalStore, NotFound
from tests.fixtures import synthetic
from tests.fixtures.runs import WAIT_S

PREVIEW = "trial"
LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


@pytest.fixture
def as_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(scope.APP_ENV, raising=False)


@pytest.fixture
def as_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(scope.APP_ENV, PREVIEW)


# ------------------------------------------------------------------ production is unchanged


@pytest.mark.parametrize("env", [None, "", scope.PRODUCTION])
def test_production_keeps_every_key_and_path_byte_for_byte(
    monkeypatch: pytest.MonkeyPatch, env: str | None
) -> None:
    if env is None:
        monkeypatch.delenv(scope.APP_ENV, raising=False)
    else:
        monkeypatch.setenv(scope.APP_ENV, env)
    key = hashlib.sha256(b"a step").hexdigest()
    assert scope.app() is None
    assert scope.key(key) == key
    assert scope.site_id("s_0123456789abcdef") == "s_0123456789abcdef"
    for path in (
        layout.cache_entry(key, "artefact.json"),
        layout.site_file("h", "history", "k.json"),
        layout.batch_file("b_1", "portfolio.json"),
        pz.zip_path("b_1", "k"),
        "cache/sources/rwi/MOZ/v1.csv",
        "runs/r_1/block1/output.json",
    ):
        assert scope.scoped_key(path) == path
    assert layout.cache_entry(key, "artefact.json") == f"cache/{key}/artefact.json"


# ------------------------------------------------------------------ the preview's own keys


def test_a_preview_keys_and_paths_follow_its_app_name(monkeypatch: pytest.MonkeyPatch) -> None:
    key = hashlib.sha256(b"a step").hexdigest()
    got: dict[str, tuple[str, str, str, str]] = {}
    for app in (PREVIEW, "trial-2"):
        monkeypatch.setenv(scope.APP_ENV, app)
        assert scope.app() == app
        got[app] = (
            scope.key(key),
            scope.site_id("s_0123456789abcdef"),
            scope.scoped_key(layout.cache_entry(key, "artefact.json")),
            scope.scoped_key(layout.site_file("h", "history", "k.json")),
            scope.scoped_key(layout.batch_file("b_1", "portfolio.json")),
            scope.scoped_key(pz.zip_path("b_1", "k")),
        )
        salted, site, entry, site_file, table, zipped = got[app]
        assert salted == hashlib.sha256(f"{app}|{key}".encode()).hexdigest() != key
        assert site.startswith("s_") and len(site) == 18 and site != "s_0123456789abcdef"
        assert entry == f"cache-preview/{app}/{key}/artefact.json"
        assert site_file == f"sites-preview/{app}/h/history/k.json"
        assert table == f"batches-preview/{app}/b_1/portfolio.json"
        assert zipped == f"batches-preview/{app}/b_1/reports/k.zip"
        # what every app reads where production wrote it: the mirrored sources, and run
        # folders, whose ids are the run's own
        for path in ("cache/sources/rwi/MOZ/v1.csv", "cache/reference/x/MOZ/d.parquet"):
            assert scope.scoped_key(path) == path
        assert scope.scoped_key("runs/r_1/block1/output.json") == "runs/r_1/block1/output.json"
    a, b = got.values()
    assert all(x != y for x, y in zip(a, b, strict=True))


def test_the_batch_table_and_zip_of_each_app_are_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = scope.Scoped(LocalStore(tmp_path))
    table, status = layout.batch_file("b_1", "portfolio.json"), pz.status_path("b_1", "k")
    monkeypatch.setenv(scope.APP_ENV, PREVIEW)
    store.put_bytes(table, b"preview")
    pz.write_status(store, "b_1", "k", {"status": "done"})
    assert (tmp_path / "batches-preview" / PREVIEW / "b_1" / "portfolio.json").exists()
    assert sorted(store.list("batches/b_1")) == sorted([status, table])
    monkeypatch.delenv(scope.APP_ENV)
    assert not (tmp_path / "batches").exists()
    assert not store.exists(table) and pz.read_status(store, "b_1", "k") is None
    with pytest.raises(NotFound):
        store.get_bytes(table)
    store.put_bytes(table, b"production")
    assert (tmp_path / "batches" / "b_1" / "portfolio.json").read_bytes() == b"production"
    monkeypatch.setenv(scope.APP_ENV, PREVIEW)
    assert store.get_bytes(table) == b"preview"


def _artefact(value: str) -> Artefact[Any]:
    prov = Provenance(
        dataset_id="pvgis",
        version="5.3",
        mode=Mode.API,
        tag=Tag.MEASURED,
        licence="CC BY 4.0",
        attribution="test",
    )
    return Artefact(payload={"v": value}, provenance=(prov,), status=Status.COMPUTED)


def test_the_point_cache_of_each_app_writes_and_reads_only_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = Cache(scope.Scoped(LocalStore(tmp_path)))
    key = hashlib.sha256(b"a point").hexdigest()
    monkeypatch.setenv(scope.APP_ENV, PREVIEW)
    cache.put(key, _artefact("preview"))
    assert (tmp_path / "cache-preview" / PREVIEW / key / "payload.json").exists()
    assert not (tmp_path / "cache").exists()
    monkeypatch.delenv(scope.APP_ENV)
    assert cache.get(key) is None  # production never sees the preview's entry
    cache.put(key, _artefact("production"))
    assert (tmp_path / "cache" / key / "payload.json").exists()
    got = cache.get(key)
    assert got is not None and got.payload == {"v": "production"}
    monkeypatch.setenv(scope.APP_ENV, PREVIEW)
    got = cache.get(key)
    assert got is not None and got.payload == {"v": "preview"}  # nor the preview production's


# ------------------------------------------------------------------ one registry, two apps


@pytest.fixture(scope="module")
def apps() -> Iterator[dict[str, Any]]:
    mp = pytest.MonkeyPatch()
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="preview_scope_"))
    ctx = synthetic.build(tmp / "data")
    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp / "home"))
    api = client.app.state.services()[0]  # type: ignore[attr-defined]
    body = {"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False}

    def site_and_run() -> tuple[str, dict[str, Any]]:
        site = client.post("/api/sites", json=body).json()["site"]["site_id"]
        got = client.post("/api/runs", json={"site_id": site, "params": {}}).json()
        api.wait(got["run_id"], timeout=WAIT_S)
        assert api.registry.get_run(got["run_id"])["status"] == "done"
        return site, got

    hits: list[str] = []
    get = api.registry.cache_get

    def counted(key: str) -> Any:
        hit = get(key)
        if hit is not None:
            hits.append(key)
        return hit

    mp.delenv(scope.APP_ENV, raising=False)
    prod_site, prod = site_and_run()
    mp.setenv(scope.APP_ENV, PREVIEW)
    api.registry.cache_get = counted
    try:
        prev_site, prev = site_and_run()
    finally:
        del api.registry.cache_get
    prev_hits = list(hits)
    mp.delenv(scope.APP_ENV)
    prod_site_again = client.post("/api/sites", json=body).json()["site"]["site_id"]
    again = client.post("/api/runs", json={"site_id": prod_site_again, "params": {}}).json()
    try:
        yield {
            "api": api,
            "prod_site": prod_site,
            "prod": prod,
            "prev_site": prev_site,
            "prev": prev,
            "prev_hits": prev_hits,
            "prod_site_again": prod_site_again,
            "again": again,
        }
    finally:
        mp.undo()


def _blocks(api: Any, run_id: str) -> dict[str, dict[str, Any]]:
    return {b["block"]: b for b in api.registry.get_blocks(run_id)}


def test_a_preview_registers_its_own_site_row(
    apps: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    api = apps["api"]
    assert apps["prev_site"] != apps["prod_site"] == apps["prod_site_again"]
    prod = api.registry.get_site(apps["prod_site"])
    assert prod["site_card"]["site_id"] == apps["prod_site"]
    monkeypatch.setenv(scope.APP_ENV, PREVIEW)
    prev = api.registry.get_site(apps["prev_site"])
    assert prev["site_card"]["site_id"] == apps["prev_site"]


def test_each_row_carries_its_app_and_each_app_lists_and_opens_only_its_own(
    apps: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither app lists or opens the other's site or run."""
    api, prod, prev = apps["api"], apps["prod"], apps["prev"]
    reg = api.registry

    def app_of(table: str, col: str, value: str) -> Any:
        return reg.db.query(f"SELECT app FROM {table} WHERE {col} = %s", (value,))[0]["app"]

    assert app_of("sites", "site_id", apps["prod_site"]) is None
    assert app_of("runs", "run_id", prod["run_id"]) is None
    assert app_of("sites", "site_id", apps["prev_site"]) == PREVIEW
    assert app_of("runs", "run_id", prev["run_id"]) == PREVIEW
    for app, mine, theirs in (
        (None, (apps["prod_site"], prod["run_id"]), (apps["prev_site"], prev["run_id"])),
        (PREVIEW, (apps["prev_site"], prev["run_id"]), (apps["prod_site"], prod["run_id"])),
    ):
        if app is None:
            monkeypatch.delenv(scope.APP_ENV, raising=False)
        else:
            monkeypatch.setenv(scope.APP_ENV, app)
        studies = {s["site_id"] for s in reg.list_studies(internal=True)}
        runs = {r["run_id"] for r in reg.list_runs(internal=True)}
        assert mine[0] in studies and theirs[0] not in studies
        assert mine[1] in runs and theirs[1] not in runs
        assert reg.get_site(mine[0]) is not None and reg.get_site(theirs[0]) is None
        assert reg.get_run(mine[1]) is not None and reg.get_run(theirs[1]) is None
        assert theirs[1] not in reg.site_runs(theirs[0])
        assert not reg.rename_site(theirs[0], "not mine")


def test_a_preview_reuses_no_production_run_and_reads_no_production_step(
    apps: dict[str, Any],
) -> None:
    api, prod, prev = apps["api"], apps["prod"], apps["prev"]
    assert prev["run_id"] != prod["run_id"] and prev["cached"] is False
    assert apps["prev_hits"] == []
    mine, theirs = _blocks(api, prev["run_id"]), _blocks(api, prod["run_id"])
    assert "cached" not in {b["status"] for b in mine.values()}
    done = [k for k, b in mine.items() if b["status"] == "done" and b["cache_key"]]
    assert len(done) > 20
    site_prev, site_prod = apps["prev_site"].encode(), apps["prod_site"].encode()
    for k in done:
        # its own keys, and the same output but for the site id it carries, since the code
        # is the same
        assert mine[k]["cache_key"] != theirs[k]["cache_key"], k
        ours = api.read(prev["run_id"], k, "output.json").replace(site_prev, site_prod)
        assert ours == api.read(prod["run_id"], k, "output.json"), k
    prod_key = api.registry.get_run(prod["run_id"])["run_key"]
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(scope.APP_ENV, PREVIEW)
        assert api.registry.get_run(prev["run_id"])["run_key"] != prod_key


def test_production_never_sees_a_preview_write_and_still_reuses_its_own_run(
    apps: dict[str, Any],
) -> None:
    api, prod, prev = apps["api"], apps["prod"], apps["prev"]
    assert apps["again"] == {"run_id": prod["run_id"], "cached": True}
    row = api.registry.get_site(apps["prod_site"])
    aoi = aoi_of(row)
    key = api.run_key(aoi, RunParams(), api.catalogue_digest(aoi))
    assert api.registry.find_done_run(key) == prod["run_id"]
    looked = 0
    for b in _blocks(api, prod["run_id"]).values():
        if b["status"] == "done" and b["cache_key"]:
            hit = api.registry.cache_get(b["cache_key"])
            # every production key still leads to production's own output, never the preview's
            assert hit is not None and prev["run_id"] not in hit["output_uri"], b["block"]
            looked += 1
    assert looked > 20
