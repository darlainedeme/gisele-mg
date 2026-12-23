"""Write the web app's graph fixture: the run graph as /api/graph serves it and the
server's own re-run sets for the keys the Study options page switches, so the page's
mirror of the rule (packages/web/src/options.ts) is tested against the server's.
tests/api/test_graph_fixture.py fails while the fixture is out of date; run this to
refresh it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from gisele.core import graph
from gisele.core.block4.productive import ELASTICITY_SCENARIO

OUT = Path(__file__).resolve().parents[1] / "packages" / "web" / "src" / "fixtures" / "graph.json"

# the keys the Study options page's wired switches change (packages/web/src/options.ts)
KEYS = (
    "block9.shs_eligibility",
    "ws07.instrument_scenario",
    "ws10.rate_scenarios_enabled",
    "run.productive_v2",
    "block4.population_productive",
    "block4.household_entrepreneurs",
    "block4.productive_seasonality",
    "ws03.appliance_finance",
    "block4.elasticity",
    "run.bundles",
    "block2.whole_community_unelectrified",
    "block2.household_size_source",
    "block3.wealth_link_rho",
    "block3.everyone_connects_from_year",
    "block3.connection_share_override",
    "run.supply_engine",
    "block5.solar_fallback_nasa",
    "block5.solar_uncertainty",
    "block5.plot_fit_loop",
    "block5.wind_option",
    "block5.biomass_option",
    "block6.serve_safety_margin",
    "block6.power_floor",
    "ws05.asset_ageing_enabled",
    "block6.max_unserved_share",
    "block7.mv_option",
    "block7.connection_cost_cap_on",
    "block7.connection_cost_cap_usd",
    "block7.reuse_existing_lv",
)


def build() -> dict[str, object]:
    return {
        "graph": graph.export(),
        "income_graph": graph.export(income_feedback=True),
        "income_reruns": graph.reruns("ws03.productive_income_feedback"),
        "reruns": {k: graph.reruns(k) for k in KEYS},
        # the value a wired switch sets when on, where it is a number of the server's: the page's
        # own copy is tested against it
        "scenarios": {"block4.elasticity": ELASTICITY_SCENARIO},
    }


def text() -> str:
    return json.dumps(build(), indent=1) + "\n"


if __name__ == "__main__":
    OUT.write_text(text())
    print(f"wrote {OUT}", file=sys.stderr)
