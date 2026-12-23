"""Tests of block3."""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pytest
import shapely

from gisele.core.amda import by_region
from gisele.core.block3 import model as m
from gisele.core.block3 import profiles as prof
from gisele.core.block3.demand import DemandInputs, DemandResult, run_demand
from gisele.core.canonical import digest, normalise
from gisele.core.pins import Pin
from gisele.core.types import FeatureSet
from tests.fixtures.synthetic import ramp_series


def _village(
    n: int = 300, served: int = 0, public: int = 3, residential: bool = True
) -> FeatureSet:
    rng = np.random.default_rng(0)
    area = rng.uniform(20, 300, n)
    klass = np.array(["residential" if residential else "commercial"] * n, dtype=object)
    subtype = np.array(["house"] * n, dtype=object)
    for i, st in enumerate(["school", "health", "religious"][:public]):
        klass[i], subtype[i] = "public", st
    hh = np.where(klass == "residential", np.clip(np.floor(area / 120 + 0.5), 1, 4), 0).astype(
        np.int64
    )
    srv = np.zeros(n, dtype=bool)
    srv[public : public + served] = True
    return FeatureSet(
        geometry=np.array([shapely.Point(i, 0) for i in range(n)], dtype=object),
        columns={
            "id": np.array([f"b{i:04d}" for i in range(n)], dtype=object),
            "class": klass,
            "subtype": subtype,
            "households": hh,
            "served": srv,
            "area_m2": area,
            "size_class": np.where(
                area < 120, "small", np.where(area < 200, "medium", "large")
            ).astype(object),
            "section": np.arange(n) % 4,
        },
    )


def _archetypes(zone: str = "F4", cooling: str = "OM") -> prof.Archetypes:
    series = ramp_series()
    return prof.Archetypes(
        zone=zone,
        cooling=cooling,
        households={f"T{t}": series[f"HH_{cooling}_{zone}_T{t}"] for t in range(1, 6)},
        facilities={k: v for k, v in series.items() if not k.startswith("HH_")},
        version="test",
        source="ramp-archetypes@test",
    )


def _run(
    offer: m.Offer,
    fs: FeatureSet | None = None,
    bundles: tuple[str, ...] = ("central",),
    draws: int = 200,
    archetypes: prof.Archetypes | None = None,
    assumptions: dict | None = None,
):
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs or _village(),
            offer=offer,
            bundles=bundles,
            draws=draws,
            archetypes=archetypes,
            assumptions=assumptions,
        )
    )


OFFER = m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=20.0)


def test_scaling_integrates_to_the_target() -> None:
    for shape in prof.SHAPES.values():
        for target in (0.2, 0.5, 1.0, 2.0):
            assert prof.scaled(shape, target).sum() == pytest.approx(target, rel=1e-3)
    day = prof.year_8760(prof.scaled(prof.RESIDENTIAL, 1.0))
    assert len(day) == 8760 and day.sum() == pytest.approx(365.0, rel=1e-3)
    # every RAMP tier and facility shape, rescaled to an annual energy, integrates to it
    arch = _archetypes()
    for w in (30, 50, 100, 200, 500):
        shape = prof.household_year_shape(arch, w)
        assert len(shape) == 8760
        for kwh in (40.0, 73.0, 364.0):
            assert (shape * kwh).sum() == pytest.approx(kwh, rel=1e-3)
    for key in ("HF_T1", "HF_T2", "SCH_T1"):
        assert arch.facility_shape(key).sum() == pytest.approx(1.0, rel=1e-9)


def test_service_levels_take_their_ramp_tier() -> None:
    assert [prof.tier_for_power(w) for w in (20, 50, 100, 200, 500)] == [
        "T1",
        "T2",
        "T3",
        "T4",
        "T5",
    ]
    assert prof.latitude_zone(-24.36) == "F4" and prof.latitude_zone(2.0) == "F2"
    assert prof.latitude_zone(14.0) == "F1" and prof.latitude_zone(-33.0) == "F5"
    assert prof.cooling_regime(-24.36) == "OM" and prof.cooling_regime(0.3) == "AY"
    assert prof.cooling_regime(12.0) == "AS" and prof.cooling_regime(-24.0, "NC") == "NC"
    assert prof.solar_shift_hours(34.1, 2) == 0 and prof.solar_shift_hours(40.5, 2) == -1


def test_ramp_year_carries_the_energy_and_its_seasons() -> None:
    offer = m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=20.0)
    r = _run(offer, archetypes=_archetypes())
    assert not any("RAMP" in w for w in r.warnings)
    assert r.load_shapes["levels"]["50 W"] == "HH_OM_F4_T2"
    assert r.load_shapes["levels"]["200 W"] == "HH_OM_F4_T4"
    series = r.series["central"]
    year1 = series["p50"] * series["factor"][0] + series["public"]
    b = r.bundles["central"]
    # the P50 draw's year: residential energy grown and ramped, plus the public buildings
    assert year1.sum() == pytest.approx(
        b.by_year[0].residential_kwh.p50 + b.by_year[0].public_kwh, rel=0.02
    )
    # a real year, not one day repeated: the cooling months differ from the others
    days = year1.reshape(365, 24).sum(axis=1)
    assert days[:60].mean() != pytest.approx(days[150:210].mean(), rel=1e-3)
    # the mean day shown on the page is the year's average day
    assert np.allclose(b.daily_profile_kw["year1_p50"], prof.mean_day(year1), atol=1e-5)
    fallback = _run(offer)
    assert any("RAMP" in w for w in fallback.warnings)


def test_monotonic_in_price_and_instalments() -> None:
    res = _run(OFFER).bundles["central"]
    tariff_shares = [b.p50 for b in res.affordability_tariff.share]
    fee_shares = [b.p50 for b in res.affordability_fee.share]
    assert all(a >= b - 1e-12 for a, b in pairwise(tariff_shares))
    assert all(a >= b - 1e-12 for a, b in pairwise(fee_shares))
    shares = []
    for months in (0, 3, 6, 12, 24):
        r = _run(OFFER.model_copy(update={"instalment_months": months, "connection_fee_usd": 60.0}))
        shares.append(r.bundles["central"].connection_share.value)
    assert all(b >= a - 1e-12 for a, b in pairwise(shares))


def _shares(offer: m.Offer, n: int = 200_000, p: dict | None = None) -> float:
    """Take-up of a large synthetic population through `decide` (monthly budgets ample)."""
    p = p or m.DEFAULTS
    rng = np.random.default_rng(5)
    conn = m.draw_connection_wtp(rng, (1, n), p)
    month = np.full((1, n), 1e6)
    dec = m.decide(offer, conn, month, np.zeros((1, n), int), np.zeros((1, n), bool), p)
    return float(dec.connected.mean())


CPI14, CPI23 = 1.359924, 1.056583  # USD2014 and USD2023 to USD2025


def test_kenya_points_within_three_points() -> None:
    """The four arms at the experiment's 2014 prices, which the curve holds at 2025's."""
    for price14, observed in m.KENYA_POINTS:
        price = price14 * CPI14
        assert abs(float(m.connection_takeup(price)) - observed) <= 0.03, price
    # the sensitivity curve too
    p = {**m.DEFAULTS, "conn_curve": "price"}
    for price14, observed in m.KENYA_POINTS:
        price = price14 * CPI14
        assert abs(float(m.connection_takeup(price, p)) - observed) <= 0.03, price
    # the latent draws reproduce the curve (plateau lifted to see the zero-price arm)
    unc = {**m.DEFAULTS, "plateau": 1.0}
    for price14, _ in m.KENYA_POINTS:
        price = price14 * CPI14
        offer = m.Offer(tariff_usd_per_kwh=0.1, connection_fee_usd=price, wiring_usd=0.0)
        assert _shares(offer, p=unc) == pytest.approx(float(m.connection_takeup(price)), abs=0.005)


def _s14_log(price: np.ndarray) -> np.ndarray:
    """The log curve as fitted, at 2014 prices: c 10, mu 4.8671."""
    out: np.ndarray = 0.95 / (1.0 + np.exp(3.2556 * (np.log(price + 10.0) - 4.8671)))
    return out


def _s14_price(price: np.ndarray) -> np.ndarray:
    """The plain logistic as fitted, at 2014 prices: m 34.04, s 0.012485."""
    out: np.ndarray = 1.571 / (1.0 + np.exp(0.012485 * (price - 34.04)))
    return out


def test_the_curves_are_the_2014_fits_at_2025_prices() -> None:
    """The parameters sit at the 9 significant digits every stored output keeps, so a run reads them
    back as the defaults; mu's ninth digit leaves the log curve within 3.3e-9 of S14(P / 1.359924),
    the price curve within 1e-9."""
    assert m.USD2014_TO_USD2025 == CPI14
    prices = np.linspace(0.0, 2000.0, 4001)
    s25 = m.connection_takeup(prices)
    assert np.max(np.abs(s25 - _s14_log(prices / CPI14))) < 3.3e-9
    price = {**m.DEFAULTS, "conn_curve": "price"}
    assert np.max(np.abs(m.connection_takeup(prices, price) - _s14_price(prices / CPI14))) < 1e-9
    d = m.DEFAULTS
    for k in ("conn_offset_usd", "conn_log_mu", "conn_price_slope", "conn_price_mid"):
        assert normalise(d[k]) == d[k], k  # as a run stores it
    assert d["conn_offset_usd"] == pytest.approx(10.0 * CPI14, abs=1e-12)
    assert d["conn_offset_usd"] == pytest.approx(13.599241, abs=1.5e-6)
    assert d["conn_log_mu"] == pytest.approx(4.8671 + np.log(CPI14), abs=5e-9)
    assert d["conn_log_mu"] == pytest.approx(5.174529, abs=5e-7)
    assert d["conn_price_mid"] == pytest.approx(46.2918, abs=5e-5)
    assert d["conn_price_slope"] == pytest.approx(0.0091807, abs=5e-8)
    # the slope in log P, the tops and the plateau are as they were
    assert (d["conn_log_slope"], d["conn_top"], d["conn_price_top"]) == (3.2556, 0.95, 1.571)
    assert d["plateau"] == 0.80
    # the inverted draw is the 2014 one at 2025 prices
    u = np.linspace(0.001, 0.799, 799)
    a, s_, mu = 0.95, 3.2556, 4.8671
    w14 = np.exp(mu + np.log(a / u - 1.0) / s_) - 10.0
    assert np.max(np.abs(m.wtp_at_quantile(u) / (w14 * CPI14) - 1.0)) < 5e-9
    for k in ("conn_offset_usd", "conn_log_mu", "conn_price_slope", "conn_price_mid"):
        basis = m.PARAMS[k].basis
        assert "2025 prices" in basis and "1.359924" in basis, k
        assert "USD2014 to USD2025" in basis, k


def test_the_wiring_is_usd_145_at_2025_prices() -> None:
    """USD 145; the note keeps Ruhinduka et al.'s comparison."""
    assert m.DEFAULT_WIRING_USD == 145.0 == m.DEFAULTS["wiring_usd"]
    assert m.Offer(tariff_usd_per_kwh=0.1).wiring_usd == 145.0
    basis = m.PARAMS["wiring_usd"].basis
    assert "USD 145 at 2025 prices" in basis and "a placeholder" in basis
    assert "8.8 times the connection fees households paid" in basis


def test_the_budgets_are_amdas_2023_money_times_d23() -> None:
    """The medians, the calibration tariffs, the ARPU targets and the bounds, all times d23 =
    1.056583 together; the realisation factor stays 1."""
    assert m.USD2023_TO_USD2025 == CPI23
    before = {
        "low": {"ESA": 4.69, "WCA": 4.73},
        "central": {"ESA": 7.74, "WCA": 7.80},
        "high": {"ESA": 11.73, "WCA": 11.82},
    }
    for bundle, regions in before.items():
        now = m.BUNDLES[bundle]["monthly_median_usd"].value
        assert normalise(now) == now, bundle  # as a run stores it
        for region, old in regions.items():
            assert now[region] == pytest.approx(old * CPI23, rel=5e-9), (bundle, region)
        assert "1.056583" in m.BUNDLES[bundle]["monthly_median_usd"].basis
    d = m.DEFAULTS
    pairs = {
        "calibration_tariff_usd_kwh": {"ESA": 0.40, "WCA": 0.25},
        "arpu_target_usd_month": {"ESA": 2.5, "WCA": 2.0},
    }
    for k, regions in pairs.items():
        assert normalise(d[k]) == d[k], k
        for region, old in regions.items():
            assert d[k][region] == pytest.approx(old * CPI23, rel=5e-9), (k, region)
    assert d["monthly_min_usd"] == pytest.approx(0.5 * CPI23, rel=5e-9)
    assert d["monthly_max_usd"] == pytest.approx(50.0 * CPI23, rel=5e-9)
    assert d["realisation_factor"] == 1.0
    for k in ("calibration_tariff_usd_kwh", "arpu_target_usd_month", "monthly_min_usd"):
        basis = m.PARAMS[k].basis
        assert "2025 prices" in basis and "1.056583" in basis, k
    # every money figure of the fit times d23 together: the same kWh, ARPU times d23
    rng = np.random.default_rng(3)
    n = 50_000
    wealth = rng.random(n)
    z = rng.standard_normal((1, n))
    desired = rng.integers(0, 5, (1, n))

    def fit(scale: float) -> tuple[np.ndarray, float]:
        p = {
            **d,
            "monthly_min_usd": d["monthly_min_usd"] * scale,
            "monthly_max_usd": d["monthly_max_usd"] * scale,
        }
        tariff = d["calibration_tariff_usd_kwh"]["ESA"] * scale
        median = m.BUNDLES["central"]["monthly_median_usd"].value["ESA"] * scale
        mult = np.exp(float(p["wealth_slope"]) * (wealth - 0.5))
        month = np.clip(
            median * mult[None, :] * np.exp(float(p["monthly_sigma"]) * z),
            p["monthly_min_usd"],
            p["monthly_max_usd"],
        )
        offer = m.Offer(tariff_usd_per_kwh=tariff)
        dec = m.decide(offer, np.full((1, n), np.inf), month, desired, np.zeros((1, n), bool), p)
        return dec.kwh_month, float(m.arpu(offer, dec)[0])

    kwh25, arpu25 = fit(1.0)
    kwh23, arpu23 = fit(1.0 / CPI23)
    assert np.array_equal(kwh25, kwh23)
    assert arpu25 == pytest.approx(arpu23 * CPI23, rel=1e-9)


def test_take_up_never_passes_the_plateau() -> None:
    free = m.Offer(tariff_usd_per_kwh=0.1, connection_fee_usd=0.0, wiring_usd=0.0)
    assert _shares(free) == pytest.approx(0.80, abs=0.005)
    r = _run(free.model_copy(update={"instalment_months": 24}), draws=100)
    band = r.bundles["central"].connection_share.band
    assert band is not None and band.p90 <= 0.80 + 1e-9


def test_legacy_instalment_uplift_is_a_separate_sensitivity() -> None:
    """The old 1.5 uplift remains an explicit sensitivity, not the central offer."""
    legacy = {**m.DEFAULTS, "instalment_wtp_multiplier": 1.5}
    gains = {}
    # the prices at 2014's, the experiment's, and at 2025's as the curve holds them
    for price in (0.0, 50.0, 115.0, 171.0, 284.0, 398.0):
        fee = price * CPI14
        upfront = m.Offer(tariff_usd_per_kwh=0.1, connection_fee_usd=fee, wiring_usd=0.0)
        twelve = upfront.model_copy(update={"instalment_months": 12})
        a, b = _shares(upfront, p=legacy), _shares(twelve, p=legacy)
        assert b >= a - 1e-12
        # the pure decision holds the plateau up to sampling (200,000 draws); the site run
        # holds it in every draw (test_take_up_never_passes_the_plateau)
        assert b <= float(m.DEFAULTS["plateau"]) + 0.003
        gains[price] = b - a
    assert gains[0.0] == pytest.approx(0.0, abs=1e-9)  # already at the plateau
    steepest = max(gains, key=lambda k: gains[k])
    assert steepest in (115.0, 171.0), gains
    assert gains[steepest] > 2 * gains[398.0]
    # the multiplier rises with the term to its value at 12 months
    assert m.instalment_multiplier(0) == 1.0
    assert m.instalment_multiplier(6, legacy) == pytest.approx(1.25)
    assert m.instalment_multiplier(12, legacy) == m.instalment_multiplier(36, legacy) == 1.5


def _population(region: str, bundle: str = "central", n: int = 200_000) -> dict:
    """The fit's figures on a large synthetic population at the region's residential
    tariff, as library/block3_calibration.py computes them."""
    p = m.DEFAULTS
    tariff = by_region(p["calibration_tariff_usd_kwh"], region)
    median = by_region(m.BUNDLES[bundle]["monthly_median_usd"].value, region)
    rng = np.random.default_rng(7)
    wealth = rng.random(n)
    offer = m.Offer(tariff_usd_per_kwh=tariff)
    month = m.draw_monthly_wtp(rng, (1, n), median, wealth, p)
    desired = m.DefaultHouseholdSource().draw(rng, 1, n, wealth, None, region=region).desired_level
    dec = m.decide(offer, np.full((1, n), np.inf), month, desired, np.zeros((1, n), bool), p)
    c = dec.connected[0]
    kwh = dec.kwh_month[0][c]
    return {
        "arpu": float(m.arpu(offer, dec)[0]),
        "pass": float(c.mean()),
        "mean": float(kwh.mean()),
        "median": float(np.median(kwh)),
        "on_25w": float((dec.level[0][c] == 0).mean()),
        "kwh_25w": float(offer.monthly_kwh()[0]),
    }


def test_levels_and_medians_fit_amda_eastern_and_southern() -> None:
    """Desired levels and the monthly median fitted jointly to AMDA 2024 at USD 0.40: ARPU USD 2.5
    (table 8) and 6 kWh a month (table 7) cannot both hold (ARPU is kWh times tariff), so each is
    missed by about 2%; the median customer is on the 25 W level, about 3 kWh a month (p. 53).
    AMDA's money at 2023 prices, the model's at 2025's: tariff, ARPU and medians times d23, the kWh
    as they were."""
    shares = m.DefaultHouseholdSource().shares("ESA")
    assert sum(shares) == pytest.approx(1.0) and shares[0] > 0  # tier 1 can be desired
    assert shares[0] + shares[1] == pytest.approx(0.77)  # Masselus et al. 2025
    f = _population("ESA")
    assert f["arpu"] == pytest.approx(2.45 * CPI23, abs=0.01)
    assert f["mean"] == pytest.approx(6.12, abs=0.03)
    assert abs(f["arpu"] / (2.5 * CPI23) - 1) < 0.025 and abs(f["mean"] / 6.0 - 1) < 0.025
    assert f["on_25w"] >= 0.5 and f["median"] == pytest.approx(f["kwh_25w"])
    assert f["median"] == pytest.approx(3.0, abs=0.1)
    assert f["pass"] > 0.99


def test_western_and_central_fits_its_own_figures() -> None:
    """Western and Central refitted on its own AMDA 2024 figures at USD 0.25 (ARPU USD 2.0, table 8;
    8.1 kWh, table 7), without the p. 53 median, the 77/23 split kept. The two figures pin only the
    mean (8.05 kWh, each missed by 0.6%), so its central median is held at the Eastern and Southern
    one."""
    shares = m.DefaultHouseholdSource().shares("WCA")
    assert sum(shares) == pytest.approx(1.0) and shares[0] + shares[1] == pytest.approx(0.77)
    assert shares[2:] == m.DefaultHouseholdSource().shares("ESA")[2:]
    f = _population("WCA")
    assert f["arpu"] == pytest.approx(2.012 * CPI23, abs=0.01)
    assert f["mean"] == pytest.approx(8.05, abs=0.04)
    assert abs(f["arpu"] / (2.0 * CPI23) - 1) < 0.01 and abs(f["mean"] / 8.1 - 1) < 0.01
    central = m.BUNDLES["central"]["monthly_median_usd"].value
    assert central["WCA"] == pytest.approx(central["ESA"], abs=0.1)  # type: ignore[index]


@pytest.mark.parametrize(("region", "target"), [("ESA", 2.45 * CPI23), ("WCA", 2.01 * CPI23)])
def test_central_arpu_at_a_site_follows_the_fit(region: str, target: float) -> None:
    """The fitted revenue per user of the region, in 2023 prices."""
    r = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(n=600),
            offer=OFFER,
            bundles=("low", "central", "high"),
            region=region,
        )
    )
    arpu = {k: float(b.arpu_at_calibration_tariff.value) for k, b in r.bundles.items()}
    assert arpu["central"] == pytest.approx(target, abs=0.1), arpu
    assert arpu["low"] < arpu["central"] < arpu["high"]
    # the run's own ARPU is the bill at its tariff
    b = r.bundles["central"]
    assert float(b.arpu_usd_month.value) == pytest.approx(
        float(b.kwh_per_connection_month.value) * OFFER.tariff_usd_per_kwh, rel=0.02
    )
    # the offer's levels, 25 W first, with the connected households on each
    assert list(b.level_shares) == ["25 W", "50 W", "100 W", "200 W", "500 W"]
    assert sum(b.level_shares.values()) == pytest.approx(1.0, abs=1e-3)


def test_who_pays_the_wiring() -> None:
    """Household (the default), operator or subsidised."""
    base = m.Offer(tariff_usd_per_kwh=0.1, connection_fee_usd=20.0)
    assert base.wiring_payer == m.WiringPayer.HOUSEHOLD
    assert base.effective_price() == pytest.approx(165.0)
    op = base.model_copy(update={"wiring_payer": m.WiringPayer.OPERATOR})
    assert op.effective_price() == pytest.approx(20.0)
    assert op.wiring_split() == (0.0, 145.0, 0.0)
    sub = base.model_copy(
        update={"wiring_payer": m.WiringPayer.SUBSIDISED, "wiring_subsidy_share": 0.4}
    )
    assert sub.effective_price() == pytest.approx(20.0 + 87.0)
    assert sum(sub.wiring_split()) == pytest.approx(145.0)
    shares = {
        payer: _run(base.model_copy(update={"wiring_payer": payer}), draws=80)
        .bundles["central"]
        .connection_share.value
        for payer in m.WiringPayer
    }
    assert shares[m.WiringPayer.OPERATOR] >= shares[m.WiringPayer.SUBSIDISED]
    assert shares[m.WiringPayer.SUBSIDISED] >= shares[m.WiringPayer.HOUSEHOLD]
    r = _run(op, draws=40)
    assert r.offer["wiring_operator_usd"].value == 145.0
    assert r.offer["wiring_household_usd"].value == 0.0
    assert r.offer["effective_price_usd"].value == 20.0


def test_wiring_default_and_edits_carry_their_tags() -> None:
    offer = m.Offer(tariff_usd_per_kwh=0.1, connection_fee_usd=0.0)
    r = _run(offer, draws=40)
    assert r.offer["wiring_usd"].value == 145.0 and r.offer["wiring_usd"].tag.value == "default"
    edited = _run(offer, draws=40, assumptions={"block3.wiring_usd": 60.0})
    assert edited.offer["wiring_usd"].value == 60.0
    assert edited.offer["wiring_usd"].tag.value == "user"
    assert edited.parameters["wiring_usd"].tag.value == "user"
    quoted = _run(
        offer, draws=40, assumptions={"block3.wiring_usd": {"value": 80.0, "measured": True}}
    )
    assert quoted.offer["wiring_usd"].tag.value == "measured"
    # the offer's own wiring wins over the default and is the user's
    own = _run(offer.model_copy(update={"wiring_usd": 30.0}), draws=40)
    assert own.offer["wiring_usd"].value == 30.0 and own.offer["wiring_usd"].tag.value == "user"


def test_price_logistic_sensitivity_runs() -> None:
    r = _run(OFFER, draws=60, assumptions={"block3.conn_curve": "price"})
    assert r.connection_curve["curve"] == "price"
    assert r.connection_curve["largest_miss_points"] <= 3.0
    base = _run(OFFER, draws=60)
    assert base.connection_curve["largest_miss_points"] <= 3.0
    shares = (
        r.bundles["central"].connection_share.value,
        base.bundles["central"].connection_share.value,
    )
    assert shares[0] != shares[1]


def test_zero_willingness_gives_zero_connections_and_a_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(m.PARAMS, "monthly_min_usd", m.param(0.0, "USD/month", "test"))
    monkeypatch.setitem(m.PARAMS, "monthly_max_usd", m.param(0.0, "USD/month", "test"))
    r = _run(OFFER)
    assert r.bundles["central"].connected_households.value == 0
    assert any("no household connects" in w for w in r.warnings)


def test_fully_electrified_and_public_only_sites_run() -> None:
    served_all = _village(n=50, served=47)
    r = _run(OFFER, served_all)
    assert r.already_served.value == 47
    public_only = _village(n=20, residential=False)
    r2 = _run(OFFER, public_only)
    assert r2.bundles["central"].public_facilities == 3
    assert r2.bundles["central"].households_residential.value == 0


def test_determinism_same_seed_same_output() -> None:
    a = _run(OFFER, bundles=("low", "central", "high"), draws=60)
    b = _run(OFFER, bundles=("low", "central", "high"), draws=60)
    assert digest(a) == digest(b)


def test_bundles_are_ordered_and_bands_hold() -> None:
    r = _run(OFFER, bundles=("low", "central", "high"))
    low, central, high = (
        r.bundles[k].connected_households.value for k in ("low", "central", "high")
    )
    assert low <= central <= high
    for bundle in r.bundles.values():
        b = bundle.connected_households.band
        assert b.p10 <= b.p50 <= b.p90
        y1, y3 = bundle.by_year[0], bundle.by_year[2]
        assert y1.connected.p50 == pytest.approx(0.6 * y3.connected.p50, rel=1e-6)  # the ramp
        assert len(bundle.by_year) == 20
        assert bundle.by_year[0].peak_kw_with_margin_and_losses.p50 > bundle.by_year[0].peak_kw.p50


def test_cost_reflective_mode_says_it_needs_blocks_7_to_9() -> None:
    with pytest.raises(m.CostReflectiveNotAvailable):
        _run(m.Offer(mode="cost_reflective", tariff_usd_per_kwh=0.3))


def test_curve_inverts_to_the_capped_take_up() -> None:
    rng = np.random.default_rng(1)
    draws = m.draw_connection_wtp(rng, (1, 200_000))
    for price in (0.0, 60.0, 115.0, 200.0, 350.0):
        assert np.mean(draws >= price) == pytest.approx(float(m.takeup_capped(price)), abs=0.01)


def test_household_jitter_keeps_the_twin_count_as_the_mean() -> None:
    """One more or one fewer household per building and draw, symmetric, so the
    demand side does not add households the twin did not find."""
    fs = _village(n=400, public=0)
    twin = int(fs.column("households").sum())
    r = _run(m.Offer(tariff_usd_per_kwh=0.2), fs, draws=400)
    band = r.bundles["central"].households_residential.band
    assert band is not None
    assert abs(band.p50 - twin) / twin < 0.02


def test_pinned_building_always_holds_a_connection() -> None:
    fs = _village(n=60, public=0)
    offer = m.Offer(tariff_usd_per_kwh=5.0, connection_fee_usd=500.0)  # nobody can afford it
    r = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs,
            offer=offer,
            bundles=("central",),
            draws=100,
            seed=1,
            pinned={"b0005": True},
        )
    )
    row = next(b for b in r.bundles["central"].buildings if b.id == "b0005")
    assert row.connection_probability == 1.0


def test_plateau_check_says_what_bound_the_run() -> None:
    """Take-up before and after the per-draw trim, the draws trimmed, and whether the run is
    plateau-bound or offer-bound."""
    op = m.Offer(tariff_usd_per_kwh=0.14, wiring_payer=m.WiringPayer.OPERATOR)
    check = _run(op, draws=100).bundles["central"].plateau_check
    assert check["bound"] == "plateau"
    assert check["share_offer_only"].p50 > 0.8
    assert check["share_after_trim"].p90 <= 0.8 + 1e-9
    assert check["share_before_trim"].p50 >= check["share_after_trim"].p50
    assert 0 <= check["draws_trimmed"] <= 100
    hh = _run(m.Offer(tariff_usd_per_kwh=0.14), draws=100).bundles["central"].plateau_check
    assert hh["bound"] == "offer" and hh["draws_trimmed"] == 0
    assert hh["share_before_trim"] == hh["share_after_trim"]


def test_a_bundle_does_not_depend_on_its_companions() -> None:
    alone = _run(OFFER, bundles=("central",), draws=60).bundles["central"]
    beside = _run(OFFER, bundles=("low", "central", "high"), draws=60).bundles["central"]
    assert alone.model_dump() == beside.model_dump()


def test_pinned_public_facilities_join_on_the_placeholders() -> None:
    """A health centre and three schools the twin did not find, pinned with their source, connected
    on block 3's placeholders and tagged U."""
    src = "Come Zebra et al. 2026"
    fs = _village(n=80, public=0)
    base = _run(OFFER, fs=fs, draws=50).bundles["central"]
    pins = (Pin(kind="health", source=src), Pin(kind="school", count=3, source=src))
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, draws=50, pins=pins)
    ).bundles["central"]
    assert base.public_facilities == 0 and r.public_facilities == 4
    health = prof.FACILITY_KWH_DAY["health"].value
    school = prof.FACILITY_KWH_DAY["school"].value
    assert r.public_kwh_day.value == pytest.approx(health + 3 * school)
    assert [f.kind for f in r.pinned_facilities] == ["health", "school", "school", "school"]
    assert all(f.tag.value == "user" and f.source == src for f in r.pinned_facilities)
    # households decide as before; the public load is on top
    assert r.connected_households.value == base.connected_households.value
    assert r.by_year[0].public_kwh == pytest.approx((health + 3 * school) * 365.0)


def test_a_pin_read_off_a_map_keeps_its_precision() -> None:
    """Points read off Come Zebra et al. 2026 Fig. 4 are good to about 500 m, and the pinned
    facility says so. A pin without a point has no precision."""
    src = "Come Zebra et al. 2026 Fig. 4"
    pins = (
        Pin(kind="health", source=src, lon=34.731, lat=-23.058, precision_m=500),
        Pin(kind="admin", source="Come Zebra et al. 2026"),
    )
    fs = _village(n=30, public=0)
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, draws=20, pins=pins)
    ).bundles["central"]
    health, admin = r.pinned_facilities
    assert (health.lon, health.lat, health.precision_m) == (34.731, -23.058, 500)
    assert health.tag.value == "user" and health.source == src
    assert admin.lon is None and admin.precision_m is None
    with pytest.raises(ValueError, match="greater than 0"):
        Pin(kind="school", source=src, precision_m=0)


def test_the_tariff_shows_in_local_currency_only_as_set() -> None:
    """Tariffs are set in the country's currency. The offer shows the local figure only where a
    source gives it, says it is pending otherwise, and never shows a figure converted from USD as
    the tariff."""
    fs = _village(n=40)

    def local(offer: m.Offer = OFFER, **kw: object) -> dict:
        base: dict = {"offer_is_default": True, "currency": "MZN", "fx_per_usd": 63.82}
        inp = DemandInputs(
            site_id="s", aoi_hash="h", buildings=fs, offer=offer, draws=20, **{**base, **kw}
        )
        return run_demand(inp).offer["local"]

    pending = local(offer_source="Come Zebra et al. 2026")
    assert pending["label"] == "USD 0.14 (Come Zebra et al. 2026). MZN value pending source"
    assert pending["status"] == "MZN value pending source" and "tariff_per_kwh" not in pending
    edm = m.Offer(tariff_usd_per_kwh=0.104, connection_fee_usd=0.0)
    as_set = local(edm, offer_source="EDM domestic tariff", offer_local_per_kwh=6.63)
    assert as_set["label"] == "USD 0.104 (EDM domestic tariff), MZN 6.63/kWh as set"
    assert as_set["tariff_per_kwh"].value == 6.63
    assert as_set["tariff_per_kwh"].unit == "MZN/kWh"
    mine = local(offer_is_default=False)
    assert mine == {"label": "USD 0.14 (your offer)", "status": "the offer is set in USD"}


def test_the_consumption_elasticity_is_off_by_default_and_scales_kwh() -> None:
    """An optional intensive-margin elasticity on household kWh relative to the calibration tariff
    (Lukuyu et al. 2021: -1.2, with their caution)."""
    fs = _village(n=200)
    off = _run(OFFER, fs=fs, draws=50).bundles["central"]
    on = _run(OFFER, fs=fs, draws=50, assumptions={"block3.consumption_elasticity": -1.2})
    b = on.bundles["central"]
    factor = (0.14 / (0.40 * CPI23)) ** -1.2  # ESA's calibration tariff at 2025 prices
    assert m.DEFAULTS["consumption_elasticity"] == 0.0
    # the same households connect; each uses more at the lower tariff
    assert b.connected_households.value == off.connected_households.value
    assert b.kwh_per_connection_month.value == pytest.approx(
        off.kwh_per_connection_month.value * factor,
        rel=1e-3,  # type: ignore[operator]
    )
    # at the calibration tariff itself nothing changes
    assert b.arpu_at_calibration_tariff.value == pytest.approx(
        off.arpu_at_calibration_tariff.value,
        rel=1e-6,  # type: ignore[arg-type]
    )


def test_facilities_from_official_lists_scale_by_classrooms_and_class() -> None:
    fs = _village(n=60, public=2)
    n = len(fs)
    cols = dict(fs.columns)
    school, health = "ingd-schools@2022-12-22", "misau-health-facilities@2019-03-21"
    src = np.full(n, None, dtype=object)
    src[[0, 2]], src[1] = school, health
    rooms = np.full(n, np.nan)
    rooms[0] = 12.0
    fclass = np.full(n, None, dtype=object)
    fclass[0], fclass[1] = "primary, complete (EP1 and EP2)", "Hospital Rural"
    part = np.zeros(n, dtype=bool)
    part[2] = True  # the listed school's second block
    cols["class"] = cols["class"].copy()
    cols["subtype"] = cols["subtype"].copy()
    cols["class"][2], cols["subtype"][2] = "public", "school"
    lon = 34.0 + 0.001 * np.arange(n)
    lat = np.full(n, -24.0)
    cols |= {
        "class_source": src,
        "classrooms": rooms,
        "facility_class": fclass,
        "facility_name": np.full(n, None, dtype=object),
        "facility_part": part,
        "lon": lon,
        "lat": lat,
    }
    listed_fs = FeatureSet(geometry=fs.geometry, columns=cols)
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=listed_fs, offer=OFFER, draws=50)
    ).bundles["central"]
    listed = {f.kind: f for f in r.listed_facilities}
    school_kwh = prof.FACILITY_KWH_DAY["school"].value * 12 / 4
    health_kwh = prof.FACILITY_KWH_DAY["health"].value * 8
    assert listed["school"].kwh_day == pytest.approx(school_kwh)
    assert listed["school"].basis == "12 classrooms against 4"
    assert listed["health"].kwh_day == pytest.approx(health_kwh)
    assert listed["health"].basis == "Hospital Rural, x8"
    assert {f.tag.value for f in listed.values()} == {"default"}
    assert r.public_facilities == 2  # the school's second block is not a facility of its own
    assert r.public_kwh_day.value == pytest.approx(school_kwh + health_kwh)
    # the user's pin of a health unit 100 m from the listed one, good to 500 m, stands for it
    pins = (Pin(kind="health", source="user", lon=34.002, lat=-24.0, precision_m=500.0),)
    rp = run_demand(
        DemandInputs(
            site_id="s", aoi_hash="h", buildings=listed_fs, offer=OFFER, draws=50, pins=pins
        )
    ).bundles["central"]
    assert [f.kind for f in rp.listed_facilities] == ["school"]
    assert rp.public_facilities == 2 and [f.kind for f in rp.pinned_facilities] == ["health"]
    assert "counted once, as the pin" in (rp.public_kwh_day.note or "")


def test_a_listed_hospital_takes_the_inpatient_shape_whatever_its_footprint() -> None:
    """Its class now names RAMP's 24/7 inpatient shape, HF_T3; its energy is still its class's; an
    unlisted health building keeps the footprint's rule, and a listed centre takes its class's
    shape."""
    arch = _archetypes()
    assert prof.facility_year_shape(arch, "health", "small", "Hospital Rural")[1] == "HF_T3"
    assert prof.facility_year_shape(arch, "health", "tiny", "Hospital Provincial")[1] == "HF_T3"
    assert prof.facility_year_shape(arch, "health", "small", "Centro de Saúde Rural I")[1] == (
        "HF_T1"
    )
    assert prof.facility_year_shape(arch, "health", "large", None)[1] == "HF_T2"
    assert prof.facility_year_shape(arch, "school", "small", "Hospital Rural")[1] == "SCH_T1"
    # through block 3: the listed hospital's building keeps its class's energy, on HF_T3
    fs = _village(n=60, public=2)
    n = len(fs)
    cols = dict(fs.columns)
    cols["subtype"] = cols["subtype"].copy()
    cols["subtype"][0] = cols["subtype"][1] = "health"
    src = np.full(n, None, dtype=object)
    src[0] = src[1] = "misau-health-facilities@2019-03-21"
    fclass = np.full(n, None, dtype=object)
    fclass[0], fclass[1] = "Hospital Rural", "Posto de Saúde"
    cols |= {
        "class_source": src,
        "classrooms": np.full(n, np.nan),
        "facility_class": fclass,
        "facility_name": np.full(n, None, dtype=object),
        "facility_part": np.zeros(n, dtype=bool),
        "lon": 34.0 + 0.001 * np.arange(n),
        "lat": np.full(n, -24.0),
    }
    r = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=FeatureSet(geometry=fs.geometry, columns=cols),
            offer=OFFER,
            draws=50,
            archetypes=arch,
        )
    )
    shapes = r.load_shapes["facilities"]
    assert shapes["health: Hospital Rural"] == "HF_T3"
    # the listed Posto takes its class's day shape, HF_T1, whatever its footprint
    assert shapes["health: Posto de Saúde"] == "HF_T1"
    listed = {f.basis: f for f in r.bundles["central"].listed_facilities}
    assert listed["Hospital Rural, x8"].kwh_day == pytest.approx(
        prof.FACILITY_KWH_DAY["health"].value * 8
    )
    # HF_T3 runs through the night where HF_T1 does not
    night = [h for h in range(8760) if h % 24 in (0, 1, 2, 3)]
    t3, t1 = arch.facility_shape("HF_T3"), arch.facility_shape("HF_T1")
    assert t3[night].sum() > t1[night].sum()


def test_an_institutional_compound_reaches_block_3_with_its_buildings_and_area() -> None:
    """The compound's building count and roofed area come to block 3 beside its customer's load,
    which stays on the seed's own footprint (the rule the facilities ran on before)."""
    fs = _village(n=60, public=1)
    n = len(fs)
    cols = dict(fs.columns)
    before = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, draws=50)
    ).bundles["central"]
    role = np.full(n, "", dtype=object)
    role[0] = "seed"
    cols |= {
        "institution_role": role,
        "institution_buildings": np.where(role == "seed", 9, 0).astype(np.int64),
        "institution_area_m2": np.where(role == "seed", 640.0, 0.0),
    }
    r = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=FeatureSet(geometry=fs.geometry, columns=cols),
            offer=OFFER,
            draws=50,
        )
    ).bundles["central"]
    assert [(c.id, c.kind, c.buildings, c.area_m2) for c in r.compounds] == [
        ("b0000", "school", 9, 640.0)
    ]
    assert r.compounds[0].size_class == str(fs.column("size_class")[0])
    assert r.public_kwh_day.value == before.public_kwh_day.value
    assert not before.compounds


def _residential_rows(fs: FeatureSet, assumptions: dict | None = None) -> dict[str, tuple]:
    r = _run(OFFER, fs, draws=100, assumptions=assumptions).bundles["central"]
    return {
        b.id: (b.connection_probability, b.kwh_day, b.modal_level_w)
        for b in r.buildings
        if b.customer_class == "residential"
    }


def test_a_building_keeps_its_draws_whatever_the_other_buildings() -> None:
    """Draws are keyed by building and household, not by position: the buildings in another order,
    or a house an official list makes the school, leave every other building's households with the
    same numbers."""
    fs = _village(n=300, public=0)
    base = _residential_rows(fs)
    assert len({v[0] for v in base.values()}) > 10  # the rows differ, so equal is a test
    order = np.arange(len(fs.geometry))[::-1]
    backwards = FeatureSet(
        geometry=fs.geometry[order], columns={k: v[order] for k, v in fs.columns.items()}
    )
    assert _residential_rows(backwards) == base
    # the wealth score is the footprint's percentile within the site, so it moves a
    # little for every building when one leaves: with its slope at 0 only the draws
    # could move the others
    flat = {"block3.wealth_slope": 0.0}
    before = _residential_rows(fs, flat)
    cols = {k: v.copy() for k, v in fs.columns.items()}
    cols["class"][150], cols["subtype"][150], cols["households"][150] = "public", "school", 0
    school = _residential_rows(FeatureSet(geometry=fs.geometry, columns=cols), flat)
    assert school == {k: v for k, v in before.items() if k != "b0150"}


def _homesteads(fs: FeatureSet, members: int) -> FeatureSet:
    """The village as homesteads: one household to each residential building, each the meter
    building of a homestead of `members` buildings."""
    cols = dict(fs.columns)
    res = cols["class"] == "residential"
    cols["households"] = np.where(res, 1, 0).astype(np.int64)
    cols["households_fixed"] = res
    cols["homestead_buildings"] = np.full(len(fs), members, dtype=np.int64)
    cols["homestead_area_m2"] = cols["area_m2"] * members
    return FeatureSet(geometry=fs.geometry, columns=cols)


def test_a_homestead_holds_one_household_in_every_draw() -> None:
    fs = _homesteads(_village(n=300, public=0), members=3)
    band = _run(m.Offer(tariff_usd_per_kwh=0.2), fs).bundles["central"].households_residential.band
    assert band is not None
    assert band.p10 == band.p50 == band.p90 == 300


def test_wiring_a_homesteads_other_buildings_lowers_take_up_unless_the_operator_pays() -> None:
    """By default the meter and the wiring go to the main house only; USD 25 for each other building
    is the named sensitivity, which lowers take-up where the household pays the wiring and not where
    the operator does."""
    one = _homesteads(_village(n=300, public=0), members=1)
    five = _homesteads(_village(n=300, public=0), members=5)
    at_25 = {"block3.wiring_extra_building_usd": m.WIRING_EXTRA_SENSITIVITY_USD}

    def connected(offer: m.Offer, fs: FeatureSet, edits: dict | None = None) -> float:
        band = _run(offer, fs, assumptions=edits).bundles["central"].connected_households.band
        assert band is not None
        return float(band.p50)

    household_pays = m.Offer(tariff_usd_per_kwh=0.2, connection_fee_usd=20.0)
    assert m.PARAMS["wiring_extra_building_usd"].value == 0.0
    assert connected(household_pays, five) == connected(household_pays, one)
    assert connected(household_pays, five, at_25) < connected(household_pays, one, at_25)
    operator_pays = m.Offer(
        tariff_usd_per_kwh=0.2, connection_fee_usd=20.0, wiring_payer="operator"
    )
    assert connected(operator_pays, five, at_25) == connected(operator_pays, one, at_25)
    # the sensitivity line, on the same draws: what USD 25 each would do, and the way back
    b = _run(household_pays, five).bundles["central"]
    s = b.sensitivities["wiring_extra_building"]
    assert s["wiring_extra_building_usd"] == 25.0
    assert s["edits"] == at_25
    assert s["connected_p50"] == connected(household_pays, five, at_25)
    assert s["connected_p50"] < s["connected_p50_run"] == connected(household_pays, five)
    back = _run(household_pays, five, assumptions=at_25).bundles["central"].sensitivities
    assert back["wiring_extra_building"]["wiring_extra_building_usd"] == 0.0
    assert not _run(household_pays, one).bundles["central"].sensitivities  # one building each


def _site_wealth(fs: FeatureSet, missing: int = 0):  # type: ignore[no-untyped-def]
    """Every building in one of two cells of a small country, its footprint rank the
    order of its area (the cell's residential buildings are the village's own)."""
    from gisele.core import wealth as cw

    rwi = np.array([-0.6, -0.3, 0.2, 0.8])
    persons = np.array([400.0, 300.0, 200.0, 100.0])
    rural = np.array([400.0, 300.0, 0.0, 0.0])
    p_cell, place = cw.weighted_mid_percentile(rwi, persons)
    m_, w_all, w_rural = cw.national_histogram(p_cell, persons, rural)
    nat = cw.NationalWealth(m_, w_all, w_rural, 1000.0, 700.0, 4)
    ids = fs.column("id").astype(str)
    area = fs.column("area_m2").astype(float)
    cell = np.arange(len(ids)) % 2  # alternate between the two poorest cells
    q = np.empty(len(ids))
    for c in (0, 1):
        sel = cell == c
        q[sel] = cw.mid_ranks(np.sort(area[sel]), area[sel])
    keep = np.arange(len(ids)) >= missing
    return cw.SiteWealthInputs(
        ids=ids[keep],
        rwi=rwi[cell][keep],
        err=np.full(int(keep.sum()), 0.38),
        p_cell=p_cell[cell][keep],
        q=q[keep],
        cell_note=np.full(int(keep.sum()), "own cell", dtype=object),
        national=nat,
        place=place,
    ), cw.scores(p_cell[cell][keep], q[keep], nat, 0.5)


def test_the_wealth_score_is_the_rural_percentile_from_the_index() -> None:
    """The score is the building's percentile among rural people, from its cell's index and its
    footprint's rank in the cell; a building with no cell keeps the rank within the site and the run
    says so; 'site' is the rank as without the wealth index."""
    fs = _village()
    inputs, sc = _site_wealth(fs)
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, wealth=inputs)
    )
    assert r.wealth is not None and r.wealth["source"] == "rwi"
    assert r.wealth["fallback_buildings"] == 0
    res = fs.column("class") == "residential"
    want = np.percentile(sc.rural[res], [10, 50, 90])
    assert r.wealth["rural_percentile"] == [round(float(x), 4) for x in want]
    # the poorest cells of the country: most of the village sits in the rural half's middle
    assert 0.2 < r.wealth["rural_percentile"][1] < 0.8
    inputs, _ = _site_wealth(fs, missing=10)
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, wealth=inputs)
    )
    assert r.wealth is not None and r.wealth["fallback_buildings"] == 7  # 3 of 10 are public
    assert any("no relative wealth index within two cells" in w for w in r.warnings)
    site = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs,
            offer=OFFER,
            wealth=inputs,
            assumptions={"block3.wealth_source": "site"},
        )
    )
    assert site.wealth == {"source": "site", "rule": "the footprint area's rank within the site"}
    plain = _run(OFFER, fs)
    assert digest(site.bundles["central"].model_dump()) == digest(
        plain.bundles["central"].model_dump()
    )


def test_the_households_consumption_is_at_block_2s_household_size() -> None:
    """Block 3 reads the persons per household block 2 resolved, the census lookup by default; under
    the named sensitivity (the DHS 2022-23) it is the read it made before, to the last digit; with
    no record (no census or survey for the country) it keeps the DHS read, as before."""
    from gisele.core import household_size as hsz
    from gisele.core import wealth as cw

    fs = _village()
    inputs, _ = _site_wealth(fs)
    dist = cw.ConsumptionDistribution(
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
    dhs = cw.HouseholdSize(mean=5.0, shares=(1.0,), label="Gaza", source="DHS 2022-23")
    base: dict = {
        "site_id": "s",
        "aoi_hash": "h",
        "buildings": fs,
        "offer": OFFER,
        "wealth": inputs,
        "consumption": dist,
        "household_size": dhs,
    }

    def consumption(**kw: object) -> dict:
        r = run_demand(DemandInputs(**base, **kw))  # type: ignore[arg-type]
        assert r.wealth is not None
        out: dict = r.wealth["consumption"]
        return out

    before = consumption()
    assert before["persons_per_household"] == 5.0
    assert before["persons_source"] == "Gaza, DHS 2022-23"
    sens = consumption(persons_per_household=hsz.from_survey(dhs, "rural"))
    for k in ("household_month_usd", "household_month_lcu", "per_person_usd_2017ppp_day"):
        assert sens[k] == before[k], k
    census = hsz.PersonsPerHousehold(
        value=3.92631056,
        tag=hsz.Tag.MEASURED,
        switch=hsz.CENSUS,
        basis="census",
        level="district",
        area="Chigubo",
        residence_basis="all",
        requested_residence="rural",
        source="INE 2017 census",
    )
    got = consumption(persons_per_household=census)
    assert got["persons_per_household"] == 3.92631056
    assert (got["persons_tag"], got["persons_level"], got["residence_basis"]) == (
        "measured",
        "district",
        "all",
    )
    assert got["persons_source"] == "Chigubo (district), INE 2017 census"
    assert got["per_person_usd_2017ppp_day"] == before["per_person_usd_2017ppp_day"]
    for a, b in zip(got["household_month_lcu"], before["household_month_lcu"], strict=True):
        assert a == pytest.approx(b * 3.92631056 / 5.0, abs=0.01)


def test_a_country_without_census_or_survey_reads_its_own_country_table_size() -> None:
    """Never where a resolved size or the survey has the country: there the read is as before, to
    the last digit."""
    from gisele.core import household_size as hsz
    from gisele.core import wealth as cw
    from gisele.core.types import Tag

    fs = _village()
    inputs, _ = _site_wealth(fs)
    dist = cw.ConsumptionDistribution(
        iso3="UGA",
        p=np.array([0.0, 0.5, 1.0]),
        ppp_lcu_per_usd=1221.0876,
        ppp_day=np.array([0.5, 2.7, 9.0]),
        cpi_ratio=1.3471,
        price_year=2025,
        fx_per_usd=3946.0,
        currency="UGX",
        survey="test PIP",
    )
    record = hsz.own(4.4, "the country table", "census", "rural").model_dump(mode="json")
    own = hsz.own_of(record, "2024 census 4.4 (4.7 in 2014); urban and rural unverified")
    assert own is not None and own.own and own.value == 4.4
    base: dict = {
        "site_id": "s",
        "aoi_hash": "h",
        "buildings": fs,
        "offer": OFFER,
        "wealth": inputs,
        "consumption": dist,
    }

    def wealth(**kw: object) -> dict:
        r = run_demand(DemandInputs(**base, **kw))  # type: ignore[arg-type]
        assert r.wealth is not None
        return r.wealth

    assert "consumption" not in wealth()  # before: no size, no household consumption
    got = wealth(own_household_size=own)["consumption"]
    assert got["persons_per_household"] == 4.4
    assert (got["persons_tag"], got["persons_level"]) == ("default", "country table")
    assert got["persons_source"] == (
        "the country table (country table), the country table's persons per household for "
        "the site's country: 2024 census 4.4 (4.7 in 2014); urban and rural unverified"
    )
    assert "the country table's persons per household for the site's country" in got["rule"]
    # a survey row or a resolved size comes first: the own value changes nothing there
    dhs = cw.HouseholdSize(mean=5.0, shares=(1.0,), label="Gaza", source="DHS 2022-23")
    assert wealth(household_size=dhs, own_household_size=own) == wealth(household_size=dhs)
    census = hsz.PersonsPerHousehold(
        value=3.9,
        tag=Tag.MEASURED,
        switch=hsz.CENSUS,
        basis="census",
        level="district",
        area="Chigubo",
        residence_basis="all",
        requested_residence="rural",
        source="INE 2017 census",
    )
    assert wealth(persons_per_household=census, own_household_size=own) == wealth(
        persons_per_household=census
    )


def test_no_building_with_a_consumption_per_person_gives_no_household_consumption() -> None:
    """Block 3 then emits no household consumption, with a warning, at a valid size, so block 9
    keeps the take-up rule. A non-finite resolved size gives none either."""
    from dataclasses import replace

    from gisele.core import household_size as hsz
    from gisele.core import wealth as cw
    from gisele.core.types import Tag

    fs = _village()
    inputs, _ = _site_wealth(fs)
    dist = cw.ConsumptionDistribution(
        iso3="UGA",
        p=np.array([0.0, 0.5, 1.0]),
        ppp_lcu_per_usd=1221.0876,
        ppp_day=np.array([0.5, 2.7, 9.0]),
        cpi_ratio=1.3471,
        price_year=2025,
        fx_per_usd=3946.0,
        currency="UGX",
        survey="test PIP",
    )
    record = hsz.own(4.4, "the country table", "census", "rural").model_dump(mode="json")
    own = hsz.own_of(record, "2024 census 4.4 (4.7 in 2014); urban and rural unverified")

    def run(**kw: object) -> DemandResult:
        return run_demand(
            DemandInputs(  # type: ignore[arg-type]
                site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, consumption=dist, **kw
            )
        )

    blank = replace(inputs, p_cell=np.full(len(inputs.p_cell), np.nan))
    r = run(wealth=blank, own_household_size=own)
    assert r.wealth is not None and "consumption" not in r.wealth
    assert any("no residential building has a consumption per person" in w for w in r.warnings)
    # the same site with its cells reads a usable consumption
    ok = run(wealth=inputs, own_household_size=own)
    assert ok.wealth is not None and cw.consumption_usable(ok.wealth["consumption"])
    assert not any("consumption per person" in w for w in ok.warnings)
    # a non-finite resolved size never reaches the read
    census = hsz.PersonsPerHousehold(
        value=float("nan"),
        tag=Tag.MEASURED,
        switch=hsz.CENSUS,
        basis="census",
        level="district",
        area="Chigubo",
        residence_basis="all",
        requested_residence="rural",
        source="INE 2017 census",
    )
    bad = run(wealth=inputs, persons_per_household=census)
    assert bad.wealth is not None and "consumption" not in bad.wealth


def test_own_of_hands_block_3_only_block_2s_own_value() -> None:
    """`own_of` is None for a census, survey or edited size and for no record; for block 2's
    own value it names the country table's note, or keeps the record's source without one."""
    from gisele.core import household_size as hsz
    from gisele.core.types import Tag

    assert hsz.own_of(None, "x") is None
    census = hsz.PersonsPerHousehold(
        value=3.9,
        tag=Tag.MEASURED,
        switch=hsz.CENSUS,
        basis="census",
        level="district",
        area="Chigubo",
        residence_basis="all",
        requested_residence="rural",
        source="INE 2017 census",
    )
    assert hsz.own_of(census.model_dump(mode="json"), "x") is None
    record = hsz.own(5.6, "the country table", "census", None).model_dump(mode="json")
    plain = hsz.own_of(record, None)
    assert plain is not None and plain.source == "the country table" and plain.value == 5.6
    assert hsz.used(record) is None  # blocks 3's other reads and block 4 keep their own


def test_a_non_finite_own_size_never_reaches_block_3() -> None:
    """NaN, infinity, zero or a negative hand over nothing."""
    import math

    from gisele.core import household_size as hsz

    for bad in (math.nan, math.inf, 0.0, -1.0):
        record = hsz.own(bad, "the country table", "census", None).model_dump(mode="json")
        assert hsz.own_of(record, "a note") is None, bad
    good = hsz.own(4.0, "the country table", "census", None).model_dump(mode="json")
    own = hsz.own_of(good, "a note")
    assert own is not None and own.value == 4.0


def test_a_homesteads_household_is_ranked_on_its_roofed_area_in_its_cell() -> None:
    """A homestead's household takes its homestead's rank in the index cell, its roofed area among
    the cell's homesteads, in place of its footprint's rank."""
    from dataclasses import replace

    from gisele.core import wealth as cw

    fs = _homesteads(_village(), members=3)
    inputs, _ = _site_wealth(fs)
    q_home = 1.0 - inputs.q  # the opposite order, to tell the two ranks apart
    inputs = replace(inputs, q_home=q_home)
    r = run_demand(
        DemandInputs(site_id="s", aoi_hash="h", buildings=fs, offer=OFFER, wealth=inputs)
    )
    res = fs.column("class") == "residential"
    want = cw.scores(inputs.p_cell, q_home, inputs.national, 0.5).rural
    assert r.wealth is not None and r.wealth["homestead_buildings"] == int(res.sum())
    assert r.wealth["rural_percentile"] == [
        round(float(x), 4) for x in np.percentile(want[res], [10, 50, 90])
    ]
