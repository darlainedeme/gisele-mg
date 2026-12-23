"""Block 9's leaf finance step: no path back to demand, costing or plant sizing."""

from __future__ import annotations

from typing import Any

from gisele.core.block9.rate_scenarios import BASIS_FILE, OFFER_FILE, PARAMS, rate_scenarios
from gisele.core.params import resolve


def block9_rates(state: Any) -> Any:
    from gisele.api.runner import BlockOutput, _Raw

    enabled = resolve(PARAMS, state.params.for_block("ws10"), "ws10")
    if not enabled["rate_scenarios_enabled"].value:
        return BlockOutput(output=_Raw({"status": "off"}))
    files = state.results["affordability"].files
    basis, offer = files.get(BASIS_FILE), files.get(OFFER_FILE)
    if basis is None and offer is None:
        return BlockOutput(
            output=_Raw(
                {"status": "unavailable", "message": "No affordable-tariff or offer design."}
            )
        )
    return BlockOutput(output=_Raw(rate_scenarios(basis, offer, enabled["country_rate_real"])))
