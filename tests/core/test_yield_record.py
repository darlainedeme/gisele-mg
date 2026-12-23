"""Tests of yield record."""

from __future__ import annotations

import math
from typing import Any

import pytest

from gisele.core import quantiles as qs
from gisele.core.block5 import yield_record as yr
from gisele.core.params import resolve

YEARS = {"2005": 120.0, "2006": 100.0, "2007": 140.0, "2008": 110.0, "2009": 130.0}


def resource(by_year: dict[str, float] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "source": "pvgis",
        "database": "PVGIS-SARAH3",
        "tag": "measured",
        "annual_kwh_per_kwp": {"value": 125.0, "unit": "kWh/kWp/year", "tag": "measured"},
        "annual_kwh_per_kwp_by_year": YEARS if by_year is None else by_year,
        "mounting": {"slope": 17.0, "azimuth": -179.0, "rule": "north-facing"},
        "holes": {"rule": "SARAH3 holes filled from ERA5"},
        "solar_source": {"service": "PVGIS", "version": "5.3"},
        "yield_range": {"sd_y": {"value": 15.0}},
        **extra,
    }


def on(**edits: Any) -> dict[str, Any]:
    edits = {"yield_record": True, **edits}
    return resolve(yr.PARAMS, {f"row11.{k}": v for k, v in edits.items()}, "row11")


def test_the_switch_ships_off_and_every_parameter_is_tagged() -> None:
    assert yr.PARAMS["yield_record"].value is False
    for name, p in yr.PARAMS.items():
        assert p.tag == "default", name
        assert p.basis, name
    for name in ("combined_satellite_share", "combined_model_share", "combined_loss_share"):
        assert "placeholder" in yr.PARAMS[name].basis


def test_off_says_off_and_nothing_else() -> None:
    assert yr.yield_record(resource(), yr.PARAMS) == {"status": "off"}


def test_sample_through_the_record() -> None:
    out = yr.yield_record(resource(), on())
    assert out["status"] == "computed"
    m = out["manifest"]
    assert m["n_years"] == 5 and m["period"] == [2005, 2009]
    assert m["year_length_days"] == 365 and m["database"] == "PVGIS-SARAH3"
    assert m["geometry"]["slope"] == 17.0
    assert [y["year"] for y in out["years"]] == [2005, 2006, 2007, 2008, 2009]
    assert out["estimator"]["id"] == "type7"
    assert out["estimator"]["version"] == qs.QUANTILES_VERSION
    emp = out["weather_only"]["empirical"]
    assert emp["P50"]["value"]["value"] == 120.0
    assert emp["P90"]["value"]["value"] == pytest.approx(104.0)
    assert emp["P95"]["value"]["value"] == pytest.approx(102.0)
    assert emp["P99"]["value"]["value"] == pytest.approx(100.4)
    # the short-record flag n(1 - p) < 1, shown on the level, never hiding it
    assert [emp[k]["short_record"] for k in ("P50", "P90", "P95", "P99")] == [
        False,
        True,
        True,
        True,
    ]
    assert emp["P99"]["value"]["tag"] == "measured"  # the producer's lineage
    assert "short-record tail diagnostic" in emp["P99"]["value"]["note"]


def test_weather_only_and_combined_are_kept_apart() -> None:
    out = yr.yield_record(resource(), on())
    mean = 120.0
    sd = float(qs.sample_sd(list(YEARS.values())))
    normal = out["weather_only"]["normal"]
    assert normal["P90"]["value"]["value"] == pytest.approx(
        qs.normal_exceedance(mean, sd, 0.9), abs=0.01
    )
    comb = out["combined"]
    assert comb["status"] == "computed"
    sigma = math.sqrt((sd / mean) ** 2 + 0.05**2 + 0.02**2 + 0.02**2)
    assert comb["sigma"]["value"] == pytest.approx(sigma, abs=1e-4)
    assert comb["sigma"]["tag"] == "default"
    assert comb["levels"]["P90"]["value"]["value"] == pytest.approx(
        mean * (1 - 1.2815515655446 * sigma), abs=0.01
    )
    assert comb["levels"]["P90"]["value"]["tag"] == "default"
    # weather-only never borrows the combined stack
    assert normal["P90"]["value"]["value"] > comb["levels"]["P90"]["value"]["value"]


def test_an_unset_component_leaves_combined_unavailable_and_weather_only_stands() -> None:
    out = yr.yield_record(resource(), on(combined_model_share=None))
    assert out["combined"]["status"] == "not_available"
    assert "combined_model_share" in out["combined"]["note"]
    assert out["combined"]["levels"] == {}
    assert out["weather_only"]["empirical"]["P90"]["value"]["value"] == pytest.approx(104.0)


def test_covariance_enters_the_stack() -> None:
    zero = yr.yield_record(resource(), on())["combined"]["sigma"]["value"]
    pos = yr.yield_record(resource(), on(combined_correlation=0.5))["combined"]["sigma"]
    # Var = sum var + 2 sum cov over the three persistent pairs
    sd = float(qs.sample_sd(list(YEARS.values()))) / 120.0
    p = (0.05, 0.02, 0.02)
    cov = 2 * 0.5 * (p[0] * p[1] + p[0] * p[2] + p[1] * p[2])
    want = math.sqrt(sd**2 + sum(x * x for x in p) + cov)
    assert pos["value"] == pytest.approx(want, abs=1e-4) and pos["value"] > zero


def test_a_negative_normal_tail_is_unsuitable_not_clipped() -> None:
    years = {"2005": 1.0, "2006": 100.0, "2007": 1.0, "2008": 100.0}
    out = yr.yield_record(resource(years), on())
    p99 = out["weather_only"]["normal"]["P99"]["value"]
    assert p99["status"] == "unavailable" and p99["value"] is None
    assert "below zero" in p99["note"]


def test_one_year_gives_no_p_value_never_zero() -> None:
    out = yr.yield_record(resource({"2023": 1500.0}, source="nasa_power"), on())
    assert out["status"] == "not_available"
    assert "one year" in out["note"]
    assert out["weather_only"] == {} and out["combined"] == {}
    assert yr.yield_record(None, on())["status"] == "not_available"


def test_an_n_year_horizon_keeps_persistent_error_whole() -> None:
    one = yr.yield_record(resource(), on())
    ten = yr.yield_record(resource(), on(horizon_years=10))
    assert ten["quantity"]["horizon_years"] == 10
    # the annual sample gives one-year quantiles only
    assert ten["weather_only"]["empirical"]["P90"]["value"]["status"] == "unavailable"
    sd = float(qs.sample_sd(list(YEARS.values())))
    want = qs.normal_exceedance(120.0, math.sqrt(sd**2 / 10), 0.9)
    assert ten["weather_only"]["normal"]["P90"]["value"]["value"] == pytest.approx(want, abs=0.01)
    # independent years shrink, the 5%, 2% and 2% do not
    s1, s10 = one["combined"]["sigma"]["value"], ten["combined"]["sigma"]["value"]
    floor = math.sqrt(0.05**2 + 0.02**2 + 0.02**2)
    assert floor < s10 < s1
    assert s10 == pytest.approx(math.sqrt((sd / 120) ** 2 / 10 + floor**2), abs=1e-4)


def test_lag_correlation_slows_the_shrinking() -> None:
    sd = float(qs.sample_sd(list(YEARS.values())))
    ten = yr.yield_record(resource(), on(horizon_years=10, interannual_lag1_correlation=0.5))
    rho = [0.5**k for k in range(1, 10)]
    var = qs.n_year_mean_variance(sd**2, rho, 10)
    want = qs.normal_exceedance(120.0, math.sqrt(var), 0.9)
    assert ten["weather_only"]["normal"]["P90"]["value"]["value"] == pytest.approx(want, abs=0.01)


def test_the_typical_year_is_not_called_p50() -> None:
    out = yr.yield_record(resource(), on())
    assert out["typical_year"]["value"] == 125.0
    assert "not the P50" in out["typical_year"]["note"]
    assert any("loan cover" in line for line in out["limits"])


def test_chronology_fixture_equal_energy_different_backup() -> None:
    assert yr.backup_without_storage_kwh([1.0, 1.0], [1.0, 1.0]) == 0.0
    assert yr.backup_without_storage_kwh([1.0, 1.0], [2.0, 0.0]) == 1.0


def test_a_user_edit_is_tagged_user() -> None:
    p = on(combined_satellite_share=0.04)
    assert p["combined_satellite_share"].tag == "user"
    out = yr.yield_record(resource(), p)
    assert out["combined"]["components"]["satellite"]["tag"] == "user"


def test_every_parameter_is_declared() -> None:
    # the record's parameters are declared rows, so the register lists each one
    assert set(yr.PARAMS) >= {
        "yield_record",
        "combined_satellite_share",
        "combined_model_share",
        "combined_loss_share",
        "combined_correlation",
        "horizon_years",
        "interannual_lag1_correlation",
    }


def test_an_invalid_persistent_covariance_is_refused_whatever_the_weather() -> None:
    wide = {"2005": 70.0, "2006": 130.0, "2007": 80.0, "2008": 120.0}
    out = yr.yield_record(
        resource(wide),
        on(
            combined_satellite_share=0.1,
            combined_model_share=0.1,
            combined_loss_share=0.1,
            combined_correlation=-0.75,
        ),
    )
    assert out["combined"]["status"] == "not_available"
    assert "positive semidefinite" in out["combined"]["note"]
    assert out["weather_only"]["empirical"]["P50"]["value"]["value"] == 100.0
    # -0.5 is the bound for three: allowed
    ok = yr.yield_record(
        resource(wide),
        on(
            combined_satellite_share=0.1,
            combined_model_share=0.1,
            combined_loss_share=0.1,
            combined_correlation=-0.5,
        ),
    )
    assert ok["combined"]["status"] == "computed"
    neg = yr.yield_record(resource(), on(combined_model_share=-0.02))
    assert neg["combined"]["status"] == "not_available"


@pytest.mark.parametrize(
    ("mounting", "fixed"),
    [
        ({"request": {"optimalangles": 1, "peakpower": 1}, "rule": "optimal"}, False),
        ({"request": {"aspect": 180, "optimalinclination": 1}, "rule": "north"}, False),
        (
            {
                "request": {"optimalangles": 1},
                "rule": "PVGIS's long-term optimum, PVcalc's inclination and aspect, for "
                "every year: PVGIS's per-year optimum broke at the site",
                "per_year_optimum_broke": [2005],
            },
            True,
        ),
        ({"request": {"angle": 15, "aspect": 0}}, True),
        ({"request": {"angle": 0, "aspect": 0}}, True),  # flat and south: still established
        ({}, None),
        ({"request": {"raddatabase": "PVGIS-SARAH3"}}, None),
        ({"request": {"angle": 15}}, None),
    ],
)
def test_one_physical_array_is_never_assumed(mounting: dict[str, Any], fixed: bool | None) -> None:
    out = yr.yield_record(resource(mounting=mounting), on())
    array = out["manifest"]["array"]
    assert array["fixed_array"] is fixed
    if fixed is not True:
        assert array["note"] in out["limits"]
        assert "one physical array for every year" not in out["manifest"]["chronology"] or (
            "unverified" in out["manifest"]["chronology"]
        )
    else:
        assert array["note"] not in out["limits"]


@pytest.mark.parametrize(
    ("mounting", "fixed"),
    [
        ({"slope_deg": 24.0, "azimuth_deg": 0.0}, True),
        ({"slope_deg": 24.0}, None),
        ({"technology": "c-Si"}, None),
    ],
)
def test_a_modelled_year_needs_its_tilt_and_azimuth(
    mounting: dict[str, Any], fixed: bool | None
) -> None:
    res = resource({"2023": 1500.0}, source="nasa_power", mounting=mounting)
    assert yr.array_geometry(res)["fixed_array"] is fixed
