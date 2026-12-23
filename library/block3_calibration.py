"""Block 3 calibration.

    uv run python library/block3_calibration.py

1. Fits the connection demand curve to the four price arms of Lee, Miguel and
   Wolfram (2020): take-up 95% at USD 0, 24% at 171, 7% at 284 and about 1% at
   398. The default is a logistic in log(P + 10) with the zero-price take-up fixed at 95%, fitted on
        the take-up shares (least squares, two parameters). The sensitivity is the plain logistic in
        P with its top free (three). Both are fitted at the experiment's 2014 prices; the model
        holds them at 2025 prices, S25(P) = S14(P / 1.359924), which this prints.
2. Fits the shares of households desiring each service level and the central monthly
   willingness-to-pay median jointly to three AMDA 2024 Eastern and Southern figures at USD 0.40/kWh
   (AMDA's 2023 prices, which the model holds times d23 = 1.056583 at 2025 prices): household ARPU
   USD 2.5 (table 8, p. 51), mean residential consumption 6 kWh/month (table 7, p. 51), and a
   typical customer at about 3 kWh/month (p. 53: "For example, a grain mill operator on a minigrid
   site uses approximately 300 kWh of electricity per month, equivalent to 100 typical residential
   customers who consume an average of just 3 kWh/month."), read as the median connected household.
   Then the Western and Central median on its ARPU and consumption with the same shares, and prints
   every bundle.

The figures depend only on the monthly draws, the desired levels and the
service levels, not on the site or the connection price (the two
willingness-to-pay values are drawn independently and the wealth score is a
within-site percentile), so a large synthetic population gives them exactly.

What the three targets can pin. Revenue is energy times the tariff, so ARPU USD
2.5 at USD 0.40 is 6.25 kWh a month, 4% above table 7's 6: the two cannot both
hold, and the fit takes the mean that misses each by the same relative amount
(6.12 kWh, ARPU USD 2.45, each about 2% off). The median sits on the 25 W
level's 3.03 kWh when at least half of the connected households are on it. So
the targets fix two things, while the levels' desired shares and the median
are five unknowns. The fit keeps what evidence there is: 77% of households own
nothing beyond lamps, phone and radio and 23% more (Masselus et al. 2024), the
23% split 17, 5 and 1 as before (placeholder). It fits how the 77% divide
between lights and phone only (25 W) and lamps, phone and radio (50 W), and the
median: half of the connected on the 25 W level, mean 6.12 kWh. The desired
share is rounded up to the whole percent, so the median stays on the 25 W level,
and the monthly median solved again. AMDA 2024 gives no distribution of
residential consumption and no share of customers below a threshold, so p. 53's
sentence is the only figure for the median.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import brentq, least_squares

from gisele.core.amda import by_region
from gisele.core.block3 import model as m

N = 400_000
PRICES = np.array([x for x, _ in m.KENYA_POINTS])
OBSERVED = np.array([y for _, y in m.KENYA_POINTS])


def log_curve(x: np.ndarray, s: float, mu: float, a: float = 0.95, c: float = 10.0) -> np.ndarray:
    out: np.ndarray = a / (1 + np.exp(s * (np.log(x + c) - mu)))
    return out


def price_curve(x: np.ndarray, a: float, s: float, mid: float) -> np.ndarray:
    out: np.ndarray = a / (1 + np.exp(s * (x - mid)))
    return out


# Masselus et al. (2024): 77% of connected households own nothing beyond lamps,
# phone and radio; the other 23% split 17, 5 and 1 (TV, fridge, heavier; placeholder)
LAMPS_PHONE_RADIO = 0.77
UPPER = (0.17, 0.05, 0.01)


def arpu(median: float, tariff: float, seed: int = 7) -> tuple[float, float, float]:
    """ARPU, share passing the monthly test and kWh a month of the connected, at blocks."""
    bill, share, kwh, _, _ = simulate(median, tariff, seed=seed)
    return bill, share, kwh


def simulate(
    median: float,
    tariff: float,
    shares: tuple[float, ...] | None = None,
    seed: int = 7,
    region: str = "ESA",
) -> tuple[float, float, float, float, np.ndarray]:
    """ARPU, share passing the monthly test, mean and median kWh a month of the
    connected, and their shares by service level, for desired-level `shares`
    (the model's for the region when None)."""
    p = m.DEFAULTS
    rng = np.random.default_rng(seed)
    wealth = rng.random(N)
    offer = m.Offer(tariff_usd_per_kwh=tariff)
    month = m.draw_monthly_wtp(rng, (1, N), median, wealth, p)
    source = m.DefaultHouseholdSource(tuple(shares) if shares is not None else None)
    desired = source.draw(rng, 1, N, wealth, None, region=region).desired_level
    conn = np.full((1, N), np.inf)  # the connection price is not what ARPU depends on
    dec = m.decide(offer, conn, month, desired, np.zeros((1, N), bool), p)
    connected = dec.connected[0]
    bill = float(m.arpu(offer, dec)[0])
    kwh = dec.kwh_month[0][connected]
    levels = np.bincount(dec.level[0][connected], minlength=len(offer.blocks)) / len(kwh)
    return bill, float(connected.mean()), float(kwh.mean()), float(np.median(kwh)), levels


def balanced_mean(arpu_target: float, tariff: float, kwh_target: float) -> float:
    """The mean kWh a month that misses ARPU and consumption by the same relative
    amount (least squares on the two relative misses; ARPU is kWh times tariff)."""
    a = arpu_target / tariff
    return (1 / a + 1 / kwh_target) / (1 / a**2 + 1 / kwh_target**2)


def shares_for(tier1: float) -> tuple[float, ...]:
    return (tier1, LAMPS_PHONE_RADIO - tier1, *UPPER)


def fit_levels(tariff: float, arpu_target: float, kwh_target: float) -> tuple[float, float]:
    """The share desiring the 25 W level and the monthly median: half of the connected
    on the 25 W level (the median customer at about 3 kWh) and the balanced mean."""
    target = balanced_mean(arpu_target, tariff, kwh_target)

    def tier1_for(median: float) -> float:
        def on_25w(t1: float) -> float:
            return float(simulate(median, tariff, shares_for(t1))[4][0]) - 0.5

        return float(brentq(on_25w, 0.0, LAMPS_PHONE_RADIO, xtol=1e-5))

    def mean_gap(median: float) -> float:
        return simulate(median, tariff, shares_for(tier1_for(median)))[2] - target

    median = float(brentq(mean_gap, 3.0, 20.0, xtol=1e-3))
    return tier1_for(median), median


def median_for(
    shares: tuple[float, ...], tariff: float, arpu_target: float, kwh_target: float
) -> float:
    """The monthly median giving the balanced mean with these desired shares."""
    target = balanced_mean(arpu_target, tariff, kwh_target)
    return float(brentq(lambda x: simulate(x, tariff, shares)[2] - target, 0.5, 60.0, xtol=1e-3))


def main() -> None:
    fit = least_squares(lambda v: log_curve(PRICES, *v) - OBSERVED, [3.0, 4.8])
    s, mu = fit.x
    fitted = log_curve(PRICES, s, mu)
    print(f"log curve: s = {s:.4f}, mu = {mu:.4f}, half of the top at P = {np.exp(mu) - 10:.1f}")
    miss = 100 * np.abs(fitted - OBSERVED).max()
    print(f"  fitted {np.round(100 * fitted, 2)} %, largest miss {miss:.2f} points")
    fit2 = least_squares(lambda v: price_curve(PRICES, *v) - OBSERVED, [1.2, 0.01, 60.0])
    a2, s2, m2 = fit2.x
    fitted2 = price_curve(PRICES, a2, s2, m2)
    print(f"price curve (sensitivity): a = {a2:.4f}, s = {s2:.6f}, m = {m2:.2f}")
    miss2 = 100 * np.abs(fitted2 - OBSERVED).max()
    print(f"  fitted {np.round(100 * fitted2, 2)} %, largest miss {miss2:.2f} points")
    # the model's rounded fits at 2025 prices, S25(P) = S14(P / f)
    f = m.USD2014_TO_USD2025
    p = m.DEFAULTS
    print(
        f"the model at 2025 prices (x {f}): log c = {m.CONN_OFFSET_USD2014} x f = "
        f"{p['conn_offset_usd']:.5f}, mu = {m.CONN_LOG_MU_USD2014} + ln f = "
        f"{p['conn_log_mu']:.6f}, s as it is; price m = {m.CONN_PRICE_MID_USD2014} x f = "
        f"{p['conn_price_mid']:.4f}, s = {m.CONN_PRICE_SLOPE_USD2014} / f = "
        f"{p['conn_price_slope']:.7f}, a as it is; the arms at USD "
        f"{', '.join(f'{x * f:.2f}' for x in PRICES)}"
    )

    # the desired levels and the monthly medians. Eastern and Southern at USD 0.40 on three figures:
    # ARPU, mean and p. 53's typical customer. Western and Central at USD 0.25 on its ARPU and mean
    # alone: they pin the mean, not the split of the 77%, so its central median is held at the
    # Eastern and Southern one and the split follows (rounded to the whole percent). Low and high
    # keep their first ratios to the central (2.0 and 5.0 against 3.3)
    p = m.DEFAULTS
    fitted: dict[str, tuple[tuple[float, ...], float]] = {}
    t_esa = by_region(p["calibration_tariff_usd_kwh"], "ESA")
    a_esa = by_region(p["arpu_target_usd_month"], "ESA")
    k_esa = by_region(p["residential_kwh_month"], "ESA")
    tier1, median = fit_levels(t_esa, a_esa, k_esa)
    print(f"\nfit (ESA): 25 W desired by {100 * tier1:.2f}%, monthly median {median:.3f}")
    esa = shares_for(float(np.ceil(tier1 * 100) / 100))
    fitted["ESA"] = (esa, median_for(esa, t_esa, a_esa, k_esa))
    t_wca = by_region(p["calibration_tariff_usd_kwh"], "WCA")
    a_wca = by_region(p["arpu_target_usd_month"], "WCA")
    k_wca = by_region(p["residential_kwh_month"], "WCA")

    def wca_median(t1: float) -> float:
        return median_for(shares_for(t1), t_wca, a_wca, k_wca)

    t1_wca = float(brentq(lambda t: wca_median(t) - fitted["ESA"][1], 0.0, 0.40, xtol=1e-4))
    print(f"fit (WCA): 25 W desired by {100 * t1_wca:.2f}% at the ESA central median")
    wca = shares_for(float(np.round(t1_wca * 100) / 100))
    fitted["WCA"] = (wca, wca_median(float(wca[0])))
    sizes = ", ".join(f"{b.power_w:g} W" for b in m.DEFAULT_BLOCKS)
    for region, (shares, central) in fitted.items():
        tariff = by_region(p["calibration_tariff_usd_kwh"], region)
        target = by_region(p["arpu_target_usd_month"], region)
        kwh_amda = by_region(p["residential_kwh_month"], region)
        mean = balanced_mean(target, tariff, kwh_amda)
        print(
            f"\n{region} at USD {tariff}/kWh: desired {np.round(100 * np.array(shares), 1)} %, "
            f"central median {central:.3f} (low {central * 2.0 / 3.3:.3f}, high "
            f"{central * 5.0 / 3.3:.3f}) for a mean of {mean:.3f} kWh; AMDA ARPU {target}, "
            f"{kwh_amda} kWh"
        )
        for name, bundle in m.BUNDLES.items():
            med = by_region(bundle["monthly_median_usd"].value, region)
            bill, share, kwh, kwh_median, levels = simulate(med, tariff, region=region)
            print(
                f"  {name:8s} median {med:5.2f} (model): ARPU {bill:.3f}, monthly test passed by "
                f"{100 * share:.2f}%, {kwh:.3f} kWh a month, median {kwh_median:.2f}; connected "
                f"on {sizes}: {np.round(100 * levels, 2)} %"
            )


if __name__ == "__main__":
    main()
