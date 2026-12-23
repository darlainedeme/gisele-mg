"""The site inside a protected area: block 1's flag with each area's name and share of the site,
block 5's record of every rule a cell fails, and the portfolio row that carries the flag into a
batch's outputs."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.api import portfolio as pf
from gisele.core.block1 import context as cx
from gisele.core.block5 import siting


def test_each_overlapping_area_by_its_id_with_its_share_of_the_site() -> None:
    site = shapely.box(0, 0, 100, 100)
    areas = np.array(
        [
            shapely.box(-10, -10, 110, 110),  # the whole site
            shapely.box(50, 0, 150, 50),  # a quarter, in two pieces of one area
            shapely.box(50, 50, 150, 100),
            shapely.box(90, 0, 100, 10),  # 1%
        ],
        dtype=object,
    )
    ids = np.array(["np", "nr", "nr", "small"], dtype=object)
    names = np.array(["Parque Nacional", "Reserva", "Reserva", None], dtype=object)
    classes = np.array(["national_park", "nature_reserve", "nature_reserve", None], dtype=object)
    got = cx.protected_inside(site, areas, ids, names, classes)
    assert [(a["id"], a["share"]) for a in got] == [("np", 1.0), ("nr", 0.5), ("small", 0.01)]
    assert got[0]["name"] == "Parque Nacional" and got[0]["class"] == "national_park"
    assert got[2]["name"] is None
    assert cx.inside_label(got[0]) == "Parque Nacional (national park): the whole site"
    assert cx.inside_label(got[1]) == "Reserva (nature reserve): 50% of the site"
    assert cx.inside_label(got[2]) == "an unnamed protected area: 1% of the site"
    assert cx.protected_inside(site, areas[:0], ids[:0], names[:0], classes[:0]) == []


def test_the_flag_says_yes_no_or_that_it_could_not_tell() -> None:
    yes = cx.inside_flag(
        [{"name": "Parque Nacional do Limpopo", "class": "national_park", "share": 1.0}], True, None
    )
    assert yes.key == "inside_protected_area" and yes.state == "yes"
    assert yes.evidence == ["Parque Nacional do Limpopo (national park): the whole site"]
    no = cx.inside_flag([], True, None)
    assert no.state == "no" and "no part of the site" in no.evidence[0]
    unknown = cx.inside_flag([], False, "the land-use layer failed")
    assert unknown.state == "undetermined" and unknown.evidence == ["the land-use layer failed"]
    # 21: the past-year dating reads the run's parameters, written as 22; 23: SiteData's road pad
    # from one method, no output moves; 25: the screen in one reading, printed
    # only where it moves the words
    assert cx.CODE_VERSION == "block1/31"


def test_a_sliver_never_reads_or_stores_zero() -> None:
    """An area inside the site that covers under half a percent
    of it reads "under 1% of the site", and a share that rounds to 0 is stored as
    0.0001."""
    site = shapely.box(0, 0, 100, 100)
    areas = np.array([shapely.box(99.6, 0, 120, 100), shapely.box(99.99999, 0, 120, 1)])
    ids = np.array(["sliver", "speck"], dtype=object)
    names = np.array(["Tuchila Forest Reserve", "Speck"], dtype=object)
    classes = np.array(["nature_reserve", None], dtype=object)
    got = {a["id"]: a for a in cx.protected_inside(site, areas, ids, names, classes)}
    assert got["sliver"]["share"] == 0.004
    assert got["speck"]["share"] == 0.0001
    assert cx.inside_label(got["sliver"]) == (
        "Tuchila Forest Reserve (nature reserve): under 1% of the site"
    )
    assert cx.inside_label(got["speck"]) == "Speck: under 1% of the site"
    # half a percent prints as 0% at a whole percent, so it reads "under 1%" too
    assert cx.inside_label({"name": "Half", "share": 0.005}) == "Half: under 1% of the site"
    assert cx.inside_label({"name": "More", "share": 0.0051}) == "More: 1% of the site"


def test_every_rule_a_cell_fails_and_the_cells_a_rule_alone_keeps_out() -> None:
    # nine cells: road far for six, protected for six, the two overlapping on four
    road = np.array([1, 1, 1, 1, 1, 1, 0, 0, 0], dtype=bool)
    prot = np.array([0, 0, 1, 1, 1, 1, 1, 1, 0], dtype=bool)
    fails, alone = siting.rule_counts({"far from a road": road, "protected area": prot})
    assert fails == {"far from a road": 6, "protected area": 6}
    assert alone == {"far from a road": 2, "protected area": 2}
    # a rule no cell fails is left out of both
    fails, alone = siting.rule_counts({"slope": np.zeros(9, dtype=bool), "protected area": prot})
    assert fails == {"protected area": 6} and alone == {"protected area": 6}
    assert siting.rule_counts({}) == ({}, {})
    assert siting.CODE_VERSION == "block5/33"


@pytest.mark.parametrize(
    ("b1", "want"),
    [
        (None, {"inside_protected_area": None, "protected_share": None}),
        (
            {
                "protected_inside": [
                    {"name": "Parque Nacional do Limpopo", "share": 1.0},
                    {"name": None, "share": 0.02},
                ],
                "flags": [],
            },
            {
                "inside_protected_area": "Parque Nacional do Limpopo; unnamed protected area",
                "protected_share": 1.0,
            },
        ),
        (
            {"protected_inside": [], "flags": []},
            {"inside_protected_area": "", "protected_share": None},
        ),
        # a run stored before block1/16: the within-1 km flag's "overlaps the site" lines
        (
            {
                "flags": [
                    {
                        "key": "protected_area",
                        "state": "yes",
                        "evidence": [
                            "Reserva Natural de Exemplo overlaps the site",
                            "Reserva de teste 600 m from the site",
                        ],
                    }
                ]
            },
            {"inside_protected_area": "Reserva Natural de Exemplo", "protected_share": None},
        ),
        (
            {"flags": [{"key": "protected_area", "state": "undetermined", "evidence": []}]},
            {"inside_protected_area": None, "protected_share": None},
        ),
    ],
)
def test_the_portfolio_row_carries_the_flag(
    b1: dict[str, object] | None, want: dict[str, object]
) -> None:
    assert pf.protected_of(b1) == want


def test_the_columns_and_the_table_version() -> None:
    cols = pf.columns()
    assert (
        cols.index("inside_protected_area") < cols.index("protected_share") < len(pf.SITE_COLUMNS)
    )
    # 6: the run's commit and its step versions; 7: The grant per connection, the shortfall beside
    # it and the before-grant flag, each lens's columns after every site column, so the
    # protected-area columns keep their place
    assert pf.VERSION == 7
    for lens in pf.LENSES:
        for key in (pf.COMPARED, pf.SHORTFALL, pf.BEFORE):
            assert cols.index(f"{key}@{lens}") >= len(pf.SITE_COLUMNS)
