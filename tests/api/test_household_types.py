"""P5's Households by type: block 3's stored households summed by type, with each type's RAMP basket
and kWh a year, and no household id."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gisele.api import household_types as ht
from gisele.api import households as hr
from gisele.core.block3 import model as m
from gisele.core.block3.demand import DemandInputs, DemandResult, run_demand
from tests.core.test_block3 import _archetypes, _village
from tests.fixtures.golden import client_on, new_site


def _demand(
    archetypes: bool = True, bundles: tuple[str, ...] = ("central",), n: int = 60, public: int = 3
) -> DemandResult:
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(n, public=public),
            offer=m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=20.0),
            bundles=bundles,
            draws=8,
            archetypes=_archetypes() if archetypes else None,
        )
    )


@pytest.fixture(scope="module")
def ramp() -> tuple[DemandResult, bytes]:
    demand = _demand()
    return demand, hr.write(demand.households)


def test_the_record_summed_by_type_matches_the_record(ramp: tuple[DemandResult, bytes]) -> None:
    demand, data = ramp
    out = ht.summary(data, "central", 1, demand.load_shapes)
    assert out["version"] == ht.VERSION == 2 and out["status"] == "stored"
    rows, info = hr.read(data, "central", None, 1)
    assert out["draw"] == info["draw"] == info["median_draw"]
    # the types add up to the household record at the median draw, the same year
    totals = hr.totals(rows)
    assert out["totals"]["households"] == totals["households"]
    assert out["totals"]["connected"] == pytest.approx(totals["connected"])
    assert out["totals"]["kwh_year"] == pytest.approx(12 * totals["demand_kwh_month"])
    kinds = [t["type"] for t in out["types"]]
    assert kinds == sorted({r["type"] for r in rows}, key=hr.watts)
    for t in out["types"]:
        group = [r for r in rows if r["type"] == t["type"]]
        assert t["households"] == len(group)
        if t["few_households"]:
            assert t["kwh_year"] is t["kwh_year_by_year"] is t["kwh_year_per_connected"] is None
            assert t["connected"] is None
            continue
        assert t["kwh_year"] == pytest.approx(12 * sum(r["demand_kwh_month"] for r in group))
        assert t["kwh_year_by_year"][0] == pytest.approx(t["kwh_year"])
        assert len(t["kwh_year_by_year"]) == out["years"]
        if t["connected"] > 0:
            assert t["kwh_year_per_connected"] == pytest.approx(t["kwh_year"] / t["connected"])
        else:
            assert t["kwh_year_per_connected"] is None


def test_every_year_agrees_with_the_shared_reports_aggregates(
    ramp: tuple[DemandResult, bytes],
) -> None:
    demand, data = ramp
    cells = hr.aggregates(data, "central")
    years = max(c["year"] for c in cells)
    for year in (1, 3, years):
        out = ht.summary(data, "central", year, demand.load_shapes)
        assert out["year"] == year
        for t in out["types"]:
            (cell,) = [c for c in cells if c["type"] == t["type"] and c["year"] == year]
            assert t["households"] == cell["households"]
            if t["few_households"]:
                assert t["connected"] is None and t["kwh_year"] is None
                continue
            assert t["connected"] == pytest.approx(cell["connected"])
            assert t["kwh_year"] == pytest.approx(12 * cell["demand_kwh_month"])
            assert t["kwh_year_by_year"][year - 1] == pytest.approx(t["kwh_year"])


def test_each_type_carries_the_ramp_basket_block_3_took_its_shape_from(
    ramp: tuple[DemandResult, bytes],
) -> None:
    demand, data = ramp
    out = ht.summary(data, "central", 1, demand.load_shapes)
    levels = demand.load_shapes["levels"]
    assert out["cooling_regime"] == "OM" and out["cooling_months"] is True
    assert "placeholder" not in out["basis"]
    for t in out["types"]:
        assert t["ramp_archetype"] == levels[t["type"]]
        assert t["ramp_tier"] == int(levels[t["type"]].rsplit("_T", 1)[1])
        basket = {a["appliance"]: (a["units"], a["rated_w"]) for a in t["appliances"]}
        assert basket["light bulb"][1] == 20.0 and "phone charger" in basket
    # the RAMP release's tiers, as household_tiers.csv lists them
    t1 = {a["appliance"]: (a["units"], a["rated_w"]) for a in ht._appliances(ht.BASKETS[1], 1)}
    assert t1 == {"light bulb": (2, 20.0), "phone charger": (2, 7.0)}
    assert ht.COOLING[1] == () and ht.COOLING[3] == (("fan", 1, 50.0),)
    t5 = ht._appliances(ht.BASKETS[5], 5)
    assert {"appliance": "iron", "units": 1, "rated_w": 1000.0, "note": "weekends"} in t5
    assert ("air conditioner", 1, 1000.0) in ht.COOLING[5]


@pytest.mark.parametrize("protect", [True, False])
def test_no_household_or_building_can_be_told_apart(
    ramp: tuple[DemandResult, bytes], protect: bool
) -> None:
    demand, data = ramp
    text = json.dumps(ht.summary(data, "central", 1, demand.load_shapes, protect=protect))
    # the served words name no rule code, step or field
    for words in (ht.RULE, ht.RULE_GRANULAR, ht.BASIS, ht.PLACEHOLDER):
        names = (
            "few_households",
            "Block 3",
            "block 3",
            "RAMP tier",
            "tier_for_power",
        )
        for name in (*names, "household record", "granular"):
            assert name not in words, (name, words)
    assert "hh_" not in text and '"id"' not in text
    for record in demand.households.values():
        for column in ("id",):
            for value in record["columns"].get(column, [])[:200]:
                assert str(value) not in text


def test_a_type_with_few_households_shows_no_kwh(ramp: tuple[DemandResult, bytes]) -> None:
    """Fewer than 3 households in a type, no connected households and no kWh, and the subtraction
    guard: the totals less the shown types never give fewer than 3 households'."""
    demand, data = ramp
    out = ht.summary(data, "central", 1, demand.load_shapes)
    counts = {t["type"]: t["households"] for t in out["types"]}
    # the village: one 200 W household, so 200 W shows no kWh, and the guard takes 100 W too
    assert counts == {"25 W": 47, "50 W": 28, "100 W": 17, "200 W": 1}
    few = {t["type"] for t in out["types"] if t["few_households"]}
    assert few == {"100 W", "200 W"}
    for t in out["types"]:
        if t["few_households"]:
            assert t["kwh_year"] is None and t["kwh_year_by_year"] is None
            assert t["kwh_year_per_connected"] is None and t["connected"] is None
            assert t["households"] == counts[t["type"]] and t["appliances"]
    shown = [t for t in out["types"] if not t["few_households"]]
    hidden = sum(t["households"] for t in out["types"] if t["few_households"])
    assert out["totals"]["kwh_year"] > sum(t["kwh_year"] for t in shown)
    assert out["totals"]["connected"] > sum(t["connected"] for t in shown)
    assert hidden >= ht.K_MIN and out["totals"]["few_households"] is False
    # the rule alone
    assert ht.blanked([47, 28, 17, 1]) == {2, 3}
    assert ht.blanked([5, 4, 3]) == set()
    assert ht.blanked([2, 2, 10]) == {0, 1}
    assert ht.blanked([1, 1]) == {0, 1}
    assert ht.blanked([1]) == {0}
    assert ht.blanked([]) == set()


def test_a_site_with_few_households_shows_no_totals() -> None:
    demand = _demand(n=1, public=0)
    out = ht.summary(hr.write(demand.households), "central", 1, demand.load_shapes)
    assert out["totals"]["households"] == 2 < ht.K_MIN
    assert out["totals"] == {
        "households": 2,
        "few_households": True,
        "connected": None,
        "kwh_year": None,
    }
    assert all(t["few_households"] for t in out["types"])
    assert all(t["connected"] is None and t["kwh_year"] is None for t in out["types"])
    assert sum(t["households"] for t in out["types"]) == 2
    # three households or more: the totals show
    three = _demand(n=2, public=0)
    got = ht.summary(hr.write(three.households), "central", 1, three.load_shapes)["totals"]
    assert got["households"] == 3 and got["few_households"] is False
    assert got["kwh_year"] is not None and got["connected"] is not None


def test_until_the_release_every_type_shows_its_figures(ramp: tuple[DemandResult, bytes]) -> None:
    """The small-group blanking follows the release switch: in the granular view, until the release,
    the 200 W type of one household and the 100 W type the guard takes show their connected
    households and kWh, and the types add up to the totals."""
    demand, data = ramp
    shown = ht.summary(data, "central", 1, demand.load_shapes, protect=False)
    blank = ht.summary(data, "central", 1, demand.load_shapes)
    assert shown["rule"] == ht.RULE_GRANULAR and blank["rule"] == ht.RULE
    assert not any(t["few_households"] for t in shown["types"])
    assert shown["totals"]["few_households"] is False
    for t in shown["types"]:
        assert t["connected"] is not None and t["kwh_year"] is not None
        assert t["kwh_year_by_year"] is not None
    assert sum(t["kwh_year"] for t in shown["types"]) == pytest.approx(shown["totals"]["kwh_year"])
    assert sum(t["connected"] for t in shown["types"]) == pytest.approx(
        shown["totals"]["connected"]
    )
    # the same figures as the release view wherever that view shows them
    assert shown["totals"] == blank["totals"]
    for a, b in zip(shown["types"], blank["types"], strict=True):
        assert a["households"] == b["households"] and a["appliances"] == b["appliances"]
        if not b["few_households"]:
            assert a["kwh_year"] == b["kwh_year"] and a["connected"] == b["connected"]
    # a site of 2 households shows its totals too
    small = _demand(n=1, public=0)
    got = ht.summary(hr.write(small.households), "central", 1, small.load_shapes, protect=False)
    assert got["totals"]["households"] == 2 and got["totals"]["few_households"] is False
    assert got["totals"]["kwh_year"] is not None and got["totals"]["connected"] is not None


def test_a_run_on_placeholder_shapes_says_its_baskets_are_the_power_s_tier() -> None:
    demand = _demand(archetypes=False)
    data = hr.write(demand.households)
    out = ht.summary(data, "central", 1, demand.load_shapes)
    assert ht.PLACEHOLDER in out["basis"] and out["cooling_months"] is False
    for t in out["types"]:
        assert t["ramp_archetype"] is None
        assert t["ramp_tier"] == int(ht.tier_for_power(t["power_w"])[1:])
    # a stored output without load shapes reads the same way
    assert ht.load_shapes_of(None) is None
    assert ht.load_shapes_of(json.dumps({"code_version": "x"}).encode()) is None


def test_out_of_range_asks_are_refused(ramp: tuple[DemandResult, bytes]) -> None:
    demand, data = ramp
    with pytest.raises(ValueError, match="no such household bundle"):
        ht.summary(data, "missing", 1, demand.load_shapes)
    with pytest.raises(ValueError, match="out of range"):
        ht.summary(data, "central", 0, demand.load_shapes)
    with pytest.raises(ValueError, match="out of range"):
        ht.summary(data, "central", 21, demand.load_shapes)


def test_the_route_reads_the_stored_record_and_writes_nothing(
    tmp_path: Path, ramp: tuple[DemandResult, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.data import layout

    demand, data = ramp
    client = client_on(tmp_path / "data", tmp_path / "home")
    site = new_site(client)
    orch, _, registry = client.app.state.services()
    rid = "r_households_by_type"
    registry.create_run(
        rid, site, "by-type", "test", "test", "test", 7, {}, orch.runs.uri(layout.run_folder(rid))
    )
    url = f"/api/runs/{rid}/households/by-type"
    # a run with no stored record says so
    assert client.get(url).json() == {
        "status": "unavailable",
        "version": ht.VERSION,
        "basis": "This run stored no households to sum by type. Existing runs are not recomputed.",
    }
    orch.runs.put_bytes(layout.run_file(rid, "block3", hr.FILE), data)
    output = json.dumps({"load_shapes": demand.load_shapes}).encode()
    orch.runs.put_bytes(layout.run_file(rid, "block3", "output.json"), output)

    def no_write(*args: object, **kwargs: object) -> None:
        pytest.fail("GET households/by-type wrote or computed a model step")

    for spec in orch.specs.values():
        monkeypatch.setattr(spec, "run", no_write)
    monkeypatch.setattr(orch.runs, "put_bytes", no_write)
    # the release view blanks the few types; the granular view, the default until the
    # release, shows them (the release switch, `gisele.api.release`)
    for view, protect in (("release", True), ("granular", False), (None, False)):
        if view is None:
            monkeypatch.delenv("GISELE_VIEW", raising=False)
        else:
            monkeypatch.setenv("GISELE_VIEW", view)
        got = client.get(url)
        assert got.status_code == 200
        want = ht.summary(data, "central", 1, demand.load_shapes, protect=protect)
        assert got.json() == json.loads(json.dumps(want)), view
    assert client.get(url, params={"year": 2}).json()["year"] == 2
    for params in ({"year": 0}, {"year": 21}, {"bundle": "missing"}):
        assert client.get(url, params=params).status_code == 422
    assert client.get("/api/runs/r_missing/households/by-type").status_code == 404


# household_tiers.csv of RAMP household archetypes 1.0.0 (Zenodo 22832973, CC BY 4.0), as
# mirrored under tables/ramp-archetypes/1.0.0-zenodo-22832973/ (retrieved 16 Nov 2026)
TIERS_CSV = """tier,user_category_in_inputs,appliance_basket (units x rated power),cooling_appliances (only in cooling months)
1,low income,"light bulb 2x20 W; phone charger 2x7 W",none
2,lower middle income,"light bulb 3x20 W; radio 1x10 W; phone charger 2x7 W",none
3,middle income,"light bulb 3x20 W; radio 1x10 W; TV 1x70 W; phone charger 2x7 W",fan 1x50 W
4,higher middle income,"light bulb 4x20 W; radio 1x10 W; stereo 1x50 W; TV 1x70 W; DVD 1x20 W; decoder 1x15 W; fridge 1x140 W; phone charger 3x7 W",fan 2x50 W
5,high income,"light bulb 6x20 W; radio 1x10 W; stereo 1x50 W; TV 2x70 W; DVD 1x20 W; decoder 1x15 W; toaster 1x1000 W; fridge 1x140 W; phone charger 3x7 W; PC 1x65 W; iron 1x1000 W (weekends); oven 1x1500 W; water heater 1x500 W","fan 2x50 W; air conditioner 1x1000 W"
"""  # noqa: E501


def test_the_baskets_are_the_ramp_release_s_rows() -> None:
    import csv
    import io
    import re

    item = re.compile(r"^(?P<name>.+) (?P<units>\d+)x(?P<w>\d+) W(?: \((?P<note>[^)]+)\))?$")

    def parse(cell: str, tier: int) -> tuple[tuple[str, int, float], ...]:
        if cell == "none":
            return ()
        out = []
        for part in cell.split("; "):
            got = item.match(part)
            assert got is not None, part
            out.append((got["name"], int(got["units"]), float(got["w"])))
            if got["note"]:
                assert ht.NOTES[(tier, got["name"])] == got["note"]
        return tuple(out)

    rows = list(csv.DictReader(io.StringIO(TIERS_CSV)))
    assert len(rows) == len(ht.BASKETS) == len(ht.COOLING) == 5
    for row in rows:
        tier = int(row["tier"])
        assert ht.BASKETS[tier] == parse(row["appliance_basket (units x rated power)"], tier)
        assert ht.COOLING[tier] == parse(row["cooling_appliances (only in cooling months)"], tier)
