"""Build the sixteen productive-use types table.

    uv run python library/productive_use_types.py

Writes `packages/data/src/gisele/data/tables/productive_use_types_v0.csv`, which
`gisele catalogue publish-tables` puts in the public bucket as a versioned
artefact. Every row is a placeholder tagged default until its sources
are compiled (RAMP productive-use archetypes, Efficiency for Access appliance
data, Energy4Impact load studies); the column `source_to_check` names them per
row, so no row is empty and none pretends to be sourced.

The hourly shape is built from the operating window: a flat share of the daily
energy for refrigeration or other always-on appliances (`base_share`), the rest
spread over the operating hours with an optional peak window weighted double.
Shares sum to one, so a type's hourly load is `daily_kwh * shape`.
"""

from __future__ import annotations

import csv
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "packages/data/src/gisele/data/tables"

E4A = "Efficiency for Access appliance data"
RAMP = "RAMP productive-use archetypes"
E4I = "Energy4Impact productive-use load studies"

# id, name, appliances, rated kW, daily kWh, start, end, base share, peak window,
# three-phase, sector, small type (lever 2), genset multiplier, crop-seasonal, sources
TYPES: list[tuple] = [
    (
        "retail_shop",
        "Retail shop",
        "chest freezer 150 W, 4 lamps 10 W, phone charging, radio",
        0.35,
        2.2,
        7,
        21,
        0.35,
        (18, 21),
        False,
        "trade",
        True,
        0.8,
        False,
        f"{E4A}; {RAMP}",
    ),
    (
        "bar_restaurant",
        "Bar or restaurant",
        "two fridges, lamps, TV, music system",
        0.9,
        4.5,
        10,
        23,
        0.3,
        (18, 23),
        False,
        "services",
        False,
        1.6,
        False,
        f"{E4A}; {RAMP}",
    ),
    (
        "phone_charging",
        "Phone charging and digital services",
        "20-port charging station, laptop, printer, router",
        0.4,
        1.5,
        7,
        20,
        0.0,
        None,
        False,
        "services",
        True,
        0.2,
        False,
        f"{E4A}; {E4I}",
    ),
    (
        "tailoring",
        "Tailoring",
        "two electric sewing machines 100 W, iron 1 kW, lamps",
        1.2,
        1.6,
        8,
        18,
        0.0,
        None,
        False,
        "manufacturing",
        True,
        0.4,
        False,
        f"{E4A}; {RAMP}",
    ),
    (
        "hair_salon",
        "Hair salon or barber",
        "clippers, hair dryer 1.2 kW, lamps, radio",
        1.4,
        1.8,
        8,
        19,
        0.0,
        (15, 19),
        False,
        "services",
        True,
        0.8,
        False,
        f"{E4A}; {RAMP}",
    ),
    (
        "carpentry",
        "Carpentry workshop",
        "planer 2.2 kW, table saw 1.5 kW, drill, grinder",
        3.7,
        6.0,
        8,
        17,
        0.0,
        None,
        False,
        "manufacturing",
        False,
        2.4,
        False,
        f"{E4I}; {RAMP}",
    ),
    (
        "welding",
        "Welding and metalwork",
        "arc welder 5 kW, angle grinder 1 kW, drill",
        6.0,
        6.5,
        8,
        17,
        0.0,
        None,
        True,
        "manufacturing",
        False,
        3.0,
        False,
        f"{E4I}; {RAMP}",
    ),
    (
        "milling",
        "Grain mill (maize, cassava, rice)",
        "hammer mill 11 kW",
        11.0,
        22.0,
        7,
        17,
        0.0,
        (7, 11),
        True,
        "agro-processing",
        False,
        4.0,
        True,
        f"{E4I}; {E4A}",
    ),
    (
        "oil_pressing",
        "Oil pressing",
        "screw expeller 5.5 kW",
        5.5,
        22.0,
        8,
        17,
        0.0,
        None,
        True,
        "agro-processing",
        False,
        4.0,
        True,
        f"{E4I}; {E4A}",
    ),
    (
        "drying_threshing",
        "Drying and threshing",
        "thresher 3 kW, dryer fans 0.5 kW",
        3.5,
        10.0,
        8,
        17,
        0.0,
        None,
        False,
        "agro-processing",
        False,
        2.0,
        True,
        f"{E4I}",
    ),
    (
        "cold_storage",
        "Cold storage and ice",
        "cold room compressor 3 kW, ice maker",
        3.5,
        30.0,
        0,
        24,
        0.6,
        (10, 17),
        False,
        "services",
        False,
        4.0,
        False,
        f"{E4A}; {E4I}",
    ),
    (
        "milk_chilling",
        "Milk chilling",
        "bulk milk cooler 2.5 kW",
        2.5,
        14.0,
        0,
        24,
        0.5,
        (6, 9),
        False,
        "agro-processing",
        False,
        4.0,
        False,
        f"{E4A}; {E4I}",
    ),
    (
        "irrigation_pumping",
        "Irrigation pumping",
        "surface pump 2.2 kW",
        2.2,
        11.0,
        8,
        16,
        0.0,
        None,
        False,
        "agriculture",
        False,
        3.0,
        True,
        f"{E4A}; {E4I}",
    ),
    (
        "water_pumping",
        "Water pumping for sale",
        "borehole pump 1.5 kW",
        1.5,
        7.5,
        7,
        17,
        0.0,
        None,
        False,
        "services",
        False,
        3.0,
        False,
        f"{E4A}",
    ),
    (
        "guest_house",
        "Guest house",
        "lamps, fans, TV, fridge, water heater",
        2.0,
        6.0,
        17,
        23,
        0.25,
        (19, 22),
        False,
        "services",
        False,
        2.4,
        False,
        f"{RAMP}; {E4A}",
    ),
    (
        "small_manufacturing",
        "Small manufacturing (bakery, soap, bricks)",
        "electric oven 6 kW, dough mixer 1.5 kW",
        7.5,
        18.0,
        4,
        14,
        0.0,
        (4, 8),
        True,
        "manufacturing",
        False,
        3.0,
        False,
        f"{E4I}; {RAMP}",
    ),
]


def shape(start: int, end: int, base: float, peak: tuple[int, int] | None) -> list[float]:
    hours = [(h - start) % 24 < (end - start) % 24 or end - start == 24 for h in range(24)]
    weights = [0.0] * 24
    for h in range(24):
        if hours[h]:
            weights[h] = 2.0 if peak and (h - peak[0]) % 24 < (peak[1] - peak[0]) % 24 else 1.0
    total = sum(weights)
    out = [base / 24.0 + (1.0 - base) * w / total for w in weights]
    s = sum(out)
    return [round(v / s, 6) for v in out]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "productive_use_types_v0.csv"
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "type_id",
                "name",
                "appliances",
                "rated_kw",
                "daily_kwh",
                "start_hour",
                "end_hour",
                "three_phase",
                "sector",
                "small_type",
                "genset_multiplier",
                "crop_seasonal",
                "shape_24h",
                "status",
                "source_to_check",
            ]
        )
        for t in TYPES:
            (
                tid,
                name,
                app,
                kw,
                kwh,
                start,
                end,
                base,
                peak,
                three,
                sector,
                small,
                gen,
                seasonal,
                src,
            ) = t
            w.writerow(
                [
                    tid,
                    name,
                    app,
                    kw,
                    kwh,
                    start,
                    end,
                    str(three).lower(),
                    sector,
                    str(small).lower(),
                    gen,
                    str(seasonal).lower(),
                    ";".join(f"{v:.6f}" for v in shape(start, end, base, peak)),
                    "placeholder",
                    src,
                ]
            )
    print(f"wrote {path} ({len(TYPES)} types)")


if __name__ == "__main__":
    main()
