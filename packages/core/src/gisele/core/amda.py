"""AMDA 2024's regions, shared by the blocks that calibrate on its figures (blocks 3 and 4).

AMDA and Odyssey (2024), Benchmarking Africa's Minigrids Report 2024, reports
consumption, ARPU and tariffs for two regions: Western and Central Africa (the
ECOWAS and ECCAS members) and Eastern and Southern Africa (the rest). A site's
region follows its country.
"""

from __future__ import annotations

from typing import Any

AMDA_2024 = (
    "AMDA and Odyssey (2024), Benchmarking Africa's Minigrids Report 2024, https://www.africamda"
    ".org/wp-content/uploads/2025/04/Benchmarking-Africas-Minigrids-Report-2024-Online-version"
    ".pdf"
)
WCA = frozenset(
    {
        "BEN", "BFA", "CPV", "CIV", "GMB", "GHA", "GIN", "GNB", "LBR", "MLI", "MRT", "NER",
        "NGA", "SEN", "SLE", "TGO", "CMR", "CAF", "TCD", "COG", "COD", "GNQ", "GAB", "STP",
    }
)  # fmt: skip


def amda_region(iso3: str | None) -> str:
    """ESA (Eastern and Southern Africa) or WCA (Western and Central Africa)."""
    return "WCA" if (iso3 or "").upper() in WCA else "ESA"


def by_region(value: Any, region: str) -> float:
    """A regional parameter's value for the region; a plain number (a user's edit)
    applies everywhere."""
    if isinstance(value, dict):
        return float(value[region] if region in value else value.get("ESA", 0.0))
    return float(value)
