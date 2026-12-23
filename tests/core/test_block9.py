"""Block 9: the cash-flow model on a hand-built case.

Twenty years, a year-0 build of USD 300,000, running costs of USD 12,000 a year and a
battery replacement in year 10; 150 households connecting over three years, with
productive and public kWh beside them. Mozambique-like currency: MZN 63.82 per USD,
3% more inflation than the USD, the tariff fixed in local currency.
"""

from __future__ import annotations

import dataclasses
import itertools

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf

H = 20


def _demand(scale: float = 1.0) -> cf.Demand:
    hh = np.minimum(np.array([60.0, 120.0, 150.0] + [150.0] * (H - 3)), 150.0) * scale
    return cf.Demand(
        households=hh,
        kwh_residential=hh * 7.0 * 12.0,
        kwh_productive=np.full(H, 9000.0) * scale,
        kwh_public=np.full(H, 3000.0) * scale,
        connections=hh + 12.0,
    )


def _costs() -> cf.Costs:
    capex = np.zeros(H + 1)
    capex[0] = 300_000.0
    opex = np.r_[0.0, np.full(H, 12_000.0)]
    rep = np.zeros(H + 1)
    rep[10] = 40_000.0
    return cf.Costs(capex=capex, opex=opex, replacement=rep)


def _case(**kw: object) -> cf.Case:
    case = cf.Case(
        costs=_costs(),
        collection=cf.Collection(),
        currency=cf.Currency(fx0=63.82, inflation_usd=0.02, inflation_differential=0.03),
        finance=cf.Finance(
            wacc_real=0.12,
            social_rate_real=0.06,
            tax_rate=0.32,
            tranches=(cf.Tranche(share=0.6, rate_real=0.08, tenor=10, grace=2),),
        ),
    )
    return cf.with_changes(case, **kw) if kw else case


TARIFF = cf.Tariff(household=0.14, productive=0.14, public=0.14)


def test_the_solved_tariff_gives_npv_zero_at_the_wacc() -> None:
    """NPV zero at the WACC within 0.1% of capex."""
    case = _case()
    out = cf.solve_tariff(TARIFF, _demand(), case)
    assert out["status"] == "solved"
    t = out["tariff_usd_kwh"]
    m = cf.evaluate(TARIFF.scaled(t), _demand(), case)[1]
    assert abs(m.npv_wacc_usd) <= 0.001 * 300_000.0
    assert t > 0.14  # the offer does not pay for this system
    # at the offer the revenue does not cover the running costs: not viable at any
    # subsidy below capex; at 70% of the solved tariff, a gap a grant closes
    at_offer = cf.evaluate(TARIFF, _demand(), case)[1]
    assert at_offer.gap_status == "not_viable"
    gap = cf.evaluate(TARIFF.scaled(0.7 * t), _demand(), case)[1]
    assert gap.gap_status == "gap" and gap.gap_pv_usd == pytest.approx(-gap.npv_wacc_usd)


def test_the_solved_tariff_is_the_least_whose_npv_is_not_negative() -> None:
    """A bisection closed to 1e-12 USD/kWh, never stopped on the NPV's size. The tariff found is the
    least whose NPV is not negative, to that width."""
    case, d = _case(), _demand()
    t = cf.solve_tariff(TARIFF, d, case)["tariff_usd_kwh"]
    npv = cf.evaluate(TARIFF.scaled(t), d, case)[1].npv_wacc_usd
    below = cf.evaluate(TARIFF.scaled(t - 2 * cf.TARIFF_PRECISION_USD_KWH), d, case)[1]
    assert npv >= 0.0 > below.npv_wacc_usd
    assert abs(npv) <= 1e-6 * 300_000.0


def test_noise_in_the_npv_moves_no_subsidy_by_a_cent(monkeypatch: pytest.MonkeyPatch) -> None:
    """The NPV's last bits differ between machines (CI's runner and a laptop). The old rule stopped
    at the first step within 1e-6 of the capex, so noise at that band's edge picked another step and
    moved the subsidy per connection by a cent. The bisection to a fixed width reads only the NPV's
    sign, which noise flips only next to the root: under noise of a millionth of a dollar the tariff
    moves by less than 1e-9 USD/kWh and the subsidy per connection by less than a hundredth of a
    cent."""
    case, d = _case(), _demand()
    exact = cf.solve_tariff(TARIFF, d, case)["tariff_usd_kwh"]
    calls = itertools.count()
    real = cf.evaluate

    def noisy(tariff: cf.Tariff, demand: cf.Demand, c: cf.Case) -> tuple:  # type: ignore[type-arg]
        a, m = real(tariff, demand, c)[:2]
        jitter = (1 if next(calls) % 2 else -1) * 1e-6
        return (a, dataclasses.replace(m, npv_wacc_usd=m.npv_wacc_usd + jitter))

    monkeypatch.setattr(cf, "evaluate", noisy)
    jittered = cf.solve_tariff(TARIFF, d, case)["tariff_usd_kwh"]
    monkeypatch.undo()
    assert abs(jittered - exact) < 1e-9
    offer = cf.Tariff(household=0.14, productive=0.14, public=0.14)
    a = cf.subsidy(offer, d, case, exact)["pv_per_connection_usd"]
    b = cf.subsidy(offer, d, case, jittered)["pv_per_connection_usd"]
    assert abs(a - b) < 1e-4


def _gap_tariff() -> cf.Tariff:
    """A tariff at which the operation pays its way but not the build: a gap a capital
    grant can close."""
    t = cf.solve_tariff(TARIFF, _demand(), _case())["tariff_usd_kwh"]
    return TARIFF.scaled(0.7 * t)


def test_monotonic_in_the_wacc_the_payment_rate_and_the_grants() -> None:
    """A higher WACC never lowers the gap; a higher payment rate never
    raises it; no grant raises it. Where the revenue does not even cover the
    running costs the site is not viable at any subsidy below capex (a higher rate
    would only shrink the losses' present value), so the test is on a gap tariff."""
    d = _demand()
    tar = _gap_tariff()
    runs = [cf.evaluate(tar, d, _case(wacc_real=w))[1] for w in (0.06, 0.1, 0.14, 0.2)]
    assert all(m.gap_status == "gap" for m in runs)
    gaps = [m.gap_pv_usd for m in runs]
    assert gaps == sorted(gaps)
    pay = [
        cf.evaluate(tar, d, _case(household=r, productive=r))[1].gap_pv_usd
        for r in (0.7, 0.8, 0.9, 1.0)
    ]
    assert pay == sorted(pay, reverse=True)
    losing = cf.evaluate(TARIFF, d, _case())[1]
    assert losing.gap_status == "not_viable" and losing.gap_per_connection_usd is None
    base = cf.evaluate(tar, d, _case())[1].gap_pv_usd
    for kw in (
        {"capital_grant_share": 0.3},
        {"rbf_usd": 300.0},
        {"buy_down_usd_kwh": 0.05, "buy_down_years": 5},
        {"fee_subsidy_usd": 20.0},
    ):
        assert cf.evaluate(tar, d, _case(**kw))[1].gap_pv_usd <= base


def test_rbf_lowers_the_gap_by_exactly_its_present_value() -> None:
    """USD 500 per connection, paid in the year each connects (nominal
    USD), lowers the gap by exactly its present value at that phasing."""
    d = _demand()
    case = _case()
    tar = _gap_tariff()
    base = cf.evaluate(tar, d, case)[1]
    rbf = cf.evaluate(tar, d, _case(rbf_usd=500.0))[1]
    new_conn = np.maximum(np.diff(np.r_[0.0, 0.0, d.connections]), 0.0)
    real = 500.0 * new_conn / (1.02 ** np.arange(H + 1))
    pv = cf.npv(real, case.finance.wacc_real)
    assert base.gap_pv_usd - rbf.gap_pv_usd == pytest.approx(pv, rel=1e-9)
    assert rbf.gap_pv_usd > 0  # still a gap, so the identity is exact


def test_dscr_against_a_hand_built_two_tranche_schedule() -> None:
    """Two tranches, one with two years' grace; the schedule and the DSCR
    against a hand computation, exact."""
    tr = (
        cf.Tranche(share=0.4, rate_real=0.05, tenor=8, grace=2),
        cf.Tranche(share=0.2, rate_real=0.02, tenor=5, grace=0),
    )
    s = cf.debt_schedule(100_000.0, tr, 0.0, 10)
    # tranche 1: 40,000 at 5%, interest only in years 1-2, annuity over 6 years
    ann1 = 40_000 * 0.05 / (1 - 1.05**-6)
    # tranche 2: 20,000 at 2%, annuity over 5 years
    ann2 = 20_000 * 0.02 / (1 - 1.02**-5)
    hand = np.zeros(11)
    hand[1:3] += 40_000 * 0.05
    hand[3:9] += ann1
    hand[1:6] += ann2
    assert s["interest"][1:] + s["principal"][1:] == pytest.approx(hand[1:], rel=1e-9)
    assert s["balance"][8] == pytest.approx(0.0, abs=1e-6)
    case = _case(tranches=tr, inflation_usd=0.0, inflation_differential=0.0)
    a, m = cf.evaluate(TARIFF.scaled(0.5), _demand(), case)
    paying = a.usd["debt_service"] > 0
    dscr = a.usd["cfads"][paying] / a.usd["debt_service"][paying]
    assert m.dscr_min == pytest.approx(float(dscr.min()))
    assert a.usd["debt_service"][1:9] == pytest.approx(
        (hand[1:9] / 100_000.0) * (300_000.0), rel=1e-9
    )


def test_llcr_against_the_same_hand_built_schedule() -> None:
    """The loan life cover ratio on two tranches, by hand. The tranches are serviced
    in years 1 to 8; their share-weighted real rate is (0.4 x 5% + 0.2 x 2%) / 0.6 = 4%; the balance
    drawn at year 0 is 60% of USD 300,000."""
    tr = (
        cf.Tranche(share=0.4, rate_real=0.05, tenor=8, grace=2),
        cf.Tranche(share=0.2, rate_real=0.02, tenor=5, grace=0),
    )
    case = _case(tranches=tr, inflation_usd=0.0, inflation_differential=0.0)
    a, m = cf.evaluate(TARIFF.scaled(0.5), _demand(), case)
    assert a.debt["balance"][0] == pytest.approx(180_000.0)
    assert np.flatnonzero(a.usd["debt_service"] > 0).tolist() == list(range(1, 9))
    hand = sum(float(a.real["cfads"][t]) / 1.04**t for t in range(1, 9)) / 180_000.0
    assert m.llcr == pytest.approx(hand, rel=1e-12)
    # with US inflation the nominal ratio is the same number: the real one, exactly
    nominal_case = _case(tranches=tr, inflation_usd=0.02, inflation_differential=0.0)
    a2, m2 = cf.evaluate(TARIFF.scaled(0.5), _demand(), nominal_case)
    r_nom = 1.04 * 1.02 - 1.0
    nominal = sum(float(a2.usd["cfads"][t]) / (1 + r_nom) ** t for t in range(1, 9))
    assert m2.llcr == pytest.approx(nominal / float(a2.debt["balance"][0]), rel=1e-9)


def test_no_debt_drawn_has_no_llcr() -> None:
    case = _case(tranches=(cf.Tranche(share=0.0, rate_real=0.08, tenor=10, grace=2),))
    _, m = cf.evaluate(TARIFF, _demand(), case)
    assert m.llcr is None and m.dscr_min is None


def test_a_capital_grant_lowers_the_regulated_tariff_by_its_share() -> None:
    """A grant of 30% of capex, excluded from the asset base, lowers the
    regulator's tariff by exactly its share of the revenue requirement."""
    d = _demand()
    base = cf.regulator_tariff(TARIFF, d, _case())
    grant = cf.regulator_tariff(TARIFF, d, _case(capital_grant_share=0.3))
    r = base["allowed_return_real"]
    capex = _costs().capex.copy()
    part = np.zeros(H + 1)
    part[0] = 0.3 * capex[0]
    dep = cf._depreciation(part, 20)
    rab = np.cumsum(part) - np.cumsum(dep)
    ret = np.zeros(H + 1)
    ret[1:] = r * rab[:-1]
    share = cf.npv(dep + ret, r) / base["revenue_requirement_pv_usd"]
    assert grant["tariff_usd_kwh"] == pytest.approx(base["tariff_usd_kwh"] * (1 - share), rel=1e-9)


def test_every_grant_leaves_the_regulated_asset_base() -> None:
    """10(5)(d), (e))."""
    d = _demand()
    base = cf.regulator_tariff(TARIFF, d, _case())["tariff_usd_kwh"]
    rbf = cf.regulator_tariff(TARIFF, d, _case(rbf_usd=200.0))["tariff_usd_kwh"]
    assert rbf < base
    # the fixture's capex is all in year 0, so a phased grant is the year-0 grant
    phased = cf.regulator_tariff(TARIFF, d, _case(capital_grant_phased=0.3))["tariff_usd_kwh"]
    once = cf.regulator_tariff(TARIFF, d, _case(capital_grant_share=0.3))["tariff_usd_kwh"]
    assert phased == pytest.approx(once, rel=1e-12) and phased < base


def test_the_regulated_tariff_divides_by_billed_sales() -> None:
    """15(1)(a)), so the payment rates leave the divisor; the collection channel's cost share stays
    a cost."""
    d = _demand()
    full = cf.regulator_tariff(TARIFF, d, _case(household=1.0, productive=1.0, public=1.0))
    poor = cf.regulator_tariff(TARIFF, d, _case(household=0.8, productive=0.8, public=0.7))
    assert poor["tariff_usd_kwh"] == pytest.approx(full["tariff_usd_kwh"], rel=1e-12)
    dearer = cf.regulator_tariff(TARIFF, d, _case(cost_share=0.10))
    assert dearer["tariff_usd_kwh"] > full["tariff_usd_kwh"]


def test_grid_arrival_book_value_counts_each_vintages_wear() -> None:
    costs = _costs()  # USD 300,000 at year 0, a USD 40,000 replacement in year 10
    s = cf.Support(arrival_year=10, compensation="book_value")
    ones, none = np.ones(H + 1), np.zeros(H + 1)
    cur = _case().currency
    one_life = cf._compensation(s, costs, cur, ones, none, costs.capex, costs.replacement)
    assert one_life == pytest.approx(300_000 * 0.5 + 40_000 * (1 - 1 / 20))
    life = np.where(np.arange(H + 1) == 10, 10.0, 0.0)
    own = dataclasses.replace(costs, replacement_life=life)
    assert cf._compensation(s, own, cur, ones, none, own.capex, own.replacement) == (
        pytest.approx(300_000 * 0.5 + 40_000 * (1 - 1 / 10))
    )


def test_both_lenses_agree_on_the_cash_flows() -> None:
    """The lens changes the rate and the headline only."""
    d = _demand()
    tar = _gap_tariff()
    inv, mi = cf.evaluate(tar, d, _case(lens="investor"))
    pub, mp = cf.evaluate(tar, d, _case(lens="public"))
    for k in inv.real:
        assert inv.real[k] == pytest.approx(pub.real[k])
    assert mi.npv_wacc_usd == pytest.approx(mp.npv_wacc_usd)
    assert mi.lens_rate == 0.12 and mp.lens_rate == 0.06
    assert mp.gap_pv_usd < mi.gap_pv_usd


def test_zero_revenue_and_never_meeting_complete_with_the_messages() -> None:
    """Zero revenue is not viable at any subsidy below capex; a demand that
    collapses as the price rises never meets."""
    zero = _demand(0.0)
    m = cf.evaluate(TARIFF, zero, _case())[1]
    assert m.gap_status == "not_viable" and m.gap_per_connection_usd is None
    out = cf.solve_tariff(TARIFF, zero, _case())
    assert out["status"] == "not_viable" and out["message"] == cf.NOT_VIABLE

    def falling(t: float) -> cf.Demand:
        return _demand(max(0.0, 1.0 - 4.0 * t))  # nobody at USD 0.25 and above

    loop = cf.solve_tariff(TARIFF, falling, _case())
    assert loop["status"] == "never_meet" and cf.NEVER_MEET in loop["message"]
    fixed = cf.solve_tariff(TARIFF, lambda t: _demand(), _case())
    assert fixed["status"] == "fixed_point"


def test_currency_paths() -> None:
    """Under parity and an inflation-indexed tariff the real results in the
    two currencies coincide; a tariff fixed in local currency loses real value, and a
    faster depreciation raises the gap when costs are imported."""
    d = _demand()
    cpi = _case(indexation="local_cpi")
    a, _ = cf.evaluate(TARIFF, d, cpi)
    infl_l = (1.0 + cpi.currency.inflation_local) ** np.arange(H + 1)
    real_local = a.local["sales"] / infl_l / cpi.currency.fx0
    assert real_local == pytest.approx(a.real["sales"], rel=1e-9)
    tar = _gap_tariff()
    fixed = cf.evaluate(tar, d, _case())[1].gap_pv_usd
    indexed = cf.evaluate(tar, d, cpi)[1].gap_pv_usd
    assert indexed < fixed
    # every cost imported: a faster depreciation only erodes the local revenue in USD
    imported = {"capex_imported": 1.0, "opex_imported": 1.0, "replacement_imported": 1.0}
    same = cf.evaluate(tar, d, _case(**imported))[1].gap_pv_usd
    worse = cf.evaluate(tar, d, _case(extra_depreciation=0.03, **imported))[1].gap_pv_usd
    assert worse > same


def test_grid_arrival_by_the_country_rule() -> None:
    """Arrival in year 3 with Mozambique's book value gives a lower NPV than
    Nigeria's formula on the same site, and both are lower than no arrival (at the
    solved tariff, where the operation pays)."""
    case = _case()
    t = cf.solve_tariff(TARIFF, _demand(), case)["tariff_usd_kwh"]
    tar = TARIFF.scaled(t * 1.5)  # an operation well worth continuing
    none = cf.evaluate(tar, _demand(), case)[1].npv_wacc_usd
    book = cf.evaluate(tar, _demand(), _case(arrival_year=3, compensation="book_value"))[1]
    nga = cf.evaluate(tar, _demand(), _case(arrival_year=3, compensation="nigeria"))[1]
    assert book.npv_wacc_usd < nga.npv_wacc_usd < none


# ------------------------------------------------------------------ the block


def _inputs(households: float = 150.0, **kw: object) -> object:
    from gisele.core.block9 import grid as gm
    from gisele.core.block9.model import BusinessInputs
    from gisele.core.types import Tag, Value

    k = households / 150.0
    d = _demand(k)
    costs = cf.Costs(
        capex=_costs().capex * k, opex=_costs().opex * k, replacement=_costs().replacement * k
    )
    wacc = Value(
        value=0.12064,
        unit="per year, real",
        tag=Tag.DEFAULT,
        note="investor lens: WACC ...; placeholder until a country rate is in the country table",
    )
    cat = {
        "grid_mv_line_33kv": 15000.0,
        "grid_terrain_multiplier": 1.2,
        "grid_line_om": 2.0,
        "grid_transformer": 70.0,
        "grid_cost_of_supply": 0.10,
        "grid_td_losses": 15.0,
        "grid_outage_hours": 500.0,
        "new_substation_hv_mv": 2230000.0,
        "shs_kit_50": 180.0,
        "shs_kit_100": 400.0,
        "shs_kit_200": 900.0,
        "shs_payg_uplift": 1.6,
        "life_shs": 5.0,
    }
    grid = gm.GridInputs(
        distances=[
            gm.Distance("current", "mapped MV line", 50.3, "OSM", "connection point"),
            gm.Distance("gridfinder", "gridfinder predicted", 19.4, "gridfinder", "predicted"),
            gm.Distance("named", "Come Zebra et al. 2026, p. 7", 54.0, "paper", "published"),
            gm.Distance("hv_corridor", "400 kV corridor", 34.5, "OSM", "hv corridor"),
        ],
        headline="current",
        uncertain="yes",
        peak_kw=30.0 * k,
        kwh_by_year=d.kwh(),
        network_capex_usd=90_000.0 * k,
        households_year5=float(d.households[4]),
        connections_year5=float(d.connections[4]),
        service_kwh_month=6.0,
        service_w=50.0,
    )
    base: dict[str, object] = {
        "site_id": "t",
        "demand": d,
        "costs": costs,
        "offer_tariff_usd_kwh": 0.14,
        "lens": "investor",
        "discount_rate": wacc,
        "wacc": wacc,
        "social_rate": 0.06,
        "finance_components": {
            "debt_share": 0.6,
            "cost_of_debt_real": 0.08,
            "cost_of_equity_real": 0.22,
            "corporate_tax_rate": 0.32,
        },
        "country": {
            "fx_per_usd": "63.82",
            "currency": "MZN",
            "inflation_differential": "0.03",
            "grid_arrival_compensation": "book_value",
            "minigrid_tariff_usd_kwh": "0.1039",
            "utility_standard_usd_kwh": "0.104",
            "utility_lifeline_usd_kwh": "0.017",
            "tax_depreciation_years": "8",
            "tax_loss_carry_years": "5",
        },
        "capex_band": (270_000.0 * k, 300_000.0 * k, 345_000.0 * k),
        "tax_share_of_capex": 0.15,
        "staff_by_model": {
            m: np.r_[0.0, np.full(H, s)]
            for m, s in (
                ("public", 5000.0),
                ("community", 6000.0),
                ("private_local", 6000.0),
                ("private_portfolio", 4000.0),
            )
        },
        "curve_x": (0.02, 0.05, 0.08, 0.10, 0.14, 0.20, 0.30, 0.40, 0.50, 0.75, 1.00, 1.50),
        "curve_share": (0.6, 0.58, 0.55, 0.53, 0.5, 0.47, 0.42, 0.38, 0.34, 0.26, 0.2, 0.12),
        "service_levels": ((25, 3.0), (50, 6.1), (100, 15.2), (200, 30.4), (500, 60.8)),
        "monthly_spend_usd": 4.0,
        "diesel_usd_l": 1.82,
        "genset_kwh_per_litre": 2.0,
        "catalogue": cat,
        "catalogue_bands": {
            "grid_mv_line_33kv": (8000.0, 15000.0, 25000.0),
            "grid_terrain_multiplier": (1.0, 1.2, 1.6),
        },
        "grid": grid,
    }
    base.update(kw)
    return BusinessInputs(**base)  # type: ignore[arg-type]


def test_collection_follows_the_metering() -> None:
    """Prepaid meters collect 98% whoever operates them (bypass and theft only); postpaid collects
    80% for a public operator and 95% for a private one, less the model's non-technical loss. The
    public model is prepaid where the country table says its public mini-grids are (FUNAE), postpaid
    otherwise; the run can choose. Public facilities pay from a ministry's or a facility's budget.
    On a prepaid meter a facility cannot owe (a tight budget shows as less use), so it pays as
    households do; on postpaid bills it pays the public payment rate, 75%, a placeholder, with no
    non-technical loss."""
    from gisele.core.block9.model import _collection, _setup

    def col(model: str, country: dict[str, str] | None = None, **edits: object) -> dict:
        inp = _inputs(assumptions={f"block9.{k}": v for k, v in edits.items()})
        p = _setup(inp).p  # type: ignore[arg-type]
        return _collection(model, p, country or {})

    private = col("private_local")
    assert private["metering"] == "prepaid" and private["household"] == pytest.approx(0.98)
    assert private["public"] == pytest.approx(0.98) and private["non_technical_loss"] == 0.0
    public = col("public")
    assert public["metering"] == "postpaid" and public["channel"] == "postpaid"
    assert public["household"] == pytest.approx(0.8 * 0.95)
    assert public["public"] == pytest.approx(0.75)  # no non-technical loss on it
    funae = col("public", {"public_metering": "prepaid", "public_metering_note": "FUNAE"})
    assert funae["metering"] == "prepaid" and funae["household"] == pytest.approx(0.98)
    assert funae["public"] == pytest.approx(0.98)
    assert "FUNAE" in funae["metering_basis"]
    chosen = col("private_local", metering="postpaid")
    assert chosen["household"] == pytest.approx(0.95 * 0.98)
    assert chosen["public"] == pytest.approx(0.75)
    # the public payment rate is the postpaid bills' only: a prepaid run ignores it
    assert col("private_local", public_payment_rate=0.5)["public"] == pytest.approx(0.98)
    assert col("public", public_payment_rate=0.5)["public"] == pytest.approx(0.5)
    community = col("community")
    assert community["metering"] == "prepaid" and community["channel"] == "agent"


def test_the_tariff_is_indexed_by_default_and_fixed_nominal_is_a_sensitivity() -> None:
    """The tariff follows local inflation by default; fixed in nominal local currency is the named
    sensitivity tariff_fixed_nominal, whose real revenue per kWh is lower (its real value falls
    every year); a user's choice beats the country table's."""
    from gisele.core.block9.model import _setup, run_business

    r = run_business(_inputs())  # type: ignore[arg-type]
    both = r.currency["indexation_both_ways"]
    assert r.currency["indexation"] == "local_cpi" and both["local_cpi"]["base"] is True
    fixed, indexed = both["local_fixed"], both["local_cpi"]
    assert fixed["revenue_usd_kwh_real"] < indexed["revenue_usd_kwh_real"]
    assert fixed["cost_reflective_usd_kwh"] > indexed["cost_reflective_usd_kwh"]
    sens = r.sensitivities["tariff_fixed_nominal"]
    assert sens["edits"] == {"block9.tariff_indexation": "local_fixed"}
    assert sens["figures"] == fixed
    assert indexed["revenue_usd_kwh_real"] == r.gap["operating"]["revenue_usd_kwh"]
    row = {**_inputs().country, "tariff_indexation": "usd"}  # type: ignore[attr-defined]
    assert _setup(_inputs(country=row)).case.currency.indexation == "usd"  # type: ignore[arg-type]
    mine = _inputs(country=row, assumptions={"block9.tariff_indexation": "local_fixed"})
    assert _setup(mine).case.currency.indexation == "local_fixed"  # type: ignore[arg-type]


def test_the_block_prints_the_placeholder_rate_and_the_two_tariffs() -> None:
    """Every output carries the cost of capital, a placeholder until a country rate is entered; the
    cost-reflective, regulated and affordable tariffs; the gap beside the RBF on offer; the four
    models; the waterfall; the subsidy table."""
    from gisele.core.block9.model import OPERATING_MODELS, run_business

    r = run_business(_inputs())  # type: ignore[arg-type]
    assert r.status == "computed"
    assert r.cost_of_capital["placeholder"] is True
    assert "placeholder" in r.notes[0]
    t = r.tariffs
    assert t["cost_reflective"]["status"] == "solved"
    assert t["cost_reflective"]["tariff_usd_kwh"] > t["offered_usd_kwh"]
    assert t["regulator"]["tariff_usd_kwh"] > 0
    # 50% connect at the offer (0.14), so the affordable tariff keeps 45%: at 0.24
    assert t["affordable"]["tariff_usd_kwh"] == pytest.approx(0.24, abs=1e-6)
    assert t["affordable"]["offer_share"] == pytest.approx(0.5)
    assert r.cap["breach"] is True and "de facto" in r.cap["basis"]
    assert [m["model"] for m in r.operating_models] == list(OPERATING_MODELS)
    assert len(r.toggles["waterfall"]) == 6
    for step in r.toggles["waterfall"]:  # no toggle raises the tariff the costs need
        after, before = (
            step["cost_reflective_after_usd_kwh"],
            step["cost_reflective_before_usd_kwh"],
        )
        assert after <= before + 1e-9
    # at the offer the running costs are not covered: an operating subsidy per kWh, then
    # a capital grant of all the capex on top of the covered account
    assert r.gap["status"] == "needs_operating_subsidy"
    assert r.gap["message"] == cf.NEEDS_OPERATING_SUBSIDY
    assert r.gap["operating"]["subsidy_usd_kwh"] > 0
    assert r.gap["capital"]["grant_share_of_capex"] == pytest.approx(1.0, abs=1e-4)
    assert r.gap["at_regulated"]["operating"]["margin_usd_kwh"] >= -1e-6
    # at the cost-reflective tariff both accounts close: no subsidy, no capital gap
    at_cr = r.gap["at_cost_reflective"]
    assert at_cr["tariff_usd_kwh"] == pytest.approx(t["cost_reflective"]["tariff_usd_kwh"], 1e-4)
    assert at_cr["operating"]["subsidy_usd_kwh"] == pytest.approx(0.0, abs=1e-6)
    assert at_cr["capital"]["grant_share_of_capex"] == pytest.approx(0.0, abs=1e-3)
    assert at_cr["status"] == "viable"  # the solver's tolerance is not a gap
    assert r.subsidies["status"] in ("computed", "not_needed", "needs_operating_subsidy")
    if r.subsidies["status"] == "computed":
        costs = [x["public_cost_pv_usd"] for x in r.subsidies["rows"] if x["reaches"]]
        assert costs == sorted(costs)
    assert {b["benchmark"] for b in r.benchmarks} == {
        "utility_lifeline_usd_kwh",
        "utility_standard_usd_kwh",
        "cap",
        "household_spend",
        "diesel_generator",
        "solar_home_system",
    }
    assert len(r.tornado) == 10
    dist = r.distributions
    assert dist["npv_lens_usd"].p10 <= dist["npv_lens_usd"].p90
    assert dist["operating_subsidy_usd_kwh"].p50 > 0
    assert r.portfolio_row["gap_status"] == "needs_operating_subsidy"
    assert r.annual is not None and len(r.annual["year"]) == H + 1


def test_the_grid_comparison_a6() -> None:
    """Spec 14 A.6.1 to A.6.4: the grid's cost rises with distance and d* does
    not move; at zero distance with 500 connections the grid wins, at 50 km it loses;
    more outage hours bring d* closer; the network and connections are the same in the
    grid and mini-grid columns."""
    from gisele.core.block9 import grid as gm
    from gisele.core.block9.model import _setup

    inp = _inputs(500.0)
    s = _setup(inp)  # type: ignore[arg-type]
    out = gm.compare(inp.grid, s, inp)  # type: ignore[attr-defined]
    xs = out["chart"]["distance_km"]
    ys = out["chart"]["grid_per_connection_usd"]
    assert all(b > a for a, b in itertools.pairwise(ys))  # A.6.1
    moved = gm.compare(
        gm.GridInputs(**{**inp.grid.__dict__, "headline": "gridfinder"}),  # type: ignore[attr-defined]
        s,
        inp,
    )
    assert moved["breakeven_km"] == out["breakeven_km"]
    near = gm.GridInputs(
        **{
            **inp.grid.__dict__,  # type: ignore[attr-defined]
            "distances": [gm.Distance("current", "mapped", 0.0, "OSM", "connection point")],
        }
    )
    far = gm.GridInputs(
        **{
            **inp.grid.__dict__,  # type: ignore[attr-defined]
            "distances": [gm.Distance("current", "mapped", 50.0, "OSM", "connection point")],
        }
    )
    assert gm.compare(near, s, inp)["winner_at_headline"] == "grid"  # A.6.2
    assert gm.compare(far, s, inp)["winner_at_headline"] == "mini-grid"
    dark = dict(inp.catalogue)  # type: ignore[attr-defined]
    dark["grid_outage_hours"] = 1500.0
    inp_dark = _inputs(500.0, catalogue=dark)
    d_dark = gm.compare(inp_dark.grid, _setup(inp_dark), inp_dark)["breakeven_km"]  # type: ignore[arg-type,attr-defined]
    assert d_dark < out["breakeven_km"]  # A.6.3
    row = out["table"][0]  # A.6.4
    assert row["grid_usd"] == row["minigrid_usd"] == pytest.approx(90_000.0 * 500 / 150)
    assert out["breakeven_band_km"][0] <= out["breakeven_km"] <= out["breakeven_band_km"][1]
    hv = next(x for x in out["distances"] if x["key"] == "hv_corridor")
    assert "substation" in hv["note"]
    assert xs[0] == 0.0 and out["verdict"].startswith("At 50.3 km")


def test_the_notes_say_what_their_sources_give() -> None:
    """22 and the HREA cut-off a design choice. Wording only: the values stay."""
    from gisele.core.block1.served import PARAMS as P1
    from gisele.core.block9 import grid as gm
    from gisele.core.block9.model import PARAMS as P9
    from gisele.core.block9.model import _setup

    inp = _inputs(500.0)
    shs = gm.compare(inp.grid, _setup(inp), inp)["options"]["shs"]  # type: ignore[arg-type,attr-defined]
    assert "A proxy" in shs["note"] and "not one checked to serve it" in shs["note"]
    rbf = P9["rbf_placeholder_usd"]
    assert rbf.value == 400.0 and "low end" not in rbf.basis
    assert "no programme source" in rbf.basis and "Table 1.7, p. 43" in rbf.basis
    doc = cf._compensation.__doc__ or ""
    assert "22(5)" in doc and "22(6)" in doc
    hrea = P1["hrea_threshold"]
    assert hrea.value == 0.5 and hrea.basis.startswith("a design choice")
    assert "authors' own cut-off" not in hrea.basis


def test_the_grid_is_priced_on_its_route_along_the_roads() -> None:
    """With the grid route step's route, the MV line is priced on its
    priced km (road km plus the off-road multiplier times the rest), not the straight
    line times the detour factor; the breakeven in km of route does not depend on the
    route; in km of straight line it moves with the headline route's own ratio; a
    distance without a route keeps the detour factor."""
    from gisele.core.block9 import grid as gm
    from gisele.core.block9.model import _setup

    inp = _inputs(500.0)
    s = _setup(inp)  # type: ignore[arg-type]
    base = gm.compare(inp.grid, s, inp)  # type: ignore[attr-defined]
    routed_d = [
        gm.Distance(d.key, d.label, d.km, d.source, d.kind, 61.0, 70.0, 0.8, "routed")
        if d.key == "current"
        else d
        for d in inp.grid.distances  # type: ignore[attr-defined]
    ]
    grid = gm.GridInputs(**{**inp.grid.__dict__, "distances": routed_d})  # type: ignore[attr-defined]
    out = gm.compare(grid, s, inp)
    cur = next(x for x in out["distances"] if x["key"] == "current")
    cur0 = next(x for x in base["distances"] if x["key"] == "current")
    gf = next(x for x in out["distances"] if x["key"] == "gridfinder")
    assert cur["priced_km"] == 70.0 and cur["priced_by"] == "route along the roads"
    assert cur0["priced_km"] == pytest.approx(50.3 * 1.3, abs=1e-3)
    assert gf["priced_km"] == pytest.approx(19.4 * 1.3, abs=1e-3) and "detour" in gf["priced_by"]
    per_km = out["options"]["mv_line"]["per_km_with_om_pv_usd"]
    conn = out["connections_year5"]
    step = (cur["grid_per_connection_usd"] - cur0["grid_per_connection_usd"]) * conn
    assert step == pytest.approx(per_km * (70.0 - 50.3 * 1.3), rel=1e-4)
    ratio = out["options"]["mv_line"]["priced_per_straight_km"]
    assert ratio == pytest.approx(70.0 / 50.3, rel=1e-4)
    assert out["breakeven_route_km"] == pytest.approx(base["breakeven_route_km"], rel=1e-4)
    assert out["breakeven_km"] == pytest.approx(out["breakeven_route_km"] / ratio, rel=1e-3)
    assert "(61.0 km along the roads)" in out["verdict"]
    hv = next(x for x in out["distances"] if x["key"] == "hv_corridor")
    assert hv["priced_by"].startswith("straight line") and "substation" in hv["note"]


# ------------------------------------------------------------------ the gap in two accounts


def test_the_capital_gap_never_falls_as_the_rate_rises() -> None:
    """Holding everything else fixed, the capital gap per connection is non-decreasing in the
    discount rate, whether the revenue covers the running costs or needs an operating subsidy
    first."""
    d = _demand()
    t_star = cf.solve_tariff(TARIFF, d, _case())["tariff_usd_kwh"]
    for scale in (0.14 / 0.14, 0.4 * t_star / 0.14, 0.7 * t_star / 0.14, 0.9 * t_star / 0.14):
        tar = TARIFF.scaled(0.14 * scale)
        gaps = [
            cf.gap_split(tar, d, _case(wacc_real=r)).capital_gap_per_connection_usd
            for r in (0.03, 0.06, 0.09, 0.12, 0.15, 0.2, 0.25)
        ]
        assert all(g is not None for g in gaps)
        assert all(b >= a - 1e-6 for a, b in itertools.pairwise(gaps)), (scale, gaps)


def test_a_negative_operating_margin_needs_an_operating_subsidy() -> None:
    """A project whose revenue does not cover its running costs is reported as needing an operating
    subsidy, with the figure per kWh and per connection a year, and its capital gap is all the capex
    on top of the covered account, never a smaller present-value loss."""
    d = _demand()
    g = cf.gap_split(TARIFF, d, _case())
    assert g.status == "needs_operating_subsidy" and g.message == cf.NEEDS_OPERATING_SUBSIDY
    assert g.operating_margin_usd_kwh is not None and g.operating_margin_usd_kwh < 0
    assert g.operating_subsidy_usd_kwh > 0 and g.operating_subsidy_per_connection_year_usd > 0
    assert g.capital_grant_share == pytest.approx(1.0, abs=1e-6)
    assert g.capital_gap_usd == pytest.approx(float(np.sum(_costs().capex)), rel=1e-6)
    # with the subsidy the operating account is exactly covered
    covered = _case(buy_down_usd_kwh=g.operating_subsidy_usd_kwh, buy_down_years=H)
    a = cf.annual(
        d,
        covered.costs,
        TARIFF,
        covered.collection,
        covered.currency,
        covered.finance,
        covered.support,
    )
    running = a.real["project"] + a.real["capex"] - a.real["grants"]
    assert cf.npv(running, 0.12) == pytest.approx(0.0, abs=1e-3 * 300_000.0)
    # a paying tariff: a capital gap only; the cost-reflective tariff: none
    t_star = cf.solve_tariff(TARIFF, d, _case())["tariff_usd_kwh"]
    part = cf.gap_split(TARIFF.scaled(0.7 * t_star), d, _case())
    assert part.status == "capital_gap" and part.operating_subsidy_usd_kwh == 0.0
    assert part.capital_grant_share is not None and 0 < part.capital_grant_share < 1
    full = cf.gap_split(TARIFF.scaled(t_star * 1.0001), d, _case())
    assert full.status == "viable" and full.capital_grant_share == 0.0


# ------------------------------------------------------------------ item e


def test_a_fixed_public_tariff_is_moved_by_no_scaling() -> None:
    """Public loads billed at the country's regulated tariff whatever tariff the loop
    tries; tracking, they move with the household tariff as before. The kWh a change of
    the household tariff moves leave the fixed public loads out."""
    fixed = cf.Tariff(household=0.14, productive=0.14, public=0.104, public_fixed=True)
    moved = fixed.scaled(0.5)
    assert moved.household == 0.5 and moved.productive == pytest.approx(0.5)
    assert moved.public == 0.104 and moved.public_fixed
    track = cf.Tariff(household=0.14, productive=0.14, public=0.14)
    assert track.scaled(0.5).public == pytest.approx(0.5)
    d = _demand()
    assert fixed.moving_kwh(d) == pytest.approx(d.kwh_residential + d.kwh_productive)
    assert track.moving_kwh(d) == pytest.approx(d.kwh_residential + d.kwh_productive + d.kwh_public)


def test_the_subsidy_is_the_gap_on_the_kwh_sold_per_connection() -> None:
    """The subsidy that closes the gap: the gap per kWh on the kWh sold whose tariff
    moves, in present value at the lens's rate over the project's life, over the
    connections in year 5; none where no tariff recovers the cost."""
    fixed = cf.Tariff(household=0.14, productive=0.14, public=0.104, public_fixed=True)
    d, case = _demand(), _case()
    s = cf.subsidy(fixed, d, case, 0.9)
    r = case.finance.lens_rate
    kwh = d.kwh_residential + d.kwh_productive
    pv = sum(k / (1.0 + r) ** (y + 1) for y, k in enumerate(kwh))
    assert s["gap_usd_kwh"] == pytest.approx(0.76) and s["kwh_pv"] == pytest.approx(pv)
    assert s["connections_year5"] == pytest.approx(d.connections[4])
    assert s["pv_per_connection_usd"] == pytest.approx(0.76 * pv / d.connections[4])
    assert cf.subsidy(fixed, d, case, None)["pv_per_connection_usd"] is None


def test_a_public_tariff_fixed_where_the_others_settle_changes_nothing() -> None:
    """With the public facilities fixed at the tariff the others settle at, the
    cost-reflective and the regulator's tariffs are those of a public tariff that tracks;
    fixed lower, the other classes carry more of the cost."""
    d, case = _demand(), _case()
    for solve in (
        lambda t: cf.solve_tariff(t, d, case)["tariff_usd_kwh"],
        lambda t: cf.regulator_tariff(t, d, case)["tariff_usd_kwh"],
    ):
        t_track = solve(TARIFF)
        at = cf.Tariff(household=0.14, productive=0.14, public=t_track, public_fixed=True)
        assert solve(at) == pytest.approx(t_track, rel=1e-4)
        low = cf.Tariff(household=0.14, productive=0.14, public=0.104, public_fixed=True)
        assert solve(low) > t_track


def test_public_billing_says_how_facilities_are_billed_and_who_pays() -> None:
    """In the words "public loads billed at X, paid by Y", tagged default: the country's regulated
    tariff in both currencies, and the rate the metering gives, prepaid as households pay, postpaid
    the public payment rate, a placeholder."""
    from gisele.core.block9.model import run_business

    b = run_business(_inputs()).model_dump()  # type: ignore[arg-type]
    pb = b["offer"]["public_billing"]
    assert pb["billing"] == "fixed" and pb["tag"] == "default"
    assert pb["tariff_usd_kwh"] == pytest.approx(0.15)  # the parameter's own default here
    assert pb["text"].startswith("Public loads billed at USD 0.150/kWh (MZN 9.57)")
    assert (
        "paid by the ministry's or the facility's budget on prepaid meters, 98% collected"
        in pb["text"]
    )
    post = run_business(_inputs(assumptions={"block9.metering": "postpaid"})).model_dump()  # type: ignore[arg-type]
    assert post["offer"]["public_billing"]["text"].endswith(
        "on postpaid bills, 75% of them collected, a placeholder."
    )
    track = run_business(_inputs(assumptions={"block9.public_billing": "track"})).model_dump()  # type: ignore[arg-type]
    tb = track["offer"]["public_billing"]
    assert tb["billing"] == "track" and tb["tag"] == "user"
    assert tb["text"].startswith("Public loads billed at the household tariff, moving with it")
    # the drawer's row for the billing says it in the same words
    assert b["parameters"]["public_billing"]["note"].startswith("Public loads billed at")


def test_the_affordable_tariff_keeps_nine_tenths_of_the_offers_households() -> None:
    """The affordable tariff is the highest tariff that loses no more than a tenth of the households
    who would connect at the offer."""
    from gisele.core.block9.model import affordable_tariff, affordable_words, share_at

    xs = (0.02, 0.05, 0.08, 0.10, 0.14, 0.20, 0.30, 0.40, 0.50, 0.75, 1.00, 1.50)
    lists = (0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.4975, 0.4861, 0.4635, 0.3964)
    none = (0.5042,) * 7 + (0.5034, 0.5008, 0.4902, 0.4693, 0.4007)
    old = [affordable_tariff(xs, c, 0.5) for c in (lists, none)]
    assert old[0] == pytest.approx(0.400, abs=1e-3) and old[1] == pytest.approx(0.519, abs=1e-3)
    new = []
    for c in (lists, none):
        at_offer = share_at(xs, c, 0.1039)
        assert at_offer is not None
        new.append(affordable_tariff(xs, c, 0.9 * at_offer))
    assert new[0] == pytest.approx(1.1006, abs=1e-3) and new[1] == pytest.approx(1.1130, abs=1e-3)
    assert abs(new[1] - new[0]) < 0.02 < abs(old[1] - old[0])
    assert affordable_words(0.9) == (
        "the highest tariff that loses no more than a tenth of the households who would connect "
        "at the offer"
    )
    assert "20% of the households" in affordable_words(0.8)


VILLAGE_CONSUMPTION = {
    "quantiles": [0.2, 0.5, 0.8],
    "household_month_usd": [53.12, 85.07, 140.53],
    "household_month_lcu": [3390.19, 5428.86, 8968.81],
    "currency": "MZN",
    "fx_per_usd": 63.82,
}


def test_a_consumption_read_without_a_usable_median_keeps_the_take_up_rule() -> None:
    """A record whose consumption is NaN, null, zero or negative (an older stored block 3 output, or
    a site without a consumption per person) gives no consumption tariffs, and the affordable tariff
    is the take-up rule's, as without a record."""
    from gisele.core.block9.model import PARAMS, consumption_tariffs, run_business
    from gisele.core.params import values

    take_up = run_business(_inputs())  # type: ignore[arg-type]
    p = values(PARAMS)
    nan = float("nan")
    for usd in (
        [nan, nan, nan],
        [53.12, nan, 140.53],
        [None, None, None],
        [0.0, 0.0, 0.0],
        [-5.0, 85.07, 140.53],
    ):
        bad = {**VILLAGE_CONSUMPTION, "household_month_usd": usd}
        assert consumption_tariffs(bad, p) is None, usd
        r = run_business(_inputs(consumption=bad))  # type: ignore[arg-type]
        assert r.tariffs["affordable"]["basis"] == "take_up", usd
        assert (
            r.tariffs["affordable"]["tariff_usd_kwh"]
            == take_up.tariffs["affordable"]["tariff_usd_kwh"]
        )
        names = [x["name"] for x in r.tariffs["affordable_sensitivities"]]
        assert not any(n.startswith("consumption_") for n in names), usd
    assert consumption_tariffs(VILLAGE_CONSUMPTION, p) is not None


def test_the_affordable_tariff_is_five_percent_of_the_median_households_consumption() -> None:
    """The highest tariff at which 365 kWh a year costs no more than 5% of the site's median
    household's consumption; the 20th and 80th percentile households and the 90% take-up rule are
    sensitivity lines, and the rule switches back."""
    from gisele.core.block9.model import run_business

    r = run_business(_inputs(consumption=VILLAGE_CONSUMPTION))  # type: ignore[arg-type]
    a = r.tariffs["affordable"]
    assert a["basis"] == "consumption"
    assert a["tariff_usd_kwh"] == pytest.approx(0.05 * 85.07 / (365 / 12), abs=1e-4)
    assert a["household"] == "the site's median household"
    assert "5% of the site's median household's consumption" in a["rule"]
    lines = {x["name"]: x for x in r.tariffs["affordable_sensitivities"]}
    assert set(lines) == {"consumption_p20", "consumption_p80", "take_up_90"}
    assert lines["consumption_p20"]["tariff_usd_kwh"] == pytest.approx(0.0873, abs=1e-4)
    assert lines["consumption_p80"]["tariff_usd_kwh"] == pytest.approx(0.2310, abs=1e-4)
    assert lines["take_up_90"]["tariff_usd_kwh"] == pytest.approx(0.24, abs=1e-6)
    # the gap is read at the bound the headline uses
    assert r.gap["at_affordable"] is not None
    back = run_business(  # type: ignore[arg-type]
        _inputs(
            consumption=VILLAGE_CONSUMPTION, assumptions={"block9.affordability_rule": "take_up"}
        )
    )
    assert back.tariffs["affordable"]["basis"] == "take_up"
    assert back.tariffs["affordable"]["tariff_usd_kwh"] == pytest.approx(0.24, abs=1e-6)
    names = [x["name"] for x in back.tariffs["affordable_sensitivities"]]
    assert "consumption_p50" in names
