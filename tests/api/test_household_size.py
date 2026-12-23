"""One household size for blocks 2, 3 and 4 on the synthetic site: block 2 resolves it, the census
lookup by default, and records it; block 3 and productive use v2 read that record; the DHS 2022-23
is the named sensitivity, a user's edit of the country table's value comes first, and outside the
census's countries each block keeps its own value."""

from __future__ import annotations

from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.pipeline import make_site, new_pool, official_lists, run_twin
from gisele.api.sitedata import SiteData
from gisele.core import household_size as hsz
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block2.twin import TwinInputs, build_twin
from gisele.core.types import Tag
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
BOX = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
DISTRICT = 4.66542869  # INE 2017: 43,967 persons in private dwellings over 9,424 households
DHS_INHAMBANE = 4.0  # the DHS 2022-23 mean of Inhambane, the read block 3 made before


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> DataContext:
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("household_size"))


def _data(ctx: DataContext, country_edits: dict[str, Any] | None = None) -> SiteData:
    site = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="test"))
    assert site.ok and site.aoi and site.card
    sd = SiteData(ctx.for_run(), site.aoi, site.card, new_pool(), country_edits=country_edits)
    sd.prefetch()
    return sd


def test_block2_counts_people_at_the_districts_census_size(ctx: DataContext) -> None:
    twin = run_twin(_data(ctx))
    size = hsz.PersonsPerHousehold.model_validate(twin.household_size)
    assert (size.basis, size.level, size.area) == ("census", "district", "Funhalouro")
    assert (size.residence_basis, size.requested_residence) == ("all", "rural")
    assert size.value == DISTRICT and size.tag == Tag.MEASURED and size.switch == "census"
    assert size.sources == ("ine-districts-2017@v1", "ine-provinces-2017@v1")
    hh = float(twin.summary.households.value)  # type: ignore[arg-type]
    persons = twin.summary.persons
    assert persons.value == round(hh * DISTRICT, 1) and persons.tag == Tag.MEASURED
    assert "ine-districts-2017@v1" in persons.sources
    assert persons.note is not None and "4.665 persons per household" in persons.note
    assert "residence_basis all" in persons.note
    assert twin.parameters["household_size_source"].value == "census"


def test_the_dhs_is_the_named_sensitivity_and_a_users_edit_comes_first(
    ctx: DataContext,
) -> None:
    data = _data(ctx)
    dhs = run_twin(data, None, {"block2.household_size_source": "dhs_2022_23"})
    size = hsz.PersonsPerHousehold.model_validate(dhs.household_size)
    assert (size.basis, size.area, size.value, size.switch) == (
        "survey",
        "Inhambane",
        DHS_INHAMBANE,
        "dhs_2022_23",
    )
    # the DHS figure is the one the household-size fetch gives block 1 and gave block 3
    survey = data.get("household_size").payload
    assert survey.mean == size.value and survey.label == size.area
    hh = float(dhs.summary.households.value)  # type: ignore[arg-type]
    assert dhs.summary.persons.value == round(hh * DHS_INHAMBANE, 1)
    assert dhs.parameters["household_size_source"].tag == Tag.USER
    for raw, tag in ((5.5, Tag.USER), ({"value": 5.5, "measured": True}, Tag.MEASURED)):
        edited = run_twin(_data(ctx, {"country.persons_per_household": raw}))
        size = hsz.PersonsPerHousehold.model_validate(edited.household_size)
        assert (size.basis, size.value, size.tag) == ("user", 5.5, tag)


def test_a_site_outside_the_census_keeps_each_blocks_own_value(ctx: DataContext) -> None:
    """No census and no survey for the country: block 2 counts people at the country table's
    value as before, and its record tells blocks 3 and 4 to keep theirs."""
    data = _data(ctx)
    row, _ = data.get("country")
    buildings, _cells, _path = data.get("attributes")
    twin = build_twin(
        TwinInputs(
            aoi=data.aoi,
            card=data.card,
            buildings=buildings,
            roads=data.get("roads"),
            infrastructure=data.get("infrastructure"),
            places=data.get("places"),
            water=data.get("water"),
            grid=data.get("grid"),
            persons_per_household=float(row["persons_per_household"]),
            official=official_lists(data),
        )
    )
    hh = float(twin.summary.households.value)  # type: ignore[arg-type]
    assert float(row["persons_per_household"]) == 4.4
    assert twin.summary.persons.value == round(hh * 4.4, 1)
    assert twin.summary.persons.tag == Tag.DEFAULT
    assert twin.summary.persons.note == "households x 4.4 persons (country default)"
    assert twin.household_size["basis"] == "own"
    assert hsz.used(twin.household_size) is None


def test_blocks_2_3_and_4_read_one_size_in_a_run(
    ctx: DataContext, tmp_path_factory: pytest.TempPathFactory
) -> None:
    from gisele.api import productive_v2, runner

    seen: dict[str, list[Any]] = {"block3": [], "v2": []}
    real_demand, real_v2 = runner.run_demand, productive_v2.compute

    def demand(inp: Any) -> Any:
        seen["block3"].append(inp.persons_per_household)
        return real_demand(inp)

    def v2(*a: Any, **kw: Any) -> Any:
        seen["v2"].append(kw.get("household_size"))
        return real_v2(*a, **kw)

    mp = pytest.MonkeyPatch()
    mp.setattr(runner, "run_demand", demand)
    mp.setattr(productive_v2, "compute", v2)
    try:
        client = TestClient(
            create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("hs_home"))
        )
        r = client.post(
            "/api/sites",
            json={"geometry": shapely.geometry.mapping(BOX), "name": "village", "auto_run": False},
        )
        site = r.json()["site"]["site_id"]
        rid = client.post("/api/runs", json={"site_id": site, "params": {}}).json()["run_id"]
        wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
        b2 = client.get(f"/api/runs/{rid}/blocks/block2").json()
        size = hsz.used(b2["household_size"])
        assert size is not None and size.value == DISTRICT
        assert seen["block3"] and all(s == size for s in seen["block3"])
        assert seen["v2"] and all(s == size for s in seen["v2"])
        # the productive page's preview reads the run's record too: a pinned water kiosk
        # sells to households of the district's census size
        pin = {"kind": "water_kiosk", "source": "test", "lon": LON0, "lat": LAT0}
        out = client.post(
            f"/api/runs/{rid}/productive_v2", json={"pins": [pin], "overrides": {}}
        ).json()
        kiosk = next(c for c in out["business_cases"] if c["activity_id"] == "water_kiosk")
        line = next(ln for ln in kiosk["inputs"] if ln["name"] == "_common.persons_per_household")
        assert line["value"] == DISTRICT and line["quality"] == "measured"
        assert "households x 4.66543 persons" in out["features"]["fishing_vessels"]["note"]
    finally:
        mp.undo()
