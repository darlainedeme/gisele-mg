"""Finance-only rescoring of the headline's fixed design at other discount rates.

Each case solves the tariff and the subsidy again at its own real rate, with the plant, the
network, the demand and the costs as the run settled them. The cases are what-if rates, not
estimates of a country's cost of capital: that one is the user's to give (`country_rate_real`).
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

import numpy as np

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import BusinessInputs, _setup
from gisele.core.params import Param, param
from gisele.core.types import Tag

CODE_VERSION = "block9_rates/6"
BASIS_FILE = "headline_finance.json"
OFFER_FILE = "offer_finance.json"
PARAMS = {
    "rate_scenarios_enabled": param(
        True,
        "on/off",
        "The headline's fixed design rescored at four real discount rates, at the affordable "
        "tariff and at the offer. Finance only: the headline itself does not move.",
    ),
    "country_rate_real": param(
        None,
        "per year, real",
        "The country's own cost of capital, real and after tax, for you to fill with its source. "
        "Empty by default: no published country value is shipped. Filled, it adds a case to the "
        "table and moves nothing else.",
    ),
}
SOURCE = "a what-if rate, chosen to span public finance to a high private return"
INVESTOR_SOURCE = (
    "the default after-tax WACC from its components: 60% debt at 8%, equity at 22%, 32% tax"
)
RATES = (
    ("planner", 0.06, "Planner", Tag.DEFAULT, SOURCE),
    ("flat", 0.10, "Flat rate", Tag.DEFAULT, SOURCE),
    ("investor", 0.1206, "Investor", Tag.DEFAULT, INVESTOR_SOURCE),
    ("stress", 0.156, "Stress case", Tag.DEFAULT, SOURCE),
)
COUNTRY_CASE = "country"


# Fields the finance dataclasses gained after the sidecar's form was fixed, with the default each is
# left out at: the debt's currency and the sculpted service and reserve, and the ramp-up's
# capitalised interest years. At its default a field stays out of the stored sidecar, so a run that
# leaves them stores the bytes it stored before (the step's cache key does not move with them), and
# `read_basis` fills each back from its dataclass default. A field added later joins here.
LATER_FINANCE: dict[str, Any] = {
    "sculpted_service_usd": None,
    "dsra_months": 0.0,
    "capitalised_years": 0,
}
LATER_TRANCHE: dict[str, Any] = {"currency": "hard"}


def _without_later_defaults(case: dict[str, Any]) -> dict[str, Any]:
    if case["costs"].get("residual_usd") == 0.0:
        del case["costs"]["residual_usd"]
    f = case["finance"]
    for name, default in LATER_FINANCE.items():
        if name in f and f[name] == default:
            del f[name]
    for tranche in f.get("tranches", ()):
        for name, default in LATER_TRANCHE.items():
            if name in tranche and tranche[name] == default:
                del tranche[name]
    return case


def financial_basis(inp: BusinessInputs) -> bytes:
    """Keep full precision, rather than rebuilding inputs from rounded page figures."""
    s = _setup(inp)
    if s.instrument is not None and s.instrument["status"] == "not_computed":
        raise ValueError(s.instrument["message"])
    case = _without_later_defaults(asdict(s.case))
    # the irrigation points only where a run has them: without, the basis keeps its bytes
    demand = {k: v for k, v in asdict(inp.demand).items() if not (k == "uncounted" and v is None)}
    return json.dumps(
        {"tariff": asdict(s.tariff), "demand": demand, "case": case},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=lambda x: x.tolist(),
    ).encode()


def read_basis(data: bytes) -> tuple[cf.Tariff, cf.Demand, cf.Case]:
    raw = json.loads(data)
    c = raw["case"]
    costs = c["costs"]
    for name in ("capex", "opex", "replacement", "replacement_life"):
        if costs.get(name) is not None:
            costs[name] = np.asarray(costs[name], dtype=np.float64)
    f = c["finance"]
    f["tranches"] = tuple(cf.Tranche(**t) for t in f["tranches"])
    if f.get("sculpted_service_usd") is not None:  # a tuple on the dataclass, a list in JSON
        f["sculpted_service_usd"] = tuple(float(x) for x in f["sculpted_service_usd"])
    from gisele.core.block9.instruments import InstrumentSupport

    support_type = InstrumentSupport if "grant_receipt_by_year" in c["support"] else cf.Support
    return (
        cf.Tariff(**raw["tariff"]),
        cf.Demand(
            **{
                k: np.asarray(v, dtype=np.float64)
                for k, v in raw["demand"].items()
                if v is not None  # a basis without irrigation points stores none
            }
        ),
        cf.Case(
            costs=cf.Costs(**costs),
            collection=cf.Collection(**c["collection"]),
            currency=cf.Currency(**c["currency"]),
            finance=cf.Finance(**f),
            support=support_type(**c["support"]),
        ),
    )


def _point(data: bytes, country: Param | None = None) -> dict[str, Any]:
    tariff, demand, base = read_basis(data)
    cases = list(RATES)
    if country is not None and country.value is not None:
        cases.append(
            (COUNTRY_CASE, float(country.value), "Your country rate", country.tag, country.basis)
        )
    rows: list[dict[str, Any]] = []
    for key, rate, label, tag, source in cases:
        # solve_tariff uses WACC, subsidy uses the lens rate. Override both explicitly;
        # debt, taxes, collection, tariff ratios, costs and demand stay on this design.
        case = cf.with_changes(base, wacc_real=rate, social_rate_real=rate)
        solved = cf.solve_tariff(tariff, demand, case)
        rows.append(
            {
                "id": key,
                "rate_real": rate,
                "label": label,
                "tag": tag.value,
                "source": source,
                "wacc_real": case.finance.wacc_real,
                "lens_rate_real": case.finance.lens_rate,
                "cost_reflective": solved,
                "subsidy": cf.subsidy(tariff, demand, case, solved["tariff_usd_kwh"]),
                # at the design's own tariff before any subsidy, at the case's rate
                "project_npv_usd": cf.evaluate(tariff, demand, case)[1].npv_lens_usd,
            }
        )
    return {
        "tariff_usd_kwh": tariff.household,
        "connections_year5": rows[0]["subsidy"]["connections_year5"],
        "rows": rows,
    }


def rate_scenarios(
    data: bytes | None, offer: bytes | None = None, country: Param | None = None
) -> dict[str, Any]:
    """The affordable design's rows at the top level and the offer's beside them; a design
    without its sidecar has no rows. `country` is the user's own rate, when given."""
    point = _point(data, country) if data is not None else None
    return {
        "status": "computed",
        "design_mode": "finance_only_fixed_design",
        "tariff_usd_kwh": None if point is None else point["tariff_usd_kwh"],
        "connections_year5": None if point is None else point["connections_year5"],
        "source": SOURCE,
        "rows": [] if point is None else point["rows"],
        "offer": None if offer is None else _point(offer, country),
    }
