"""The lone small buildings the homesteads count as homes.

The homestead rule counts an untagged 8 to 15 m2 building with nothing larger within its district's
distance as a home of its own (a round hut 4 m across is about 12.5 m2). Its class came from the
size rule before that, which calls it ancillary, so it was in the site's households while every
later step that asks for residential buildings (demand, siting, the network, its cost, the
productive hosts) passed it by. With the switch on, the default, such a home is a house, as the area
rule already makes of a small building it counts.

It is asked after the official lists, the institutional compounds and the user's edits, so a
building one of those took keeps what it was given, and only a building that still holds a
household is touched. A site with none keeps every byte: the parameter is reported only where a
building was changed.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from gisele.core.block2.household_rule import SMALL_RULE
from gisele.core.params import param, resolve

KEY = "lone_small_homes_are_houses"
RULE = "homestead:lone-small"  # the class rule such a home carries in place of its size's
CONFIDENCE = 0.6  # the size rule's own for it, and the area rule's for a small building counted

PARAMS = {
    KEY: param(
        True,
        "on/off",
        "15 Dec 2026: a lone building of 8 to 15 m2 that the homesteads count as a home is "
        "classed as a house, so it gets demand, a connection and its cost like any other home. "
        "Its size alone had it ancillary, so it was counted as a household and then left out of "
        "every later step. On by default; off, as before. Reported only where a "
        "building changes",
        sources=("docs/methods/03-community.md",),
    ),
}


def on(edits: Mapping[str, Any] | None) -> bool:
    """Whether the run classes them as houses, by its block 2 edits."""
    return bool(resolve(PARAMS, dict(edits or {}), "block2")[KEY].value)


def homes(
    role: np.ndarray, klass: np.ndarray, class_rule: np.ndarray, households: np.ndarray
) -> np.ndarray:
    """The buildings that head a homestead and hold its household while their size alone has
    them ancillary."""
    return np.asarray(
        (role == "head")
        & (klass == "ancillary")
        & (class_rule == SMALL_RULE)
        & (np.asarray(households) > 0),
        dtype=bool,
    )
