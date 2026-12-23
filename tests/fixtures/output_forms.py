"""The files a switch that is off must leave exactly as a run that never names it stores them."""

from __future__ import annotations

SAME_WHEN_OFF = (
    "block3/output.json",
    "block4/load_8760.parquet",
    "block4/output.json",
    "block5/output.json",
    *(
        f"{step}@{lens}/output.json"
        for step in ("block6", "block6_preview", "block7", "block8", "block9")
        for lens in ("investor", "planner")
    ),
)
