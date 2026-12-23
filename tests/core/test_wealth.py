"""Wealth per building from the relative wealth index, consumption from PIP's distribution, the
affordable tariff at 5% of a household's consumption, and the population's range from the DHS's
households by size."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from gisele.core import wealth as cw

PLACE = (33.11363, -23.35692)


def test_a_point_lies_in_its_tile_and_fairview_in_the_index_cell_it_reads() -> None:
    x, y = cw.tile_xy(np.array([PLACE[0]]), np.array([PLACE[1]]))
    assert (int(x[0]), int(y[0])) == (9699, 9285)
    w, s, e, n = cw.tile_bounds(int(x[0]), int(y[0]))
    assert w <= PLACE[0] < e and s <= PLACE[1] < n
    # the index's rows are the tiles' centres: HDX's Mozambique row for this tile
    cx, cy = (w + e) / 2, (s + n) / 2
    xx, yy = cw.tile_xy(np.array([cx]), np.array([cy]))
    assert (int(xx[0]), int(yy[0])) == (9699, 9285)


def test_a_buildings_rank_in_its_cell_does_not_depend_on_the_polygon() -> None:
    rng = np.random.default_rng(1)
    cell = np.sort(rng.lognormal(3.5, 0.6, 300))
    inside_a, inside_b = cell[:120], cell[80:]
    common = cell[80:120]
    qa = cw.mid_ranks(cell, inside_a)[80:]
    qb = cw.mid_ranks(cell, inside_b)[:40]
    assert np.array_equal(qa, qb)
    assert np.allclose(cw.mid_ranks(cell, common), (np.arange(80, 120) + 0.5) / 300)
    # a building the run made residential takes its place and moves no other
    newcomer = np.array([float(np.median(cell))])
    assert 0.49 < float(cw.mid_ranks(cell, newcomer)[0]) < 0.51
    assert np.array_equal(cw.mid_ranks(cell, cell), (np.arange(300) + 0.5) / 300)


def _country(n_cells: int = 400, seed: int = 2) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    rwi = rng.normal(-0.4, 0.3, n_cells)
    persons = rng.lognormal(6.0, 1.2, n_cells)
    rural = persons * (rwi < -0.2)
    return rwi, persons, rural


def test_the_national_percentile_is_uniform_over_the_countrys_people() -> None:
    rwi, persons, rural = _country()
    p_cell, _ = cw.weighted_mid_percentile(rwi, persons)
    m, w_all, w_rural = cw.national_histogram(p_cell, persons, rural)
    nat = cw.NationalWealth(m, w_all, w_rural, float(persons.sum()), float(rural.sum()), len(rwi))
    rng = np.random.default_rng(3)
    # people drawn in proportion to the cells' persons, each at a random rank in its cell
    cells = rng.choice(len(rwi), size=20_000, p=persons / persons.sum())
    q = rng.uniform(0, 1, len(cells))
    sc = cw.scores(p_cell[cells], q, nat, 0.5)
    assert stats.kstest(sc.national, "uniform").statistic < 0.02
    # among rural people the rural percentile is uniform too
    is_rural = rural[cells] > 0
    assert stats.kstest(sc.rural[is_rural], "uniform").statistic < 0.03


def test_the_between_share_weighs_the_cell_against_the_footprint() -> None:
    rwi, persons, rural = _country()
    p_cell, _ = cw.weighted_mid_percentile(rwi, persons)
    m, w_all, w_rural = cw.national_histogram(p_cell, persons, rural)
    nat = cw.NationalWealth(m, w_all, w_rural, float(persons.sum()), float(rural.sum()), len(rwi))
    same_cell = np.full(5, 0.3)
    ranks = np.array([0.1, 0.3, 0.5, 0.7, 0.9])
    all_cell = cw.scores(same_cell, ranks, nat, 1.0).national
    assert np.ptp(all_cell) < 1e-6  # all between cells: the footprint moves nothing
    none_cell = cw.scores(same_cell, ranks, nat, 0.0).national
    assert np.allclose(none_cell, ranks, atol=0.02)  # none between: the rank is the percentile
    half = cw.scores(same_cell, ranks, nat, 0.5).national
    assert np.all(np.diff(half) > 0)


def _pip() -> cw.ConsumptionDistribution:
    p = np.array([0.02, 0.25, 0.5, 0.75, 0.995])
    ppp = np.array([0.2561, 0.8381, 1.3501, 2.2596, 21.1337])
    return cw.ConsumptionDistribution(
        iso3="MOZ",
        p=p,
        ppp_day=ppp,
        ppp_lcu_per_usd=21.988,
        cpi_ratio=257.68323359846 / 170.704777480577,
        price_year=2025,
        fx_per_usd=63.82,
        currency="MZN",
        survey="IOF 2022.08",
    )


def test_consumption_reads_pips_distribution_and_carries_it_to_local_prices() -> None:
    dist = _pip()
    assert float(dist.per_person_day(np.array([0.5]))[0]) == pytest.approx(1.3501)
    # below PIP's reliable range the lowest percentile it answers stands
    assert float(dist.per_person_day(np.array([0.001]))[0]) == pytest.approx(0.2561)
    month = float(dist.household_month_lcu(np.array([0.5]), 4.0)[0])
    expected = 1.3501 * 21.988 * (257.68323359846 / 170.704777480577) * 4.0 * 365.25 / 12
    assert month == pytest.approx(expected)
    assert float(dist.household_month_usd(np.array([0.5]), 4.0)[0]) == pytest.approx(
        expected / 63.82
    )


def test_the_affordable_tariff_is_the_package_at_five_percent_of_consumption() -> None:
    t = cw.affordable_tariff_at(85.07, 0.05, 365.0)
    assert t == pytest.approx(0.05 * 85.07 / (365.0 / 12.0))
    assert round(t, 4) == 0.1398
    assert cw.affordable_tariff_at(10.0, 0.05, 365.0, fixed_usd_month=1.0) == 0.0


def test_household_sizes_close_on_the_surveys_mean() -> None:
    # the DHS 2022-23's Inhambane: 19, 13, 14, 14.3, 16.3, 9.4, 5.5, 3.8 and 4.8% of
    # households with 1 to 9+ members, mean 4.0
    shares = np.array([19, 13, 14, 14.3, 16.3, 9.4, 5.5, 3.8, 4.8]) / 100.1
    hs = cw.HouseholdSize(mean=4.0, shares=tuple(shares), label="Inhambane", source="DHS")
    sizes = hs.sizes()
    assert float(np.dot(sizes, shares)) == pytest.approx(4.0)
    assert sizes[-1] > 9
    # every household of four: the range collapses on households x 4
    four = cw.HouseholdSize(
        mean=4.0, shares=(0, 0, 0, 1, 0, 0, 0, 0, 0), label="four", source="test"
    )
    u = np.random.default_rng(4).uniform(size=(50, 30))
    pr = cw.population_range(np.array([10, 20]), u, four)
    assert (pr.p10, pr.p50, pr.p90) == (120.0, 120.0, 120.0)
    pr = cw.population_range(
        np.array([100, 200]), np.random.default_rng(5).uniform(size=(200, 300)), hs
    )
    assert pr.p10 < pr.p50 < pr.p90
    assert pr.p50 == pytest.approx(300 * 4.0, rel=0.05)


def test_the_sites_households_quantiles_weigh_buildings_by_their_households() -> None:
    values = np.array([1.0, 2.0, 3.0])
    assert cw.weighted_quantiles(values, np.array([1.0, 1.0, 1.0]), (0.5,)) == [2.0]
    # a building of many households pulls the median its way
    assert cw.weighted_quantiles(values, np.array([1.0, 1.0, 10.0]), (0.5,))[0] > 2.5


def test_a_homesteads_household_takes_its_homesteads_rank_in_the_cell() -> None:
    """Where households come from homesteads, a homestead's household is ranked on the homestead's
    roofed area among its cell's homesteads, in place of its footprint."""
    rwi, persons, rural = _country()
    p_cell, place = cw.weighted_mid_percentile(rwi, persons)
    m, w_all, w_rural = cw.national_histogram(p_cell, persons, rural)
    nat = cw.NationalWealth(m, w_all, w_rural, float(persons.sum()), float(rural.sum()), len(rwi))
    inp = cw.SiteWealthInputs(
        ids=np.array(["a", "b", "c"]),
        rwi=np.full(3, -0.4),
        err=np.full(3, 0.38),
        p_cell=np.full(3, 0.3),
        q=np.array([0.2, 0.5, 0.8]),
        cell_note=np.full(3, "own cell", dtype=object),
        national=nat,
        place=place,
        q_home=np.array([0.9, np.nan, 0.1]),
    )
    both = inp.on_homesteads(np.array([True, True, False]))
    assert both.q.tolist() == [0.9, 0.5, 0.8]  # b has no homestead rank, c is not one's
    assert inp.on_homesteads(np.zeros(3, dtype=bool)) is inp
    from dataclasses import replace

    assert replace(inp, q_home=None).on_homesteads(np.ones(3, dtype=bool)).q.tolist() == [
        0.2,
        0.5,
        0.8,
    ]


def test_the_placer_pickles_and_places_as_the_closure_did() -> None:
    """The placer is a class, so the country's wealth data pickles; it gives the closure's numbers
    exactly."""
    import pickle

    rng = np.random.default_rng(3)
    rwi = rng.normal(size=400)
    persons = rng.uniform(0.0, 50.0, size=400)
    _, place = cw.weighted_mid_percentile(rwi, persons)
    order = np.argsort(rwi, kind="stable")
    v, w = rwi[order], persons[order]
    x = rng.normal(size=1000)
    cum = np.concatenate([[0.0], np.cumsum(w)])
    lo, hi = np.searchsorted(v, x, side="left"), np.searchsorted(v, x, side="right")
    closure = (cum[lo] + cum[hi]) / 2.0 / float(w.sum())
    assert np.array_equal(place(x), closure)
    assert np.array_equal(pickle.loads(pickle.dumps(place))(x), closure)
