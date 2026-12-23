"""Compare two runs' list: filtered by kind and status first, then capped at
50. With the internal runs' switch off it is the newest 50 finished runs of studies and never
holds an internal run, however many internal runs are newer; with it on, the newest 50
finished runs of every kind."""

from __future__ import annotations

from pathlib import Path

from gisele.api.registry import Registry

SQUARE = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}


def _registry(tmp_path: Path) -> Registry:
    reg = Registry.local(tmp_path / "r.db")
    for kind in ("study", "smoke", "probe"):
        reg.upsert_site(
            f"s_{kind}", f"h_{kind}", kind, "draw", "MOZ", None, 0.0, 1.0, SQUARE, {}, None, kind
        )
    # 60 studies' runs, every fourth one failed, then 80 newer internal runs, all finished
    for k in range(60):
        reg.create_run(f"r_study_{k:03d}", "s_study", f"k{k}", "test", "c", "g", 1, {}, "f")
        reg.db.execute(
            "UPDATE runs SET status = %s, created_at = %s WHERE run_id = %s",
            ("failed" if k % 4 == 0 else "done", f"2026-10-01T00:{k:02d}:00", f"r_study_{k:03d}"),
        )
    for k in range(80):
        site = "s_smoke" if k % 2 else "s_probe"
        reg.create_run(f"r_int_{k:03d}", site, f"i{k}", "test", "c", "g", 1, {}, "f")
        reg.db.execute(
            "UPDATE runs SET status = 'done', created_at = %s WHERE run_id = %s",
            (f"2026-10-02T{k // 60:02d}:{k % 60:02d}:00", f"r_int_{k:03d}"),
        )
    return reg


def test_switch_off_is_the_newest_50_finished_studies_and_never_an_internal_run(
    tmp_path: Path,
) -> None:
    reg = _registry(tmp_path)
    rows = reg.list_runs(50, internal=False, status="done")
    assert len(rows) == 45  # the 60 studies' runs less the 15 failed: all of them fit
    assert {r["kind"] for r in rows} == {"study"}
    assert all(r["status"] == "done" for r in rows)
    # the cap comes after the filters: 50 when there are more than 50 that pass
    assert len(reg.list_runs(20, internal=False, status="done")) == 20
    newest = [r["run_id"] for r in reg.list_runs(5, internal=False, status="done")]
    assert newest == ["r_study_059", "r_study_058", "r_study_057", "r_study_055", "r_study_054"]


def test_switch_on_is_the_newest_50_finished_runs_of_every_kind(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    rows = reg.list_runs(50, internal=True, status="done")
    assert len(rows) == 50
    assert {r["kind"] for r in rows} == {"smoke", "probe"}  # the 80 internal runs are newer
    assert rows[0]["run_id"] == "r_int_079"


def test_without_a_status_home_still_lists_every_status(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    rows = reg.list_runs(50)
    assert len(rows) == 50 and {r["kind"] for r in rows} == {"study"}
    assert {r["status"] for r in rows} == {"done", "failed"}
