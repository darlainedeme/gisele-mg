"""The run's whole biomass units in one provisional line in the supply section, each route bought or
its label, and the store the chosen gasifier buys."""

from __future__ import annotations

from gisele.api import report as rp

LP = "the LP dispatches before the store is priced, so a candidate's cost may overstate it"


def test_a_built_gasifier_names_its_store() -> None:
    line = rp.biomass_units_line(
        {
            "chosen": {"residues": 30.0},
            "labels": {"residues": {"text": "built: it wins with the loose store"}},
            "store_bought": {"area_m2": 1279, "usd_m2": 125.0},
            "store_basis": {"lp": LP},
        }
    )
    assert line == (
        "Biomass in whole commercial unit sizes, provisional: one 30 kWe gasifier "
        "genset. The gasifier genset's seasonal store is 1,279 m2 of open-sided roofed shed at "
        f"USD 125 a m2, bought once and billed with the costs. As built, {LP}."
    )


def test_a_route_not_built_carries_its_label() -> None:
    line = rp.biomass_units_line(
        {
            "chosen": {"residues": 0.0, "dung": 10.0},
            "labels": {
                "residues": {"text": "fails on storage in either form"},
                "dung": {"text": "built: it wins with the loose store"},
            },
        }
    )
    assert line == (
        "Biomass in whole commercial unit sizes, provisional: no gasifier genset (fails "
        "on storage in either form); one 10 kWe biogas genset."
    )
