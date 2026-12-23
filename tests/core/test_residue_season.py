"""The seasonal residue limit. The known answers are the feedstock spec and the biomass plant spec:
a cohort released on its maturity day, usable for six calendar months, never drawn before its
release or after its expiry, its stock carried across 1 January with its own expiry, and in the
preview LP a chronological inventory in place of the pool's yearly row."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core import fuel_stock as fs
from gisele.core.block5 import residue_season as rs
from gisele.core.block6 import lp
from gisele.core.params import resolve
from tests.core.test_block5 import data  # noqa: F401  (the module's fixture)
from tests.core.test_block6_biomass_lp import DEAR, IDEAL

P = resolve(rs.PARAMS, {}, "block5")


def gen(budget: float, cohorts: tuple[lp.Cohort, ...] = ()) -> lp.CappedGenerator:
    return lp.CappedGenerator("gasifier", "residues", budget, 1.0, 1.0, cohorts=cohorts)


# -------------------------------------------------------------------------------- the calendar


def test_a_1_january_cohort_is_usable_on_30_june_not_1_july() -> None:
    """F8: six calendar months from 1 January end at the start of 1 July."""
    usable, clipped = rs.expiry(0, 6)
    assert (usable, clipped) == (181, False)
    assert rs.mmdd(usable - 1) == "06-30" and rs.mmdd(usable) == "07-01"
    # 31 August plus six months clips to 28 February, and says so: unusable from its start
    start, _ = rs.release_index(243)
    assert rs.mmdd(start) == "08-31"
    assert rs.expiry(start, 6) == (181, True)
    assert rs.mmdd(start + 180) == "02-27" and rs.mmdd(start + 181) == "02-28"
    # a maturity day of 366 is read as day 365, recorded; days outside 1 to 366 fail, never clipped
    # to a date (day 400 was read as 365)
    assert rs.release_index(366) == (364, True)
    for bad in (0, 400, 367, 120.5, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="maturity day"):
            rs.release_index(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="keeps 1 to 12 months"):
        rs.expiry(0, 13)


def test_a_cohort_carried_across_1_january_keeps_its_expiry() -> None:
    """Crossing a year boundary does not renew a cohort. A cohort released on 18 October is usable
    to 17 April in the steady year, and stops at 31 December in the commissioning year."""
    start = 290
    usable, _ = rs.expiry(start, 6)
    steady = fs.cohort_days(start, usable, "steady")
    assert steady[0] == start and steady[-1] == (start + usable - 1) % 365
    assert rs.mmdd(steady[-1]) == "04-17"
    assert len(steady) == usable
    zero = fs.cohort_days(start, usable, "zero")
    assert zero == list(range(start, 365))


# ------------------------------------------------------------------------------------ the stock


def test_the_stock_steps() -> None:
    # F7: arrival 10 at step 1, withdrawal 4 leaves 6; step 2 loss 1, withdrawal 3 leaves 2
    first = fs.stock_step(0.0, 10.0, 4.0)
    assert first == 6.0
    assert fs.stock_step(first, 0.0, 3.0, loss=1.0) == 2.0
    # Opening 0, arrival 10, withdrawal 4, loss 1 and expiry 2 close at 3
    assert fs.stock_step(0.0, 10.0, 4.0, loss=1.0, expiry=2.0) == 3.0
    # with zero opening stock a withdrawal before the arrival fails
    with pytest.raises(ValueError, match="withdrawal"):
        fs.stock_step(0.0, 0.0, 1.0)
    # a loss and an expiry never take the same kilogram twice
    with pytest.raises(ValueError, match="twice"):
        fs.stock_step(0.0, 10.0, 4.0, loss=4.0, expiry=3.0)


def test_the_ledger_carries_a_cohort_across_1_january_and_expires_it_on_its_date() -> None:
    use = np.zeros(365)
    use[300:310] = 10.0  # this year's harvest, burnt in October
    use[0:20] = 5.0  # last year's harvest of the same crop, burnt in January
    (row,) = fs.ledger([(400.0, 290, 181)], [use], "steady")
    assert row == {
        "kwh": 400.0,
        "opening": 300.0,  # carried in: its mass less what it gave from October
        "given": 200.0,
        "expired": 200.0,  # what the carried part had left on 18 April
        "closing": 300.0,  # carried out: the steady year closes as it opened
        "outside": 0.0,
    }
    # in the commissioning year nothing is carried in: the January burn had no stock, so it was
    # drawn on days the cohort was not usable, and the replay fails
    with pytest.raises(fs.ReplayError, match="100 kWh on days it was not usable"):
        fs.ledger([(400.0, 290, 181)], [use], "zero")
    within = np.zeros(365)
    within[300:310] = 10.0
    (zero,) = fs.ledger([(400.0, 290, 181)], [within], "zero")
    assert (zero["opening"], zero["given"], zero["expired"], zero["closing"]) == (
        0.0,
        100.0,
        0.0,
        300.0,
    )


# ------------------------------------------------------------------------------- the cohorts


def _season(spam: dict[str, list[float]], cal: dict[str, list[object]] | None):  # type: ignore[no-untyped-def]
    cols = {k: np.asarray(v, dtype=float) for k, v in spam.items()}
    return rs.build_season(
        cols,
        np.ones(len(cols["lon"])),
        {"maize": ("maize_t",), "millet": ("pearl_millet_t", "small_millet_t")},
        cal,
        "ggcmi-crop-calendar@test",
        {"maize": 1.0, "millet": 1.0},
        0.25,
        1.3,
        P,
    )


def test_cohorts_are_attached_per_cell_before_they_are_added_up() -> None:
    """December and January maturity days stay two releases, never their average; the millets
    take the one millet calendar; a cell with no calendar over it is not evaluated and its
    residue is not in the seasonal fuel."""
    spam = {
        "lon": [35.0, 35.6, 36.4],
        "lat": [-15.0, -15.0, -15.0],
        "maize_t": [100.0, 40.0, 10.0],
        "pearl_millet_t": [8.0, 0.0, 0.0],
        "small_millet_t": [2.0, 0.0, 0.0],
    }
    cal = {
        "crop": ["maize", "maize", "millet"],
        "lon": [35.25, 35.75, 35.25],
        "lat": [-15.25, -15.25, -15.25],
        "maturity_day": [360, 5, 120],
    }
    season, warnings = _season(spam, cal)
    by = {(c.crop, c.maturity_day): c for c in season.cohorts}
    assert set(by) == {("maize", 360), ("maize", 5), ("millet", 120)}
    assert by[("maize", 360)].residue_t == pytest.approx(25.0)
    assert by[("maize", 5)].residue_t == pytest.approx(10.0)
    assert by[("millet", 120)].residue_t == pytest.approx(2.5)
    assert by[("maize", 360)].kwh == pytest.approx(25.0 * 1000 / 1.3, rel=1e-12)
    assert by[("maize", 360)].released == "12-26" and by[("maize", 5)].released == "01-05"
    # the third cell, at 36.4 E, has no calendar cell over it
    (left,) = season.not_evaluated
    assert left["crop"] == "maize" and left["residue_t"] == pytest.approx(2.5)
    assert any("leaves out 2.5 t of maize" in w for w in warnings)
    assert season.kwh_year == pytest.approx(sum(c.kwh for c in season.cohorts))
    assert season.loss == rs.LOSS and "zero-loss" in season.loss
    assert season.storage_months == 6 and season.opening == "steady"


def test_no_calendar_in_the_catalogue_evaluates_nothing() -> None:
    spam = {"lon": [35.0], "lat": [-15.0], "maize_t": [100.0], "pearl_millet_t": [0.0],
            "small_millet_t": [0.0]}  # fmt: skip
    season, _ = _season(spam, None)
    assert season.cohorts == [] and season.kwh_year == 0.0
    assert "not in the catalogue" in season.not_evaluated[0]["reason"]
    # The season says not evaluated with its reason
    assert season.status == "not_evaluated"
    assert season.reason == rs.NO_CALENDAR


# -------------------------------------------


def test_a_withdrawal_before_arrival_fails_the_replay() -> None:
    """Point 2: five kWh drawn before a cohort arrives is never a computed replay. The replay fails
    with its reason; a draw within the tolerance is solver noise, recorded."""
    use = np.zeros(365)
    use[100] = 5.0  # before the release on day 120
    use[120:130] = 10.0
    with pytest.raises(fs.ReplayError, match=r"5 kWh on days it was not usable \(first on day 100"):
        fs.ledger([(1000.0, 120, 184)], [use], "steady")
    noise = use.copy()
    noise[100] = fs.REPLAY_TOLERANCE_KWH / 10
    (row,) = fs.ledger([(1000.0, 120, 184)], [noise], "steady")
    assert row["outside"] == pytest.approx(fs.REPLAY_TOLERANCE_KWH / 10)
    assert row["given"] == pytest.approx(100.0)


def test_the_replay_refuses_inputs_it_cannot_check() -> None:
    """Point 2: non-finite, negative and wrong-length withdrawals, a cohort out of range, and
    generation that does not match the withdrawals each fail with a named reason."""
    good = np.zeros(365)
    good[120:130] = 10.0
    cohort = [(1000.0, 120, 184)]
    for bad, said in (
        (np.r_[good[:-1], np.nan], "not finite"),
        (np.r_[good[:-1], np.inf], "not finite"),
        (np.r_[good[:-1], -1.0], "negative value"),
        (good[:364], "364 values, not one a day"),
    ):
        with pytest.raises(fs.ReplayError, match=said):
            fs.ledger(cohort, [bad], "steady")
    with pytest.raises(fs.ReplayError, match="2 withdrawal vectors for 1 cohorts"):
        fs.ledger(cohort, [good, good], "steady")
    for c, said in (
        ((float("nan"), 120, 184), "kWh is nan"),
        ((-5.0, 120, 184), "kWh is -5"),
        ((1000.0, 365, 184), "release day is 365"),
        ((1000.0, 120, 0), "life is 0 days"),
    ):
        with pytest.raises(fs.ReplayError, match=said):
            fs.ledger([c], [good], "steady")
    # the pool's generation each day must be its cohorts' withdrawals: reconciled
    (row,) = fs.ledger(cohort, [good], "steady", generated=good)
    assert row["given"] == pytest.approx(100.0)
    made = good.copy()
    made[125] += 1.0
    with pytest.raises(fs.ReplayError, match="on day 125 the pool's generators made 11 kWh"):
        fs.ledger(cohort, [good], "steady", generated=made)
    with pytest.raises(fs.ReplayError, match="generated kWh has 8760 values"):
        fs.ledger(cohort, [good], "steady", generated=np.zeros(8760))
    # a withdrawal the stock cannot cover names its cohort and day
    over = good.copy()
    over[121] = 2000.0
    with pytest.raises(fs.ReplayError, match="cohort 0 on day 121: a withdrawal"):
        fs.ledger(cohort, [over], "steady")


def _cells(n: int, tonnes: float, days: list[float] | None, covered: int | None = None):  # type: ignore[no-untyped-def]
    """n MapSPAM cells of maize half a degree apart, each with `tonnes`; the first `covered`
    (all by default) under a calendar cell of their own with the day given."""
    lon = [30.0 + 0.5 * i for i in range(n)]
    spam = {
        "lon": lon,
        "lat": [-15.0] * n,
        "maize_t": [tonnes] * n,
        "pearl_millet_t": [0.0] * n,
        "small_millet_t": [0.0] * n,
    }
    k = n if covered is None else covered
    cal = None
    if days is not None:
        cal = {
            "crop": ["maize"] * k,
            "lon": lon[:k],
            "lat": [-15.0] * k,
            "maturity_day": days[:k],
        }
    return spam, cal


def test_two_cohorts_of_0_06_kwh_hand_on_0_12() -> None:
    """Point 3: two cells, one crop at two dates, 0.000312 t each x 0.25 recoverable / 1.3 kg/kWh x
    1,000 = 0.06 kWh a cohort. The exact total is 0.12; rounding each cohort before summing handed
    on 0.2. Full precision, rounded for display."""
    spam, cal = _cells(2, 0.000312, [121.0, 200.0])
    season, _ = _season(spam, cal)
    assert len(season.cohorts) == 2
    for c in season.cohorts:
        assert c.kwh == pytest.approx(0.06, rel=1e-12)
        assert c.residue_t == pytest.approx(0.000078, rel=1e-12)
    assert season.kwh_year == pytest.approx(0.12, rel=1e-12)
    assert season.kwh_year == pytest.approx(sum(c.kwh for c in season.cohorts), rel=1e-15)
    assert season.kwh_year != pytest.approx(0.2)


def test_many_small_cohorts_and_partial_coverage_conserve_the_annual_residue() -> None:
    """Point 3: the cohorts and the residue not evaluated add up to the annual physical
    residue at full precision, with many small cohorts and a calendar that covers part of the
    cells; a broken sum fails the reading, never hands on fuel it does not have."""
    n = 200
    days = [float(1 + (3 * i) % 366) for i in range(n)]
    spam, cal = _cells(n, 0.000312, days, covered=150)
    season, _ = _season(spam, cal)
    annual_t = n * 0.000312 * 1.0 * 0.25
    annual_kwh = annual_t * 1000 / 1.3
    assert len(season.cohorts) > 100 and season.status == "computed"
    left = season.not_evaluated
    assert sum(r["cells"] for r in left) == 50 and left[0]["reason"] == rs.NO_CELL
    mass = sum(c.residue_t for c in season.cohorts) + sum(r["residue_t"] for r in left)
    kwh = season.kwh_year + sum(r["kwh"] for r in left)
    assert mass == pytest.approx(annual_t, rel=1e-12)
    assert kwh == pytest.approx(annual_kwh, rel=1e-12)
    assert season.kwh_year == pytest.approx(150 * 0.06, rel=1e-12)
    # the same cells against a wrong annual budget fail the conservation check
    with pytest.raises(ValueError, match="must conserve the residue"):
        rs.build_season(
            {k: np.asarray(v, dtype=float) for k, v in spam.items()},
            np.ones(n),
            {"maize": ("maize_t",), "millet": ("pearl_millet_t", "small_millet_t")},
            cal,
            "ggcmi-crop-calendar@test",
            {"maize": 1.0, "millet": 1.0},
            0.25,
            1.3,
            P,
            annual_residue_t=annual_t * 1.01,
        )


def test_day_400_and_a_non_unique_cell_are_not_evaluated() -> None:
    """Point 4: a containing cell's maturity day outside 1 to 366, not finite or not a whole day,
    and two calendar cells containing one MapSPAM cell's centre, each go to not evaluated with its
    reason, never clipped to day 365 or read from the first row. Day 366 still reads as day 365,
    recorded."""
    spam, _ = _cells(6, 10.0, None)
    lon = spam["lon"]
    cal = {
        "crop": ["maize"] * 7,
        "lon": [lon[0], lon[1], lon[2], lon[3], lon[4], lon[4] + 0.2, lon[5]],
        "lat": [-15.0] * 7,
        "maturity_day": [400.0, float("nan"), 0.0, 120.5, 150.0, 151.0, 366.0],
    }
    season, warnings = _season(spam, cal)
    (cohort,) = season.cohorts
    assert (cohort.maturity_day, cohort.release_index, cohort.clipped) == (366, 364, True)
    reasons = {r["reason"]: r["cells"] for r in season.not_evaluated}
    assert reasons == {
        "its GGCMI maturity day 400 is outside 1 to 366": 1,
        "its GGCMI calendar cell has no maturity day (not finite)": 1,
        "its GGCMI maturity day 0 is outside 1 to 366": 1,
        "its GGCMI maturity day 120.5 is not a whole day": 1,
        rs.NOT_UNIQUE: 1,
    }
    assert any("outside 1 to 366" in w for w in warnings)
    # every crop's cell refused: the season is not evaluated, with its reasons, and no fuel
    spam1, cal1 = _cells(1, 10.0, [400.0])
    bad, _ = _season(spam1, cal1)
    assert bad.status == "not_evaluated" and bad.cohorts == [] and bad.kwh_year == 0.0
    assert bad.reason == "its GGCMI maturity day 400 is outside 1 to 366"


# ------------------------------------------------------------------------------------- the LP

DAYS = 10
LOAD = np.full(24 * DAYS, 1.0)


def test_no_generation_before_the_release_even_with_an_ample_year() -> None:
    c = lp.Cohort(kwh=1000.0, days=(5, 6, 7))
    sol = lp.solve(LOAD, np.zeros(len(LOAD)), DEAR, IDEAL, 1.0, capped=(gen(1000.0, (c,)),))
    assert sol.status == "Optimal"
    out = sol.capped[0].reshape(DAYS, 24).sum(axis=1)
    assert out[:5] == pytest.approx(np.zeros(5), abs=1e-9)
    assert out[8:] == pytest.approx(np.zeros(2), abs=1e-9)
    assert out[5:8] == pytest.approx(np.full(3, 24.0), abs=1e-6)
    (use,) = sol.cohort_use
    assert use == pytest.approx(out, abs=1e-6)
    # the same budget as a yearly row would burn every day
    annual = lp.solve(LOAD, np.zeros(len(LOAD)), DEAR, IDEAL, 1.0, capped=(gen(1000.0),))
    assert float(annual.capped[0].sum()) == pytest.approx(240.0, abs=1e-6)


def test_each_cohort_gives_at_most_its_mass_and_two_cohorts_stay_two() -> None:
    """A December cohort carried into January and a February one: each at most its own kWh
    on its own days, never pooled into one stock."""
    dec = lp.Cohort(kwh=30.0, days=(8, 9, 0, 1))
    feb = lp.Cohort(kwh=10.0, days=(2, 3, 4))
    sol = lp.solve(LOAD, np.zeros(len(LOAD)), DEAR, IDEAL, 1.0, capped=(gen(40.0, (dec, feb)),))
    use_dec, use_feb = sol.cohort_use
    assert float(use_dec.sum()) == pytest.approx(30.0, abs=1e-6)
    assert float(use_feb.sum()) == pytest.approx(10.0, abs=1e-6)
    assert use_dec[[2, 3, 4, 5, 6, 7]] == pytest.approx(np.zeros(6), abs=1e-12)
    assert use_feb[[0, 1, 5, 6, 7, 8, 9]] == pytest.approx(np.zeros(7), abs=1e-12)
    out = sol.capped[0].reshape(DAYS, 24).sum(axis=1)
    assert out[5:8] == pytest.approx(np.zeros(3), abs=1e-9)
    assert out == pytest.approx(use_dec + use_feb, abs=1e-6)


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_representative_days_keep_the_yearly_row() -> None:
    """Representative days hold no stock: the pool keeps its yearly row at the cohorts' total,
    and no withdrawal is reported."""
    load = np.zeros(24)
    load[18] = 1.0
    c = lp.Cohort(kwh=1.5, days=(0,))
    sol = lp.solve(
        load, np.zeros(24), DEAR, IDEAL, 1.0, day_weights=np.array([3.0]), capped=(gen(1.5, (c,)),)
    )
    assert sol.cohort_use == ()
    assert 3.0 * float(sol.capped[0].sum()) == pytest.approx(1.5, abs=1e-9)


def test_without_cohorts_the_model_is_the_one_before() -> None:
    before = lp.solve(LOAD, np.zeros(len(LOAD)), DEAR, IDEAL, 1.0, capped=(gen(50.0),))
    assert before.cohort_use == ()
    assert before.cols == 5 + 5 * len(LOAD) + (len(LOAD) + 2)
    assert float(before.capped[0].sum()) == pytest.approx(50.0, abs=1e-6)
    c = lp.Cohort(kwh=50.0, days=tuple(range(DAYS)))
    every_day = lp.solve(LOAD, np.zeros(len(LOAD)), DEAR, IDEAL, 1.0, capped=(gen(50.0, (c,)),))
    # one cohort usable every day is the yearly budget again, by another route
    assert every_day.objective == pytest.approx(before.objective, rel=1e-9)


def test_a_full_year_replays_with_no_use_before_release_or_after_expiry() -> None:
    n = 8760
    start = 290
    usable, _ = rs.expiry(start, 6)
    days = tuple(fs.cohort_days(start, usable, "steady"))
    c = lp.Cohort(kwh=2000.0, days=days)
    sol = lp.solve(np.full(n, 1.0), np.zeros(n), DEAR, IDEAL, 1.0, capped=(gen(2000.0, (c,)),))
    assert sol.status == "Optimal"
    (use,) = sol.cohort_use
    (row,) = fs.ledger([(2000.0, start, usable)], [use], "steady")
    assert row["outside"] == 0.0
    assert row["given"] == pytest.approx(2000.0, abs=1e-3)
    assert row["opening"] == pytest.approx(row["closing"], abs=1e-6)
    out = sol.capped[0].reshape(365, 24).sum(axis=1)
    off = np.ones(365, dtype=bool)
    off[list(days)] = False
    assert float(out[off].sum()) == pytest.approx(0.0, abs=1e-6)


# --------------------------------------------------------------------------- block 5's reading


def _seasonal_cells(cal: bool = True, centre: tuple[float, float] | None = None):  # type: ignore[no-untyped-def]
    """One MapSPAM cell and its two GGCMI calendar cells, on `centre` (lon, lat) or on the biomass
    tests' centre. A site's reading draws its disk around the site's own centre, and a cut with no
    cell in reach reads not evaluated, so a site test puts them there."""
    from gisele.core.types import Artefact
    from tests.core.test_block5_biomass import LAT0, LON0, SPAM, _one_cell, _prov

    lon, lat = centre if centre is not None else (LON0, LAT0)
    cell = _one_cell(maize_t=100, sorghum_t=40)
    cell["lon"], cell["lat"] = [lon], [lat]
    payload: dict[str, object] = {"mapspam": cell}
    prov = [SPAM]
    if cal:
        payload["ggcmi"] = {
            "crop": ["maize", "sorghum"],
            "lon": [lon + 0.1, lon - 0.1],
            "lat": [lat, lat],
            "maturity_day": [121, 151],
        }
        prov.append(_prov("ggcmi-crop-calendar", "phase3-v1.01-zenodo-5062513", "CC-BY-4.0"))
    return Artefact(payload=payload, provenance=tuple(prov))


def test_the_reading_carries_its_cohorts_only_with_the_switch_on() -> None:
    from gisele.core.block5 import biomass
    from tests.core.test_block5_biomass import LAT0, LON0, _p

    on = _p(biomass_option=True, residue_seasonal=True)
    r, _ = biomass.read_biomass(_seasonal_cells(), (LON0, LAT0), 1.0, on)  # type: ignore[arg-type]
    season = r.residues.season
    assert season is not None
    by = {c.crop: c for c in season.cohorts}
    assert by["maize"].released == "05-01" and by["maize"].expires == "11-01"
    assert by["sorghum"].released == "05-31" and by["sorghum"].expires == "11-30"
    assert season.calendar == "ggcmi-crop-calendar@phase3-v1.01-zenodo-5062513"
    # the cohorts add up to the annual reading when every crop has its calendar
    assert season.kwh_year == pytest.approx(r.residues.kwh_year, abs=0.2)
    # the switch off: no season, and the bytes of the 10.6 reading
    off, _ = biomass.read_biomass(_seasonal_cells(), (LON0, LAT0), 1.0, _p(biomass_option=True))  # type: ignore[arg-type]
    assert off.residues.season is None
    assert "season" not in off.model_dump(mode="json")["residues"]


def test_off_keeps_the_biomass_runs_bytes(data) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    from gisele.core.block5 import siting
    from tests.core.test_block5 import _inputs

    # the seasonal limit named off, on by default
    on = {"block5.biomass_option": True, "block5.residue_seasonal": False}
    # the cells on the site's own centre, inside the reading's disk
    middle = _inputs(data).aoi.shape().centroid
    centre = (float(middle.x), float(middle.y))
    a = siting.run_siting(
        _inputs(data, assumptions=on, biomass_cells=_seasonal_cells(centre=centre))
    )
    dumped = a.model_dump(mode="json")
    assert "season" not in dumped["biomass"]["residues"]
    assert not any(k in dumped["parameters"] for k in rs.PARAMS)
    b = siting.run_siting(
        _inputs(
            data,
            assumptions={**on, "block5.residue_seasonal": True},
            biomass_cells=_seasonal_cells(centre=centre),
        )
    )
    assert b.code_version == a.code_version == siting.CODE_VERSION == "block5/33"
    assert set(rs.PARAMS) <= set(b.parameters)
    assert b.biomass is not None and b.biomass.residues.season is not None
    x, y = b.model_dump(mode="json"), dict(dumped)
    x["biomass"]["residues"].pop("season")
    for k in ("code_version", "parameters", "warnings"):
        x.pop(k, None)
        y.pop(k, None)
    assert x == y
