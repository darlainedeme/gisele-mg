"""The solar year's spread between years: beside the typical year block 6 sizes on, the one-year PV
yields exceeded with 50, 90, 95 and 99% probability. Reports only: block 6 and every step after it
size on the typical year, as before, and read none of this.

An energy yield's P90 is the yield exceeded in 90% of years, the 10th percentile of the
annual yield (non-exceedance 10%), the solar industry's convention. It is the opposite end
of the P10 to P90 band GISEle's Monte Carlo prints elsewhere, where P90 is the high case,
so every label here says "exceeded".

Three sets, each labelled:

- empirical: the percentiles of PVGIS's annual yields of every year of its database, 19
  years of SARAH3 (2005 to 2023), linear interpolation between order statistics
  (Hyndman and Fan's type 7, numpy's default). With 19 years, P95 and P99 rest on the one
  or two lowest years;
- normal: the mean of those years less z times PVGIS's own standard deviation between
  years (`SD_y` of PVcalc), z the standard normal quantile (1.2816 for P90, 1.6449 for
  P95, 2.3263 for P99);
- combined: the normal one-year yield with the weather's spread and the estimate's own uncertainty
  together, root-sum-square of shares of the mean: SD_y over the mean, 5% for the satellite data, 2%
  for the PV model and 2% for the losses (tagged default).

The typical year is not P50: it is PVGIS's month selection, and beside the mean it shows by
how much.
"""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from gisele.core.types import Tag, Value

LEVELS = (50, 90, 95, 99)
# the standard normal quantile below which a share 1 - p/100 of years falls
Z = {p: abs(NormalDist().inv_cdf(1.0 - p / 100.0)) for p in LEVELS}
PERCENTILE_METHOD: Literal["linear"] = "linear"  # Hyndman and Fan type 7, numpy's default
STACK: dict[str, tuple[float, str]] = {
    "satellite": (0.05, "the satellite irradiance's uncertainty (SARAH3), 5% of the mean"),
    "model": (0.02, "the PV model's uncertainty, 2% of the mean"),
    "loss": (0.02, "the system loss's uncertainty (14% assumed), 2% of the mean"),
}
SOURCE = "docs/methods/06-site-and-resource.md"
UNIT = "kWh/kWp/year"
OFF_NOTE = (
    "probability labels off (Study options, Solar yield P50 to P99): the typical year and "
    "the years' yields are reported without P values"
)


class YieldRange(BaseModel):
    """The spread of the annual PV yield between years, beside the typical year."""

    status: str  # "computed", "off" (the switch) or "not_available" (one year only)
    note: str
    shown: bool  # the Study options switch, `block5.solar_uncertainty`
    database: str
    years: list[int] = Field(default_factory=list)  # the first and last year
    n_years: int = 0
    typical_year: Value
    mean: Value
    sd_y: Value
    typical_over_mean: Value
    empirical: dict[str, Value] = Field(default_factory=dict)
    normal: dict[str, Value] = Field(default_factory=dict)
    combined: dict[str, Value] = Field(default_factory=dict)
    combined_sigma: Value = Field(default_factory=lambda: Value.unavailable("not computed"))
    stack: dict[str, Value] = Field(default_factory=dict)
    method: str = (
        "P90 is the one-year yield exceeded in 90% of years, the 10th percentile; empirical: "
        "percentiles of the years' yields, linear between order statistics (Hyndman and Fan "
        "type 7); normal: the mean less z times PVGIS's SD_y; combined: the mean less z times "
        "the root-sum-square of SD_y over the mean, 5% satellite, 2% model and 2% loss"
    )


def _label(p: int) -> str:
    return f"P{p}"


def _nth(p: int) -> str:
    """The percentile a P value is: P90's is the 10th, P99's the 1st."""
    q = 100 - p
    return f"{q}{'st' if q % 10 == 1 and q != 11 else 'th'}"


def _unavailable(note: str) -> dict[str, Value]:
    return {_label(p): Value.unavailable(note, UNIT) for p in LEVELS}


def yield_range(
    payload: dict[str, Any],
    typical_kwh: float,
    tag: Tag,
    sources: tuple[str, ...],
    shown: bool = True,
) -> YieldRange:
    """The spread at a point from its solar record (`gisele.data.resource`): the annual yield of
    every year and PVGIS's SD_y. A record with fewer than two years (NASA POWER's one year) gives no
    P value: each one is reported as not available, never as zero."""
    db = str(payload.get("database", ""))
    by_year = {
        str(k): float(v) for k, v in (payload.get("annual_kwh_per_kwp_by_year") or {}).items()
    }
    sd_y = payload.get("sd_y_kwh_per_kwp")
    typical = Value(
        value=round(typical_kwh, 2),
        unit=UNIT,
        tag=tag,
        sources=sources,
        note="the typical year block 6 sizes on: PVGIS's TMY months, 365 days"
        if payload.get("source") == "pvgis"
        else f"the year block 6 sizes on: {db or 'the solar source'}, 365 days",
    )
    if len(by_year) < 2:
        if payload.get("source") == "pvgis":
            why = "this PVGIS record keeps no year's yield: no P50 to P99"
        else:
            why = (
                f"{db or 'the solar source'} gives one year here: no spread between years, "
                "so no P50 to P99 (not zero)"
            )
        none = Value.unavailable(why, UNIT)
        return YieldRange(
            status="not_available",
            note=why,
            shown=shown,
            database=db,
            years=[int(y) for y in payload.get("years_available") or []],
            n_years=max(len(by_year), 1),
            typical_year=typical,
            mean=none,
            sd_y=none,
            typical_over_mean=Value.unavailable(why, "ratio"),
            empirical=_unavailable(why) if shown else {},
            normal=_unavailable(why) if shown else {},
            combined=_unavailable(why) if shown else {},
            combined_sigma=Value.unavailable(why, "share"),
        )
    years = sorted(by_year, key=int)
    ys = np.array([by_year[y] for y in years], dtype=np.float64)
    mean = float(ys.mean())
    span = f"{years[0]} to {years[-1]}"
    n = len(years)
    years_note = f"{n} years of {db}, {span}, each 365 days as the typical year"
    out: dict[str, Any] = {
        "status": "computed" if shown else "off",
        "note": (
            f"the one-year yield's spread over {years_note}; reports only, block 6 sizes on "
            "the typical year"
            if shown
            else OFF_NOTE
        ),
        "shown": shown,
        "database": db,
        "years": [int(years[0]), int(years[-1])],
        "n_years": n,
        "typical_year": typical,
        "mean": Value(
            value=round(mean, 2), unit=UNIT, tag=tag, sources=sources, note=f"mean of {years_note}"
        ),
        "sd_y": (
            Value(
                value=round(float(sd_y), 2),
                unit=UNIT,
                tag=tag,
                sources=sources,
                note="PVGIS's standard deviation of the annual yield between years (PVcalc "
                f"SD_y), {span}",
            )
            if sd_y is not None
            else Value.unavailable("PVGIS gave no SD_y", UNIT)
        ),
        "typical_over_mean": Value(
            value=round(typical_kwh / mean, 4),
            unit="ratio",
            tag=tag,
            sources=sources,
            note="the typical year over the mean of the years: the typical year is PVGIS's "
            "month selection, not the P50",
        ),
    }
    if not shown:
        return YieldRange(**out, method="")

    def v(x: float, what: str, t: Tag = tag, src: tuple[str, ...] = sources) -> Value:
        return Value(
            value=round(x, 2),
            unit=UNIT,
            tag=t,
            sources=src,
            note=f"{what}; {100.0 * x / mean:.1f}% of the mean",
        )

    out["empirical"] = {
        _label(p): v(
            float(np.percentile(ys, 100 - p, method=PERCENTILE_METHOD)),
            f"exceeded in {p}% of years: the {_nth(p)} percentile of {n} years' yields "
            f"({span}), linear between order statistics",
        )
        for p in LEVELS
    }
    if sd_y is not None:
        sd = float(sd_y)
        out["normal"] = {
            _label(p): v(
                mean - Z[p] * sd,
                (
                    f"exceeded in {p}% of years: the mean less {Z[p]:.4f} x PVGIS's SD_y "
                    f"({sd:.2f}), a normal distribution"
                )
                if p != 50
                else "exceeded in 50% of years: the mean, a normal distribution",
            )
            for p in LEVELS
        }
        rel = sd / mean
        shares = {"interannual": rel, **{k: s for k, (s, _w) in STACK.items()}}
        sigma = math.sqrt(sum(s * s for s in shares.values()))
        src = (*sources, SOURCE)
        out["stack"] = {
            "interannual": Value(
                value=round(rel, 4),
                unit="share",
                tag=tag,
                sources=sources,
                note="the weather's spread between years: PVGIS's SD_y over the mean",
            ),
            **{
                k: Value(value=s, unit="share", tag=Tag.DEFAULT, sources=(SOURCE,), note=w)
                for k, (s, w) in STACK.items()
            },
        }
        out["combined_sigma"] = Value(
            value=round(sigma, 4),
            unit="share",
            tag=Tag.DEFAULT,
            sources=src,
            note="root-sum-square of the weather's spread and the 5%, 2% and 2% shares",
        )
        out["combined"] = {
            _label(p): v(
                mean * (1.0 - Z[p] * sigma),
                (
                    f"exceeded in {p}% of years, the weather and the estimate's own "
                    f"uncertainty together: the mean x (1 - {Z[p]:.4f} x {sigma:.4f}), a "
                    "normal distribution"
                )
                if p != 50
                else "exceeded in 50% of years, the weather and the estimate's own "
                "uncertainty together: the mean, a normal distribution",
                t=Tag.DEFAULT,
                src=src,
            )
            for p in LEVELS
        }
    else:
        why = "PVGIS gave no SD_y: no normal or combined P values"
        out["normal"] = _unavailable(why)
        out["combined"] = _unavailable(why)
        out["combined_sigma"] = Value.unavailable(why, "share")
    return YieldRange(**out)
