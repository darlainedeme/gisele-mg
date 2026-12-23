"""Find sites through the API: nothing built reads 404 and lists no country; once a table is
built, its regions, the screened rows with their reasons, a preset's notes, the CSV with the
wealth index's licence stated in it, and a study's estimate from past studies."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import dre, rwi_credit
from gisele.api import find_sites as fsa
from gisele.api.app import create_app
from gisele.core import screen as cs
from gisele.data import find_sites as fs
from gisele.data.adapters import MEMO
from tests.data.test_find_sites import layers
from tests.fixtures import synthetic

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    dre._INDEX.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("find_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("find_home"))
    )
    orch, _data_ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    return {"client": client, "orch": orch, "registry": registry}


def _build(env: dict[str, Any]) -> None:
    lay = layers()
    t = fs.assemble(lay, log=lambda _m: None)
    fs.write(env["orch"].runs, "MOZ", t, fs.version_of(lay), lay.sources)


def test_nothing_built_reads_404_and_no_country(env: dict[str, Any]) -> None:
    c = env["client"]
    cfg = c.get("/api/find-sites/config").json()
    assert cfg["countries"] == []
    assert {s["key"] for s in cfg["screens"]} == set(cs.SCREEN_BY_KEY)
    assert "CC BY-NC 4.0" in cfg["wealth"]["note"]
    r = c.get("/api/find-sites/regions", params={"iso3": "MOZ"})
    assert r.status_code == 404 and "screening only" in r.json()["detail"]
    assert c.post("/api/find-sites", json={"iso3": "MOZ"}).status_code == 404


def test_the_config_serves_the_wealth_index_in_its_credit(env: dict[str, Any]) -> None:
    """The screen's stored wealth note, terms and preset notes carry the older wording, and the
    config serves them in the credit, as the answer does, so the page's notes match."""
    body = env["client"].get("/api/find-sites/config")
    assert body.status_code == 200
    assert "CIESIN" not in body.text and "fine for research" not in body.text
    cfg = body.json()
    assert cfg["wealth"]["terms"] == rwi_credit.CREDIT
    assert rwi_credit.CREDIT in cfg["wealth"]["note"]
    notes = [n for p in cfg["presets"] for n in p.get("notes", [])]
    assert cfg["wealth"]["note"] in notes


def test_regions_rows_reasons_and_presets(env: dict[str, Any]) -> None:
    _build(env)
    c = env["client"]
    cfg = c.get("/api/find-sites/config").json()
    assert [k["iso3"] for k in cfg["countries"]] == ["MOZ"]
    assert cfg["countries"][0]["coverage"]["rows"] == 3
    regions = c.get("/api/find-sites/regions", params={"iso3": "MOZ"}).json()["provinces"]
    assert regions == [
        {
            "name": "Niassa",
            "count": 3,
            "districts": [{"name": "Lago", "count": 2}, {"name": "Sanga", "count": 1}],
        }
    ]
    # the defaults remove every settlement, and say how many each screen removed
    body = c.post("/api/find-sites", json={"iso3": "MOZ", "admin1": "Niassa"}).json()
    assert body["passed"] == 0 and body["region"]["count"] == 3
    assert body["removed"]["unserved"] == 1 and body["removed"]["buildings"] == 1
    # Alpha is dark but 3 km from gridfinder's line: dark, but near a line
    assert body["near_line"] == 1
    assert any("dark at night but within" in n for n in body["notes"])
    # with the MV distance at 2 km and the flood screen off, Alpha passes, with its reasons
    q = {
        "iso3": "MOZ",
        "admin1": "Niassa",
        "admin2": "Lago",
        "settings": {"screens": {"mv": {"value": 2}, "flood": {"on": False}}},
    }
    body = c.post("/api/find-sites", json=q).json()
    assert body["region"]["count"] == 2 and body["passed"] == 1
    row = body["rows"][0]
    assert row["dre_id"] == "kv3" and row["name"] == "Alpha" and row["rank"] == 1
    assert row["sources"]["mv_source"] == "gridfinder"
    assert any("gridfinder, predicted" in r for r in row["reasons"])
    assert row["rwi"] == -0.4 and row["wealth_pct"] is not None
    assert "wealth" not in row["terms"]
    # a preset sets the filters and brings its notes: DARES as written, no BRILHO rule
    prog = c.post("/api/find-sites", json={"iso3": "MOZ", "preset": "programme"}).json()
    assert prog["settings"]["screens"]["buildings"]["value"] == 100
    assert any("no published site rule" in n for n in prog["notes"])
    access = c.post("/api/find-sites", json={"iso3": "MOZ", "preset": "access"}).json()
    assert any(n.startswith("Filtering for wealthier") for n in access["notes"])


def test_bad_requests_read_422(env: dict[str, Any]) -> None:
    _build(env)
    c = env["client"]
    r = c.post("/api/find-sites", json={"iso3": "MOZ", "admin1": "Atlantis"})
    assert r.status_code == 422 and "Atlantis" in r.json()["detail"]
    r = c.post("/api/find-sites", json={"iso3": "MOZ", "preset": "nope"})
    assert r.status_code == 422


def test_csv_states_the_wealth_licence(env: dict[str, Any]) -> None:
    _build(env)
    q = {"iso3": "MOZ", "settings": {"screens": {"mv": {"value": 2}, "flood": {"on": False}}}}
    r = env["client"].post("/api/find-sites.csv", json=q)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="find-sites-moz-country.csv"' in r.headers["content-disposition"]
    lines = r.text.splitlines()
    head = [ln for ln in lines if ln.startswith("#")]
    # the index's credit in the words, its two links on the same line
    assert any(rwi_credit.FILE_LINE in ln for ln in head)
    assert not any("CIESIN" in ln for ln in head)
    assert any(ln.startswith("# table version: find-sites/1") for ln in head)
    body = [ln for ln in lines if not ln.startswith("#")]
    assert body[0].startswith("rank,settlement id")
    assert "relative wealth index" in body[0]
    assert len(body) == 2 and ",kv3," in body[1]


def _past_study(registry: Any, n: int, area_km2: float, steps: tuple[tuple[int, int], ...]) -> None:
    """A finished study whose steps ran from and to these seconds after 10:00 UTC."""
    site, run = f"s_find_{n}", f"r_find_{n}"
    box = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}
    registry.upsert_site(site, f"h{n}", f"Study {n}", "draw", "MOZ", None, 0.0, area_km2, box, {})
    registry.create_run(run, site, f"k{n}", "test", "v", "sha", 1, {}, "file:///x")
    t0 = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)
    for i, (a, b) in enumerate(steps):
        registry.upsert_block(
            run,
            f"block{i}",
            "done",
            started_at=(t0 + timedelta(seconds=a)).isoformat(timespec="milliseconds"),
            finished_at=(t0 + timedelta(seconds=b)).isoformat(timespec="milliseconds"),
            duration_ms=(b - a) * 1000,
        )
    registry.set_run_status(run, "done")


def test_the_estimate_before_a_study(env: dict[str, Any]) -> None:
    _build(env)
    c = env["client"]
    assert c.get("/api/find-sites/nope/estimate").status_code == 404
    first = c.get("/api/find-sites/kv3/estimate").json()
    assert first["status"] == "unavailable" and first["area_km2"] > 0
    registry = env["registry"]
    area = first["area_km2"]
    # one study far larger than Alpha's outline: the estimate reads it, flagged as any size. Its two
    # steps overlap (0 to 60 s, 10 to 40 s): the wall time is 1 minute, not the 1.5 minutes their
    # sum would give
    _past_study(registry, 1, area * 50, ((0, 60), (10, 40)))
    got = c.get("/api/find-sites/kv3/estimate").json()
    assert got["status"] == "estimate" and got["samples"] == 1
    assert got["minutes"] == 1.0
    assert "of any size" in got["basis"] and "an estimate" in got["basis"]
    assert "median wall time" in got["basis"]
    # two studies of a similar size, walls of 2 and 4 minutes: only they count, their median
    _past_study(registry, 2, area * 1.5, ((0, 120), (30, 90)))
    _past_study(registry, 3, area * 0.8, ((0, 100), (100, 240)))
    got = c.get("/api/find-sites/kv3/estimate").json()
    assert got["samples"] == 2 and got["minutes"] == 3.0
    assert "half to twice this area" in got["basis"]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/api/find-sites/regions?iso3=../x", None),
        ("get", "/api/find-sites/regions?iso3=MOZAMBIQUE", None),
        ("get", "/api/find-sites/kv3/estimate?iso3=M0Z", None),
        ("post", "/api/find-sites", {"iso3": "a/b"}),
        ("post", "/api/find-sites.csv", {"iso3": "MOZZ"}),
    ],
)
def test_a_bad_country_code_is_refused_before_any_read(
    env: dict[str, Any], method: str, path: str, body: dict[str, Any] | None
) -> None:
    c = env["client"]
    r = c.get(path) if method == "get" else c.post(path, json=body)
    assert r.status_code == 422, r.text


def test_the_two_sources_the_table_never_listed_are_served_and_never_doubled(
    env: dict[str, Any],
) -> None:
    """The JRC flood layer and Meta's wealth index, each named with its credit, served on the page
    and in the file; a dataset the table lists is never doubled."""
    _build(env)
    c = env["client"]
    answer = c.post("/api/find-sites", json={"iso3": "MOZ"}).json()["sources"]
    config = c.get("/api/find-sites/config").json()["countries"][0]["sources"]
    csv = c.post("/api/find-sites.csv", json={"iso3": "MOZ"}).text
    for got in (answer, config):
        by = {r["dataset"]: r for r in got}
        assert len(got) == len(by)
        assert by["jrc-flood-rp100"]["attribution"] == fsa.JRC_CREDIT
        assert by["meta-relative-wealth-index"]["attribution"] == rwi_credit.CREDIT
    assert fsa.JRC_CREDIT == (
        "Flood hazard map of the World, 100-year return period: European Commission, Joint "
        "Research Centre (2016), Dottori et al. CC BY 4.0. Clipped and summarised by GISEle-L."
    )
    assert any(ln.startswith("# source: jrc-flood-rp100 ") for ln in csv.splitlines())
    # the file carries the credit CC BY asks for, once, on its own line
    assert csv.splitlines().count(f"# flood layer: {fsa.JRC_CREDIT}") == 1
    assert any(ln.startswith("# source: meta-relative-wealth-index ") for ln in csv.splitlines())
    # a table that lists a dataset already keeps its own row; one with no reading names neither
    listed = SimpleNamespace(
        sources=[
            {"dataset": "jrc-flood-rp100", "version": "v", "licence": "L", "attribution": "A"},
            {"dataset": "meta-relative-wealth-index", "version": "v", "licence": "L"},
        ],
        columns={"flood_share": [0.1], "rwi": [0.2]},
    )
    assert fsa.served_sources(listed, None, "MOZ") == listed.sources  # type: ignore[arg-type]
    nan = float("nan")
    bare = SimpleNamespace(sources=[], columns={"flood_share": [nan], "rwi": [nan]})
    assert fsa.served_sources(bare, None, "MOZ") == []  # type: ignore[arg-type]
