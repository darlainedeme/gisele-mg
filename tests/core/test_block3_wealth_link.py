"""Today a household's connection WTP quantile is drawn on its own, so a rich and a poor household
are equally likely to clear the price. The draw's set of quantiles does not change, so the number of
households clearing the connection price does not either: rho changes who connects, not how many.
01's central value is 0.30, a labelled assumption until owner item the replication download; the
Phase 3 rule builds it off (rho 0, today's draw, bit for bit), and 01 asks that rho 0 always shows
beside the rho in use.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.special import ndtri

from gisele.core.block3 import model as m
from gisele.core.block3.demand import DemandInputs, DemandResult, run_demand
from gisele.core.canonical import digest, normalise
from gisele.core.types import FeatureSet, Tag
from tests.core.test_block3 import OFFER, _archetypes, _village

LINKED: dict[str, object] = {"block3.wealth_link_rho": 0.3}


def _run(fs: FeatureSet, assumptions: dict[str, object] | None = None) -> DemandResult:
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs,
            offer=OFFER,
            draws=50,
            archetypes=_archetypes(),
            assumptions=assumptions,
        )
    )


@pytest.fixture(scope="module")
def village() -> FeatureSet:
    return _village(n=300)


@pytest.fixture(scope="module")
def pair(village: FeatureSet) -> tuple[DemandResult, DemandResult]:
    return _run(village), _run(village, LINKED)


def test_the_parameter_ships_at_rho_0() -> None:
    p = m.PARAMS["wealth_link_rho"]
    assert p.value == 0.0
    assert "0.3" in p.basis


def test_rho_0_is_the_draw_as_it_is() -> None:
    rng = np.random.default_rng(0)
    u, e = rng.random((4, 50)), rng.standard_normal((4, 50))
    wealth = rng.random(50)
    out = m.wealth_linked_quantiles(u, wealth, 0.0, e)
    assert np.array_equal(out, u)


def test_each_draw_keeps_its_quantiles() -> None:
    """A reorder within each draw, among that draw's households: the same values, so the
    same count clears any price; a slot with no household that draw keeps its value."""
    rng = np.random.default_rng(1)
    u, e = rng.random((6, 80)), rng.standard_normal((6, 80))
    wealth = rng.random(80)
    active = rng.random((6, 80)) < 0.8
    out = m.wealth_linked_quantiles(u, wealth, 0.3, e, active)
    for d in range(6):
        assert np.array_equal(np.sort(out[d, active[d]]), np.sort(u[d, active[d]])), d
        assert np.array_equal(out[d, ~active[d]], u[d, ~active[d]]), d
    assert not np.array_equal(out, u)
    # the same inputs, the same answer
    assert np.array_equal(out, m.wealth_linked_quantiles(u, wealth, 0.3, e, active))


def test_the_order_is_rho_z_plus_noise() -> None:
    """The household with the highest score takes the draw's smallest quantile (the highest
    WTP, the curve falls with u), and so on down; z is the normal score of the wealth rank,
    ndtri((rank + 0.5) / n), ties in the order given."""
    rng = np.random.default_rng(2)
    n = 40
    u, e = rng.random((3, n)), rng.standard_normal((3, n))
    wealth = rng.random(n)
    rho = 0.3
    out = m.wealth_linked_quantiles(u, wealth, rho, e)
    rank = np.empty(n)
    rank[np.argsort(wealth, kind="stable")] = np.arange(n)
    z = ndtri((rank + 0.5) / n)
    for d in range(3):
        score = rho * z + np.sqrt(1 - rho**2) * e[d]
        want = np.empty(n)
        want[np.argsort(-score, kind="stable")] = np.sort(u[d])
        assert np.array_equal(out[d], want), d
    # rho 1: wealth alone sets the order, the richest the smallest quantile
    one = m.wealth_linked_quantiles(u, wealth, 1.0, e)
    for d in range(3):
        assert np.array_equal(np.argsort(one[d]), np.argsort(-wealth, kind="stable")), d


def test_01s_synthetic_check() -> None:
    """01's check: 10,000 households at a price 55.78% clear. rho 0.30 moves the poorest
    fifth from about 55% to about 39% and the richest to about 71% (01's one draw: 55.3 to
    38.8% and 55.5 to 70.9%); 5,578 clear either way. Here the mean of 20 draws."""
    rng = np.random.default_rng(3)
    n, draws, t = 10_000, 20, 0.5578
    wealth = rng.random(n)
    u, e = rng.random((draws, n)), rng.standard_normal((draws, n))
    fifth = np.argsort(np.argsort(wealth)) * 5 // n
    before = u < t
    after = m.wealth_linked_quantiles(u, wealth, 0.3, e) < t
    assert np.array_equal(before.sum(axis=1), after.sum(axis=1))  # how many: unchanged
    share = [float(after[:, fifth == f].mean()) for f in range(5)]
    assert 0.36 <= share[0] <= 0.41 and 0.69 <= share[4] <= 0.75, share
    assert share == sorted(share)  # richer fifths clear more often
    for f in range(5):
        assert float(before[:, fifth == f].mean()) == pytest.approx(t, abs=0.02), f


def test_rho_outside_0_to_1_is_refused(village: FeatureSet) -> None:
    for rho in (-0.1, 1.5):
        with pytest.raises(ValueError, match="wealth_link_rho"):
            _run(village, {"block3.wealth_link_rho": rho})


def test_off_is_block_3_as_it_is_bit_for_bit(village: FeatureSet) -> None:
    today = _run(village)
    named = _run(village, {"block3.wealth_link_rho": 0.0})
    assert digest(normalise(named.bundles)) == digest(normalise(today.bundles))
    assert named.load_shapes == today.load_shapes
    assert today.parameters["wealth_link_rho"].value == 0.0
    assert today.parameters["wealth_link_rho"].tag == Tag.DEFAULT
    assert named.parameters["wealth_link_rho"].tag == Tag.USER


def test_who_connects_by_wealth_fifth_with_rho_0_beside_it(
    pair: tuple[DemandResult, DemandResult],
) -> None:
    """Block 3 reports, for the central bundle at the offer, the share of each wealth fifth's
    households that connect (the mean over the draws), at the rho in use and at rho 0 from the
    same draws. At rho 0 the two columns are the same; at 0.30 the rho 0 column is today's."""
    today, linked = pair
    w0, w = today.who_connects, linked.who_connects
    assert w0 is not None and w is not None
    assert w0.rho == 0.0 and w.rho == 0.3
    assert len(w0.fifths) == len(w0.share_connected) == len(w0.share_connected_rho_0) == 5
    assert w0.fifths[0] == "poorest fifth" and w0.fifths[-1] == "richest fifth"
    assert w0.share_connected == w0.share_connected_rho_0
    assert w.share_connected_rho_0 == w0.share_connected  # the paired comparison
    assert w.share_connected[4] > w.share_connected[0]
    assert w.share_connected[4] > w0.share_connected[4]
    assert w.share_connected[0] < w0.share_connected[0]
    assert all(0.0 <= s <= 1.0 for s in (*w.share_connected, *w.share_connected_rho_0))


def test_the_parameter_reaches_the_output(pair: tuple[DemandResult, DemandResult]) -> None:
    _today, linked = pair
    assert linked.parameters["wealth_link_rho"].value == 0.3
    assert linked.parameters["wealth_link_rho"].tag == Tag.USER
