"""The user-chosen sensitivity step. A leaf after each lens's affordability pass that reads its
stored affordable-tariff design (the sidecar the discount-rate scenarios read); no step reads it
back, and no sizing runs."""

from __future__ import annotations

from typing import Any

from gisele.core.block9.rate_scenarios import BASIS_FILE, read_basis
from gisele.core.block9.sensitivity import KEYS, PARAMS, study
from gisele.core.params import resolve


def row11_study(state: Any) -> Any:
    from gisele.api.runner import BlockOutput, _Raw

    edits = state.params.assumptions
    # its own keys only: the yield record's share the row11 prefix (graph_inputs)
    params = resolve(PARAMS, {k: edits[k] for k in KEYS if k in edits}, "row11")
    if not params["sensitivity"].value and not params["morris"].value:
        # both off reads nothing upstream: the step's stored output is these bytes alone; either
        # switch runs the study (the screen runs alone)
        return BlockOutput(output=_Raw({"status": "off"}))
    data = state.results["affordability"].files.get(BASIS_FILE)
    return BlockOutput(output=_Raw(study(None if data is None else read_basis(data), params)))
