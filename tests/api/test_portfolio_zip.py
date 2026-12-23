"""The portfolio report as one zip: the comparison report ranks the batch's sites on the subsidy per
connection at each site's affordable tariff, the spreadsheet carries the ranking and every column,
and the top N sites' own reports go in as HTML and PDF. The API builds it as a job, keeps it under
the batch, and answers the kept zip for the same table, lens, N and threshold."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from gisele.api import portfolio as pf
from gisele.api import portfolio_zip as pz
from gisele.api import step_versions as sv
from gisele.api.app import create_app
from gisele.data import layout

BATCH = "b_test_zip_001"


def _row(
    n: int, name: str, planner: float | None, investor: float | None, **x: Any
) -> dict[str, Any]:
    return {
        "n": n,
        "name": name,
        "province": "Tete",
        "district": "Doa",
        "status": "done",
        "run_id": f"r_{n:03d}",
        "buildings": 100.0 * n,
        f"{pf.COMPARED}@planner": planner,
        f"{pf.COMPARED}@investor": investor,
        "affordable_tariff_usd_kwh@planner": 0.15,
        **x,
    }


ROWS = [
    _row(1, "Hilltop", 2400.0, 2600.0),
    _row(
        2,
        "Riverbend",
        1057.0,
        1300.0,
        code_sha="0123456789abcdef0123456789abcdef01234567",
        step_versions="block1/18 (format block1/17); block2/14; affordability/21",
    ),
    _row(3, "Lakeside", 1532.0, 1200.0),
    _row(4, "Crossroads", None, None),
    {
        "n": 5,
        "name": "Gone",
        "status": "failed",
        "failed_at": "block2",
        "reason": "no buildings in the polygon",
    },
]
TABLE = {
    "batch_id": BATCH,
    "version": pf.VERSION,
    "log_updated_at": "2026-10-19T22:52:40||0",
    "threshold": {
        "label": "no threshold on record",
        "tag": "default",
        "basis": "none on record",
        "value": None,
    },
    "references": pf.references(),
    "rows": ROWS,
}


def _fetch(run_id: str, lens: str) -> tuple[bytes, bytes]:
    if run_id == "r_003":
        raise RuntimeError("the report broke")
    return f"<html>{run_id} {lens}</html>".encode(), b"%PDF-1.7 " + run_id.encode()


def test_the_ranking_is_lowest_subsidy_first_with_the_unranked_after_and_the_failed_apart() -> None:
    planner = pz.ranked(ROWS, "planner")
    assert [(r["name"], r["rank"]) for r in planner] == [
        ("Riverbend", 1),
        ("Lakeside", 2),
        ("Hilltop", 3),
        ("Crossroads", None),
    ]
    # the investor lens ranks on its own figure
    names = [r["name"] for r in pz.ranked(ROWS, "investor")]
    assert names[:3] == ["Lakeside", "Riverbend", "Hilltop"]
    assert [r["name"] for r in pz.failed(ROWS)] == ["Gone"]


def test_the_key_moves_when_only_the_zip_s_format_moves(monkeypatch: pytest.MonkeyPatch) -> None:
    """A kept zip is never served across a format move, even with the code and the table the same:
    the format alone moves the key, as when E9 reworded the hydro line inside each site's report."""
    k = pz.key(TABLE, "planner", 20, None)
    monkeypatch.setattr(pz, "VERSION", pz.VERSION + 1)
    assert pz.key(TABLE, "planner", 20, None) != k
    monkeypatch.setattr(pz, "VERSION", pz.VERSION - 1)
    assert pz.key(TABLE, "planner", 20, None) == k
    monkeypatch.setattr(pz.pf, "VERSION", f"{pz.pf.VERSION}-next")
    assert pz.key(TABLE, "planner", 20, None) != k


def test_the_key_moves_with_what_the_zip_is_built_from() -> None:
    k = pz.key(TABLE, "planner", 20, None)
    assert len(k) == 16 and int(k, 16) >= 0
    assert pz.key(TABLE, "planner", 20, None) == k
    assert pz.key(TABLE, "investor", 20, None) != k
    assert pz.key(TABLE, "planner", 10, None) != k
    assert pz.key(TABLE, "planner", 20, 1500.0) != k
    assert pz.key({**TABLE, "log_updated_at": "later||0"}, "planner", 20, None) != k
    # the registry's names for the sites the zip takes: a rename draws the zip again
    named = pz.key(TABLE, "planner", 20, None, {"r_002": "Riverbend"})
    assert named != k
    assert pz.key(TABLE, "planner", 20, None, {"r_002": "Riverbend (North)"}) != named
    # only the top N's names count: Lakeside (r_003) is second, outside a top 1
    top1 = pz.key(TABLE, "planner", 1, None, {"r_002": "Riverbend"})
    assert pz.key(TABLE, "planner", 1, None, {"r_002": "Riverbend", "r_003": "Lakeside 2"}) == top1
    # and a name the registry holds for a run outside the table moves nothing
    assert pz.key(TABLE, "planner", 20, None, {"r_999": "Elsewhere"}) == k
    assert (
        pz.clamp_top(None) == pz.TOP_DEFAULT
        and pz.clamp_top(500) == pz.TOP_MAX
        and pz.clamp_top(0) == 1
    )


def test_the_zip_holds_the_comparison_the_spreadsheet_and_the_top_sites_reports() -> None:
    progress: list[tuple[int, int]] = []
    data, summary = pz.build(
        TABLE, "planner", 2, None, _fetch, progress=lambda d, n: progress.append((d, n))
    )
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {pz.COMPARISON, pz.WORKBOOK, pz.CSV, pz.README} <= names
    assert "sites/01-riverbend/report.html" in names and "sites/01-riverbend/report.pdf" in names
    assert not any(n.startswith("sites/02-lakeside/") for n in names)
    assert not any("hilltop" in n for n in names)
    assert summary["sites"] == 2 and summary["built"] == 1
    assert summary["failed"] == [{"run_id": "r_003", "error": "the report broke"}]
    assert sorted(progress) == [(1, 2), (2, 2)]
    readme = z.read(pz.README).decode()
    assert "sites/02-lakeside  run r_003 (report not built: the report broke)" in readme
    assert "Ranked on: subsidy per connection" in readme
    page = z.read(pz.COMPARISON).decode()
    assert "3 sites ranked, planner lens" in page
    assert 'href="sites/01-riverbend/report.html"' in page  # only built reports are linked
    assert "sites/02-lakeside/report.html" not in page
    assert "no buildings in the polygon" in page  # the failed site, apart
    assert "USD 350 per connection" in page and "USD 600 per connection" in page
    wb = load_workbook(io.BytesIO(z.read(pz.WORKBOOK)))
    assert wb.sheetnames == ["Ranking", "All columns", "About"]
    ranking = [[c.value for c in r] for r in wb["Ranking"].iter_rows(min_row=2)]
    assert [r[:2] for r in ranking] == [
        [1, "Riverbend"],
        [2, "Lakeside"],
        [3, "Hilltop"],
        [None, "Crossroads"],
    ]
    assert [c.value for c in wb["All columns"][1]] == pf.columns()
    assert z.read(pz.CSV).decode().startswith("# clearing threshold: no threshold on record")
    # the two provenance columns, said in one line in the README and the About sheet, and carried in
    # the spreadsheet and the CSV
    assert pz.VERSION == 13
    assert f"Versions: {sv.COLUMNS_LINE}" in readme
    about = {r[0].value: r[1].value for r in wb["About"].iter_rows()}
    assert about["Versions"] == sv.COLUMNS_LINE and about["Zip format"] == 13
    # the reader's names, never the columns' code names
    for text in (about["Versions"], readme):
        assert "Code version" in text and "Calculation versions" in text
        for code in ("code_sha", "step_versions", "git_sha"):
            assert code not in text, code
    cols = pf.columns()
    riverbend = next(
        [c.value for c in r]
        for r in wb["All columns"].iter_rows(min_row=2)
        if r[2].value == "Riverbend"
    )
    assert riverbend[cols.index("code_sha")] == "0123456789abcdef0123456789abcdef01234567"
    assert riverbend[cols.index("step_versions")].startswith("block1/18 (format block1/17); ")
    assert "block1/18 (format block1/17); block2/14; affordability/21" in z.read(pz.CSV).decode()


def test_a_users_threshold_is_the_one_the_zip_clears_against() -> None:
    data, _ = pz.build(TABLE, "planner", 1, 1500.0, _fetch)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert (
        z.read(pz.CSV).decode().startswith("# clearing threshold: USD 1,500 per connection (user)")
    )
    wb = load_workbook(io.BytesIO(z.read(pz.WORKBOOK)))
    header = [c.value for c in wb["Ranking"][1]]
    clears = header.index("Clears the threshold")
    rows = {r[1].value: r[clears].value for r in wb["Ranking"].iter_rows(min_row=2)}
    assert rows["Riverbend"] is True and rows["Lakeside"] is False  # 1,057 and 1,532 against 1,500


def test_an_unknown_lens_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown lens"):
        pz.build(TABLE, "banker", 1, None, _fetch)


@pytest.fixture
def client(tmp_path: Any) -> TestClient:
    app = create_app(profile="test", home=tmp_path)
    store = app.state.services()[0].runs
    store.put_bytes(
        layout.batch_file(BATCH, "log.json"),
        json.dumps({"updated_at": "2026-10-19T22:52:40"}).encode(),
    )
    store.put_bytes(layout.batch_file(BATCH, pf.TABLE_FILE), json.dumps(TABLE).encode())
    # the job, run where the test can wait for it: the reports of runs that are not in this
    # registry fail, and the zip is built without them
    app.state.zip_launch = lambda payload: app.state.zip_build(**payload)
    return TestClient(app)


def test_the_api_builds_the_zip_once_and_answers_the_kept_one(client: TestClient) -> None:
    first = client.post(f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 2})
    assert first.status_code == 200, first.text
    job = first.json()
    assert job["status"] == "done" and job["top"] == 2 and job["lens"] == "planner"
    assert job["sites"] == 2 and job["built"] == 0 and len(job["failed"]) == 2
    key = job["key"]
    status = client.get(f"/api/batches/{BATCH}/report/{key}").json()
    assert status["status"] == "done" and status["key"] == key

    # the same ask answers the kept zip without a second job
    launched: list[dict[str, Any]] = []
    client.app.state.zip_launch = launched.append  # type: ignore[attr-defined]
    again = client.post(f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 2}).json()
    assert again["key"] == key and again["status"] == "done" and launched == []
    # another lens is another zip, and its job starts
    other = client.post(
        f"/api/batches/{BATCH}/report", params={"lens": "investor", "top": 2}
    ).json()
    assert other["status"] == "queued" and other["key"] != key and len(launched) == 1

    got = client.get(f"/api/batches/{BATCH}/report/{key}/download")
    assert got.status_code == 200 and got.headers["content-type"] == "application/zip"
    assert "attachment" in got.headers["content-disposition"]
    names = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert pz.COMPARISON in names and pz.WORKBOOK in names

    assert client.post(f"/api/batches/{BATCH}/report", params={"lens": "banker"}).status_code == 422
    assert client.post("/api/batches/not-a-batch/report").status_code == 404
    assert client.post("/api/batches/..%2Fruns/report").status_code >= 400
    assert client.get(f"/api/batches/{BATCH}/report/notakey").status_code == 404
    assert client.get(f"/api/batches/{BATCH}/report/{'0' * 16}").status_code == 404
    assert client.get(f"/api/batches/{BATCH}/report/{other['key']}/download").status_code == 404


def test_a_job_that_stopped_answering_reads_as_failed_and_a_new_ask_restarts_it(
    client: TestClient,
) -> None:
    import datetime as dt

    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    key = pz.key(TABLE, "planner", 5, None)
    old = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=pz.STALE_S + 60)).isoformat()
    doc = {"batch_id": BATCH, "lens": "planner", "top": 5, "status": "building", "done": 1, "of": 3}
    store.put_bytes(
        pz.status_path(BATCH, key), json.dumps({**doc, "key": key, "updated_at": old}).encode()
    )
    status = client.get(f"/api/batches/{BATCH}/report/{key}").json()
    assert status["status"] == "failed" and status["error"] == "the job stopped answering"
    again = client.post(f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 5}).json()
    assert again["key"] == key and again["status"] == "done"


def test_a_renamed_site_is_drawn_again_rather_than_served_from_the_kept_zip(
    client: TestClient,
) -> None:
    """The ask reads the registry's names for the batch, so the zip kept before the rename is not
    the one served after it, and its job starts again to draw the new name on the report's cover."""
    reg = client.app.state.services()[2]  # type: ignore[attr-defined]
    names = {"r_002": "Riverbend"}
    reg.batch_names = lambda batch_id: dict(names) if batch_id == BATCH else {}
    first = client.post(f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 2}).json()
    assert first["status"] == "done"
    assert first["key"] == pz.key(TABLE, "planner", 2, None, {"r_002": "Riverbend"})

    launched: list[dict[str, Any]] = []
    client.app.state.zip_launch = launched.append  # type: ignore[attr-defined]
    same = client.post(f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 2}).json()
    assert same["key"] == first["key"] and same["status"] == "done" and launched == []

    names["r_002"] = "Riverbend (North)"
    renamed = client.post(
        f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 2}
    ).json()
    assert renamed["key"] != first["key"] and renamed["status"] == "queued"
    assert [p["key"] for p in launched] == [renamed["key"]]


def test_one_name_everywhere_in_the_zip() -> None:
    """A site the registry holds no name for keeps the table's."""
    named = pz.with_names(TABLE, {"r_002": "Riverbend (North)"})
    assert [r.get("name") for r in named["rows"]] == [
        "Hilltop",
        "Riverbend (North)",
        "Lakeside",
        "Crossroads",
        "Gone",
    ]
    assert [r.get("name") for r in TABLE["rows"]][1] == "Riverbend"  # the kept table is untouched
    assert pz.with_names(TABLE, {}) == TABLE

    data, _ = pz.build(named, "planner", 2, None, _fetch)
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert "sites/01-riverbend-north/report.html" in names
    assert not any(n.startswith("sites/01-riverbend/") for n in names)
    page = z.read(pz.COMPARISON).decode()
    assert 'href="sites/01-riverbend-north/report.html">Riverbend (North)</a>' in page
    wb = load_workbook(io.BytesIO(z.read(pz.WORKBOOK)))
    ranking = [[c.value for c in r] for r in wb["Ranking"].iter_rows(min_row=2)]
    assert ranking[0][:2] == [1, "Riverbend (North)"]
    csv_text = z.read(pz.CSV).decode()
    assert "Riverbend (North)" in csv_text
    assert ",Riverbend," not in csv_text


def test_the_job_builds_the_zip_on_the_registry_s_names(client: TestClient) -> None:
    """The zip job reads the registry's names for the batch, so the zip a renamed site's
    ask builds carries the new name in its folders and its comparison, not only in the key."""
    reg = client.app.state.services()[2]  # type: ignore[attr-defined]
    reg.batch_names = lambda batch_id: {"r_002": "Riverbend (North)"} if batch_id == BATCH else {}
    job = client.post(f"/api/batches/{BATCH}/report", params={"lens": "planner", "top": 1}).json()
    assert job["status"] == "done"
    got = client.get(f"/api/batches/{BATCH}/report/{job['key']}/download")
    z = zipfile.ZipFile(io.BytesIO(got.content))
    page = z.read(pz.COMPARISON).decode()
    assert "Riverbend (North)" in page
    # this registry holds no run, so the site's report is listed in the README, not built,
    # under the folder its new name gives it
    assert "sites/01-riverbend-north  run r_002" in z.read(pz.README).decode()


def test_the_registry_reads_a_batch_runs_site_names_with_a_rename(tmp_path: Any) -> None:
    from gisele.api.registry import Registry

    reg = Registry.local(tmp_path / "r.db")
    square = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}
    for site, name in (("s_a", "Riverbend"), ("s_b", None)):
        reg.upsert_site(
            site, f"h_{site}", name, "draw", "MOZ", 2024, 0.0, 1.0, square, {"name": name}
        )
    for run_id, site, batch in (("r_1", "s_a", BATCH), ("r_2", "s_b", BATCH), ("r_3", "s_a", None)):
        reg.create_run(run_id, site, "k", "test", "c", "g", 0, {}, "uri", batch_id=batch)
    # a site without a name in the registry is left out; a run outside the batch too
    assert reg.batch_names(BATCH) == {"r_1": "Riverbend"}
    assert reg.rename_site("s_a", "Riverbend (North)")
    assert reg.batch_names(BATCH) == {"r_1": "Riverbend (North)"}
    assert reg.batch_names("b_none_000") == {}


def test_a_folder_name_keeps_the_letters_of_an_accented_name() -> None:
    """An accented letter loses its accent, not itself."""
    assert pz.slug("Rivière") == "riviere"
    assert pz.slug("São João") == "sao-joao"
    assert pz.slug("Riverbend (North)") == "riverbend-north"
    assert pz.slug("") == "site" and pz.slug("—") == "site"
    assert pz.site_folder({"rank": 8, "name": "Rivière"}) == "sites/08-riviere"
