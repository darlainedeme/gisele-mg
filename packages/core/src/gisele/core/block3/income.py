"""A single income sensitivity, using the first pass's stored margins."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from gisele.core.params import param
from gisele.core.types import FeatureSet

CODE_VERSION = "block3_income/13"
# The affordability loop with the switch on: each pass reruns block 3 at its tariff with the budgets
# held fixed, then block 4. It keys the loop of an on run only, so an off run's keys and outputs
# stay the default's.
LOOP_VERSION = "income_loop/1"
KEY = "ws03.productive_income_feedback"
SOURCE = (
    "placeholder, 26 Oct 2026, 13:52 Sao Paulo: no observed consumption share or Mozambique "
    "causal coefficient"
)
PARAMS = {"productive_income_feedback": param(False, "on/off", SOURCE)}


def enabled(assumptions: Mapping[str, Any]) -> bool:
    raw = assumptions.get(KEY, False)
    if isinstance(raw, Mapping):
        raw = raw.get("value", False)
    return raw is True


def additions(
    buildings: FeatureSet,
    loads: Sequence[Mapping[str, Any]],
    payload: Mapping[str, Any] | None,
    share: float,
) -> tuple[dict[str, float], dict[str, int]]:
    """One load is one owned unit. Slot zero owns it in a multi-household building.

    Only found loads and sized-in candidates enter. Margins are the stored rounded
    annual margins at block 4's original tariff, never repriced at a later tariff.
    """
    from gisele.core.block4.v2.engine import V0_TO_V2

    owners = {
        str(bid): (str(klass), float(hh or 0))
        for bid, klass, hh in zip(
            buildings.column("id"),
            buildings.column("class"),
            buildings.column("households"),
            strict=True,
        )
    }
    cases = {c["activity_id"]: c for c in (payload or {}).get("cases", [])}
    skipped = dict.fromkeys(
        (
            "not_in_run",
            "non_residential",
            "no_household",
            "no_case",
            "service",
            "dryer",
            "anchor",
            "public",
            "no_margin",
            "non_positive_margin",
        ),
        0,
    )
    out: dict[str, float] = {}
    for load in loads:
        if load.get("status") not in (
            "existing",
            "existing_untyped",
            "surveyed",
            "pinned",
            "anchor",
            "candidate_v2",
        ):
            skipped["not_in_run"] += 1
            continue
        bid = str(load.get("building_id") or "")
        reasons = []
        owner = owners.get(bid)
        if owner is None or owner[0] != "residential":
            reasons.append("non_residential")
        elif owner[1] <= 0:
            reasons.append("no_household")
        act = str(load.get("type_id") or "")
        case = cases.get(V0_TO_V2.get(act, act))
        margin = (case or {}).get("margin_usd")
        if case is None:
            reasons.append("no_case")
        else:
            kind = (case.get("parts") or {}).get("kind")
            if kind in ("service", "dryer", "anchor", "public"):
                reasons.append(kind)
            elif margin is None:
                reasons.append("no_margin")
            elif float(margin) <= 0:
                reasons.append("non_positive_margin")
        for reason in reasons:
            skipped[reason] += 1
        if not reasons and share > 0:
            assert margin is not None
            out[bid] = out.get(bid, 0.0) + share * float(margin) / 12.0
    return out, skipped


def comparison(first: Mapping[str, Any], second: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Compare P50 connections and take-up, by bundle and model year, without iterating."""
    rows = []
    for name, bundle in second["bundles"].items():
        for a, b in zip(first["bundles"][name]["by_year"], bundle["by_year"], strict=True):
            before, after = float(a["connected"]["p50"]), float(b["connected"]["p50"])
            delta = after - before
            share1 = float(a["connection_share"]["p50"])
            share2 = float(b["connection_share"]["p50"])
            unsettled = abs(delta) > 0.01 * before
            rows.append(
                {
                    "bundle": name,
                    "year": b["year"],
                    "connections_pass1": before,
                    "connections_pass2": after,
                    "connections_delta": delta,
                    "take_up_pass1": share1,
                    "take_up_pass2": share2,
                    "take_up_delta": share2 - share1,
                    "residual_share": abs(delta) / before
                    if before
                    else (0.0 if not delta else None),
                    "above_one_percent": unsettled,
                    "note": "one pass does not settle it" if unsettled else "one-pass sensitivity",
                }
            )
    return rows
