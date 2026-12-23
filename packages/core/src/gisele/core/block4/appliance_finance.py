"""Finance only the run's eligible productive appliances, never households."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

from gisele.core.block4.v2.engine import V0_TO_V2
from gisele.core.geojson import Layer
from gisele.core.params import param, resolve
from gisele.core.types import Band, Tag, Value

if TYPE_CHECKING:
    from gisele.core.block4.productive import ProductiveLoad, ProductiveResult
    from gisele.core.block4.v2.tables import Catalogue

SWITCH = "ws03.appliance_finance"
SOURCE = "D_uptake row 6b; Lukuyu et al. 2021 p.6, measured SSA"
MODELS = ("off", "paygo", "mfi", "operator-owned")
UPLIFT = {"low": 0.15, "central": 0.35, "high": 0.65}
DECAY = {"1": 1.0, "2": 0.5, "3+": 0.25}
PARAMS = {
    "appliance_finance": param(
        "off",
        "payment model",
        "finance found loads and v2 candidates whose catalogue payment_models names the chosen "
        "model; off keeps the existing run. Household entrepreneurs stay unchanged. " + SOURCE,
        sources=(SOURCE,),
        choices=tuple((m, m) for m in MODELS),
    ),
}


def model_of(assumptions: dict[str, Any]) -> str:
    return str(resolve(PARAMS, assumptions, "ws03")["appliance_finance"].value)


def activity_of(load: ProductiveLoad) -> str | None:
    return load.type_id if load.status == "candidate_v2" else V0_TO_V2.get(load.type_id)


def decay(year: int) -> float:
    return DECAY[str(year)] if year < 3 else DECAY["3+"]


def apply_finance(
    result: ProductiveResult, catalogue: Catalogue, assumptions: dict[str, Any]
) -> ProductiveResult:
    """Add only each financed load's uplift; retain every other part of the hourly day."""
    from gisele.core.block4.productive import (
        DAY_END,
        DAY_START,
        daily_by_activity,
    )

    model = model_of(assumptions)
    if model == "off":
        return result
    uplift = UPLIFT[result.scenario]
    financed = {
        ld.id
        for ld in result.loads
        if ld.id in result.hourly_loads
        and (act := activity_of(ld)) in catalogue.activities
        and model in {m.strip().lower() for m in catalogue.text(act, "payment_models").split(";")}
    }
    hourly = {}
    for y, day in result.hourly.items():
        extra = sum(
            (np.asarray(result.hourly_loads[lid][y], dtype=float) for lid in sorted(financed)),
            np.zeros(24),
        )
        hourly[y] = np.asarray(day, dtype=float) + extra * uplift * decay(int(y))
    groups = {
        y: {
            **result.hourly_by_group.get(y, {}),
            "appliance finance": hourly[y] - np.asarray(result.hourly[y], dtype=float),
        }
        for y in hourly
    }
    stored = tuple(
        k.removeprefix("year").removesuffix("_productive")
        for k in result.daily_profile_kw
        if k.endswith("_productive")
    )
    years = []
    for yt in result.by_year:
        day = hourly[str(yt.year)]
        delta = float((day - result.hourly[str(yt.year)]).sum()) * 365.0
        years.append(
            yt.model_copy(
                update={
                    "kwh": Band(**{k: v + delta for k, v in yt.kwh.model_dump().items()}),
                    "peak_kw": Band(
                        p10=float(day.max()), p50=float(day.max()), p90=float(day.max())
                    ),
                    "daytime_share": float(day[DAY_START:DAY_END].sum() / day.sum())
                    if day.sum() > 0
                    else 0.0,
                }
            )
        )
    daily = dict(result.daily_profile_kw)
    for key in daily:
        if key.endswith("_productive"):
            y = key.removeprefix("year").removesuffix("_productive")
            daily[key] = [round(float(v), 5) for v in hourly[y]]
    y5 = str(years[min(4, len(years) - 1)].year)
    day5 = hourly[y5]
    res = np.asarray(daily.get(f"year{y5}_residential_public", np.zeros(24)))
    total = res + day5
    financed_activities = {activity_of(ld) for ld in result.loads if ld.id in financed}
    seasonal = [
        {**p, "day": {y: np.asarray(d) * (1 + uplift * decay(int(y))) for y, d in p["day"].items()}}
        if p["activity"] in financed_activities
        else p
        for p in result.seasonal
    ]
    parameters = {
        **result.parameters,
        SWITCH: resolve(PARAMS, assumptions, "ws03")["appliance_finance"].as_value(),
        "appliance_finance_model": Value(
            value=model,
            unit="payment model",
            tag=Tag.DEFAULT,
            sources=("productive v2 catalogue payment_models",),
        ),
        "appliance_finance_uplift": param(uplift, "share", SOURCE, sources=(SOURCE,)).as_value(),
        "appliance_finance_decay": param(
            DECAY, "multiplier by project year", SOURCE, sources=(SOURCE,)
        ).as_value(),
        "appliance_finance_users": Value(
            value=len(financed),
            unit="users",
            tag=Tag.DEFAULT,
            note="Run loads whose payment_models names " + model,
        ),
    }
    loads = [
        ld.model_copy(update={"daily_kwh_year1": ld.daily_kwh_year1 * (1 + uplift)})
        if ld.id in financed
        else ld
        for ld in result.loads
    ]
    deltas = np.array(
        [
            float((hourly[str(yt.year)] - result.hourly[str(yt.year)]).sum()) * 365.0
            for yt in result.by_year
        ]
    )
    layers = dict(result.layers)
    if financed and (layer := layers.get("loads")) is not None:
        geo = layer.as_dict() if isinstance(layer, Layer) else layer
        layers["loads"] = {
            **geo,
            "features": [
                {
                    **f,
                    "properties": {
                        **f["properties"],
                        "daily_kwh": f["properties"]["daily_kwh"] * (1 + uplift),
                    },
                }
                if f["properties"]["id"] in financed
                else f
                for f in geo["features"]
            ],
        }
    # Keep the incoming format, including the unchanged switch-off output.
    return result.model_copy(
        update={
            "loads": loads,
            "layers": layers,
            "hourly_loads": {
                lid: {y: np.asarray(d) * (1 + uplift * decay(int(y))) for y, d in days.items()}
                if lid in financed
                else days
                for lid, days in result.hourly_loads.items()
            },
            "draws": result.draws + deltas if result.draws is not None else None,
            "hourly": hourly,
            "by_year": years,
            "daily_profile_kw": daily,
            "kwh_year": Value(
                value=round(float(day5.sum()) * 365.0, 1), unit="kWh/yr", tag=Tag.DEFAULT
            ),
            "peak_kw": Value(value=round(float(day5.max()), 3), unit="kW", tag=Tag.DEFAULT),
            "daytime_share": result.daytime_share.model_copy(
                update={"value": round(years[int(y5) - 1].daytime_share, 4)}
            ),
            "daytime_share_site": result.daytime_share_site.model_copy(
                update={
                    "value": round(float(total[DAY_START:DAY_END].sum() / total.sum()), 4)
                    if total.sum() > 0
                    else 0.0,
                }
            ),
            "seasonal": seasonal,
            "parameters": parameters,
            # The uplift is its own group, so the day by activity still adds up
            "hourly_by_group": groups,
            "daily_by_activity_kw": daily_by_activity(groups, stored),
        }
    )
