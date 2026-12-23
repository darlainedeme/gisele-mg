"""The census fill's wealth: block 1's fill_wealth_from_site, on by default. The households
B3's fill puts on a homestead beyond its own take the site's spread of wealth, not their homestead's
large roof; with it off no byte moves."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.api.runner import RunParams, fill_wealth_from_site
from gisele.core import wealth as cw
from gisele.core.block1.context import PARAMS as B1
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.types import FeatureSet
from tests.core.test_block3 import OFFER, _site_wealth, _village, digest

DIST = cw.ConsumptionDistribution(
    iso3="MOZ",
    p=np.array([0.0, 0.5, 1.0]),
    ppp_day=np.array([0.5, 1.35, 6.0]),
    ppp_lcu_per_usd=21.988,
    cpi_ratio=1.59,
    price_year=2026,
    fx_per_usd=63.24,
    currency="MZN",
    survey="test PIP",
)
SIZE = cw.HouseholdSize(mean=5.0, shares=(1.0,), label="Cabo Delgado", source="DHS 2022-23")


def village(filled: int) -> FeatureSet:
    """Homesteads of one building and one household; the `filled` largest hold four."""
    fs = _village()
    cols: dict[str, Any] = dict(fs.columns)
    res = np.asarray(cols["class"]) == "residential"
    area = np.asarray(cols["area_m2"]).astype(float)
    hh = np.where(res, 1, 0).astype(np.int64)
    largest = np.flatnonzero(res)[np.argsort(-area[res], kind="stable")][:filled]
    hh[largest] = 4
    cols["households"] = hh
    cols["households_fixed"] = res
    cols["homestead_buildings"] = np.where(res, 1, 0).astype(np.int64)
    cols["homestead_area_m2"] = np.where(res, area, 0.0)
    return FeatureSet(geometry=fs.geometry, columns=cols)


def run(fs: FeatureSet, on: bool) -> Any:
    inputs, _ = _site_wealth(fs)
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs,
            offer=OFFER,
            wealth=inputs,
            consumption=DIST,
            household_size=SIZE,
            fill_wealth_from_site=on,
        )
    )


def median(r: Any) -> float:
    return float(r.wealth["consumption"]["household_month_usd"][1])


def test_a_site_the_fill_leaves_alone_keeps_every_byte() -> None:
    fs = village(0)
    assert digest(run(fs, True).model_dump()) == digest(run(fs, False).model_dump())


def test_the_added_households_take_the_sites_spread_not_their_large_roofs() -> None:
    plain, filled = village(0), village(6)
    before, off, on = run(plain, False), run(filled, False), run(filled, True)
    assert median(off) > 1.02 * median(before)  # counted as rich, the fault
    assert median(on) == pytest.approx(median(before), rel=1e-9)
    assert "18 households the census fill added" in on.wealth["consumption"]["rule"]
    assert "census fill" not in off.wealth["consumption"]["rule"]


def test_the_added_households_willingness_to_pay_follows_the_sites_spread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The monthly willingness to pay rises with a household's score, so the added ones' too:
    their scores are read where the demand draws them."""
    from gisele.core.block3 import model as m

    seen: list[np.ndarray] = []
    real = m.draw_monthly_wtp

    def spy(rng: Any, shape: Any, median: float, wealth: np.ndarray, p: Any) -> np.ndarray:
        seen.append(np.array(wealth))
        return real(rng, shape, median, wealth, p)

    monkeypatch.setattr(m, "draw_monthly_wtp", spy)
    fs = village(6)
    run(fs, False)
    off = seen[-1]
    run(fs, True)
    on = seen[-1]
    moved = off != on
    assert moved.sum() > 0 and on[moved].mean() < off[moved].mean()
    # only the 18 added households can move: the homesteads' own keep their scores
    assert moved.sum() <= 18


def test_the_scores_and_the_weights() -> None:
    own = np.array([0.9, 0.1, 0.5, 0.3])
    keys = np.array([7, 3, 9, 1], dtype=np.uint64)
    got = cw.spread_scores(own, keys)
    assert sorted(got) == sorted(own)  # as many as the homesteads: their own spread exactly
    assert got[np.argsort(keys)].tolist() == [0.1, 0.3, 0.5, 0.9]
    assert cw.spread_scores(own, keys[:1]).tolist() == [0.5]
    assert cw.spread_scores(own, keys[:0]).tolist() == []
    w = cw.first_household_weights(np.array([4, 4, 1, 0]), np.array([True, False, True, True]))
    assert w.tolist() == [1.0, 4.0, 1.0, 0.0]


def test_the_switch_is_on_by_default_and_an_edit_turns_it_off() -> None:
    assert B1["fill_wealth_from_site"].value is True
    assert fill_wealth_from_site(RunParams()) is True
    off = RunParams(assumptions={"block1.fill_wealth_from_site": False})
    assert fill_wealth_from_site(off) is False
