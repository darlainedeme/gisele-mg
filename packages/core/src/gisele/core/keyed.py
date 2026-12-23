"""Keyed optional paths.

The keyless path is always complete. A keyed source adds data or quality when its key is
in the environment (a server's own setting), and its absence is shown, never an
error. This module only lists them; it never reads a key's value, and nothing here is
logged or returned but the variable's presence.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class KeyedSource:
    id: str
    env: str
    licence: str
    adds: str
    blocks: tuple[str, ...]
    keyless: str  # what the tool uses without it


SOURCES: tuple[KeyedSource, ...] = (
    KeyedSource(
        "acled", "ACLED_API_KEY", "ACLED terms of use (attribution; no redistribution)",
        "conflict, protest and riot events", ("block10",), "UCDP GED events (CC BY 4.0)",
    ),
    KeyedSource(
        "protected_planet", "PROTECTED_PLANET_TOKEN",
        "WDPA terms: the user's own token, non-commercial use only",
        "WDPA and WD-OECM protected areas", ("block10",),
        "OpenStreetMap protected areas (ODbL), which miss some reserves and all KBAs",
    ),
    KeyedSource(
        "ibat", "IBAT_API_KEY", "IBAT subscription terms (the commercial route)",
        "WDPA, WD-OECM and Key Biodiversity Areas", ("block10",),
        "OpenStreetMap protected areas (ODbL)",
    ),
    KeyedSource(
        "gee", "GEE_SERVICE_ACCOUNT_JSON", "Google Earth Engine terms, non-commercial",
        "the historical imagery slider and yearly composites", ("history",), "no imagery slider",
    ),
    KeyedSource(
        "gemini", "GEMINI_API_KEY", "Google Gemini API terms",
        "building classification from imagery and the report's prose layer",
        ("block2", "block12"), "rule-based classes and template prose",
    ),
)  # fmt: skip


def status(env: Mapping[str, str]) -> list[dict[str, object]]:
    """Each source with whether its variable is set, never its value."""
    return [
        {
            "id": s.id,
            "available": bool(env.get(s.env)),
            "licence": s.licence,
            "adds": s.adds,
            "blocks": list(s.blocks),
            "keyless": s.keyless,
        }
        for s in SOURCES
    ]
