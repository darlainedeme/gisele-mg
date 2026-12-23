"""The household source built from the library, behind `block3.household_library`.

Off, block 3 draws from `DefaultHouseholdSource`. On, block 3 draws
each household's desired level from the library: the type shares, the baskets by type and the
desired-service bridge (`bridge.desired`, `bridge.over_types`), with the same draw contract
(`HouseholdSource.draw`, block 3's own keyed draws) and the source's id, version, tag and basis in
block 3's parameters.

So the switch wires the method end to end and moves no number yet; a type table from published
aggregates changes `PLACEHOLDER_TYPES` and its tag, nothing else. A library that cannot evaluate
(unmapped mass with no declared fallback) is refused, never silently replaced by the default.

What it adds to block 3's output is aggregate only: the level shares and the source's provenance,
never a household record. No RAMP profile is run on this path: the ladder's own profiles serve the
levels, so the RAMP runtime is pinned when a library profile set is admitted.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import numpy as np

from gisele.core.block3 import bridge as br
from gisele.core.block3.library import InvalidInput
from gisele.core.block3.model import DefaultHouseholdSource, HouseholdDraw
from gisele.core.draws import Draws
from gisele.core.params import Param, param, resolve
from gisele.core.types import Tag

SWITCH = "block3.household_library"
VERSION = "library/1"
LEVELS = ("25 W", "50 W", "100 W", "200 W", "500 W")
ALL = "all households"
BASKET = "default ladder"
PLACEHOLDER_BASIS = (
    "placeholder (D): one household type, all households, with one basket whose bridge row is "
    "the default ladder's level shares for the AMDA region"
)
PARAMS: dict[str, Param] = {
    "household_library": param(
        "off",
        "switch",
        "on, block 3 draws each household's desired level from the household demand library, "
        "with placeholder household types (D) that reproduce the default ladder until admitted "
        "aggregates arrive; off, the default ladder as before",
        choices=(("off", "off"), ("on", "on")),
    ),
}


def is_on(assumptions: Mapping[str, Any] | None) -> bool:
    return str(resolve(PARAMS, assumptions, "block3")["household_library"].value) == "on"


def placeholder_bridge(region: str) -> br.Bridge:
    shares = DefaultHouseholdSource().shares(region)
    return br.Bridge(
        version=f"{VERSION}:{region}",
        tag="D",
        basis=PLACEHOLDER_BASIS,
        levels=LEVELS,
        rows={(BASKET, ALL): tuple(float(s) for s in shares)},
    )


class LibraryHouseholdSource:
    """The library as block 3's household source."""

    id = "household-library"
    version = VERSION
    tag = Tag.DEFAULT
    basis = PLACEHOLDER_BASIS
    # the placeholder type table: type shares, and each type's basket shares
    PLACEHOLDER_TYPES: ClassVar[dict[str, float]] = {ALL: 1.0}
    PLACEHOLDER_BASKETS: ClassVar[dict[str, dict[str, float]]] = {ALL: {BASKET: 1.0}}

    def desired(self, region: str = "ESA") -> br.Desired:
        b = placeholder_bridge(region)
        by_type = {t: br.desired(self.PLACEHOLDER_BASKETS[t], b, t) for t in self.PLACEHOLDER_TYPES}
        return br.over_types(self.PLACEHOLDER_TYPES, by_type)

    def shares(self, region: str = "ESA") -> tuple[float, ...]:
        d = self.desired(region)
        if d.status != br.EVALUATED or d.levels is None:
            raise InvalidInput(
                f"the household library is not evaluated for {region} "
                f"(unmapped mass {d.unmapped:g}): no draw from a short distribution"
            )
        return tuple(d.levels[lvl] for lvl in LEVELS)

    def draw(
        self,
        rng: Draws,
        draws: int,
        households: int,
        wealth: np.ndarray,
        stratum: str | None,
        tenant_share: float = 0.0,
        region: str = "ESA",
    ) -> HouseholdDraw:
        """The same draw contract and order as the default source, from the library's
        shares: block 3's keyed draws, so a household's draw stays with its building."""
        u = rng.random((draws, households))
        cuts = np.cumsum(self.shares(region))[:-1]
        desired = np.searchsorted(cuts, u, side="right")
        tenant = rng.random((draws, households)) < tenant_share
        return HouseholdDraw(desired_level=desired, tenant=tenant, head_female=None)
