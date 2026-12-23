"""Display-only dates for the country table v0 prices.

No price or computing input is changed here. Keep the precision the evidence gives; an undated price
stays unknown.
"""

from __future__ import annotations

import json
from typing import Any

# Country table v0, each country's Diesel and Utility tariff rows, with source IDs.
REGISTER_DATES = {
    "MOZ": ("2026-05-07", "[71]", "2019-03", "[69][70]"),
    "UGA": ("2026-09-22", "[47]", "2026-07-01", "[46]"),
    "KEN": ("2026-09-15", "[20]", "2023-03", "[17][18]"),
    "RWA": ("2026-06-06", "[58]", "2025-10-01", "[56][57]"),
    "TZA": ("2026-09-02", "[39]", "2016-04-01", "[38][28]"),
    "NGA": ("2026-09-14", "[7]", "2025-12-07", "[5][6]"),
}


def price_sources(iso3: str, params: dict[str, Any] | str) -> dict[str, dict[str, str | None]]:
    """Dates alongside existing prices, never dates for undated user edits."""
    parsed: dict[str, Any] = json.loads(params) if isinstance(params, str) else params
    dates = REGISTER_DATES.get(iso3)
    diesel, diesel_ref, utility, utility_ref = dates or (None, "", None, "")
    sources: dict[str, dict[str, str | None]] = {
        "diesel_usd_l": {"date": diesel, "source": f"country table v0 {diesel_ref}"},
        "petrol_usd_l": {"date": None, "source": "no dated petrol price in country table v0"},
        "fx_per_usd": {
            "date": "2026-09-22" if dates else None,
            "label": "2026-09-18 to 2026-09-22" if dates else None,
            "source": "country table v0, FX basis (exchange-rates.org; Wise for MZN)",
        },
        "utility_standard_usd_kwh": {
            "date": utility,
            "source": f"country table v0 {utility_ref}",
        },
        "utility_lifeline_usd_kwh": {
            "date": utility,
            "source": f"country table v0 {utility_ref}",
        },
        # MOZ's current table identifies FUNAE's tariff with EDM's March 2019 tariff.
        "minigrid_tariff_usd_kwh": {
            "date": "2019-03" if iso3 == "MOZ" else None,
            "source": "country table v0, minigrid_tariff_note and minigrid_tariff_year",
        },
        "tariff_cap_usd_kwh": {"date": None, "source": "country table v0"},
    }
    if iso3 == "NGA":
        sources["diesel_usd_l"]["label"] = "2026-09-12 to 2026-09-14"
    edits = parsed.get("assumptions") or {}
    for local, usd in (
        ("utility_standard_local_kwh", "utility_standard_usd_kwh"),
        ("utility_lifeline_local_kwh", "utility_lifeline_usd_kwh"),
        ("minigrid_tariff_local_kwh", "minigrid_tariff_usd_kwh"),
    ):
        if f"country.{local}" in edits:
            sources[usd] = {"date": None, "source": "user edit, no source date supplied"}
    for key in sources:
        if f"country.{key}" in edits:
            sources[key] = {"date": None, "source": "user edit, no source date supplied"}
    # The de facto cap falls back to the mini-grid tariff in block 9.
    sources["cap"] = sources[
        "tariff_cap_usd_kwh" if "country.tariff_cap_usd_kwh" in edits else "minigrid_tariff_usd_kwh"
    ]
    sources["block6.diesel_usd_l"] = (
        {"date": None, "source": "user edit, no source date supplied"}
        if "block6.diesel_usd_l" in edits
        else sources["diesel_usd_l"]
    )
    sources["block9.public_tariff_usd_kwh"] = (
        {"date": None, "source": "user edit, no source date supplied"}
        if "block9.public_tariff_usd_kwh" in edits
        else sources["utility_standard_usd_kwh"]
    )
    return sources
