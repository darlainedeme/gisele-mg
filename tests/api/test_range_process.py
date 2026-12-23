"""Each lens's whole-range search in a spawned child (GISELE_RANGE_PROCESS=1), with the run's pass
memo answering there, stores the same bytes as the search in the run's own process without it: every
stored output of the golden run, through the real runner, with the switch off and on."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import numpy as np
import pytest

from gisele.api import range_process
from tests.fixtures.golden import LENSES, client_on, new_site
from tests.fixtures.golden import run as _run

# wall-clock seconds, the one file a step writes that differs between two runs
TIMED = "timings.json"
# block 7's containers, written before the range starts, whose bytes differ between any two
# runs of the same inputs: the route's zip (its record's wall-clock seconds; compared array
# by array without them) and the designs' pickle
ZIPPED = ("route.npz",)
PICKLED = ("designs.pkl",)


def _untimed(meta: np.ndarray) -> dict[str, object]:
    """A route's record without its wall-clock seconds (`graph_s`, `steiner_s`)."""
    m = json.loads(str(meta[0]))
    m["stats"] = {k: v for k, v in m.get("stats", {}).items() if not k.endswith("_s")}
    return dict(m)


def _stored(home: Path, run_id: str) -> dict[str, bytes]:
    root = home / "runs" / run_id
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.parent != root and p.name != TIMED
    }


def _datasets(home: Path, run_id: str) -> list[tuple[str, str]]:
    manifest = json.loads((home / "runs" / run_id / "manifest.json").read_text())
    return sorted({(r["dataset_id"], r["version"]) for r in manifest["ledger"]})


def _golden_run(tmp: Path, on: bool, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    monkeypatch.setenv(range_process.SWITCH, "1" if on else "0")
    home = tmp / f"home_{int(on)}"
    client = client_on(tmp / f"data_{int(on)}", home)
    return home, _run(client, new_site(client), {})


def test_the_spawned_range_stores_the_same_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    home_off, off = _golden_run(tmp_path, False, monkeypatch)
    with caplog.at_level(logging.WARNING, logger=range_process.LOG.name):
        home_on, on = _golden_run(tmp_path, True, monkeypatch)
    range_process.close()
    assert not [r for r in caplog.records if r.name == range_process.LOG.name]
    a, b = _stored(home_off, off), _stored(home_on, on)
    # the run's ledger names the same datasets at the same versions (the child's rows reach
    # the run's ledger; each row's retrieval time is its own)
    assert _datasets(home_off, off) == _datasets(home_on, on)
    assert sorted(a) == sorted(b)
    differ = [k for k in a if a[k] != b[k]]
    assert [k for k in differ if not k.endswith(ZIPPED + PICKLED)] == []
    assert not [k for k in differ if k.startswith(range_process.STEP)]
    for k in (k for k in differ if k.endswith(ZIPPED)):
        za, zb = np.load(io.BytesIO(a[k])), np.load(io.BytesIO(b[k]))
        assert sorted(za.files) == sorted(zb.files), k
        assert all(np.array_equal(za[n], zb[n]) for n in za.files if n != "meta"), k
        assert _untimed(za["meta"]) == _untimed(zb["meta"]), k
    searched = [
        lens
        for lens in LENSES
        if json.loads(a[f"{range_process.STEP}@{lens}/output.json"]).get("status") == "computed"
    ]
    assert searched, "the golden run searched the whole range on no lens"
    for lens in searched:
        # the children searched with the run's pass memo (`gisele.api.pass_memo`) answering
        timed = json.loads(
            (home_on / "runs" / on / f"{range_process.STEP}@{lens}" / TIMED).read_text()
        )
        assert timed["process"]["memo_hits"] > 0, lens


def test_a_failing_child_falls_back_to_the_step_in_this_process(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class State:
        run_id, lens = "r_x", "planner"

    def broken(state: object, runs: object) -> dict[str, object]:
        raise TypeError("no recipe for a FakeStore")

    monkeypatch.setattr(range_process, "job", broken)
    with caplog.at_level(logging.WARNING, logger=range_process.LOG.name):
        got = range_process.range_step(State(), None, lambda: "in process")
    assert got == "in process"
    assert len(caplog.records) == 1 and "computed in this process" in caplog.text


def test_the_switch_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(range_process.SWITCH, raising=False)
    assert not range_process.enabled()
    monkeypatch.setenv(range_process.SWITCH, "1")
    assert range_process.enabled()


def test_store_recipes_open_the_same_stores(tmp_path: Path) -> None:
    from gisele.data.scope import Scoped
    from gisele.data.storage import HttpStore, LocalStore, S3Store

    for store in (
        Scoped(LocalStore(tmp_path)),
        S3Store(bucket="b"),
        HttpStore(base_url="https://example.org"),
    ):
        recipe = range_process.store_recipe(store)
        again = range_process.open_store(recipe)
        assert type(again) is type(store)
        assert range_process.store_recipe(again) == recipe
    assert range_process.store_recipe(None) is None
    with pytest.raises(TypeError):
        range_process.store_recipe(object())


def test_a_childs_search_reads_only_the_folders_stored_since_its_warm_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The child's second task on a run (its search after its warm-up) reads again none of
    the stored folders the first read, keeps the run's pass memo, and builds the same
    outputs from the folders kept."""
    from types import SimpleNamespace

    from gisele.api import runner
    from gisele.data import layout
    from gisele.data.storage import LocalStore

    store = LocalStore(tmp_path)
    for step, value in (("block1", 1), ("block2", 2), ("affordability@planner", 3)):
        folder = layout.run_file("r_x", step)
        store.put_bytes(
            f"{folder}/index.json", json.dumps({"layers": [], "files": ["a.bin"]}).encode()
        )
        store.put_bytes(f"{folder}/output.json", json.dumps({"value": value}).encode())
        store.put_bytes(f"{folder}/a.bin", bytes([value]))
    reads: list[str] = []
    real_get = LocalStore.get_bytes

    def counted(self: LocalStore, key: str) -> bytes:
        reads.append(key)
        return real_get(self, key)

    monkeypatch.setattr(LocalStore, "get_bytes", counted)
    monkeypatch.setattr(range_process, "_SITE", {})
    monkeypatch.setattr(
        runner, "new_state", lambda *a, **k: SimpleNamespace(data=object(), results={})
    )
    job = {
        "run_id": "r_x",
        "lens": "planner",
        "aoi": {},
        "card": {},
        "params": {},
        "catalogue_digest": "",
        "runs": range_process.store_recipe(store),
        "public": None,
        "cache": None,
        "point_cache": None,
        "keys": {},
        "catalogue": [],
    }
    # the site and its card go to `new_state` only, stubbed here
    from gisele.core.block0.site import SiteCard
    from gisele.core.types import AOI

    monkeypatch.setattr(AOI, "model_validate", classmethod(lambda cls, d: d))
    monkeypatch.setattr(SiteCard, "model_validate", classmethod(lambda cls, d: d))
    warm = range_process._rebuild({**job, "stored": ["block1", "block2"]})
    memo = range_process._SITE["memo"]
    first = len(reads)
    search = range_process._rebuild(
        {**job, "stored": ["affordability@planner", "block1", "block2"]}
    )
    assert first == 6  # two indexes, two outputs, two files
    assert sorted(reads[first:]) == sorted(
        f"{layout.run_file('r_x', 'affordability@planner')}/{n}"
        for n in ("index.json", "output.json", "a.bin")
    )
    assert range_process._SITE["memo"] is memo
    for name in ("block1", "block2"):
        assert search.results[name].files == warm.results[name].files
        assert search.results[name].output.model_dump() == warm.results[name].output.model_dump()
    assert search.results["affordability@planner"].files == {"a.bin": b"\x03"}
