"""The whole range's full-year sizings run at once, but one after another above block 0's warning on
a site's buildings, 8,000: at once, a 5 km circle of 8,569 buildings peaked at 82 % of the run
worker's memory."""

from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import affordability as aff
from gisele.core.block0.site import PARAMS as SITE_PARAMS


def _state(card: Any = None, block2: Any = None) -> Any:
    """A run's state as the range step reads it: the site card's count, then block 2's."""
    results = {} if block2 is None else {"block2": SimpleNamespace(output=block2)}
    return SimpleNamespace(
        card=SimpleNamespace(buildings=SimpleNamespace(value=card)), results=results
    )


def _block2(n: int) -> dict[str, Any]:
    return {"summary": {"buildings": {"value": n, "unit": "buildings", "tag": "proxy"}}}


def test_the_threshold_is_the_guards_warning() -> None:
    assert SITE_PARAMS["buildings_warn"].value == 8000


def test_up_to_the_warning_the_sizings_run_at_once() -> None:
    assert aff.sizes_at_once(_state(1928))
    assert aff.sizes_at_once(_state(8000))


def test_above_it_they_run_one_after_another() -> None:
    assert not aff.sizes_at_once(_state(8001))
    assert not aff.sizes_at_once(_state(8569))


def test_a_card_without_its_count_reads_block_2s() -> None:
    assert not aff.sizes_at_once(_state(None, _block2(9000)))
    assert aff.sizes_at_once(_state(None, _block2(300)))
    assert aff.site_buildings(_state(None, _block2(8569))) == 8569


def test_an_unknown_count_sizes_them_at_once_as_before() -> None:
    assert aff.site_buildings(_state(None)) is None
    assert aff.sizes_at_once(_state(None))


def test_the_switch_still_turns_them_all_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aff, "SIZE_AT_ONCE", False)
    assert not aff.sizes_at_once(_state(300))
