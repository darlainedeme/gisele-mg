"""Compare and submit the inputs accumulated against a saved study run."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from gisele.api.runner import RunParams
from gisele.core import canonical, features

# Origin metadata and the view are never client edits. Map features come from the same
# server-side snapshot that POST /api/runs uses, so they cannot be supplied as input here.
DERIVED = {"batch": False, "field_of": None, "fresh": False, "loop_rerun": None}
IGNORED = {*DERIVED, "features", "lens"}
KEYS = {
    "appliance_financing": "run.financing",
    "power_house_move": "run.moved",
    "power_house_tried": "run.tried",
}


class RunChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    params: dict[str, Any] = Field(default_factory=dict)
    who: str | None = None
    start: bool = False


def normalize_offer(params: RunParams) -> RunParams:
    """The legacy offer mode is the run's mode, and its offer the first fixed guess."""
    if params.offer is None or params.offer.mode != "cost_reflective":
        return params
    return params.model_copy(
        update={
            "mode": "cost_reflective",
            "offer": params.offer.model_copy(update={"mode": "fixed"}),
        }
    )


def with_changes(base: RunParams, patch: dict[str, Any]) -> RunParams:
    """Apply the draft once, replacing each supplied field and preserving omitted inputs.

    A supplied map is the whole edited map. An empty map therefore clears its edits.
    """
    unknown = patch.keys() - RunParams.model_fields.keys() - IGNORED
    if unknown:
        raise ValueError(f"unknown run inputs: {', '.join(sorted(unknown))}")
    data = {**base.model_dump(mode="json"), **DERIVED}
    data.update({k: v for k, v in patch.items() if k not in IGNORED})
    return normalize_offer(RunParams.model_validate(data))


def changed_keys(before: RunParams, after: RunParams) -> list[str]:
    """One key per changed input, with individual keys for the Assumptions drawer."""
    excluded = {*IGNORED, "assumptions"}
    old = before.model_dump(mode="json", exclude=excluded)
    new = after.model_dump(mode="json", exclude=excluded)

    def changed(a: dict[str, Any], b: dict[str, Any], key: str) -> bool:
        return (
            key not in a
            or key not in b
            or canonical.canonical_json(a[key]) != canonical.canonical_json(b[key])
        )

    keys = {KEYS.get(k, f"run.{k}") for k in old.keys() | new.keys() if changed(old, new, k)}
    a, b = before.assumptions, after.assumptions
    keys.update(k for k in a.keys() | b.keys() if changed(a, b, k))
    if features.content(before.features) != features.content(after.features):
        keys.add("run.features")
    return sorted(keys)
