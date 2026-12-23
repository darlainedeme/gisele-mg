"""The inside-protected-area flag and block 5's every-rule record on the synthetic site: a site 600
m from the test reserve is within 1 km but not inside it; a site drawn in the reserve is wholly
inside; and block 5's new record moves no plot."""

from __future__ import annotations

import pytest
import shapely

from gisele.api.pipeline import make_site, new_pool, run_context
from gisele.api.sitedata import SiteData
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block5 import siting
from gisele.data.adapters import MEMO, DataContext
from tests.core.test_block5 import _inputs
from tests.core.test_block5 import data as block5_data  # noqa: F401  (the module's fixture)
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> DataContext:
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("synthetic_protected"))


def _site(ctx: DataContext, box: shapely.Polygon) -> SiteData:
    site = make_site(ctx, box, SiteInput(mode=EntryMode.DRAW, name="p"))
    assert site.ok and site.aoi and site.card
    return SiteData(ctx.for_run(), site.aoi, site.card, new_pool())


def test_near_a_reserve_is_not_inside_it(ctx: DataContext) -> None:
    sd = _site(ctx, shapely.box(LON0 - 0.02, LAT0 - 0.02, LON0 + 0.02, LAT0 + 0.02))
    sheet, _ = run_context(sd)
    flags = {f.key: f for f in sheet.flags}
    assert flags["protected_area"].state == "yes"  # within 1 km
    assert flags["inside_protected_area"].state == "no"
    assert sheet.protected_inside == []


def test_a_site_in_the_reserve_is_wholly_inside_it(ctx: DataContext) -> None:
    sd = _site(ctx, shapely.box(LON0 + 0.03, LAT0 - 0.005, LON0 + 0.04, LAT0 + 0.005))
    sheet, _ = run_context(sd)
    flag = {f.key: f for f in sheet.flags}["inside_protected_area"]
    assert flag.state == "yes"
    assert flag.evidence == ["Reserva de teste (nature reserve): the whole site"]
    assert [(a["id"], a["name"], a["share"]) for a in sheet.protected_inside] == [
        ("lu1", "Reserva de teste", 1.0)
    ]


def test_the_every_rule_record_holds_together_and_moves_no_plot(block5_data: SiteData) -> None:  # noqa: F811
    res = siting.run_siting(_inputs(block5_data))
    g = res.grid
    assert res.candidates
    first, fails, alone = g["excluded_by"], g["fails_by"], g["fails_only_by"]
    # the first-rule count still adds up to every cell left out
    assert sum(first.values()) == g["cells"] - g["suitable"]
    assert set(first) <= set(fails) and set(alone) <= set(fails)
    for rule, n in fails.items():
        assert alone.get(rule, 0) <= first.get(rule, 0) <= n, rule
    # some cell fails more than one rule on this site, so the order once hid one
    assert sum(fails.values()) > sum(first.values())
    # the plots are the ones the first-rule pass finds: the record is counts only
    again = siting.run_siting(_inputs(block5_data))
    assert [p.model_dump() for p in again.candidates] == [p.model_dump() for p in res.candidates]


# ------------------------------------- the screen in one reading (block1/25)


def test_a_reserve_that_only_touches_the_edge_reads_so_and_prints_25(ctx: DataContext) -> None:
    """The site's east edge is the reserve's west edge: within 1 km, no part of the site in
    it, and the screen's line says it touches, where it said "overlaps the site" beside an
    inside flag that said no."""
    sd = _site(ctx, shapely.box(LON0 + 0.016, LAT0 - 0.01, LON0 + 0.026, LAT0 + 0.01))
    sheet, _ = run_context(sd)
    flags = {f.key: f for f in sheet.flags}
    assert flags["protected_area"].state == "yes"
    assert flags["protected_area"].evidence == ["Reserva de teste touches the site's edge"]
    assert flags["inside_protected_area"].state == "no"
    assert sheet.protected_inside == []
    assert sheet.code_version == "block1/25"


def test_a_sliver_inside_reads_less_than_one_percent_never_zero(ctx: DataContext) -> None:
    """The reserve covers 0.4% of the site, which read "0% of the
    site" beside a yes."""
    sd = _site(ctx, shapely.box(LON0 + 0.016, LAT0 - 0.01, LON0 + 0.02604, LAT0 + 0.01))
    sheet, _ = run_context(sd)
    flags = {f.key: f for f in sheet.flags}
    assert flags["protected_area"].evidence == ["Reserva de teste overlaps the site"]
    inside = flags["inside_protected_area"]
    assert inside.state == "yes"
    assert inside.evidence == ["Reserva de teste (nature reserve): under 1% of the site"]
    (area,) = sheet.protected_inside
    assert 0 < area["share"] < 0.005
    assert sheet.code_version == "block1/25"


def test_a_site_the_new_words_do_not_reach_keeps_its_printed_version(ctx: DataContext) -> None:
    """600 m from the reserve, and wholly inside it: the screen reads as it did at 24, so
    the run prints 24 and its later steps keep their keys."""
    for box in (
        shapely.box(LON0 - 0.02, LAT0 - 0.02, LON0 + 0.02, LAT0 + 0.02),
        shapely.box(LON0 + 0.03, LAT0 - 0.005, LON0 + 0.04, LAT0 + 0.005),
    ):
        sheet, _ = run_context(_site(ctx, box))
        assert sheet.code_version == "block1/24"
