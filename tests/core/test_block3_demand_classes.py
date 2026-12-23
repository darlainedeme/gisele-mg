"""The demand broken down by customer class.

Each bundle carries the P50 day of years 1 and 5 by customer class (`daily_by_class_kw`): the
households at each service level, each kind of public building and electric cooking while it
is on. The classes are the same draw, energies and shapes as the P50 day block 3 already
reported, so they add up to it hour by hour. Households' load is built from service-level
shapes, not appliances, so there is no split by end use.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block3 import model as m
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.pins import Pin
from tests.core.test_block3 import OFFER, _run, _village
from tests.core.test_block3_cooking import ON as COOKING
from tests.core.test_block3_cooking import _run as _run_cooking

DRAWS = 40


def _adds_up(bundle: Any) -> None:
    """Every year's classes add up to the P50 day block 3 reports, hour by hour."""
    for year in ("year1", "year5"):
        classes = bundle.daily_by_class_kw[year]
        total = np.sum([np.asarray(v) for v in classes.values()], axis=0)
        assert len(total) == 24
        np.testing.assert_allclose(total, bundle.daily_profile_kw[f"{year}_p50"], atol=2e-5)


@pytest.fixture(scope="module")
def default() -> Any:
    return _run(OFFER, draws=DRAWS, bundles=("low", "central", "high"))


def test_the_classes_add_up_to_the_p50_day_in_every_bundle(default: Any) -> None:
    assert default.code_version == m.OUTPUT_CODE_VERSION == "block3/42"
    for bundle in default.bundles.values():
        _adds_up(bundle)


def test_one_class_per_service_level_and_per_kind_of_public_building(default: Any) -> None:
    b = default.bundles["central"]
    classes = b.daily_by_class_kw["year1"]
    levels = [f"households, {float(r.power_w):g} W" for r in OFFER.blocks]
    # the village's three public buildings: a school, a health centre and a place of worship
    assert list(classes) == [*levels, "public, health", "public, religious", "public, school"]
    # every class is a load, and the households' classes carry the evening peak
    assert all(v >= 0 for day in classes.values() for v in day)
    households = np.sum([classes[k] for k in levels], axis=0)
    assert int(np.argmax(households)) in range(17, 23)
    # the public buildings are the same every year, as block 3's public load is
    for k in ("public, health", "public, religious", "public, school"):
        assert classes[k] == b.daily_by_class_kw["year5"][k]
        assert sum(classes[k]) > 0
    # no class for cooking while it is off, and none for an end use
    assert "electric cooking" not in classes


def test_pinned_facilities_join_their_kind() -> None:
    fs = _village(n=80, public=0)
    pins = (Pin(kind="health", source="test"), Pin(kind="school", count=3, source="test"))
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, draws=DRAWS, pins=pins)
    )
    b = r.bundles["central"]
    _adds_up(b)
    day = b.daily_by_class_kw["year1"]
    assert {"public, health", "public, school"} <= set(day)
    # three schools on the school shape use three times one school's energy
    assert sum(day["public, school"]) > sum(day["public, health"]) > 0


def test_electric_cooking_is_its_own_class_while_it_is_on() -> None:
    r = _run_cooking(COOKING)
    for bundle in r.bundles.values():
        _adds_up(bundle)
        for year in ("year1", "year5"):
            assert sum(bundle.daily_by_class_kw[year]["electric cooking"]) > 0


def test_with_everyone_connecting_the_classes_add_up_to_the_forced_day() -> None:
    r = _run(OFFER, draws=DRAWS, assumptions={f"block3.{m.EVERYONE_KEY}": 1}).bundles["central"]
    assert r.everyone_connects["from_year"] == 1
    _adds_up(r)
    off = _run(OFFER, draws=DRAWS).bundles["central"]
    households = [k for k in r.daily_by_class_kw["year5"] if k.startswith("households")]
    forced = sum(sum(r.daily_by_class_kw["year5"][k]) for k in households)
    model = sum(sum(off.daily_by_class_kw["year5"][k]) for k in households)
    assert forced > model
