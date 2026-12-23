"""Block 4, layers one and three."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core import canonical
from gisele.core.block4 import productive as prod
from gisele.core.block4.anchor import Anchor
from gisele.core.block4.productive import (
    ProductiveInputs,
    SurveyedBusiness,
    load_types,
    price_multiplier,
    resolve,
    run_productive,
)
from gisele.core.types import FeatureSet
from gisele.data.adapters import PRODUCTIVE_TYPES

TYPES = load_types(PRODUCTIVE_TYPES.package_text())
LON0, LAT0 = 34.73, -23.06


def _twin(n_res: int = 60, shops: int = 3, untyped: int = 2, mill: bool = True) -> FeatureSet:
    rows = []
    for i in range(n_res):
        rows.append(("residential", "house", "size:small", 1, 30.0 + i))
    for i in range(shops):
        rows.append(("commercial", "shop", "tag:building", 0, 5.0 + i))
    for i in range(untyped):
        rows.append(("commercial", "shop", "shape:roadside-strip", 0, 8.0 + i))
    if mill:
        rows.append(("industrial", "mill", "tag:place", 0, 12.0))
    n = len(rows)
    lon = LON0 + np.arange(n) * 1e-4
    lat = np.full(n, LAT0)
    return FeatureSet(
        geometry=np.array(
            [shapely.Point(x, y).buffer(4e-5) for x, y in zip(lon, lat, strict=True)]
        ),
        columns={
            "id": np.array([f"b{i:03d}" for i in range(n)], dtype=object),
            "class": np.array([r[0] for r in rows], dtype=object),
            "subtype": np.array([r[1] for r in rows], dtype=object),
            "class_rule": np.array([r[2] for r in rows], dtype=object),
            "households": np.array([r[3] for r in rows]),
            "served": np.zeros(n, dtype=bool),
            "lon": lon,
            "lat": lat,
            "dist_main_road_m": np.array([r[4] for r in rows]),
            "area_m2": np.full(n, 60.0),
        },
    )


def _inputs(**kw: object) -> ProductiveInputs:
    conn = np.tile(np.linspace(30, 50, 20), (50, 1)) * np.linspace(0.9, 1.1, 50)[:, None]
    args: dict[str, object] = {
        "site_id": "s",
        "aoi_hash": "h",
        "buildings": _twin(),
        "places": FeatureSet.empty(("basic_category", "category")),
        "types": TYPES,
        "connected_by_year": conn,
        "residential_daily_kw": {"year1_p50": [0.5] * 24, "year5_p50": [0.8] * 24},
        "tariff_usd_kwh": 0.40,
        "diesel_usd_l": 1.82,
    }
    args.update(kw)
    return ProductiveInputs(**args)  # type: ignore[arg-type]


def test_the_table_has_sixteen_complete_types() -> None:
    assert len(TYPES) == 16
    for t in TYPES.values():
        assert t.rated_kw > 0 and t.daily_kwh > 0
        assert t.shape.sum() == pytest.approx(1.0)
        assert "source to check" in t.source


def test_layer_one_types_and_the_generator_baseline() -> None:
    r = run_productive(_inputs())
    status = {u.status for u in r.loads}
    assert {"existing", "existing_untyped"} <= status
    mill = next(u for u in r.loads if u.type_id == "milling")
    assert mill.three_phase and mill.genset_probability == 1.0
    # the diesel ceiling: USD 1.82 a litre over 2 kWh a litre
    assert r.genset["revealed_wtp_usd_kwh"].value == pytest.approx(0.91)
    assert r.candidates.status.value == "not_yet_computed"


def test_scenario_ordering_every_year_and_draw() -> None:
    k = {s: run_productive(_inputs(scenario=s)).draws for s in ("low", "central", "high")}
    assert (k["low"] <= k["central"] + 1e-9).all()
    assert (k["central"] <= k["high"] + 1e-9).all()


SCENARIO = {"block4.elasticity": prod.ELASTICITY_SCENARIO}


def test_the_price_response_is_off_by_default() -> None:
    p = prod.PARAMS
    assert p["elasticity"].value == 0.0
    assert "-0.5" in p["elasticity"].basis
    assert prod.ELASTICITY_SCENARIO == -0.5
    assert p["elasticity_range"].value == [-1.0, -0.2]
    for region in ("ESA", "WCA"):
        for t in (0.0, 0.1, 1.0, -0.2, 0.38, 25.0):
            assert price_multiplier(t, p, region=region) == 1.0
            assert price_multiplier(t, p, 0.0, region) == 1.0
    runs = [run_productive(_inputs(tariff_usd_kwh=t)) for t in (0.0, 0.1, 0.1039, 0.4, 1.0)]
    for r in runs:
        assert r.price_multiplier.value == 1.0
        assert np.array_equal(r.draws, runs[0].draws)
        for y, day in r.hourly_found.items():
            assert np.array_equal(day, runs[0].hourly_found[y])
    # the note gives the default's 1 and, beside it, the scenario's and the range ends'
    note = runs[2].price_multiplier.note or ""
    assert note.startswith("x1: the price response is off by default")
    assert "(tariff / USD 0.4015) ^ -0.5 bounded to [0.5, 2.0], gives x1.966 here" in note
    assert note.endswith("at the range ends -0.2: x1.310 and -1: x2.000")


def test_the_named_scenario_halves_the_tariff_and_scales_volume_within_bounds() -> None:
    """On the named scenario: halving the tariff multiplies productive volume by 2^0.5;
    with -1 edited in it doubles; the volume stays inside the bounds at any tariff. The
    pair is 0.30 and 0.60, inside the bounds against the 2025 anchor of 0.4015 (0.20 at -1 would
    reach the cap of 2)."""
    p = resolve(prod.PARAMS, SCENARIO, "block4")
    assert p["elasticity"].value == -0.5 and p["elasticity"].tag.value == "user"
    # AMDA 2024's 2023 commercial tariffs at 2025 prices: 0.38 and 0.25 x 1.056583
    assert prod.by_region(p["reference_tariff_usd_kwh"].value, "ESA") == 0.4015
    assert prod.by_region(p["reference_tariff_usd_kwh"].value, "WCA") == 0.2641
    assert price_multiplier(0.30, p) == pytest.approx(2**0.5 * price_multiplier(0.60, p))
    unit = resolve(prod.PARAMS, {"block4.elasticity": -1.0}, "block4")
    assert price_multiplier(0.30, unit) == pytest.approx(2 * price_multiplier(0.60, unit))
    for t in (0.0, 0.01, 0.1, 0.4, 1.0, 5.0):
        assert 0.5 <= price_multiplier(t, p) <= 2.0
    assert price_multiplier(0.0, p) == 2.0  # a free tariff takes the upper bound, as before
    assert price_multiplier(0.4015, p) == pytest.approx(1.0)  # the calibration tariff (ESA)
    assert price_multiplier(0.2641, p, region="WCA") == pytest.approx(1.0)
    a = run_productive(_inputs(tariff_usd_kwh=0.60, assumptions=SCENARIO)).kwh_year.value
    b = run_productive(_inputs(tariff_usd_kwh=0.30, assumptions=SCENARIO)).kwh_year.value
    assert float(b) == pytest.approx(2**0.5 * float(a), rel=1e-6)  # type: ignore[arg-type]
    a1 = run_productive(_inputs(tariff_usd_kwh=0.60, assumptions={"block4.elasticity": -1.0}))
    b1 = run_productive(_inputs(tariff_usd_kwh=0.30, assumptions={"block4.elasticity": -1.0}))
    assert float(b1.kwh_year.value) == pytest.approx(  # type: ignore[arg-type]
        2 * float(a1.kwh_year.value),  # type: ignore[arg-type]
        rel=1e-6,
    )
    r = run_productive(_inputs(tariff_usd_kwh=0.1039, assumptions=SCENARIO))
    assert r.price_multiplier.value == 1.9658  # 1.9124 against the 2023 anchor
    assert (r.price_multiplier.note or "").endswith("; off, the default, x1")


FIGURES_WITHOUT_THE_RESPONSE = {
    (0.0, "central"): (17861.368559, 17443.354, 17443.354),
    (0.1039, "low"): (16679.538243, 16679.538242629613, 16679.538242629613),
    (0.1039, "central"): (17079.248632, 16679.538242629613, 16679.538242629613),
    (0.1039, "high"): (17882.801011, 16679.538242629613, 16679.538242629613),
    (0.40, "central"): (8704.554303, 8500.839206085038, 8500.839206085038),
    (1.2862, "central"): (4854.251595, 4740.646199644896, 4740.646199644896),
}


BUNDLE_SHARE_BEFORE_502 = {"low": 0.0, "central": 0.05, "high": 0.15}


@pytest.mark.parametrize(("tariff", "scenario"), sorted(FIGURES_WITHOUT_THE_RESPONSE))
def test_the_switch_on_is_the_price_response_before(tariff: float, scenario: str) -> None:
    """The Study options switch on sets the named scenario, -0.5. With the reference tariff set back
    to AMDA's 2023 prices (0.38 and 0.25), block 4's numbers are block4/9's default ones with lever
    1 at 0, at a free tariff, the offer, 0.40 and an affordable tariff, so the 2025 anchor is the
    scenario's only other difference."""
    at_2023 = {
        **SCENARIO,
        "block4.reference_tariff_usd_kwh": {"ESA": 0.38, "WCA": 0.25},
        "block4.lever2_share": BUNDLE_SHARE_BEFORE_502[scenario],
    }
    r = run_productive(_inputs(tariff_usd_kwh=tariff, scenario=scenario, assumptions=at_2023))
    y5, found1, found20 = FIGURES_WITHOUT_THE_RESPONSE[(tariff, scenario)]
    assert r.kwh_year.value == pytest.approx(y5, abs=2e-6)
    assert float(np.sum(r.hourly_found["1"])) * 365 == pytest.approx(found1, rel=1e-12)
    assert float(np.sum(r.hourly_found["20"])) * 365 == pytest.approx(found20, rel=1e-12)
    off = run_productive(_inputs(tariff_usd_kwh=tariff, scenario=scenario))
    m = r.price_multiplier.value
    # what was found and the expected users carry the multiplier, nothing else changes
    assert float(np.sum(off.hourly_found["1"])) * 365 * float(m) == pytest.approx(  # type: ignore[arg-type]
        found1, rel=1e-4
    )


def test_three_phase_flag_and_anchor_as_a_point() -> None:
    mill = Anchor(name="mill", kw=7.5, hours_per_day=6, lon=LON0, lat=LAT0 + 0.001)
    freezer = Anchor(name="freezer", kw=2.0, hours_per_day=24, lon=LON0, lat=LAT0 + 0.002)
    r = run_productive(_inputs(anchors=(mill, freezer)))
    flags = {a.type_name: a.three_phase for a in r.loads if a.status == "anchor"}
    assert flags == {"mill": True, "freezer": False}
    assert all(a.building_id is None and a.lon is not None for a in r.loads if a.status == "anchor")
    assert len(r.anchors) == 2 and r.anchors[0]["contract"] is True


def test_no_business_at_all_gives_the_density_baseline() -> None:
    # no new entrepreneurs at the default share (0%), so the 12% target is all expected users
    r = run_productive(_inputs(buildings=_twin(shops=0, untyped=0, mill=False), scenario="low"))
    expected = [u for u in r.loads if u.status == "expected"]
    assert expected, "the density table adds expected users"
    assert all(u.tag.value == "proxy" for u in expected)
    assert r.by_year[4].kwh.p50 > 0


@pytest.mark.parametrize(("scenario", "share"), [("low", None), ("central", 0.05), ("high", 0.15)])
def test_new_entrepreneurs_count_inside_the_density_target(
    scenario: str, share: float | None
) -> None:
    """The target (12 per 100 connected households by year 3) counts layer one's users and the new
    entrepreneurs; the expected users fill the rest, and nothing is added once the target is met.
    The share is 0% unless the user enters one, so the entered 5 and 15% exercise the count."""
    edits = {} if share is None else {"block4.lever2_share": share}
    inp = _inputs(
        buildings=_twin(shops=1, untyped=1, mill=False), scenario=scenario, assumptions=edits
    )
    r = run_productive(inp)
    conn3 = np.asarray(inp.connected_by_year)[:, 2]
    n1 = sum(1 for u in r.loads if u.status in ("existing", "existing_untyped"))
    lever2 = 0.0 if share is None else share
    new3 = lever2 * prod.logistic_ramp(np.array([3.0]), 3)[0] * conn3
    want = np.maximum(np.round(0.12 * conn3 - n1 - new3), 0) + n1 + new3
    users3 = np.array([r.by_year[2].users.p10, r.by_year[2].users.p50, r.by_year[2].users.p90])
    assert users3 == pytest.approx(np.percentile(want, [10, 50, 90]), abs=1e-6)
    assert (want >= 0.12 * conn3 - 0.5).all()  # the target is met, to the rounding
    if (np.round(0.12 * conn3 - n1 - new3) <= 0).all():
        assert not [u for u in r.loads if u.status == "expected"]


@pytest.mark.parametrize(("region", "kwh_month"), [("ESA", 13.1), ("WCA", 39.8)])
def test_the_calibration_puts_the_mix_on_amda_at_the_calibration_tariff(
    region: str, kwh_month: float
) -> None:
    """The trade and services types scaled by one factor so the sector-mix mean is AMDA 2024's
    commercial kWh a month in the site's region (table 7, p. 51) at that region's commercial tariff;
    machinery keeps its placeholder and is not in the mix."""
    p = resolve(prod.PARAMS, {}, "block4")
    cal, info = prod.calibrate(TYPES, p, region)
    mix = dict(p["sector_shares"].value)
    assert not set(mix) & {"milling", "welding", "carpentry"}
    mean_day, _ = prod._mean_type(mix, cal)
    assert mean_day * 365.0 / 12.0 == pytest.approx(kwh_month)
    assert info["region"] == region
    f = info["factor"].value
    assert 0 < f < 1
    for t in ("retail_shop", "bar_restaurant", "hair_salon", "tailoring", "phone_charging"):
        assert cal[t].daily_kwh == pytest.approx(TYPES[t].daily_kwh * f)
    for t in ("milling", "welding", "carpentry", "cold_storage", "oil_pressing"):
        assert cal[t].daily_kwh == TYPES[t].daily_kwh
    tariff = prod.by_region(p["reference_tariff_usd_kwh"].value, region)
    r = run_productive(_inputs(tariff_usd_kwh=tariff, region=region))  # no price response
    assert r.price_multiplier.value == pytest.approx(1.0)
    assert r.calibration["target_kwh_month"].value == kwh_month
    # a user's plain number applies whatever the region
    q = resolve(prod.PARAMS, {"block4.amda_commercial_kwh_month": 20.0}, "block4")
    assert prod.calibrate(TYPES, q, region)[1]["target_kwh_month"].value == 20.0


def test_machinery_only_where_found_or_pinned() -> None:
    from gisele.core.pins import Pin

    no_mill = _twin(shops=2, untyped=6, mill=False)
    r = run_productive(_inputs(buildings=no_mill, scenario="low"))
    assert not {u.type_id for u in r.loads} & {"milling", "welding", "carpentry"}
    src = "Come Zebra et al. 2026"
    pins = (Pin(kind="milling", count=3, kw=11.0, source=src),)
    q = run_productive(_inputs(buildings=no_mill, scenario="low", pins=pins))
    mills = [u for u in q.loads if u.type_id == "milling"]
    assert len(mills) == 3
    assert all(u.status == "pinned" and u.tag.value == "user" and src in u.rule for u in mills)
    assert all(u.rated_kw == 11.0 and u.daily_kwh_year1 == 22.0 for u in mills)
    assert all(u.building_id is None and u.lon is None for u in mills)
    assert q.by_year[4].kwh.p50 > r.by_year[4].kwh.p50
    # the pinned users count toward the density target
    assert q.by_year[2].users.p50 <= r.by_year[2].users.p50 + 3


def test_surveyed_list_replaces_layer_one_and_is_measured() -> None:
    survey = (
        SurveyedBusiness(
            name="Moagem Sol", type_id="milling", kw=15.0, hours_per_day=5, building_id="b060"
        ),
    )
    r = run_productive(_inputs(survey=survey))
    s = [u for u in r.loads if u.status == "surveyed"]
    assert len(s) == 1 and s[0].tag.value == "measured" and s[0].daily_kwh_year1 == 75.0
    assert not any(u.building_id == "b060" and u.status != "surveyed" for u in r.loads)


def test_daytime_share_is_reported() -> None:
    r = run_productive(_inputs())
    assert 0.0 < float(r.daytime_share.value) <= 1.0  # type: ignore[arg-type]
    assert 0.0 < float(r.daytime_share_site.value) < 1.0  # type: ignore[arg-type]


def test_user_edits_are_tagged_user_or_measured() -> None:
    p = resolve(prod.PARAMS, {"block4.density_per_100_households": 20.0}, "block4")
    assert p["density_per_100_households"].value == 20.0
    assert p["density_per_100_households"].tag.value == "user"
    q = resolve(
        prod.PARAMS,
        {"block4.density_per_100_households": {"value": 18.0, "measured": True, "note": "survey"}},
        "block4",
    )
    assert q["density_per_100_households"].value == 18.0
    assert q["density_per_100_households"].tag.value == "measured"
    assert "survey" in q["density_per_100_households"].basis


def test_determinism() -> None:
    a = run_productive(_inputs())
    b = run_productive(_inputs())
    assert canonical.canonical_json(a) == canonical.canonical_json(b)


def test_pins_are_taken_as_given() -> None:
    """A pin is taken at the rating and hours the user gives; block 4's price response never touches
    it."""
    from gisele.core.pins import Pin

    no_mill = _twin(shops=2, untyped=0, mill=False)
    pins = (
        Pin(kind="milling", count=3, kw=11.0, source="Come Zebra et al. 2026"),
        Pin(kind="welding", kw=6.0, hours_per_day=2.5, source="field visit"),
    )
    # no density target, so no expected users: pins count towards the target, and with lever 2 at
    # the review's 5% the expected users would fill the rest
    no_target = {"block4.density_per_100_households": 0.0}
    for tariff in (0.10, 0.40):
        r = run_productive(_inputs(buildings=no_mill, tariff_usd_kwh=tariff, assumptions=no_target))
        q = run_productive(
            _inputs(buildings=no_mill, tariff_usd_kwh=tariff, pins=pins, assumptions=no_target)
        )
        extra = (q.draws - r.draws)[:, 2:]  # from year 3
        assert extra == pytest.approx(np.full_like(extra, (3 * 22.0 + 15.0) * 365.0), rel=1e-9)
    welder = next(u for u in q.loads if u.type_id == "welding")
    assert welder.daily_kwh_year1 == 15.0 and "taken as given" in welder.rule
    placed = Pin(kind="milling", kw=11.0, source="map", lon=34.1, lat=-23.3, precision_m=500)
    q = run_productive(_inputs(buildings=no_mill, pins=(placed,)))
    mill = next(u for u in q.loads if u.status == "pinned")
    assert mill.rule.endswith("taken as given; placed to +-500 m")


def test_the_generic_growth_of_the_businesses_found_is_removed() -> None:
    """No bundle carries it, no run reports it, and what was found (typed and untyped users, pins
    and anchors) keeps its energy year after year, the same in every bundle. Lever 2's new
    entrepreneurs keep their logistic."""
    from gisele.core.pins import Pin

    assert all("lever1_growth" not in sc for sc in prod.SCENARIOS.values())
    pins = (Pin(kind="welding", kw=6.0, hours_per_day=2.5, source="field visit"),)
    anchors = (Anchor(name="mill", kw=7.5, hours_per_day=6, lon=LON0, lat=LAT0 + 0.001),)
    found = {}
    for scenario in ("low", "central", "high"):
        r = run_productive(_inputs(scenario=scenario, pins=pins, anchors=anchors))
        assert not any("lever1" in k for k in r.parameters)
        days = [np.asarray(r.hourly_found[str(y)]) for y in range(1, 21)]
        assert all(np.array_equal(d, days[0]) for d in days[1:])
        found[scenario] = days[0]
        # lever 2 at its default 0% on every bundle: every draw's kWh is the same each year
        assert np.array_equal(r.draws, np.repeat(r.draws[:, :1], r.draws.shape[1], axis=1))
    # a share the user enters: the new entrepreneurs keep their logistic
    r = run_productive(
        _inputs(pins=pins, anchors=anchors, assumptions={"block4.lever2_share": 0.05})
    )
    ent = [r.by_year[y].new_entrepreneurs.p50 for y in range(4)]
    assert ent[0] < ent[1] < ent[2] < ent[3]
    assert np.array_equal(found["low"], found["central"])
    assert np.array_equal(found["central"], found["high"])
    # a run whose parameters still carry it reads past it
    old = run_productive(_inputs(assumptions={"block4.lever1_growth": 0.3}))
    assert np.array_equal(old.draws, run_productive(_inputs()).draws)


def test_an_assumption_set_from_before_reads_lever_1_past() -> None:
    from gisele.api.assumptions import import_set

    out = import_set(
        "key,value\nblock4.lever1_growth,0.3\nblock4.density_per_100_households,12.5\n"
    )
    assert out["errors"] == []
    assert out["assumptions"] == {"block4.density_per_100_households": 12.5}
    assert any(n.startswith("line 2: block4.lever1_growth read past") for n in out["notes"])


def test_the_found_hourly_day_leaves_out_the_modelled_load() -> None:
    """`hourly_found` is block 4's day without the expected baseline and the new entrepreneurs: zero
    where nothing is found, never above the whole."""
    r = run_productive(_inputs(buildings=_twin(shops=0, untyped=0, mill=False), scenario="low"))
    assert sum(float(sum(v)) for v in r.hourly.values()) > 0
    assert all(float(sum(v)) == 0.0 for v in r.hourly_found.values())
    r = run_productive(_inputs())
    assert set(r.hourly_found) == set(r.hourly)
    for y, v in r.hourly.items():
        assert (np.asarray(r.hourly_found[y]) <= np.asarray(v) + 1e-9).all()


@pytest.mark.parametrize("tariff", [0.10, 0.40, 1.2139])
def test_lever_2_never_moves_the_businesses_found(tariff: float) -> None:
    """A switch that is off must not move any number. The found businesses' hourly day (what
    productive use v2 sizes the run on) and the untyped buildings' drawn types come from the draw
    that is the median of their own kWh, never of a total that holds lever 2's new businesses or the
    expected baseline, so no lever 2 share moves them."""
    twin = _twin(shops=2, untyped=3)
    days, labels = [], []
    for share in (0.0, 0.05, 0.12, 0.25):
        r = run_productive(
            _inputs(
                buildings=twin, tariff_usd_kwh=tariff, assumptions={"block4.lever2_share": share}
            )
        )
        days.append(np.array([r.hourly_found[str(y)] for y in range(1, 21)]))
        labels.append(sorted((u.id, u.type_id) for u in r.loads if u.status == "existing_untyped"))
    assert labels[0], "the twin has untyped businesses"
    for d, lab in zip(days[1:], labels[1:], strict=True):
        assert np.array_equal(d, days[0])
        assert lab == labels[0]


def test_lever2_has_no_preset_share_on_any_bundle() -> None:
    """Every bundle's share is 0%, the named default scenario "No additional businesses", tagged
    default, with the studies that support no positive share."""
    for name, sc in prod.SCENARIOS.items():
        p = sc["lever2_share"]
        assert p.value == 0.0, name
        assert p.tag.value == "default"
        assert p.basis.startswith(prod.LEVER2_SCENARIO)
        assert any(s.startswith("Lee, Miguel and Wolfram 2020") for s in p.sources)
        assert any(s.startswith("Levine et al. 2022") for s in p.sources)
    assert prod.LEVER2_SCENARIO == (
        "No additional businesses: 0% of connected households start a small business by year 5"
    )


def test_a_share_the_user_enters_is_theirs_and_carries_the_note() -> None:
    """A share the user enters is tagged theirs (U) and carries the note wherever it shows;
    the default carries no note. At 0% the run counts no new micro-business."""
    twin = _twin(shops=1, untyped=1, mill=False)
    base = run_productive(_inputs(buildings=twin, scenario="central"))
    zero = base.parameters["central.lever2_share"]
    assert zero.value == 0.0 and zero.tag.value == "default"
    assert prod.LEVER2_NOTE not in (zero.note or "")
    assert all(y.new_entrepreneurs.p50 == 0.0 for y in base.by_year)
    entered = run_productive(
        _inputs(buildings=twin, scenario="central", assumptions={"block4.lever2_share": 0.05})
    )
    v = entered.parameters["central.lever2_share"]
    assert v.value == 0.05 and v.tag.value == "user"
    assert (v.note or "").endswith(prod.LEVER2_NOTE)
    assert entered.by_year[4].new_entrepreneurs.p50 > 0
    assert prod.LEVER2_NOTE == (
        "No study at rural mini-grid sites yet supports a positive share; this figure is the "
        "user's own."
    )
