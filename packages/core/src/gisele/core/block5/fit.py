"""The plot-PV loop's check.

Block 5 sizes the power-house plot for a first guess of the PV; block 6 sizes the PV. Once
block 6 has sized it on both lenses, the field and the power house of the larger lens
(`pv_kwp x m2_per_kwp x spacing_factor + powerhouse_m2`, block 5's own rule) are tested
against the plot the run chose. Where they fit, nothing happens; where they do not, or no
plot was found, the orchestrator runs block 5 once more with that PV as the plot's hint
(`gisele.api.runner`). Read from stored outputs, so the check is the same in a run, a page
and a batch's table.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel


class FitCheck(BaseModel):
    fits: bool
    # the larger lens's PV and the land its field and power house need; None when block 6
    # sized no PV on either lens, which leaves nothing to fit
    kwp: float | None = None
    lens: str | None = None
    need_m2: float | None = None
    plot_m2: float | None = None


def _value(parameters: Mapping[str, Any], name: str) -> float:
    raw = parameters[name]
    value = raw["value"] if isinstance(raw, Mapping) else raw
    return float(value)


def field_need_m2(kwp: float, parameters: Mapping[str, Any]) -> float:
    """The land a PV field of `kwp` and the power house need, by block 5's parameters as
    stored in its output (each a value or a `{"value": ...}`)."""
    return kwp * _value(parameters, "m2_per_kwp") * _value(parameters, "spacing_factor") + _value(
        parameters, "powerhouse_m2"
    )


def check(
    parameters: Mapping[str, Any],
    plot_m2: float | None,
    kwp_by_lens: Mapping[str, float | None],
) -> FitCheck:
    """The larger lens's field and power house against the chosen plot (None: no plot).
    Lenses in the order given; a tie keeps the first."""
    lens: str | None = None
    kwp = 0.0
    for name, value in kwp_by_lens.items():
        if value is not None and float(value) > kwp:
            lens, kwp = name, float(value)
    if lens is None:
        return FitCheck(fits=True, plot_m2=plot_m2)
    need = field_need_m2(kwp, parameters)
    return FitCheck(
        fits=plot_m2 is not None and need <= float(plot_m2) + 1e-6,
        kwp=round(kwp, 3),
        lens=lens,
        need_m2=round(need, 1),
        plot_m2=plot_m2,
    )
