"""A test about a mechanism that the release's numbers move (not about the numbers) names them off
with this."""

from __future__ import annotations

from typing import Any

BEFORE_RELEASE: dict[str, Any] = {
    "block7.store_node_voltages": False,
    "block7.unbalance_check": False,
    "block7.peak_multiplier": "placeholder",
    "block7.conductor_datasheets": False,
    "block7.transformer_flow": False,
    "block7.economic_conductors": False,
    "block7.losses_at_flow_peak": False,
    "block7.coincident_design_load": False,
    "block7.upgrades_to_the_end": False,
    "block7.motor_start_fixes": False,
    "block4.machine_working_days": False,
    "block8.replacement_duty_hardware_only": False,
    "block9.grid_comparison_same_basis": False,
    "block9.residual_value": False,
    "ws05.asset_ageing_enabled": False,
    "block3.population_growth": 0,
    "block3.household_peak_by_level": False,
    "block6.second_plant_step_year": 0,
    "mgpy.sources": "held",
    "mgpy.signed_salvage": False,
    "mgpy.cap_final_year": False,
    "mgpy.steps_when_built": False,
    # the census fill, on by default: the homesteads as before (h2)
    "block2.households_fill_census": False,
    # the size limits, on by default: at most 8 buildings, no width limit (h2, filled
    # h3)
    "block2.homestead_caps_by_size": False,
    # the override rebuilt with the size limits and the census fill, on by default since
    "block2.homestead_override_rule2": False,
    "block4.productive_fixes_bp2": False,
    "block4.productive_sources_bp3": False,
    # on by default: both views pay duty and VAT, no sourced
    # development lines, the power floor checked, not imposed
    "block8.planner_tax_exempt": False,
    "block8.development_lines": False,
    "mgpy.power_floor_enforced": False,
    # use per connection grew 8% a year to year 6
    "block3.growth_calibrated": False,
    # 15 Dec 2026: the households the census fill adds took their homestead's roof's rank
    "block1.fill_wealth_from_site": False,
    # 15 Dec 2026: a homestead ranked among its cell's homesteads of the catalogue's tables
    "block1.wealth_rank_run_tables": False,
    # 15 Dec 2026: a lone 8 to 15 m2 home counted in the households kept its ancillary class
    "block2.lone_small_homes_are_houses": False,
    # 15 Dec 2026: a plant still over the unserved cap after five additions failed
    "mgpy.final_year_growth_until_met": False,
}
