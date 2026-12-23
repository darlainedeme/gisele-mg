"""The solar yield record step. A leaf after block 5 that reads block 5's stored resource summary;
nothing reads it back, so no number of the run moves."""

from __future__ import annotations

from typing import Any

from gisele.core.block5.yield_record import PARAMS, yield_record
from gisele.core.params import resolve


def row11_yield(state: Any) -> Any:
    from gisele.api.runner import BlockOutput, _Raw, output_json

    edits = state.params.assumptions
    # its own keys only: the user-chosen study's share the row11 prefix (graph_inputs)
    keys = [f"row11.{k}" for k in PARAMS]
    params = resolve(PARAMS, {k: edits[k] for k in keys if k in edits}, "row11")
    if not params["yield_record"].value:
        # off reads nothing upstream: the step's stored output is these bytes alone
        return BlockOutput(output=_Raw({"status": "off"}))
    resource = output_json(state, "block5").get("resource")
    return BlockOutput(output=_Raw(yield_record(resource, params)))
