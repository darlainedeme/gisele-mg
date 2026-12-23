"""`library/block3_who_connects.py` reproduces block 3's connection draws from their keys
and reads the connection rate and the use per connection by fifth of homes. Today block 3
draws every household's connection WTP from the same curve and its appliance set without
the wealth score, so both come out flat across footprints, and this test holds that flat
table. When the wealth score reaches the connection draw or the appliance set, this is the test that
must change.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _library() -> ModuleType:
    name = "block3_who_connects"
    spec = importlib.util.spec_from_file_location(name, ROOT / "library" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # its dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


w = _library()


@pytest.fixture(scope="module")
def village() -> tuple[Any, Any]:
    h = w.load()  # the invented village's recorded study
    return h, w.connection_draws(h)


def test_the_draws_are_the_stored_ones(village: tuple[Any, Any]) -> None:
    h, d = village
    assert h.run_id == "r_20260101000000_0000e8a0"
    assert (len(h.ids), int(h.households.sum())) == (263, 408)
    # every home's stored probability, which is kept to four decimals, from the keyed draws
    assert w.reproduced_gap(h, d) <= 5e-5 + 1e-12


def test_rate_and_use_are_flat_across_footprints(village: tuple[Any, Any]) -> None:
    h, _ = village
    own = w.fifths(h, h.area)
    print("\n" + w.table(own, "own footprint"))
    assert [f.homes for f in own] == [53, 52, 53, 52, 53]
    assert [f.rate for f in own] == pytest.approx(
        [0.5534, 0.5556, 0.5602, 0.5565, 0.5575], abs=5e-5
    )
    assert [f.kwh_per_connection for f in own] == pytest.approx(
        [7.564, 7.629, 7.732, 7.703, 7.829], abs=5e-4
    )
    # flat: the largest home connects and uses as the smallest does
    assert max(f.rate for f in own) - min(f.rate for f in own) < 0.01
    uses = [f.kwh_per_connection for f in own]
    assert max(uses) - min(uses) < 0.3


def test_every_household_out_fails_the_upfront_test(village: tuple[Any, Any]) -> None:
    h, d = village
    # the wiring and the fee together, USD 145; the monthly draw's floor clears the cheapest
    # level's bill, so only the upfront test keeps a household out
    assert d.price == 145.0
    assert w.monthly_cannot_bind(h)
    r = w.reasons(h, d)
    assert r.monthly == 0.0
    assert r.out == pytest.approx(180.96)
    assert r.above_plateau == pytest.approx(81.26)  # connect at no price
    assert r.under_price == pytest.approx(99.70)  # value a connection below USD 145
    assert r.above_plateau + r.under_price == pytest.approx(r.out)
