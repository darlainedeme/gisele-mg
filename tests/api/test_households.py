"""Retained draws and aggregate-only sharing."""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from gisele.api import households as hr
from gisele.api import portfolio_zip as pz
from gisele.core.block3 import model as m
from gisele.core.block3.demand import DemandInputs, DemandResult, run_demand
from gisele.data.storage import NotFound
from tests.api.test_portfolio_zip import TABLE
from tests.core.test_block3 import _archetypes, _village
from tests.fixtures.golden import block, client_on, new_site, run

PLAIN = {
    "block3.household_peak_by_level": False,
    "block3.population_growth": 0,
    "block3.growth_calibrated": False,
}


@pytest.fixture(scope="module", params=[0, 12])
def result(request: pytest.FixtureRequest) -> tuple[int, DemandResult, bytes]:
    months = int(request.param)
    result = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(32),
            offer=m.Offer(
                tariff_usd_per_kwh=0.14, connection_fee_usd=20.0, instalment_months=months
            ),
            draws=12,
            bundles=("low", "central", "high"),
            archetypes=_archetypes(),
            assumptions=PLAIN,
        )
    )
    return months, result, hr.write(result.households)


def test_each_household_sums_to_every_saved_draw_and_year(
    result: tuple[int, DemandResult, bytes],
) -> None:
    _, demand, data = result
    for bundle, draws in demand.draws.items():
        connected, kwh = [], []
        for draw in range(12):
            year_counts, year_kwh = [], []
            for year in range(1, 21):
                rows, _ = hr.read(data, bundle, draw, year)
                assert len({row["id"] for row in rows}) == len(rows)
                assert all(row["connection_year"] is None for row in rows)
                total = hr.totals(rows)
                assert total["connected"] == pytest.approx(draws["connected"][draw, year - 1])
                assert total["demand_kwh_month"] * 12 == pytest.approx(
                    draws["residential_kwh"][draw, year - 1]
                )
                assert total["bill_usd_month"] == pytest.approx(total["demand_kwh_month"] * 0.14)
                year_counts.append(total["connected"])
                year_kwh.append(total["demand_kwh_month"] * 12)
            connected.append(year_counts)
            kwh.append(year_kwh)
        for i, row in enumerate(demand.bundles[bundle].by_year):
            assert np.percentile(np.asarray(connected)[:, i], [10, 50, 90]) == pytest.approx(
                [row.connected.p10, row.connected.p50, row.connected.p90]
            )
            assert np.percentile(np.asarray(kwh)[:, i], [10, 50, 90]) == pytest.approx(
                [row.residential_kwh.p10, row.residential_kwh.p50, row.residential_kwh.p90]
            )


def test_no_residential_households_is_an_empty_record() -> None:
    demand = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(8, public=0, residential=False),
            offer=m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=20.0),
            draws=2,
        )
    )
    page = hr.page(hr.write(demand.households), "central", None, 1, "id", False, 0, 50)
    assert page["rows"] == [] and page["totals"]["households"] == 0


def test_service_types_sort_by_their_watts_not_as_text() -> None:
    """As text, "100 W" sorts before "25 W"; the table and the report order by size."""
    data = hr.write(
        {
            "central": {
                "columns": {
                    "draw": [0, 0, 0, 0],
                    "id": ["hh_a", "hh_b", "hh_c", "hh_d"],
                    "type": ["100 W", "25 W", "500 W", "25 W"],
                    "connected": [True, True, False, True],
                    "profile": [0, 0, 0, 0],
                },
                "metadata": {
                    "draws": 1,
                    "median_draw": 0,
                    "adoption": [1.0],
                    "demand_kwh_month": [[1.0]],
                    "bill_usd_month": [[0.14]],
                    "tariff_usd_kwh": 0.14,
                },
            }
        }
    )

    def order(descending: bool) -> list[tuple[str, str]]:
        rows = hr.page(data, "central", None, 1, "type", descending, 0, 50)["rows"]
        return [(r["type"], r["id"]) for r in rows]

    # equal types keep the ids' order in either direction
    assert order(False) == [
        ("25 W", "hh_b"),
        ("25 W", "hh_d"),
        ("100 W", "hh_a"),
        ("500 W", "hh_c"),
    ]
    assert order(True) == [("500 W", "hh_c"), ("100 W", "hh_a"), ("25 W", "hh_b"), ("25 W", "hh_d")]
    assert [c["type"] for c in hr.aggregates(data, "central")] == ["25 W", "100 W", "500 W"]


def test_a_short_service_menu_records_its_own_rows() -> None:
    """RunParams.offer takes any menu. With three rows, desired levels above the menu are
    clipped as the decision clips them.
    """
    blocks = m.DEFAULT_BLOCKS[:3]
    inputs = DemandInputs(
        site_id="s",
        aoi_hash="h",
        buildings=_village(32),
        offer=m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=20.0, blocks=blocks),
        draws=6,
        bundles=("central",),
        archetypes=_archetypes(),
        assumptions=PLAIN,
    )
    demand = run_demand(inputs)
    data = hr.write(demand.households)
    menu = {f"{float(b.power_w):g} W" for b in blocks}
    for draw in range(6):
        rows, _ = hr.read(data, "central", draw, 1)
        assert rows and {row["type"] for row in rows} <= menu
        assert hr.totals(rows)["connected"] == pytest.approx(
            demand.draws["central"]["connected"][draw, 0]
        )


def test_route_defaults_to_the_only_bundle(tmp_path: Path) -> None:
    from gisele.data import layout

    client = client_on(tmp_path / "data", tmp_path / "home")
    site = new_site(client)
    orch, _, registry = client.app.state.services()
    rid = "r_households_high_only"
    registry.create_run(
        rid,
        site,
        "households-high-only",
        "test",
        "test",
        "test",
        7,
        {"bundles": ["high"]},
        orch.runs.uri(layout.run_folder(rid)),
    )
    demand = run_demand(
        DemandInputs(
            site_id=site,
            aoi_hash="h",
            buildings=_village(8),
            offer=m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=20.0),
            bundles=("high",),
            draws=2,
        )
    )
    orch.runs.put_bytes(layout.run_file(rid, "block3", hr.FILE), hr.write(demand.households))
    response = client.get(f"/api/runs/{rid}/households")
    assert response.status_code == 200
    assert response.json()["bundle"] == "high"


@pytest.fixture(scope="module")
def stored(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[TestClient, str]]:
    # A run embeds elapsed timings in route.npz and designs.pkl as well as timings.json.
    # Freeze only performance telemetry, keeping orchestration deadlines on real time.
    with pytest.MonkeyPatch.context() as clock:
        clock.setattr("time.perf_counter", lambda: 0.0)
        # The serial worker path shares this clock, unlike spawned design processes.
        clock.setenv("GISELE_BLOCK7_WORKERS", "0")
        client = client_on(tmp_path_factory.mktemp("hh_data"), tmp_path_factory.mktemp("hh_home"))
        yield client, run(client, new_site(client), {"draws": 12, "assumptions": PLAIN})


def test_route_is_paged_sorted_read_only_and_handles_legacy_runs(
    stored: tuple[TestClient, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, rid = stored
    orch = client.app.state.services()[0]

    def no_write(*args: Any, **kwargs: Any) -> None:
        pytest.fail("GET households wrote or computed a model step")

    for spec in orch.specs.values():
        monkeypatch.setattr(spec, "run", no_write)
    monkeypatch.setattr(orch.runs, "put_bytes", no_write)
    url = f"/api/runs/{rid}/households"
    all_rows = []
    first = client.get(url, params={"limit": 17}).json()
    for offset in range(0, first["total"], 17):
        answer = client.get(url, params={"limit": 17, "offset": offset})
        assert answer.status_code == 200
        assert answer.json()["totals"] == first["totals"]
        all_rows.extend(answer.json()["rows"])
    assert len({r["id"] for r in all_rows}) == first["total"]
    assert hr.totals(all_rows) == first["totals"]
    for column in hr.SORTS - {"connection_year"}:
        for descending in (False, True):
            page = client.get(
                url, params={"sort": column, "descending": descending, "limit": 200}
            ).json()
            assert (page["sort"], page["descending"]) == (column, descending)
            values = [r[column] for r in page["rows"]]
            key = hr.watts if column == "type" else None
            assert values == sorted(values, key=key, reverse=descending)
    # no connection year is drawn: the rows keep the ids' order, and the answer says so
    for descending in (False, True):
        page = client.get(
            url, params={"sort": "connection_year", "descending": descending, "limit": 200}
        ).json()
        assert (page["sort"], page["descending"]) == ("id", False)
        ids = [r["id"] for r in page["rows"]]
        assert ids == sorted(ids)
    for params in (
        {"draw": -1},
        {"year": 21},
        {"bundle": "missing"},
        {"sort": "unknown"},
        {"offset": -1},
        {"limit": 201},
    ):
        assert client.get(url, params=params).status_code == 422
    assert client.get("/api/runs/r_missing/households").status_code == 404
    real_read = orch.read

    def legacy(run_id: str, *parts: str) -> bytes:
        if parts == ("block3", hr.FILE):
            raise NotFound("no household sidecar in this older run")
        return bytes(real_read(run_id, *parts))

    monkeypatch.setattr(orch, "read", legacy)
    assert client.get(url).json()["status"] == "unavailable"


def _record_ids(client: TestClient, rid: str) -> list[str]:
    """Every household id of the run's default page, read 200 rows at a time."""
    url = f"/api/runs/{rid}/households"
    first = client.get(url, params={"limit": 200}).json()
    rows = list(first["rows"])
    for offset in range(200, first["total"], 200):
        rows.extend(client.get(url, params={"offset": offset, "limit": 200}).json()["rows"])
    return [row["id"] for row in rows]


def _pdf_text(pdf: bytes, tmp_path: Path) -> str | None:
    """The PDF's text, from whichever extractor is installed (none is a dependency), or
    None. Its content streams are compressed, so its raw bytes cannot be searched.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        pass
    else:
        return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        pass
    else:
        return str(extract_text(io.BytesIO(pdf)))
    if shutil.which("pdftotext"):
        path = tmp_path / "report.pdf"
        path.write_bytes(pdf)
        return subprocess.check_output(["pdftotext", str(path), "-"], text=True)
    return None


@pytest.fixture(scope="module")
def printed(stored: tuple[TestClient, str]) -> bytes:
    client, rid = stored
    answer = client.get(f"/api/runs/{rid}/report.pdf")
    assert answer.status_code == 200
    assert answer.content.startswith(b"%PDF")
    return answer.content


def test_shared_html_and_portfolio_have_only_aggregate_cells(
    stored: tuple[TestClient, str],
    printed: bytes,
) -> None:
    client, rid = stored
    orch = client.app.state.services()[0]
    data = orch.read(rid, "block3", hr.FILE)
    ids = _record_ids(client, rid)
    download = client.get(f"/api/runs/{rid}/report.html", params={"download": True})
    assert download.status_code == 200
    html = download.text
    assert "Synthetic household totals by service type and adoption year" in html
    assert "aggregate cells only" in html
    cells = hr.aggregates(data, "central")
    for year in range(1, 21):
        grouped = [c for c in cells if c["year"] == year]
        year_rows, _ = hr.read(data, "central", None, year)
        for key, total in hr.totals(year_rows).items():
            assert sum(c[key] for c in grouped) == pytest.approx(total)
    zipped, _ = pz.build(TABLE, "planner", 2, None, lambda rid, lens: (html.encode(), printed))
    with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
        # a PDF member's bytes are compressed, so searching them proves nothing: the
        # printed report's text is checked in the next test
        bodies = [archive.read(n) for n in archive.namelist() if not n.endswith(".pdf")]
    assert html.encode() in bodies
    for identifier in ids:
        assert identifier not in html
        assert all(identifier.encode() not in body for body in bodies)


def test_printed_report_text_has_only_aggregate_cells(
    stored: tuple[TestClient, str],
    printed: bytes,
    tmp_path: Path,
) -> None:
    client, rid = stored
    text = _pdf_text(printed, tmp_path)
    if text is None:
        pytest.skip(
            "no PDF text extractor (pypdf, pdfminer.six or pdftotext) is installed, and the "
            "PDF's compressed bytes cannot be searched for a household id"
        )
    assert "Synthetic household totals" in text
    for identifier in _record_ids(client, rid):
        assert identifier not in text


def test_route_matches_the_runs_stored_block3_draws(stored: tuple[TestClient, str]) -> None:
    client, rid = stored
    draws = client.get(f"/api/runs/{rid}/blocks/block3/table/draws").json()["data"]
    for year in (1, 2, 3, 20):
        page = client.get(f"/api/runs/{rid}/households", params={"year": year}).json()
        i = next(
            i
            for i, d in enumerate(draws["draw"])
            if d == page["draw"] and draws["year"][i] == year and draws["bundle"][i] == "central"
        )
        assert page["totals"]["connected"] == pytest.approx(draws["connected"][i])
        assert page["totals"]["demand_kwh_month"] * 12 == pytest.approx(draws["kwh"][i])
    assert block(client, rid, "block3")["code_version"] == "block3/42"
