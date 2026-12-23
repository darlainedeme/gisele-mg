"""What productive use v2 calls fishable water, the shore and a landing, in one place, so the site's
features and the national ranking of fishing settlements read the same definitions (rank settlements
by the fishing archetype's strength).

Pure functions on arrays; the callers read the extracts.
"""

from __future__ import annotations

import numpy as np

FISHABLE_MIN_KM2 = 1.0  # ASSUMPTION: a lake or river polygon of 1 km2 or more is fishable
WC_WATER_MIN_HA = 100.0  # ASSUMPTION: WorldCover permanent water of 100 ha or more counts too
SHORE_M = 300.0  # a building within 300 m of fishable water lives on the shore, ASSUMPTION
LANDING_TAG_M = 1000.0  # a landing tag counts within 1 km of the polygon, ASSUMPTION
SEA_CLASSES = ("ocean", "sea", "bay", "lagoon", "strait")
BIG_WATER_SUBTYPES = ("lake", "reservoir", "river", "water")
LANDING_INFRA_CLASSES = (
    "pier",
    "quay",
    "slipway",
    "marina",
    "harbour",
    "breakwater",
    "ferry_terminal",
)
FISHY_WORDS = ("fish", "seafood", "marina", "boat")


def fishable_mask(
    subtype: np.ndarray,
    cls: np.ndarray,
    area_km2: np.ndarray,
    intermittent: np.ndarray,
    polygonal: np.ndarray,
) -> np.ndarray:
    """The sea (by subtype or class), or a permanent lake, reservoir or river polygon of
    FISHABLE_MIN_KM2 or more."""
    sea = (subtype == "ocean") | np.isin(cls, SEA_CLASSES)
    big = (
        polygonal
        & (area_km2 >= FISHABLE_MIN_KM2)
        & np.isin(subtype, BIG_WATER_SUBTYPES)
        & ~intermittent
    )
    return np.asarray(sea | big, dtype=bool)


def fishy_place(text: np.ndarray) -> np.ndarray:
    """Overture places whose categories (basic and full, lower case) read as a fish
    market, a seafood seller, a marina or a boat business."""
    return np.array([any(w in t for w in FISHY_WORDS) for t in text], dtype=bool)


def vessels(households: float, persons_per_household: float, people_per_vessel: float) -> float:
    """The fishing boats a settlement supports: its people over the people a boat supports in
    a landing community (Medard et al., Ihale, Lake Victoria: about 120 boats for 5,000
    people)."""
    if people_per_vessel <= 0:
        return 0.0
    return max(households, 0.0) * persons_per_household / people_per_vessel
