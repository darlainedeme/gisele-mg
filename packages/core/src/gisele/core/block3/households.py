"""Retain block 3's actual draws, without drawing households or connection dates again."""

from __future__ import annotations

from typing import Any

import numpy as np

from gisele.core.block3.model import Decision


def capture(
    active: np.ndarray,
    decision: Decision,
    desired: np.ndarray,
    power: np.ndarray,
    keys: np.ndarray,
    adoption: list[float],
    factors: list[float],
    tariff: float,
    median_draw: int,
    before: Decision | None = None,
    from_year: int = 1,
) -> dict[str, Any]:
    """One row per active household in each draw. Profiles retain the year's demand contribution and
    energy bill at the offer, including the fractional adoption ramp. The model has no individual
    connection-year draw.
    """
    draw, slot = np.nonzero(active)
    connected = decision.connected[draw, slot]
    # an offer may list fewer service rows than the desired levels run to: clip to its
    # menu, as the decision itself does (model._decide_cash)
    desired = np.minimum(desired, len(power) - 1)
    level = np.where(connected, decision.level[draw, slot], desired[draw, slot])
    monthly, profile = np.unique(decision.kwh_month[draw, slot], return_inverse=True)
    demand = monthly[:, None] * np.asarray(factors)[None, :]
    extra = {}
    if before is not None:
        # one profile keeps both sides of the everyone-year boundary.
        pairs, profile = np.unique(
            np.column_stack(
                (
                    before.kwh_month[draw, slot],
                    decision.kwh_month[draw, slot],
                    before.connected[draw, slot],
                    connected,
                )
            ),
            axis=0,
            return_inverse=True,
        )
        later = np.arange(1, len(factors) + 1) >= from_year
        demand = np.where(later, pairs[:, 1, None], pairs[:, 0, None]) * np.asarray(factors)
        extra["connected_by_profile"] = (
            np.where(later, pairs[:, 3, None], pairs[:, 2, None]) * np.asarray(adoption)
        ).tolist()
    return {
        "columns": {
            "draw": draw,
            "id": [f"hh_{int(keys[s]):016x}" for s in slot],
            "type": [f"{float(power[k]):g} W" for k in level],
            "connected": connected,
            "profile": profile,
        },
        "metadata": {
            "draws": active.shape[0],
            "median_draw": median_draw,
            "adoption": adoption,
            "demand_kwh_month": demand.tolist(),
            "bill_usd_month": (demand * tariff).tolist(),
            "tariff_usd_kwh": tariff,
            **extra,
        },
    }
