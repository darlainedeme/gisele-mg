"""Tests of household library source."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block3 import bridge as br
from gisele.core.block3 import library as lib
from gisele.core.block3 import library_source as ls
from gisele.core.block3.model import DefaultHouseholdSource


@pytest.mark.parametrize("region", ["ESA", "WCA"])
def test_the_placeholder_types_reproduce_the_default_ladder(region: str) -> None:
    """Until admitted aggregates arrive, the library's one placeholder type and basket give
    the default ladder's shares through the bridge, so the switch moves no number yet."""
    src = ls.LibraryHouseholdSource()
    assert src.shares(region) == pytest.approx(DefaultHouseholdSource().shares(region))
    d = src.desired(region)
    assert d.status == br.EVALUATED and d.tag == "D"
    assert d.bridge_version == f"{ls.VERSION}:{region}" and ls.PLACEHOLDER_BASIS in d.basis


def test_the_draw_contract_and_order_are_the_default_sources() -> None:
    """Same draws from the same generator: the library changes the shares' source, not how
    a household is drawn."""
    a = ls.LibraryHouseholdSource().draw(np.random.default_rng(3), 4, 50, np.zeros(50), None, 0.2)
    b = DefaultHouseholdSource().draw(np.random.default_rng(3), 4, 50, np.zeros(50), None, 0.2)
    assert np.array_equal(a.desired_level, b.desired_level)
    assert np.array_equal(a.tenant, b.tenant) and a.head_female is None


def test_a_library_that_cannot_evaluate_is_refused_not_replaced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unmapped mass with no declared fallback: the draw is refused, never silently the
    default's."""
    monkeypatch.setattr(
        ls.LibraryHouseholdSource, "PLACEHOLDER_BASKETS", {ls.ALL: {ls.BASKET: 0.8}}
    )
    with pytest.raises(lib.InvalidInput, match="not evaluated"):
        ls.LibraryHouseholdSource().shares("ESA")


def test_the_switch_is_off_by_default() -> None:
    assert not ls.is_on(None) and not ls.is_on({})
    assert ls.is_on({ls.SWITCH: "on"})
    assert ls.PARAMS["household_library"].value == "off"
