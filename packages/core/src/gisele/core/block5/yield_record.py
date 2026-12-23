"""The solar yield record: the one-year P values for the weather alone and for the weather with the
estimate's own uncertainty, kept apart.

This record sits beside block 5's `yield_range`, which stays exactly as it is: a
step of its own, `row11_yield`, reads block 5's stored output and writes this record when its
switch, `row11.yield_record`, is on. Off, the default, the step writes `{"status": "off"}` and reads
nothing.

What the record holds:

- the quantity: the annual energy of PVGIS's PV output per installed kWp (PVGIS's `P` of
  a 1 kWp system after its 14% system loss), one operating year unless `horizon_years`
  says otherwise;
- the manifest: the source and database, the period, n, the year length (365 days, 29
  February dropped as in the typical year), the geometry block 5 asked for, the loss
  ledger, the hole-filling rule and how the hours are kept;
- every year's yield;
- the estimator: the shared routine's id and version (`gisele.core.quantiles`);
- weather only: the empirical P50 to P99 of the years, each with the short-record flag
  n (1 - p) < 1, and the named normal model on the years' mean and sample SD beside them;
- combined: the normal model with the weather's spread and the estimate's own components
  (satellite, model, loss) and their covariance, `Var = sum var + 2 sum cov`. Each
  component is a declared parameter, a D placeholder; an unset one leaves combined not
  available while weather only stands.

Over a horizon of N years the weather's variance falls as the v / N^2 [N + 2 sum (N - k) rho_k],
with rho_k = rho_1^k (an AR(1) shape, a D choice), and the persistent components do not fall at all.
The empirical set is one-year only.

Nothing sizes or prices on this record: block 6 and every step after it size on the typical year, as
before. An annual P value is not an hourly year.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from gisele.core import quantiles as qs
from gisele.core.params import Param, param
from gisele.core.types import Tag, Value

# 1: the record, weather only and combined apart, behind row11.yield_record
CODE_VERSION = "row11_yield/1"
LEVELS = (0.50, 0.90, 0.95, 0.99)
UNIT = "kWh/kWp/year"
SOURCE = "docs/methods/06-site-and-resource.md"
PLACEHOLDER_A241 = "placeholder; no source yet"
PARAMS: dict[str, Param] = {
    "yield_record": param(
        False,
        "on/off",
        "the solar yield record beside block 5's P50 to "
        "P99, with the short-record flag and weather only kept apart from combined. Off by "
        "default; block 5's own P values are unchanged either way and nothing sizes on this",
    ),
    "combined_satellite_share": param(
        0.05,
        "share of the mean",
        f"the satellite irradiance's uncertainty, one sigma; {PLACEHOLDER_A241}",
    ),
    "combined_model_share": param(
        0.02,
        "share of the mean",
        f"the PV model's uncertainty, one sigma; {PLACEHOLDER_A241}",
    ),
    "combined_loss_share": param(
        0.02,
        "share of the mean",
        f"the system loss's uncertainty, one sigma; {PLACEHOLDER_A241}",
    ),
    "combined_correlation": param(
        0.0,
        "correlation",
        "the correlation between each pair of the persistent components; placeholder: 0 is "
        "the zero-covariance assumption a root-sum-square needs",
    ),
    "horizon_years": param(
        1,
        "years",
        "the energy quantity's horizon: 1, one operating year; N, the mean of N years "
        "(a D choice of the study)",
    ),
    "interannual_lag1_correlation": param(
        0.0,
        "correlation",
        "the lag-1 correlation of annual yields, rho_k = rho_1^k; placeholder: 0, "
        "independent years",
    ),
}
COMPONENTS = (
    ("satellite", "combined_satellite_share"),
    ("model", "combined_model_share"),
    ("loss", "combined_loss_share"),
)
LIMITS = (
    "a P value here is a one-year PV yield exceeded with that probability, not served "
    "energy, cash flow, a subsidy, loan cover or a confidence interval on the mean",
    "an annual P value is not an hourly year: block 6 sizes on the typical year, and a "
    "shape-held P90 scenario is not a chronology ensemble",
    "a short record's P95 and P99 are short-record tail diagnostics, not validated "
    "future guarantees",
    "the combined set rests on the placeholder components named with it",
)


def _label(p: float) -> str:
    return f"P{round(p * 100)}"


def _tag(raw: Any) -> Tag:
    try:
        return Tag(str(raw))
    except ValueError:
        return Tag.DEFAULT


def _level(value: Value, p: float, n: int) -> dict[str, Any]:
    return {
        "exceedance": p,
        "q": round(1.0 - p, 12),
        "n_times_tail": round(n * (1.0 - p), 6),
        "short_record": qs.short_record(n, p),
        "value": value.model_dump(mode="json"),
    }


def backup_without_storage_kwh(demand: Sequence[float], pv: Sequence[float]) -> float:
    """The backup energy a load needs with no storage and unlimited backup, hour by hour: the sum of
    the demand PV leaves unmet. The chronology fixture: the same annual PV energy can need different
    backup, so an annual P value cannot stand for a weather year."""
    d = np.asarray(demand, dtype=np.float64)
    g = np.asarray(pv, dtype=np.float64)
    return float(np.maximum(d - g, 0.0).sum())


# PVGIS's request keys that let it choose the angles itself, year by year in `seriescalc`
OPTIMISED = ("optimalangles", "optimalinclination")
PER_YEAR_LIMIT = (
    "the years were simulated at PVGIS's optimum for each year, so each year's array may "
    "differ: these P values describe the per-year optimum, not one fixed array, and no "
    "fixed-design exceedance is claimed"
)


def specific_energy_kwh_per_kwp(power_kw_per_kwp: Sequence[float], dt_h: Sequence[float]) -> float:
    """Energy per installed kWp from AC power per kWp and each interval's length in hours, sum g dt:
    [1, 2] kW/kWp over two half hours is 1.5 kWh/kWp, not 3."""
    g = np.asarray(power_kw_per_kwp, dtype=np.float64)
    dt = np.asarray(dt_h, dtype=np.float64)
    if g.shape != dt.shape:
        raise ValueError("one interval length for each power value")
    return float((g * dt).sum())


def _number(x: Any) -> bool:
    """Whether a geometry field holds a finite number (0 included: a flat array or a south
    aspect is still established)."""
    try:
        return x is not None and not isinstance(x, bool) and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def array_geometry(res: Mapping[str, Any]) -> dict[str, Any]:
    """Whether the stored record establishes one physical array for every year. PVGIS asked for its
    optimal angles (or inclination) optimises them in each year's `seriescalc`, so those years are
    not one array; the long-term angles for every year or a fixed request are; NASA POWER's one year
    is one array. A fixed request needs both its angle and its aspect, and a modelled year both its
    tilt and its azimuth; anything else, a request naming only the database among them, is
    unverified, never assumed."""
    mounting = dict(res.get("mounting") or {})
    request = dict(mounting.get("request") or {})
    rule = str(mounting.get("rule") or "")
    if mounting.get("per_year_optimum_broke") or "for every year" in rule:
        fixed: bool | None = True
        why = "PVGIS's long-term angles asked for every year: one array"
    elif any(request.get(k) for k in OPTIMISED):
        fixed = False
        why = PER_YEAR_LIMIT
    elif _number(request.get("angle")) and _number(request.get("aspect")):
        fixed = True
        why = "a fixed inclination and aspect asked for every year: one array"
    elif (
        str(res.get("source", "")) != "pvgis"
        and _number(mounting.get("slope_deg"))
        and _number(mounting.get("azimuth_deg"))
    ):
        fixed = True
        why = "one modelled year at a fixed tilt and aspect: one array"
    else:
        fixed = None
        why = "the record keeps no request: one physical array for every year is unverified"
    return {
        "fixed_array": fixed,
        "status": "verified" if fixed else "unverified" if fixed is None else "per_year",
        "note": why,
        "request": request,
        "rule": rule,
        "slope_deg": mounting.get("slope_deg"),
        "azimuth_deg": mounting.get("azimuth_deg"),
    }


def _manifest(res: Mapping[str, Any], years: list[int]) -> dict[str, Any]:
    mounting = dict(res.get("mounting") or {})
    holes = dict(res.get("holes") or {})
    array = array_geometry(res)
    return {
        "source": str(res.get("source", "")),
        "database": str(res.get("database", "")),
        "solar_source": dict(res.get("solar_source") or {}),
        "period": [years[0], years[-1]] if years else [],
        "n_years": len(years),
        "year_length_days": 365,
        "leap_day": "29 February dropped from every year, as in the typical year",
        "unit": UNIT,
        "quantity": "the annual sum of PVGIS's hourly PV output P of a 1 kWp (DC) system after "
        "its 14% system loss, over 1,000; no spectral term (PVcalc's E_y carries one)",
        "geometry": mounting,
        "array": array,
        "loss_ledger": {
            "system_loss_share": 0.14,
            "note": "PVGIS's default system loss, inside every year's P; the combined set's "
            "loss component is its uncertainty, not a second loss",
        },
        "fill": holes.get("rule") or "no fill recorded",
        "chronology": "calendar years from PVGIS seriescalc, hours shifted to local standard "
        f"time; {array['note']}",
    }


def yield_record(resource: Mapping[str, Any] | None, params: Mapping[str, Param]) -> dict[str, Any]:
    """The record from block 5's stored `resource` summary, or `{"status": "off"}`."""
    if not params["yield_record"].value:
        return {"status": "off"}
    horizon = int(params["horizon_years"].value)
    base: dict[str, Any] = {
        "code_version": CODE_VERSION,
        "source": SOURCE,
        "quantity": {
            "what": "one-year PV yield per installed kWp exceeded with probability p"
            if horizon == 1
            else f"the mean PV yield of {horizon} years per installed kWp exceeded with "
            "probability p",
            "unit": UNIT,
            "horizon_years": horizon,
        },
        "estimator": {
            "id": qs.Estimator.TYPE7.value,
            "version": qs.QUANTILES_VERSION,
            "rule": qs.RULES[qs.Estimator.TYPE7],
        },
        "limits": list(LIMITS),
        "parameters": {k: p.as_value().model_dump(mode="json") for k, p in params.items()},
    }
    if resource is None:
        why = "block 5 holds no solar year: no record"
        return {**base, "status": "not_available", "note": why, "weather_only": {}, "combined": {}}
    by_year = {
        int(k): float(v) for k, v in (resource.get("annual_kwh_per_kwp_by_year") or {}).items()
    }
    years = sorted(by_year)
    tag = _tag(resource.get("tag"))
    typical = resource.get("annual_kwh_per_kwp") or {}
    typical_value = typical.get("value")
    manifest = _manifest(resource, years)
    if manifest["array"]["fixed_array"] is not True:
        base["limits"] = [*base["limits"], manifest["array"]["note"]]
    out: dict[str, Any] = {
        **base,
        "manifest": manifest,
        "years": [{"year": y, "kwh_per_kwp": by_year[y]} for y in years],
        "typical_year": Value(
            value=typical_value,
            unit=UNIT,
            tag=tag,
            note="the year block 6 sizes on: PVGIS's month selection, not the P50 by "
            "definition, and the years' mean is not their median by definition",
        ).model_dump(mode="json"),
    }
    if len(years) < 2:
        db = out["manifest"]["database"] or out["manifest"]["source"] or "the solar source"
        why = (
            f"{db} gives one year here: it supports a deterministic yield, not an "
            "empirical spread between years, so no P50 to P99 (not zero)"
            if years
            else "the solar record keeps no year's yield: no P50 to P99 (not zero)"
        )
        return {**out, "status": "not_available", "note": why, "weather_only": {}, "combined": {}}

    ys = [by_year[y] for y in years]
    n = len(ys)
    mean = float(np.mean(ys))
    sd = qs.sample_sd(ys)
    span = f"{years[0]} to {years[-1]}"
    rho1 = float(params["interannual_lag1_correlation"].value)
    weather_var = qs.n_year_mean_variance(sd * sd, [rho1**k for k in range(1, horizon)], horizon)
    weather_sd = math.sqrt(weather_var)

    def val(x: float | None, note: str, t: Tag = tag, why: str | None = None) -> Value:
        if x is None:
            return Value.unavailable(why or note, UNIT)
        return Value(
            value=round(x, 2),
            unit=UNIT,
            tag=t,
            sources=(SOURCE,),
            note=f"{note}; {100.0 * x / mean:.1f}% of the mean",
        )

    empirical: dict[str, Any] = {}
    normal: dict[str, Any] = {}
    for p in LEVELS:
        lab = _label(p)
        if horizon == 1:
            got = qs.exceedance(ys, p)
            diag = (
                "; a short-record tail diagnostic (n (1 - p) < 1), not a validated future guarantee"
                if qs.short_record(n, p)
                else ""
            )
            v = val(
                got.value,
                f"exceeded in {round(p * 100)}% of years: Q({got.q:g}) of {n} years' yields "
                f"({span}), {got.estimator}{diag}",
            )
        else:
            v = Value.unavailable(
                f"the annual sample gives one-year quantiles; a mean of {horizon} years "
                "is read from the normal model only",
                UNIT,
            )
        empirical[lab] = _level(v, p, n)
        x = qs.normal_exceedance(mean, weather_sd, p)
        if x < 0:
            nv = Value.unavailable(
                f"the normal model's {lab} falls below zero: the model is unsuitable here, "
                "and clipping it would keep a false probability label",
                UNIT,
            )
        else:
            nv = val(
                x,
                f"exceeded with probability {p:g}: the named normal model, the years' mean "
                f"plus Phi^-1({1 - p:.2f}) x {weather_sd:.2f}"
                + (f" (the sample SD over a {horizon}-year mean)" if horizon > 1 else ""),
            )
        normal[lab] = _level(nv, p, n)
    sd_y = (resource.get("yield_range") or {}).get("sd_y") or {}
    out["weather_only"] = {
        "mean": val(mean, f"mean of {n} years ({span})").model_dump(mode="json"),
        "sd": Value(
            value=round(sd, 2),
            unit=UNIT,
            tag=tag,
            sources=(SOURCE,),
            note=f"sample standard deviation (n - 1) of the {n} years",
        ).model_dump(mode="json"),
        "sd_y_pvgis": sd_y.get("value"),
        "empirical": empirical,
        "normal": normal,
    }
    out["combined"] = _combined(params, mean, weather_sd, n, tag, horizon)
    out["status"] = "computed"
    out["note"] = (
        f"the PV yield's spread over {n} years of {out['manifest']['database']} ({span}); "
        "reports only, block 6 sizes on the typical year"
    )
    return out


def _combined(
    params: Mapping[str, Param],
    mean: float,
    weather_sd: float,
    n: int,
    tag: Tag,
    horizon: int,
) -> dict[str, Any]:
    unset = [key for _name, key in COMPONENTS if params[key].value is None]
    if params["combined_correlation"].value is None:
        unset.append("combined_correlation")
    if unset:
        return {
            "status": "not_available",
            "note": f"unset: {', '.join(unset)}; a missing component is not zero "
            "uncertainty, so combined is not evaluated (weather only stands)",
            "levels": {},
        }
    shares = {name: float(params[key].value) for name, key in COMPONENTS}
    rho = float(params["combined_correlation"].value)
    try:
        # the persistent structure is checked on its own, before the weather is added, so the
        # weather's variance never hides an impossible one
        persistent_var = qs.combined_variance(list(shares.values()), rho)
    except ValueError as exc:
        return {
            "status": "not_available",
            "note": f"the persistent components are not a valid covariance: {exc}",
            "levels": {},
        }
    weather_share = weather_sd / mean
    var = weather_share**2 + persistent_var
    sigma = math.sqrt(var)
    components = {
        "weather": Value(
            value=round(weather_share, 4),
            unit="share of the mean",
            tag=tag,
            note="the years' sample SD over their mean"
            + (f", over a {horizon}-year mean" if horizon > 1 else ""),
        ).model_dump(mode="json"),
        **{
            name: Value(
                value=float(params[key].value),
                unit="share of the mean",
                tag=params[key].tag,
                note=params[key].basis,
            ).model_dump(mode="json")
            for name, key in COMPONENTS
        },
    }
    levels: dict[str, Any] = {}
    for p in LEVELS:
        lab = _label(p)
        x = qs.normal_exceedance(mean, mean * sigma, p)
        v = (
            Value.unavailable(
                f"the combined normal model's {lab} falls below zero: unsuitable, not clipped",
                UNIT,
            )
            if x < 0
            else Value(
                value=round(x, 2),
                unit=UNIT,
                tag=Tag.DEFAULT,
                sources=(SOURCE,),
                note=f"exceeded with probability {p:g}, the weather and the estimate's own "
                f"uncertainty together: the mean x (1 + Phi^-1({1 - p:.2f}) x {sigma:.4f}); "
                f"{100.0 * x / mean:.1f}% of the mean",
            )
        )
        levels[lab] = _level(v, p, n)
    return {
        "status": "computed",
        "note": "Var = sum var + 2 sum cov over the persistent components, the weather "
        "independent of them; the persistent components do not shrink with the horizon",
        "sigma": Value(
            value=round(sigma, 4),
            unit="share of the mean",
            tag=Tag.DEFAULT,
            sources=(SOURCE,),
            note="combined one-sigma share; rests on placeholder components",
        ).model_dump(mode="json"),
        "components": components,
        "correlation": rho,
        "levels": levels,
    }
