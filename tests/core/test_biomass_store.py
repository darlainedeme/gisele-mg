"""Step 4's store: the known answers by hand, the peak at one common time on summed volume, no
density fallback, the seven-day floor, zero buys nothing, off-site stock without its record flagged,
baling once, and the five labels."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import biomass_store as st

TONNES = 34_164.0  # dry kg, the case: 20 kWe at full load for six months less the buffer
SHED = st.FORMS["shed"]


@pytest.mark.parametrize(
    ("crop", "loose_m2", "loose_usd", "baled_m2", "baled_usd"),
    [
        ("maize", 570, 71_250, 285, 35_625),
        ("rice", 712, 89_000, 475, 59_375),
        ("sorghum", 380, 47_500, 259, 32_375),
        ("millet", 475, 59_375, 317, 39_625),
    ],
)
def test_the_hand_figures_on_34_164_t_in_a_shed(
    crop: str, loose_m2: int, loose_usd: int, baled_m2: int, baled_usd: int
) -> None:
    """34.164 t in a 2 m x 60% shed at USD 125 a m2, loose and baled."""
    loose = st.area_m2(TONNES / st.density(crop, "loose"), SHED)
    baled = st.area_m2(TONNES / st.density(crop, "baled"), SHED)
    assert (loose, loose * SHED.usd_m2) == (loose_m2, loose_usd)
    assert (baled, baled * SHED.usd_m2) == (baled_m2, baled_usd)


def test_a_stream_on_its_own_record_uses_its_own_density() -> None:
    """Husks at 100 give 285 m2 and cobs at 150 give 190 m2 on 34.164 t."""
    for crop, m2 in (("husks", 285), ("cobs", 190)):
        rho = st.density(crop, "loose", st.RECORD_DENSITY)
        assert st.area_m2(TONNES / rho, SHED) == m2


def test_baling_is_30_a_dry_tonne() -> None:
    """19.78 / 0.90718474 x 321.943 / 236.736 = 29.65, rounded to USD 30."""
    assert round(19.78 / 0.90718474 * 321.943 / 236.736, 2) == 29.65
    assert st.BALING_USD_T == 30.0


def test_a_fuel_with_no_density_is_refused_never_defaulted() -> None:
    with pytest.raises(st.StoreError, match="no loose dry density for 'cassava'"):
        st.density("cassava", "loose")
    stock = np.zeros((1, 365))
    with pytest.raises(st.StoreError, match="not evaluated"):
        st.peak_volume(["cassava"], stock, 1.3, "loose")


def test_the_peak_is_on_summed_volume_at_one_time() -> None:
    """900 kg of rice and 500 kg of maize together take 32.5 m3 and beat 2,000 kg of sorghum alone
    at 26.67 m3, though the sorghum is the heavier stock."""
    kg_per_kwh = 1.0
    stock = np.zeros((3, 365))
    stock[0, 10] = 900.0  # rice
    stock[1, 10] = 500.0  # maize
    stock[2, 20] = 2_000.0  # sorghum
    peak = st.peak_volume(["rice", "maize", "sorghum"], stock, kg_per_kwh, "loose")
    assert peak.day == 10 and peak.volume_m3 == pytest.approx(32.5)
    assert peak.dry_kg == {"rice": 900.0, "maize": 500.0, "sorghum": 0.0}
    assert pytest.approx(26.667, abs=1e-3) == 2_000.0 / 75.0


def test_two_cohorts_peak_at_one_common_time_not_the_sum_of_their_peaks() -> None:
    """One common-time peak across cohorts. Two cohorts of the same crop, each of 1,000 kWh burnt at
    10 kWh a day: A released on day 0, B on day 150, so A is spent before B arrives. The common peak
    is one cohort's, never the two summed."""
    cohorts = [(1_000.0, 0, 120), (1_000.0, 150, 120)]
    use = [np.zeros(365), np.zeros(365)]
    use[0][0:100] = 10.0
    use[1][150:250] = 10.0
    stock = st.plant_bound_kwh(cohorts, use, "zero")
    assert stock[0, 0] == 1_000.0 and stock[1, 150] == 1_000.0
    peak = st.peak_volume(["maize", "maize"], stock, 1.0, "loose")
    assert peak.volume_m3 == pytest.approx(1_000.0 / 50.0)
    own = sum(float(row.max()) for row in stock) / 50.0
    assert own == pytest.approx(2 * peak.volume_m3)


def test_only_fuel_the_plant_burns_later_counts_and_the_carried_part_too() -> None:
    """A cohort released on day 300 for 120 days crosses 1 January in the steady year. It is
    5,000 kWh, of which the plant burns 10 kWh a day on days 300 to 364 and 0 to 54, 1,200 kWh:
    the rest expires unused and never counts. On day 300 the stock is all 1,200 it will burn;
    on day 0 it is the carried 550; between its carried expiry and its release, nothing."""
    cohorts = [(5_000.0, 300, 120)]
    w = np.zeros(365)
    w[300:365] = 10.0
    w[0:55] = 10.0
    stock = st.plant_bound_kwh(cohorts, [w], "steady")[0]
    assert stock[300] == pytest.approx(1_200.0)
    assert stock[364] == pytest.approx(10.0 + 550.0)
    assert stock[0] == pytest.approx(550.0) and stock[54] == pytest.approx(10.0)
    assert stock[55] == 0.0 and stock[299] == 0.0
    # the commissioning year carries nothing across 1 January
    zero = st.plant_bound_kwh(cohorts, [np.where(np.arange(365) >= 300, w, 0.0)], "zero")[0]
    assert zero[300] == pytest.approx(650.0) and zero[0] == 0.0


@pytest.mark.parametrize(
    ("crop", "m2"), [("maize", 73), ("rice", 91), ("sorghum", 49), ("millet", 61)]
)
def test_the_seven_day_floor_at_20_kwe_takes_each_fuel_s_own_density(crop: str, m2: int) -> None:
    """The floor takes each fuel's own density. Seven days at 20 kWe and 1.3 dry kg a kWh is 4,368
    kg; a peak below it is lifted to it."""
    week = st.week_volume(20.0, 1.3, [crop], "loose")
    assert week == pytest.approx(7 * 24 * 20 * 1.3 / st.LOOSE_DENSITY[crop])
    small = np.zeros((1, 365))
    small[0, 5] = 100.0
    s = st.store(20.0, [crop], small, 1.3, 1_000.0)
    assert s.peak is not None and s.peak.volume_m3 < week
    assert s.area_m2["shed"] == m2 and s.usd["shed"] == m2 * 125.0


def test_the_seven_day_floor_weights_each_density_by_its_share_of_the_burn() -> None:
    """Maize burns 3,000 kWh and rice 1,000, so 4,368 kg take 0.75 / 50 + 0.25 / 40 m3 a kg: 92.82
    m3, 78 m2, between maize's 73 and rice's 91."""
    stock = np.zeros((2, 365))
    stock[0, 10] = 3_000.0
    stock[1, 200] = 1_000.0
    shares = st.burn_shares(["maize", "rice"], stock)
    assert shares == pytest.approx({"maize": 0.75, "rice": 0.25})
    week = st.week_volume(20.0, 1.3, ["maize", "rice"], "loose", shares=shares)
    assert week == pytest.approx(4_368.0 * (0.75 / 50.0 + 0.25 / 40.0))
    assert week == pytest.approx(92.82)
    s = st.store(20.0, ["maize", "rice"], stock * 1e-3, 1.3, 4_000.0)
    assert s.week_m3 == pytest.approx(92.82)
    assert s.area_m2["shed"] == 78 and s.record()["week_shares"] == pytest.approx(shares)
    assert s.record()["week_basis"] == st.WEEK_BASIS
    # with no burn, the crops share the floor equally
    flat = st.burn_shares(["maize", "rice"], np.zeros((2, 365)))
    assert flat == {"maize": 0.5, "rice": 0.5}


def test_a_zero_gasifier_buys_no_store() -> None:
    s = st.store(0.0, ["maize"], np.zeros((1, 365)), 1.3, 0.0, "baled")
    assert s.complete and s.area_m2 == {"shed": 0, "enclosed": 0, "covered_pile": 0}
    assert s.usd == {"shed": 0.0, "enclosed": 0.0, "covered_pile": 0.0}
    assert s.baling_usd_year == 0.0 and s.peak is None


def test_the_three_forms_recost_one_store() -> None:
    """The shed is the central case; the enclosed store and the covered pile recost the same
    volume, the pile at its own 1.5 m x 50% geometry."""
    stock = np.zeros((1, 365))
    stock[0, 30] = TONNES  # kWh at 1 kg a kWh
    s = st.store(20.0, ["maize"], stock, 1.0, TONNES)
    assert s.area_m2 == {"shed": 570, "enclosed": 570, "covered_pile": 912}
    assert s.usd == {"shed": 71_250.0, "enclosed": 142_500.0, "covered_pile": 45_600.0}


def test_baling_is_charged_once_on_the_tonnes_burnt_and_only_with_bales() -> None:
    stock = np.zeros((1, 365))
    stock[0, 30] = TONNES
    loose = st.store(20.0, ["maize"], stock, 1.0, TONNES, "loose")
    baled = st.store(20.0, ["maize"], stock, 1.0, TONNES, "baled")
    assert loose.baling_usd_year == 0.0
    assert baled.baling_usd_year == pytest.approx(30.0 * TONNES / 1000.0)
    assert baled.area_m2["shed"] == 285 < loose.area_m2["shed"]


def test_free_off_site_stock_is_flagged_and_does_not_rank() -> None:
    """A supplier holding the stock needs a named holder, dated deliveries and a price; without them
    the case is flagged and not complete. With them the plant keeps only its seven-day buffer and
    pays the holder."""
    stock = np.zeros((1, 365))
    stock[0, 30] = TONNES
    free = st.store(20.0, ["maize"], stock, 1.0, TONNES, offsite=st.Offsite())
    assert not free.complete and "flagged" in free.flag
    held = st.Offsite(holder="a named co-operative", deliveries=(("06-01", 34.164),), usd_t=12.0)
    paid = st.store(20.0, ["maize"], stock, 1.0, TONNES, offsite=held)
    assert paid.complete and paid.peak is None
    assert paid.area_m2["shed"] == st.area_m2(paid.week_m3, SHED)
    assert paid.held_usd_year == pytest.approx(12.0 * TONNES / 1000.0)


@pytest.mark.parametrize(
    ("costs", "has_fuel", "lp_zero", "want"),
    [
        ((None, None, None), False, False, ("no_fuel", None)),
        ((None, None, None), True, True, ("fails_before_storage", "lp_zero")),
        ((105.0, 120.0, 130.0), True, False, ("fails_before_storage", "zero_wins")),
        ((90.0, 110.0, 130.0), True, False, ("fails_on_storage", None)),
        ((90.0, 95.0, 130.0), True, False, ("fails_only_on_loose", None)),
        ((80.0, 85.0, 95.0), True, False, ("built", None)),
        ((90.0, None, None), True, False, ("not_evaluated", None)),
    ],
)
def test_the_five_labels_and_the_unevaluated_state(
    costs: tuple[float | None, float | None, float | None],
    has_fuel: bool,
    lp_zero: bool,
    want: tuple[str, str | None],
) -> None:
    no_store, baled, loose = costs
    assert st.label(100.0, no_store, baled, loose, has_fuel, lp_zero) == want
    assert want[0] in st.LABELS
