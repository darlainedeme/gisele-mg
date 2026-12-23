"""Each step's two versions: the version of the step that computed an output and the format version
the output prints, recorded in the step's index at run time, served first in the block endpoint's
JSON and named in every export, with no stored output, cache key or run key moved."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import portfolio as pf
from gisele.api import report as rp
from gisele.api import rwi_credit
from gisele.api import step_versions as sv
from gisele.api import verdict as vd
from gisele.core import canonical, graph
from gisele.data import layout
from tests.api.test_batch import OUTPUTS, SITE, _view
from tests.api.test_report import outputs, run_data
from tests.fixtures import golden

PARAMS = {
    "bundles": ["central"],
    "draws": 16,
    "mode": "fixed_offer",
    "supply_engine": "preview_only",
}
# where a step's output prints an older format version than the step that computed it, on the
# default graph: the steps whose output the synthetic run stores
DIFFER = {
    # Block 4 prints its own block4/19 since E11b. Group 3 then keys block6/40 and prints it on a
    # run with a biomass reading beside wind, as the default run has, so block 6 no longer differs;
    # it keys block8/26, printed only with a fuel series shorter than the horizon, so this run
    # prints group 1's block8/23. The per-year follow-up keyed block8/27, printed only where the
    # served kWh or block 6's litres stop before the horizon, which this run's do not. The
    # provisional hydro cost keyed block8/28, printed only where a hydro scheme is held. 31 prints
    # only where a bundle no grant closes carries it, so the default run prints 30 under the key 31.
    # The per-year follow-up keys 32, printed only where the load's years stop before the horizon,
    # so this run still prints 30 the irrigation points key block9/33, printed only with them
    "block9": ("block9/37", "block9/30"),
    # they key block8/30 too, printed only with them: this run has staff, so it prints 29
    "block8": ("block8/37", "block8/29"),
    # block 3 keys block3/48 for the optional share and pinned floor and block3/50 for
    # explicit household energy edits, and still prints block3/42 with the share off and no edits
    # (the default offer is hybrid, so the 45 does not apply). Block 1 keys block1/24 since the
    # country table's snapshot rows and prints it on the synthetic site, a Mozambique site that
    # gains them, so it no longer differs here. The facility records key block3/59 and block4/25,
    # and the demand breakdown keys block3/62 and block4/27; with the switch off, their stored
    # formats remain block3/42 and block4/20.
    "block3": ("block3/74", "block3/42"),
    # the dry season and the irrigation points key block4/28, printed only where an irrigation case
    # is placed: the synthetic run places none, so it prints 20. The population plan keys block4/29,
    # and the population plan on by default block4/30; an irrigation run keeps printing 28 a default
    # run takes the population plan and prints its version, as a run with the population plan did.
    # The population plan keeping v2's resource-sized candidates beside its plan keys block4/31 and
    # prints productive-population/8 where it keeps one: the synthetic site keeps four, so it prints
    # 8 (7 where none is kept)
    "block4": ("block4/38", "productive-population/9"),
    # block 1 keys block1/25 since the protected-area screen's words and
    # prints 25 only where they move; the synthetic site's reserve lies 600 m off, so 24
    "block1": ("block1/31", "block1/24"),
    # the input guard keys block7/34 and prints it only where it stops a design: the synthetic
    # site's connections are all within their limits, so every step prints 32. The population plan
    # keys block7/35, its flip 36; a guard-stopped output keeps printing 34
    **dict.fromkeys(
        (
            "block7_route",
            "block7_connect",
            "block7_search",
            "block7_chosen",
            "block7",
            "block7_plots",
        ),
        ("block7/55", "block7/32"),
    ),
    # affordability/22 (the detailed pass) printed 21 where none ran; since 23 every run's points
    # move and print 23. B1 keys block6/41 and affordability/24, printed only where block 6 sizes a
    # hydro scheme; this run has none, so it prints block6/40 and affordability/23. Affordability
    # keys 25 since the no-feasible-network label, printed only where block 7 finds no design: not
    # here, so 23. It keys 27 since the cost-covering design, a file of its own: still printed 23
    # here
    "block6": ("block6/50", "block6/40"),
    "block6_preview": ("block6/50", "block6/40"),
    # the irrigation points key affordability/28, printed only with them, so 23 here; the population
    # plan keys 29, and a run with irrigation points keeps printing 28
    "affordability": ("affordability/37", "affordability/23"),
    "affordability_range": ("affordability/37", "affordability/23"),
}


# ------------------------------------------------------------------------- the injection


def test_the_injection_puts_the_members_first_and_keeps_every_byte_after() -> None:
    body = b'{"a":1,"b":[1,2.5,{"c":"Caf\xc3\xa9"}],"code_version":"block1/17"}'
    members = {sv.FORMAT: "block1/17", sv.STEP: "block1/18"}
    out = sv.inject(body, members)
    head = b'{"output_format_version":"block1/17","step_version":"block1/18",'
    assert out.startswith(head) and out[len(head) :] == body[1:]
    parsed = json.loads(out)
    assert list(parsed)[:2] == [sv.FORMAT, sv.STEP]
    assert {k: v for k, v in parsed.items() if k not in members} == json.loads(body)


def test_the_injection_handles_an_empty_object_a_null_and_a_body_that_is_not_one() -> None:
    old = sv.served(None)
    assert old == {sv.FORMAT: None, sv.STEP: None, sv.NOTE: sv.NOT_RECORDED}
    out = sv.inject(b"{}", old)
    assert json.loads(out) == old
    assert out == (
        b'{"output_format_version":null,"step_version":null,'
        b'"versions_note":"not recorded for this run (computed before 3 Nov 2026)"}'
    )
    assert json.loads(sv.inject(b"{ }", old)) == old
    # leading space before the object (no stored output has it) and a list are kept as they are
    assert sv.inject(b'  {"x":1}', old).startswith(b'  {"output_format_version":null,')
    assert sv.inject(b"[1,2]", old) == b"[1,2]"
    assert sv.inject(b'{"x":1}', {}) == b'{"x":1}'


def test_served_names_both_versions_and_a_backfill_mark() -> None:
    index = {"layers": [], "files": [], "sha256": "x", sv.STEP: "mgpy/19", sv.FORMAT: "mgpy/18"}
    assert sv.served(index) == {sv.FORMAT: "mgpy/18", sv.STEP: "mgpy/19"}
    marked = {**index, sv.RECORDED: "backfilled from the graph at abc"}
    assert sv.served(marked)[sv.RECORDED] == "backfilled from the graph at abc"
    # an index whose step prints no format version
    assert sv.served({sv.STEP: "affordability/21", sv.FORMAT: None}) == {
        sv.FORMAT: None,
        sv.STEP: "affordability/21",
    }


def test_the_compact_cell_names_a_format_only_where_it_differs() -> None:
    idx: dict[str, dict[str, Any]] = {
        "block1": {sv.STEP: "block1/18", sv.FORMAT: "block1/17"},
        "block2": {sv.STEP: "block2/14", sv.FORMAT: "block2/14"},
        "affordability@planner": {sv.STEP: "affordability/21", sv.FORMAT: None},
        "affordability@investor": {sv.STEP: "affordability/21", sv.FORMAT: None},
    }
    names = sv.order(["affordability@investor", "block2", "affordability@planner", "block1"])
    assert names == ["block1", "block2", "affordability@planner", "affordability@investor"]
    assert sv.compact([(n, idx[n]) for n in names]) == (
        "block1/18 (format block1/17); block2/14; affordability/21"
    )
    assert sv.of_steps(names, lambda ns: {n: idx[n] for n in ns}) == (
        "block1/18 (format block1/17); block2/14; affordability/21"
    )
    # a run that recorded none reads the note; a step that recorded none is named so
    assert sv.compact([("block1", {"layers": []}), ("block2", None)]) == sv.NOT_RECORDED
    assert sv.compact([("block1", idx["block1"]), ("block9@planner", None)]) == (
        "block1/18 (format block1/17); block9 (not recorded)"
    )
    mark = "backfilled from the graph at 0123456789abcdef0123456789abcdef01234567"
    assert sv.compact([("block2", {**idx["block2"], sv.RECORDED: mark})]) == f"block2/14; {mark}"
    assert sv.compact([]) is None and sv.of_steps(names, None) is None


# ------------------------------------------------------------------ the synthetic run


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    root = tmp_path_factory.mktemp("step_versions")
    client = golden.client_on(root / "data", root / "home")
    return client, golden.new_site(client)


@pytest.fixture(scope="module")
def runs(site: tuple[TestClient, str]) -> dict[str, Any]:
    """A run, then a second that differs only in its offer, so blocks 1, 2 and 5 come from
    the first one's cache entries; block 1's entry first loses its versions, as an entry
    computed before the index named them would have none, and block 2's gains a backfill's
    mark."""
    client, sid = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    first = golden.run(client, sid, PARAMS)
    indexes = {
        b["block"]: json.loads(orch.read(first, b["block"], "index.json"))
        for b in orch.registry.get_blocks(first)
        if b["status"] in ("done", "cached")
    }
    served = {name: client.get(f"/api/runs/{first}/blocks/{name}").content for name in indexes}
    old = {k: v for k, v in indexes["block1"].items() if k not in (sv.STEP, sv.FORMAT)}
    key = layout.run_file(first, "block1", "index.json")
    orch.runs.put_bytes(key, json.dumps(old).encode(), "application/json")
    orch.memory.put(key, json.dumps(old).encode())
    # and block 2's entry names its versions only by a backfill's mark
    marked = {**indexes["block2"], sv.RECORDED: "backfilled from the graph at a test commit"}
    key = layout.run_file(first, "block2", "index.json")
    orch.runs.put_bytes(key, json.dumps(marked).encode(), "application/json")
    orch.memory.put(key, json.dumps(marked).encode())
    offer = {"tariff_usd_per_kwh": 0.14, "connection_fee_usd": 25.0}
    second = golden.run(client, sid, {**PARAMS, "offer": offer})
    return {"first": first, "second": second, "indexes": indexes, "served": served}


def test_every_step_records_both_versions_beside_an_unchanged_output(
    site: tuple[TestClient, str], runs: dict[str, Any]
) -> None:
    client, _ = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    rid, indexes = runs["first"], runs["indexes"]
    assert len(indexes) >= 15
    differ = {}
    for name, index in indexes.items():
        step = graph.split_branch(name)[0]
        body = orch.read(rid, name, "output.json")
        assert index["sha256"] == canonical.sha256_hex(body), name
        assert index[sv.STEP] == orch.specs[step].code_version, name
        assert index[sv.FORMAT] == json.loads(body).get("code_version"), name
        assert set(index) == {"layers", "files", "sha256", sv.STEP, sv.FORMAT}
        if index[sv.FORMAT] not in (None, index[sv.STEP]):
            differ[step] = (index[sv.STEP], index[sv.FORMAT])
    # the synthetic site has no homestead table, so blocks 1 and 2 count households by the rule
    # before homesteads; block 1 prints 24 on those rows, since the site is in Mozambique and gains
    # the country table's snapshot rows 25 (the protected-area screen in one reading) prints only
    # where its words move: this site's reserve lies 600 m off, so it keys 25 and prints 24
    assert indexes["block1"][sv.STEP] == "block1/31"
    assert indexes["block1"][sv.FORMAT] == "block1/24"
    assert indexes["block2"][sv.STEP] == indexes["block2"][sv.FORMAT] == "block2/22"
    assert differ == DIFFER
    # a lens branch carries its step's versions
    for lens in graph.LENSES:
        assert indexes[f"affordability@{lens}"][sv.STEP] == "affordability/37"
        assert indexes[f"affordability@{lens}"][sv.FORMAT] == "affordability/23"
        assert indexes[f"block6@{lens}"][sv.FORMAT] == "block6/40"
        assert indexes[f"block6@{lens}"][sv.STEP] == "block6/50"


def test_the_block_endpoint_serves_the_versions_first_and_the_stored_bytes_after(
    site: tuple[TestClient, str], runs: dict[str, Any]
) -> None:
    client, _ = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    rid = runs["first"]
    for name, got in runs["served"].items():
        stored = orch.read(rid, name, "output.json") if name != "block1" else None
        index = runs["indexes"][name]
        head = sv.inject(b"{}", sv.served(index))[:-1] + b","
        assert got.startswith(head), name
        if stored is not None:
            assert got[len(head) :] == stored[1:], name
    b1 = json.loads(runs["served"]["block1"])
    assert (b1["step_version"], b1["output_format_version"]) == ("block1/31", "block1/24")
    assert b1["code_version"] == "block1/24"  # the output's own field, as stored
    # the plain name of a lens step reads the planner's branch, versions and all
    plain = client.get(f"/api/runs/{rid}/blocks/affordability").json()
    assert (plain["step_version"], plain["output_format_version"]) == (
        "affordability/37",
        "affordability/23",
    )


def test_an_index_without_versions_serves_nulls_and_the_note(
    site: tuple[TestClient, str], runs: dict[str, Any]
) -> None:
    client, _ = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    rid = runs["first"]
    r = client.get(f"/api/runs/{rid}/blocks/block1")
    assert r.status_code == 200
    out = r.json()
    assert out["step_version"] is None and out["output_format_version"] is None
    assert out["versions_note"] == "not recorded for this run (computed before 3 Nov 2026)"
    stored = orch.read(rid, "block1", "output.json")
    head = sv.inject(b"{}", sv.served(None))[:-1] + b","
    assert r.content == head + stored[1:]


def test_a_step_from_the_cache_serves_the_same_versions(
    site: tuple[TestClient, str], runs: dict[str, Any]
) -> None:
    client, _ = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    rid = runs["second"]
    status = {b["block"]: b["status"] for b in orch.registry.get_blocks(rid)}
    assert status["block1"] == status["block2"] == "cached" and status["block3"] == "done"
    for name in ("block1", "block2", "block3"):
        index = json.loads(orch.read(rid, name, "index.json"))
        assert index[sv.STEP] == runs["indexes"][name][sv.STEP], name
        assert index[sv.FORMAT] == runs["indexes"][name][sv.FORMAT], name
        served = client.get(f"/api/runs/{rid}/blocks/{name}").json()
        assert served[sv.STEP] == index[sv.STEP] and served[sv.FORMAT] == index[sv.FORMAT]
    # a backfill's mark stays with the run it was written for: the new run records its own
    assert sv.RECORDED not in json.loads(orch.read(rid, "block2", "index.json"))
    # block 1's entry had lost its versions: the run that read it from the cache wrote them in
    # from its own spec and the stored output, and its output is the entry's byte for byte
    assert json.loads(orch.read(rid, "block1", "index.json"))[sv.STEP] == "block1/31"
    assert orch.read(rid, "block1", "output.json") == orch.read(
        runs["first"], "block1", "output.json"
    )
    assert (
        client.get(f"/api/runs/{rid}/blocks/block1").json()["output_format_version"] == "block1/24"
    )


def test_the_report_lists_each_step_it_reads_with_both_versions(
    site: tuple[TestClient, str], runs: dict[str, Any]
) -> None:
    client, _ = site
    rid = runs["second"]
    r = client.get(f"/api/runs/{rid}/report.html")
    assert r.status_code == 200
    assert "<h2>Annex 9 / Run passport and local choices</h2>" in r.text

    def on(page_id: str) -> str:
        # one v8 page, to the next page's start: the passport and its versions table, never the
        # datasets table v8 sets between them
        return r.text.split(f"<section id='{page_id}'")[1].split("<section id='")[0]

    annex = on("annex_c") + on("step-versions")
    assert "report/20" in annex
    assert "<td class=''>block1</td><td class=''>block1/31</td><td class=''>block1/24</td>" in annex
    assert (
        "<td class=''>affordability@planner</td><td class=''>affordability/37</td>"
        "<td class=''>affordability/23</td>"
    ) in annex
    assert "not recorded" not in annex


def test_the_verdict_names_the_runs_commit_and_its_steps_versions(
    site: tuple[TestClient, str], runs: dict[str, Any]
) -> None:
    client, _ = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    rid = runs["second"]
    sha = orch.registry.get_run(rid)["git_sha"]
    v = client.get(f"/api/runs/{rid}/verdict").json()
    assert v["code_sha"] == sha
    both = "affordability/37 (format affordability/23)"
    assert v["lenses"]["planner"]["step_versions"] == both
    rows = list(csv.DictReader(io.StringIO(client.get(f"/api/runs/{rid}/verdict.csv").text)))
    assert list(rows[0])[-2:] == ["code_sha", "step_versions"]
    assert {(r["code_sha"], r["step_versions"]) for r in rows} == {(sha, both)}


# ------------------------------------------------------------------ the exports, offline


def test_the_portfolio_row_and_csv_carry_the_commit_and_the_step_versions() -> None:
    # block 1 is read and its index names no version
    outs: dict[str, Any] = {**OUTPUTS, "block1": {"indicators": []}}
    idx: dict[str, dict[str, Any]] = {
        "block2": {sv.STEP: "block2/14", sv.FORMAT: "block2/14"},
        "block3": {sv.STEP: "block3/40", sv.FORMAT: "block3/39"},
        "block9@planner": {sv.STEP: "block9/27", sv.FORMAT: "block9/27"},
        "affordability@planner": {sv.STEP: "affordability/21", sv.FORMAT: None},
        "affordability@investor": {sv.STEP: "affordability/21", sv.FORMAT: None},
        "block6_mgpy@planner": {sv.STEP: "mgpy/19", sv.FORMAT: "mgpy/18"},
    }

    def indexes(names: Any) -> dict[str, Any]:
        return {n: idx.get(n) for n in names}

    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"]}
    r = pf.row(
        SITE,
        log,
        _view(250.0),
        lambda step: outs.get(step),
        None,
        code_sha="0123456789abcdef0123456789abcdef01234567",
        indexes=indexes,
        steps=["block6_mgpy@planner", "affordability@planner"],
    )
    assert r["code_sha"] == "0123456789abcdef0123456789abcdef01234567"
    assert r["step_versions"] == (
        "block1 (not recorded); block2/14; block3/40 (format block3/39); block9/27; "
        "affordability/21; mgpy/19 (format mgpy/18)"
    )
    cols = pf.columns()
    assert cols.index("run_s") + 1 == cols.index("code_sha") == cols.index("step_versions") - 1
    text = pf.to_csv([r], pf.threshold_default("MOZ"))
    [row] = list(csv.DictReader(io.StringIO(rwi_credit.without_comments(text))))
    assert row["code_sha"] == r["code_sha"] and row["step_versions"] == r["step_versions"]
    # a row read without a store has neither, and the CSV leaves both empty
    bare = pf.row(SITE, log, _view(250.0), lambda step: outs.get(step), None)
    assert bare["code_sha"] is None and bare["step_versions"] is None


def test_the_verdict_view_names_each_lenss_steps_versions_offline() -> None:
    aff = {"status": "never_meet", "verdict_supply": {"kind": "offer"}, "at_offer": {}}
    run = {"run_id": "r1", "git_sha": "abc", "params": {"supply_engine": "preview_only"}}
    blocks = [{"block": f"affordability@{x}", "status": "done"} for x in ("planner", "investor")]
    outs = {f"affordability@{x}": aff for x in ("planner", "investor")}
    idx = {"affordability@planner": {sv.STEP: "affordability/21", sv.FORMAT: None}}
    v = vd.view(run, blocks, outs.get, ["planner", "investor"], True, lambda ns: idx)
    assert v["code_sha"] == "abc"
    assert v["lenses"]["planner"]["step_versions"] == "affordability/21"
    assert v["lenses"]["investor"]["step_versions"] == sv.NOT_RECORDED
    assert vd.HEADER[-2:] == ["code_sha", "step_versions"]
    rows = list(csv.DictReader(io.StringIO(vd.to_csv(v))))
    assert {r["lens"]: r["step_versions"] for r in rows} == {
        "planner": "affordability/21",
        "investor": sv.NOT_RECORDED,
    }
    assert (
        vd.view(run, blocks, outs.get, ["planner"], True)["lenses"]["planner"]["step_versions"]
        is None
    )


def test_annex_c_says_a_run_recorded_no_versions_and_where_backfilled_ones_came_from() -> None:
    data = run_data(outputs())
    page = rp.build(data)[1]
    annex = page[page.index("<h2>Annex 9 / Run passport and local choices</h2>") :]
    assert "<td class=''>block2</td><td class=''>not recorded</td>" in annex
    assert "Versions not recorded for this run (computed before 3 Nov 2026)." in annex
    mark = "backfilled from the graph at 0123456789abcdef0123456789abcdef01234567"

    def indexes(names: Any) -> dict[str, Any]:
        return {n: {sv.STEP: "x/1", sv.FORMAT: None, sv.RECORDED: mark} for n in names}

    data = run_data(outputs())
    data.indexes = indexes
    annex = rp.build(data)[1].split("<h2>Annex 9 / Run passport and local choices</h2>")[1]
    assert "<td class=''>block2</td><td class=''>x/1</td><td class=''>none printed</td>" in annex
    assert f"Versions {mark}." in annex and "not recorded" not in annex
    # the steps listed are the ones the report read, each under its stored name
    assert data.steps_read <= set(outputs()) and "block8@planner" in data.steps_read
    assert rp.REPORT_VERSION == "report/20"
