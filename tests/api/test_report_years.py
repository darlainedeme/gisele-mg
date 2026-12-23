"""The twin's buildings carry no year of their own, so every year's map holds today's buildings."""

from __future__ import annotations

import html
import io
import json
import math
import re
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.api import report as rp
from gisele.api import report_interactive as ri
from tests.api import test_report as tr
from tests.fixtures.pdf import needs_pdf

SPEC = re.compile(r" data-years='([^']*)'")
LON0, LAT0 = tr.LON0, tr.LAT0


def history() -> dict[str, Any]:
    """A site's history a reader can check by eye: twelve buildings in a 3 by 4 block, two
    to a cell, lit in turn from 2014 to 2019, the last two never, and seen by Open Buildings
    from 2016 to 2023, three never; the polygon's night lights, buildings, built-up area and
    people by year."""
    ids, lon, lat, year = [], [], [], []
    # each pair inside one cell of the fixed lattice, the pairs two cells apart
    dy = rp.CELL_M / 110_574.0
    y0 = rp.lattice_line(LAT0, dy)
    dx = rp.CELL_M / (111_320.0 * math.cos(math.radians(y0)))
    x0 = rp.lattice_line(LON0, dx)
    firsts = [2014, 2014, 2015, 2015, 2016, 2016, 2017, 2018, 2019, 2019, None, None]
    for k, first in enumerate(firsts):
        ids.append(f"b{k:02d}")
        lon.append(round(x0 + ((k // 2) * 2 + 0.2 + (k % 2) * 0.3) * dx, 6))
        lat.append(round(y0 + 0.5 * dy, 6))
        year.append(first)
    lit_by = {y: sum(1 for f in firsts if f is not None and f <= y) for y in range(2012, 2021)}
    seen = [2016, 2016, 2016, 2018, 2018, 2020, 2020, 2022, None, 2023, None, None]
    return {
        "footprints": {"years": list(range(2016, 2024)), "first_seen": seen, "threshold": 0.5},
        "buildings_lit": {
            "series": [
                {"year": y, "lit_share": n / 12, "lit": n, "sampled": 12} for y, n in lit_by.items()
            ],
            "first_lit": {"id": ids, "lon": lon, "lat": lat, "year": year},
        },
        "night_lights": {
            "li": [{"year": y, "mean_dn": 1.0 + (y - 2000) * 0.25} for y in range(2000, 2019)],
            "black_marble_as_dn": [
                {"year": y, "mean_dn": 5.5 + (y - 2019) * 0.5} for y in range(2019, 2024)
            ],
            "first_lit_year": 2015,
        },
        "growth": {
            "ghsl": [
                {"year": y, "built_ha": 10.0 + (y - 1975) * 0.2, "projected": y > 2020}
                for y in range(1975, 2031, 5)
            ],
            "open_buildings": [
                {"year": y, "buildings": 300 + (y - 2016) * 20} for y in range(2016, 2024)
            ],
        },
        "population": {
            "worldpop": [{"year": y, "people": 1000 + (y - 2015) * 30} for y in range(2015, 2026)],
            "projection": {
                "central": [
                    {"year": y, "people": 1300 + (y - 2025) * 40} for y in range(2025, 2036)
                ]
            },
        },
    }


def load_table(years: int = 12) -> bytes:
    """Block 4's load as stored, a day a year here: 10 kW and 2 kW more each year."""
    rows = {"year": [], "residential_public_kw": [], "productive_kw": []}
    for y in range(1, years + 1):
        for _ in range(24):
            rows["year"].append(y)
            rows["residential_public_kw"].append(8.0 + 2.0 * y)
            rows["productive_kw"].append(2.0)
    sink = io.BytesIO()
    pq.write_table(pa.table(rows), sink)
    return sink.getvalue()


def file_of(load: bytes | None) -> Any:
    def file(step: str, name: str) -> bytes | None:
        return load if (step, name) == ("block4", "load_8760.parquet") else None

    return file


def data(hist: dict[str, Any] | None = None, load: bytes | None = None) -> rp.RunData:
    return tr.run_data(tr.outputs(), hist=history() if hist is None else hist, file=file_of(load))


def specs(page: str) -> list[dict[str, Any]]:
    return [json.loads(html.unescape(m)) for m in SPEC.findall(page)]


def test_the_years_ride_on_the_night_lights_figure_as_stored() -> None:
    _, page = rp.build(data(load=load_table()))
    got = specs(page)
    assert len(got) == 1
    spec = got[0]
    # it rides on the night lights, the history's first figure
    at = page.index(" data-years='")
    assert (
        "Night lights over the polygon since 1992" in page[at : at + 400_000].split("</figure>")[0]
    )
    s = spec["series"]
    assert s["lit"]["2016"] == [6, 12] and s["lit"]["2020"] == [10, 12]
    # Open Buildings: the twin's buildings it sees by each year it reads, of all of them
    assert s["seen"]["2016"] == [3, 12] and s["seen"]["2019"] == [5, 12]
    assert s["seen"]["2023"] == [9, 12] and sorted(s["seen"]) == [str(y) for y in range(2016, 2024)]
    assert spec["seen_years"] == [2016, 2023] and spec["seen_threshold"] == 0.5
    assert spec["seen_note"] == rp.SEEN_NOTE
    assert s["li"]["2010"] == 3.5 and s["bm"]["2021"] == 6.5
    assert s["ob"]["2020"] == 380 and s["ghsl"]["2030"] == [21.0, True]
    assert s["pop"]["2020"] == [1150, False] and s["pop"]["2030"] == [1500, True]
    # the energy served is the demand growth figure's: kWh a year by calendar year, to 2035
    assert s["demand"]["2026"] == round(24 * (10.0 + 2.0)) and s["demand"]["2035"] == 24 * 30
    assert "2036" not in s["demand"]
    assert spec["first"] == 1975 and spec["last"] == 2035 and spec["start"] == 2026
    assert spec["lit_last"] == 2020
    assert spec["tags"]["demand"] == "D" and spec["tags"]["lit"] == "P"
    assert spec["note"] == rp.YEARS_NOTE


def test_the_buildings_are_cells_never_one_building() -> None:
    spec = rp.years_spec(data())
    assert spec is not None
    text = json.dumps(spec)
    # no building's id, nor its own place: only cells on the grid
    assert not re.search(r"\bb\d\d\b", text) and "first_lit" not in text
    cells = spec["cells"]
    assert sum(c[2] for c in cells) == 12
    assert all(c[2] == 2 for c in cells) and len(cells) == 6
    by_cell = {(c[0], c[1]): (c[3], c[4]) for c in cells}
    assert ([[2014, 2]], 0) in by_cell.values() and ([[2019, 2]], 0) in by_cell.values()
    assert ([[2017, 1], [2018, 1]], 0) in by_cell.values() and ([], 2) in by_cell.values()
    # the year Open Buildings first sees each, summed the same way
    assert [c[5] for c in cells] == [
        [[2016, 2]],
        [[2016, 1], [2018, 1]],
        [[2018, 1], [2020, 1]],
        [[2020, 1], [2022, 1]],
        [[2023, 1]],
        [],
    ]
    # the grid is the one the printed maps' cells use
    hist = history()
    pts = list(
        zip(
            hist["buildings_lit"]["first_lit"]["lon"],
            hist["buildings_lit"]["first_lit"]["lat"],
            strict=True,
        )
    )
    grid = rp.cell_grid(pts)
    assert grid is not None and spec["grid"] == list(grid[0])


def test_without_open_buildings_the_cells_show_lit_alone() -> None:
    """A run whose Open Buildings reading failed, or read other points than the lit map's,
    gets no 'seen' reading rather than one matched to the wrong buildings."""
    for fp in (None, {"years": [2016], "first_seen": [2016] * 5, "threshold": 0.5}):
        hist = history()
        hist["footprints"] = fp
        spec = rp.years_spec(data(hist))
        assert spec is not None
        assert spec["seen_years"] is None and "seen" not in spec["series"]
        assert spec["seen_note"] is None
        assert all(c[5] == [] for c in spec["cells"])


def test_the_demand_figure_and_the_slider_read_the_same_years() -> None:
    """The demand growth figure's sum, moved into `annual_energy` so the slider reads it
    too: each run year's kW summed over its hours, at the calendar year it falls in, to
    2035; read once a document."""
    d = data(load=load_table())
    want = [(2025 + y, 24.0 * (10.0 + 2.0 * y)) for y in range(1, 11)]
    assert rp.annual_energy(d) == want
    # the demand section passes the table it already holds and gets the same, from the cache
    t = pq.read_table(io.BytesIO(load_table()))
    assert rp.annual_energy(d, t) == want
    assert rp.annual_energy(data(load=None)) == []


@needs_pdf
def test_print_and_the_zip_drop_the_years(monkeypatch: pytest.MonkeyPatch) -> None:
    import weasyprint

    _, page = rp.build(data())
    assert " data-years='" in page
    got: list[str] = []

    class Printer:
        def __init__(self, string: str) -> None:
            got.append(string)

        def write_pdf(self) -> bytes:
            return b"%PDF"

    monkeypatch.setattr(weasyprint, "HTML", Printer)
    rp.render_pdf(page)
    assert "data-years" not in got[0]
    assert rp.TAG_ATTR.sub("", page.replace(rp.report_template.SCRIPT, "")) == got[0]
    zipped = rp.MAP_ATTR.sub("", page)
    assert "data-years" not in zipped and zipped.count("<figure") == page.count("<figure")


def test_no_history_no_slider() -> None:
    _, page = rp.build(tr.run_data(tr.outputs()))
    assert " data-years='" not in page
    assert rp.years_spec(tr.run_data(tr.outputs())) is None


def test_without_night_lights_it_rides_on_the_population() -> None:
    hist = history()
    hist["night_lights"] = {}
    _, page = rp.build(data(hist))
    at = page.index(" data-years='")
    assert (
        "Population of the polygon, with the projection to 2035." in page[at:].split("</figure>")[0]
    )


def test_the_slider_fetches_nothing_and_hides_in_print() -> None:
    assert "irepYears" in ri.SCRIPT
    assert not re.search(r"https?:|//cdn|@import|url\(|fetch\(|XMLHttpRequest", ri.SCRIPT)
    assert re.search(r"@media print \{ \.irep-years \{ display: none !important; \} \}", ri.STYLE)
