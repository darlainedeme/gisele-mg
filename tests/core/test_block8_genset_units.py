"""No new markup. Off, block 8 is today's to the cent.

The fixture is block 8's own round catalogue.
"""

from __future__ import annotations

import dataclasses

from gisele.core.block8.costing import CostResult, run_costs
from gisele.core.canonical import canonical_json
from gisele.core.costs import apply_edits
from gisele.core.types import Tag
from tests.core.test_block8 import CATALOGUE, QUANTITIES, RAW, _inputs, _line

# These tests are about the generator's units in the costs, not ageing, so block 8 runs with ageing
# off
NO_AGEING = {"ws05.asset_ageing_enabled": False}

KW = 31.2  # one 30 kVA and one 9 kVA unit
USD = 6174.17  # 3,704.50 + 2,469.67, the equipment prices
SOURCE = "Provisional placeholder Perkins equipment packages"
SOFT_AND_TAXES = (
    "design_engineering",
    "project_development",
    "installation_labour",
    "transport_share",
    "spare_parts",
    "contingency",
    "import_duty",
    "vat",
)


def _units() -> CostResult:
    q = dataclasses.replace(
        QUANTITIES,
        genset_new_kw=KW,
        genset_equipment_usd=USD,
        genset_equipment_source=SOURCE,
    )
    return run_costs(_inputs(quantities=q, assumptions=RAW, asset_ageing=NO_AGEING))


def test_block8_prices_block6s_units_with_its_usual_soft_costs_duty_and_vat() -> None:
    """The same price put through the catalogue's line (an edit of `genset` to USD 6,174.17
    over 31.2 kW) gives the same capex, line by line, the same duty and VAT and the same
    replacements: block 8 treats the units' price as it treats the line's."""
    units = _units()
    cat = apply_edits(CATALOGUE, {"catalogue.genset": USD / KW})
    line = run_costs(
        _inputs(
            quantities=dataclasses.replace(QUANTITIES, genset_new_kw=KW),
            catalogue=cat,
            assumptions=RAW,
            asset_ageing=NO_AGEING,
        )
    )
    assert _line(units, "genset") == USD == _line(line, "genset")
    for rid in SOFT_AND_TAXES:
        assert _line(units, rid) == _line(line, rid), rid
    assert units.capex["total"].value == line.capex["total"].value
    assert units.capex["by_year"] == line.capex["by_year"]
    reps = [(x.component, x.year, x.amount_usd) for x in units.replacements]
    assert reps == [(x.component, x.year, x.amount_usd) for x in line.replacements]
    assert any(x.component == "generator" for x in units.replacements)
    # the line says where its price comes from: block 6's units, tagged default
    row = next(x for x in units.capex_lines if x.line == "genset")
    assert row.unit_cost.value == round(USD / KW, 6) and row.unit_cost.unit == "USD per kW"
    assert row.unit_cost.tag == Tag.DEFAULT and row.unit_cost.sources == ("block6",)
    assert (row.unit_cost.note or "") == SOURCE and row.item.startswith("Generator whole units")
    assert row.bought == "imported"  # so duty applies, as to the catalogue's line
    assert row.quantity == KW


def test_block8_off_is_todays_to_the_cent() -> None:
    """No equipment price handed in, the default: the catalogue's line, every byte as before,
    and a price handed in with no new generator moves nothing either."""
    today = run_costs(_inputs(assumptions=RAW, asset_ageing=NO_AGEING))
    named = run_costs(
        _inputs(
            quantities=dataclasses.replace(QUANTITIES, genset_equipment_usd=None),
            assumptions=RAW,
            asset_ageing=NO_AGEING,
        )
    )
    assert canonical_json(today) == canonical_json(named)
    none = dataclasses.replace(QUANTITIES, genset_new_kw=0.0, genset_equipment_usd=0.0)
    zero = dataclasses.replace(QUANTITIES, genset_new_kw=0.0)
    assert canonical_json(
        run_costs(_inputs(quantities=none, assumptions=RAW, asset_ageing=NO_AGEING))
    ) == canonical_json(
        run_costs(_inputs(quantities=zero, assumptions=RAW, asset_ageing=NO_AGEING))
    )


def test_the_runner_hands_block8_block6s_equipment_price() -> None:
    """`gisele.api.runner.genset_equipment` reads block 6's output: the chosen units'
    equipment price and its source with the switch on, nothing otherwise."""
    from gisele.api.runner import genset_equipment

    on = {
        "genset_units": {
            "on": {"value": True},
            "equipment_usd": {"value": USD, "unit": "USD", "note": SOURCE},
        }
    }
    assert genset_equipment(on) == (USD, SOURCE)
    assert genset_equipment({"genset_units": {"on": {"value": False}}}) == (None, None)
    assert genset_equipment({}) == (None, None)
