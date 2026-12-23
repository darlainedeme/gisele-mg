"""The datasets productive use v2 reads, named with their licences and attributions: the report's
Annex B from the business cases stored with the run, the portfolio zip's README, the land change
tab's crops and NOTICE's fixtures line. Productive use v2 reads its own catalogue, so none of these
is in a run's dataset ledger."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from gisele.api import portfolio_zip as pz
from gisele.api import productive_cases as pc
from gisele.api import report
from gisele.data.sources import SOURCES

CASES = {
    "label": "test",
    "cases": [
        {
            "activity_id": "maize_mill",
            "inputs": [
                {"name": "maize within 10 km", "source": "mapspam-2020@2020-v2r2"},
                {"name": "buildings", "source": "block2 twin (run output), productive-cells@v1-x"},
                {"name": "price", "source": "AMDA 2022"},
                {"name": "unknown input", "source": "unknown"},
            ],
        },
        {
            "activity_id": "dairy",
            "inputs": [{"name": "cattle", "source": "glw4@2015-cattle-dvn-LHBICE-v1"}],
        },
    ],
}


def _run(cases: dict[str, Any] | None, datasets: list[dict[str, Any]] | None = None) -> Any:
    def file(step: str, name: str) -> bytes | None:
        if (step, name) == ("block4", pc.CASES_FILE) and cases is not None:
            return json.dumps(cases).encode()
        return None

    return SimpleNamespace(file=file, datasets=datasets or [])


def test_the_ids_are_read_from_the_stored_cases_inputs() -> None:
    rows = report.v2_datasets(_run(CASES))
    assert [(r[0], r[1]) for r in rows] == [
        ("glw4", "2015-cattle-dvn-LHBICE-v1"),
        ("mapspam-2020", "2020-v2r2"),
        ("productive-cells", "v1-x"),
    ]
    spam = next(r for r in rows if r[0] == "mapspam-2020")
    assert spam[2] == "CC-BY-SA-4.0" == SOURCES["mapspam-2020"].licence
    assert spam[3].startswith("International Food Policy Research Institute (IFPRI)")


def test_a_bare_id_in_the_sources_list_is_named_and_other_bare_parts_are_not() -> None:
    """`ccg-economic-activity` arrives without a version (`productive_v2.py`, the `mass_` features);
    a run output or a cited value is not a dataset."""
    cases = {
        "cases": [
            {
                "activity_id": "kiosk",
                "inputs": [
                    {
                        "name": "economic mass",
                        "source": "productive-cells@v1-x, ccg-economic-activity",
                    },
                    {"name": "twin", "source": "block2 twin (run output), AMDA 2022"},
                ],
            }
        ]
    }
    rows = report.v2_datasets(_run(cases))
    assert [(r[0], r[1]) for r in rows] == [
        ("ccg-economic-activity", "not recorded with the case"),
        ("productive-cells", "v1-x"),
    ]
    ccg = rows[0]
    assert ccg[2] == SOURCES["ccg-economic-activity"].licence == "CC-BY-4.0"
    # the catalogue's prose with an id inside it (`productive_catalogue_v2.csv`)
    prose = {
        "cases": [
            {
                "inputs": [
                    {
                        "source": "consumption: the median person's 1.3501 USD 2017 PPP a day "
                        "(pip-quantiles@v1, PIP release 20260922), area-weighted"
                    }
                ]
            }
        ]
    }
    assert [(r[0], r[1]) for r in report.v2_datasets(_run(prose))] == [("pip-quantiles", "v1")]
    # a bare id seen beside a versioned one keeps only the versioned row
    both = {"cases": [{"inputs": [{"source": "glw4@v9"}, {"source": "glw4"}]}]}
    assert [(r[0], r[1]) for r in report.v2_datasets(_run(both))] == [("glw4", "v9")]


def test_the_harvest_calendar_is_named_when_a_case_carries_monthly_factors() -> None:
    """FEWS NET's calendar sets a harvest-linked case's monthly factors and reaches only its
    `season_note`, never `inputs[].source` (`business.seasonality`); it is named from the factors,
    at the calendar table's version."""
    from gisele.data import adapters

    harvest = {
        "cases": [
            {
                "activity_id": "maize_mill",
                "inputs": [{"name": "maize", "source": "mapspam-2020@2020-v2r2"}],
                "monthly_factor": [1.1] * 4 + [0.9] * 8,
                "season_note": "main harvest months [4, 5, 6, 7]: FEWS NET",
            }
        ]
    }
    rows = report.v2_datasets(_run(harvest))
    cal = next(r for r in rows if r[0] == "productive-calendar")
    assert cal[1] == adapters.PRODUCTIVE_V2_CALENDAR.version == "v2"
    assert cal[2] == SOURCES["productive-calendar"].licence
    assert cal[3].startswith("Famine Early Warning Systems Network")
    # a flat case (no calendar for the place, or not harvest-linked) does not name it
    flat = {"cases": [{**harvest["cases"][0], "monthly_factor": [], "season_note": ""}]}
    assert "productive-calendar" not in [r[0] for r in report.v2_datasets(_run(flat))]


def test_a_run_without_stored_cases_names_none() -> None:
    assert report.v2_datasets(_run(None)) == []


def test_annex_b_names_mapspam_with_its_licence_and_attribution() -> None:
    doc = report.Doc()
    html = report.annex_sources(doc, _run(CASES, [{"dataset_id": "overture", "version": "x"}]))
    assert "Datasets productive use v2 read for the business cases" in html
    assert "mapspam-2020" in html and "CC-BY-SA-4.0" in html
    assert "International Food Policy Research Institute" in html
    assert "glw4" in html and "CC0-1.0" in html
    # a run without stored cases has the ledger's table only
    bare = report.annex_sources(report.Doc(), _run(None, [{"dataset_id": "overture"}]))
    assert "productive use v2 read" not in bare
    assert report.REPORT_VERSION == "report/20"


def test_the_portfolio_zips_readme_names_productive_v2s_datasets() -> None:
    text = pz.readme([("Batch", "b_x")], [])
    for d in pz.V2_DATASETS:
        assert f"  {d}: {SOURCES[d].title}" in text
        assert f"    licence: {SOURCES[d].licence}" in text
    assert "A MapSPAM tonnage is shared under CC BY-SA 4.0" in text
    assert pz.VERSION == 13


def test_notice_names_the_fixtures_derived_from_mapspam() -> None:
    notice = (Path(__file__).parents[2] / "NOTICE").read_text()
    for f in (
        "tests/fixtures/productive_v2_runs.json",
        "tests/fixtures/productive_v2_sites.json",
        "packages/web/src/pages/landChange.test.tsx",
    ):
        assert f in notice


# report/6: the datasets productive use v2 ranks its ventures from, where the site's country has
# them


def _ranked(cases: dict[str, Any] | None, country: list[str]) -> Any:
    run = _run(cases)
    run.v2_country = country
    return run


MOZ = list(pz.V2_DATASETS)  # every v2 dataset is cut for Mozambique


def test_the_ranking_table_lists_the_countrys_datasets_less_those_the_cases_name() -> None:
    rows = report.v2_ranking(_ranked(CASES, MOZ))
    # the cases name glw4, mapspam-2020 and productive-cells, so those are left out
    assert [r[0] for r in rows] == [
        "ggcmi-crop-calendar",
        "productive-calendar",
        "afts-ports",
        "ccg-economic-activity",
        "productive-fishing-rank",
    ]
    for dataset, licence, attribution in rows:
        assert licence == SOURCES[dataset].licence and attribution == SOURCES[dataset].attribution


def test_the_villages_known_answer_first_table_unchanged_ranking_gains_glw4() -> None:
    """The ranking's table gains GLW4, productive-cells, AfTS ports and the rest."""
    cases = {
        "cases": [
            {
                "activity_id": "grain_dryer",
                "monthly_factor": [1.0] * 12,
                "inputs": [
                    {"name": "maize", "source": "mapspam-2020@2020-v2r2"},
                    {"name": "consumption", "source": "the catalogue (pip-quantiles@v1, MOZ)"},
                ],
            }
        ]
    }
    run = _ranked(cases, MOZ)
    assert [(r[0], r[1]) for r in report.v2_datasets(run)] == [
        ("mapspam-2020", "2020-v2r2"),
        ("pip-quantiles", "v1"),
        ("productive-calendar", "v2"),
    ]
    assert [r[0] for r in report.v2_ranking(run)] == [
        "glw4",
        "ggcmi-crop-calendar",
        "afts-ports",
        "productive-cells",
        "ccg-economic-activity",
        "productive-fishing-rank",
    ]
    html = report.annex_sources(report.Doc(), run)
    assert "Productive use v2 ranks its ventures from these datasets, where the country has" in html
    assert "a dataset here is not one any case above read" in html
    assert html.index("read for the business cases") < html.index("ranks its ventures")
    assert "ODbL-1.0" in html  # productive-cells and the fishing rank


def test_a_country_without_a_mapspam_cut_does_not_list_it() -> None:
    run = _ranked({"cases": [{"activity_id": "solar_kiosk", "inputs": []}]}, [])
    assert report.v2_ranking(run) == []
    html = report.annex_sources(report.Doc(), run)
    assert "mapspam-2020" not in html and "ranks its ventures" not in html


def test_no_stored_cases_no_ranking_table() -> None:
    assert report.v2_ranking(_ranked(None, MOZ)) == []
    assert "ranks its ventures" not in report.annex_sources(report.Doc(), _ranked(None, MOZ))


class _Cat:
    def __init__(self, entries: list[tuple[str, str | None]]) -> None:
        self.entries = entries

    def current(self, dataset: str, iso3: str | None) -> Any:
        for d, i in self.entries:
            if d == dataset and (i == iso3 or i is None):
                return SimpleNamespace(dataset_id=d, iso3=i)
        return None


def test_the_countrys_datasets_are_its_own_cuts_never_a_shared_table(monkeypatch: Any) -> None:
    from gisele.api import productive_v2 as pv

    cat = _Cat([("mapspam-2020", "MOZ"), ("glw4", "MOZ"), ("productive-calendar", None)])
    monkeypatch.setattr(pv, "v2_catalogue", lambda ctx: cat)
    assert report.v2_country(None, "MOZ") == ["mapspam-2020", "glw4"]
    # Uganda has no MapSPAM or GLW4 cut, and FEWS NET's calendar is Mozambique's table only
    assert report.v2_country(None, "UGA") == []
    assert report.v2_country(None, None) == []
