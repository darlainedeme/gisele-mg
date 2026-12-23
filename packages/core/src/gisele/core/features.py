"""Immutable run snapshots of the editable map.

Only content enters a snapshot, never a store timestamp or author label. Each block keys on its own
subset; trees and mountains are display evidence only. A moved pole is block 7's: a forced
connection node.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from gisele.core import canonical


class Feature(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    kind: Literal[
        "building_added", "building_removed", "road", "land_class", "pv_area", "pole_moved"
    ]
    geometry: dict[str, Any]
    properties: dict[str, Any] = Field(default_factory=dict)


def content(features: Iterable[Feature]) -> str:
    """Hash exact snapshot floats, rather than the display serializer's nine digits."""
    records = [f.model_dump(mode="json") for f in sorted(features, key=lambda f: f.id)]
    return canonical.sha256_hex(canonical.canonical_json(records, digits=17))


def for_block(features: Iterable[Feature], block: str) -> tuple[Feature, ...]:
    def reads(f: Feature) -> bool:
        if block == "block2":
            return f.kind in ("building_added", "building_removed")
        if block == "block5":
            return f.kind == "pv_area" or (
                f.kind == "land_class" and f.properties.get("land_class") in ("no_go_pv", "water")
            )
        if block == "block7":
            # a moved pole too: block 7 routes to it as a forced node
            return f.kind in ("road", "pole_moved") or (
                f.kind == "land_class" and f.properties.get("land_class") == "no_go_grid"
            )
        return False

    return tuple(sorted((f for f in features if reads(f)), key=lambda f: f.id))
