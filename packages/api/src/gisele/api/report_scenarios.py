"""Report bindings for the named demand cases, with no model execution or imputed values."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

CASES = ("low", "central", "high")
METRICS = (
    ("connected_households", "Connected households", "households"),
    ("connection_share", "Share connecting", "share"),
    ("kwh_per_connection_month", "Consumption per connection", "kWh/month"),
)


def selected(params: Any) -> str | None:
    """Match the run graph's bundle axis; an unrecorded choice stays unrecorded."""
    if isinstance(params, str):
        try:
            params = json.loads(params)
        except ValueError:
            return None
    names = params.get("bundles") if isinstance(params, Mapping) else None
    if not isinstance(names, list) or not names:
        return None
    chosen = "central" if "central" in names else names[0]
    return str(chosen) if chosen in CASES else None


def demand(block: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Keep the producer's Value, including its tag/source. Missing is never zero."""
    bundles = block.get("bundles") or {}
    rows = []
    for name in CASES:
        bundle = bundles.get(name) or {}
        values: dict[str, Any] = {}
        for key, _, _ in METRICS:
            value = bundle.get(key)
            n = value.get("value") if isinstance(value, Mapping) else None
            if (
                isinstance(value, Mapping)
                and isinstance(n, int | float)
                and not isinstance(n, bool)
                and math.isfinite(n)
            ):
                values[key] = dict(value)
            else:
                values[key] = None
        rows.append({"name": name, "values": values})
    return rows
