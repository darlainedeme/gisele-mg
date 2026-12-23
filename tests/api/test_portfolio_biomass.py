"""Tests of portfolio biomass."""

from __future__ import annotations

import pytest

from gisele.api import portfolio as pf

B6 = {
    "biomass": {
        "gensets": [
            {
                "pool": "residues",
                "status": "computed",
                "kw": 8.0,
                "budget_kwh": 60000.0,
                "used_kwh": 45000.0,
            },
            {"pool": "dung", "status": "not_evaluated", "note": "no GLW4 cells"},
        ]
    }
}


def test_no_biomass_record_no_columns() -> None:
    assert pf.biomass_columns(None) == {}
    assert pf.biomass_columns({"sizes": {}}) == {}


def test_each_gensets_kw_and_the_budget_it_burns() -> None:
    cols = pf.biomass_columns(B6)
    assert cols["gasifier_kw"] == 8.0
    assert cols["biogas_kw"] is None  # a fuel the reading did not find is blank, never 0
    assert cols["biomass_kwh"] == 45000.0
    assert cols["biomass_budget_used_share"] == pytest.approx(0.75)


def test_the_csv_carries_biomass_columns_only_when_a_row_has_them() -> None:
    th = {"label": "x", "basis": "y"}
    plain = pf.to_csv([{"site_id": "a"}], th)
    assert "gasifier_" not in plain and "biomass_" not in plain
    with_bio = pf.to_csv([{"site_id": "a", "gasifier_kw@planner": 8.0}], th)
    assert "gasifier_kw@planner" in with_bio.splitlines()[-2]


def test_whole_units_add_each_routes_label_and_the_store() -> None:
    """With whole units, each route's label and the store bought, provisional; without them the
    columns are as before."""
    units = {
        "chosen": {"residues": 30.0, "dung": 0.0},
        "labels": {"residues": {"label": "built"}, "dung": {"label": "no_fuel"}},
        "store_bought": {"area_m2": 1279, "usd_m2": 125.0},
    }
    cols = pf.biomass_columns({"biomass": {**B6["biomass"], "units": units}})
    assert cols["gasifier_label"] == "built" and cols["biogas_label"] == "no_fuel"
    assert cols["biomass_store_m2"] == 1279.0
    failing = {**units, "labels": {"residues": {"label": "fails_on_storage"}}}
    failing.pop("store_bought")
    cols = pf.biomass_columns({"biomass": {**B6["biomass"], "units": failing}})
    assert cols["gasifier_label"] == "fails_on_storage" and cols["biomass_store_m2"] is None
    assert "gasifier_label" not in pf.biomass_columns(B6)
