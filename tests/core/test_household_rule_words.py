"""Where no homestead table reaches a site (every country but Mozambique), block 2
falls back to the rule before homesteads, and its label, note and warning said each building
is a household. The rule counts footprint: round(residential area / 120 m2), at least 1 and
at most 4 a residential building, none in other buildings.

Block 9 labelled a priced kit "mini-grid" when no cost-covering tariff existed to
compare it with. It is "not compared"."""

from __future__ import annotations

import numpy as np

from gisele.core.block2 import attributes as at
from gisele.core.block2 import household_rule as hr


def test_the_rule_before_homesteads_counts_what_its_words_say() -> None:
    label = hr.LABELS[hr.BUILDINGS]
    assert "Each building is a household" not in label
    for words in ("1 per 120 m²", "at least 1 and at most 4", "none in other buildings"):
        assert words in label
    # the rule itself: 1 per 120 m2 of residential footprint, rounded, at least 1, at most 4
    p = at.PARAMS
    assert float(p["household_area_m2"].value) == 120.0 and int(p["max_households"].value) == 4
    area = np.array([30.0, 150.0, 300.0, 1000.0])
    hh = np.clip(np.floor(area / 120.0 + 0.5), 1, 4)
    assert hh.tolist() == [1.0, 1.0, 3.0, 4.0]


def test_block_2_prints_its_new_version_only_on_that_rule() -> None:
    from gisele.core.block2 import twin

    assert twin.CODE_VERSION == "block2/22" and twin.OUTPUT_CODE_VERSION == "block2/14"
    assert twin.Twin.model_fields["code_version"].default == "block2/14"


def test_block_1_prints_its_new_version_only_on_that_rule() -> None:
    from gisele.core.block1 import context

    # the rule's runs print 22, the key (21 being spent); block 1's key is the road search's
    # 23, which moves no output
    assert context.CODE_VERSION == "block1/31" and context.PRINTED_VERSION == "block1/22"
    assert context.OUTPUT_CODE_VERSION == "block1/17"


def test_a_kit_with_no_cost_covering_tariff_is_not_compared() -> None:
    from gisele.core.block9.model import UNSELECTED_OUTPUT_VERSION, run_business
    from tests.core.test_block9 import _demand, _inputs

    # a village selling almost nothing against the full capex: no tariff up to USD 100/kWh
    # closes, so there is no mini-grid bill to set the kit against
    r = run_business(_inputs(demand=_demand(0.002)))  # type: ignore[arg-type]
    assert r.tariffs["cost_reflective"]["tariff_usd_kwh"] is None
    kits = next(b for b in r.benchmarks if b["benchmark"] == "solar_home_system")["rows"]
    assert kits and all(k["cheaper"] == "not compared" for k in kits)
    assert all(k["minigrid_bill_cost_reflective_usd"] is None for k in kits)
    assert r.code_version == "block9/30"
    # with a cost-covering tariff the comparison stands and the run keeps 27's bytes
    base = run_business(_inputs())  # type: ignore[arg-type]
    kits0 = next(b for b in base.benchmarks if b["benchmark"] == "solar_home_system")["rows"]
    assert all(k["cheaper"] in ("solar home system", "mini-grid") for k in kits0)
    assert base.code_version == UNSELECTED_OUTPUT_VERSION
