"""The run's financial lens and discount rate, one input for blocks 6 and 9.

Block 6 sizes supply with the discount rate block 9 uses. The lens is chosen once per run.
Under the investor lens the rate is the country's cost of capital for mini-grids:

1. the user's edit (`finance.wacc_real`), when there is one;
2. otherwise the country table's `wacc_real` (with `wacc_source`), which overrides the
   components when present; the table ships it empty, for a published value to fill;
3. otherwise the WACC computed from the components (debt share, cost of debt, cost of
   equity, the corporate tax rate), the country table's where it has them and placeholders
   otherwise, tagged default and named a placeholder wherever it is printed.

Under the planner lens it is the country's social rate. Both are real rates and every part
is editable (`finance.<name>`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from gisele.core.params import Param, param, resolve
from gisele.core.types import Tag, Value

CODE_VERSION = "finance/2"

Lens = Literal["planner", "investor", "public"]
LENSES: tuple[Lens, ...] = ("planner", "investor")

PLACEHOLDER = "placeholder until a published country rate is entered"
COUNTRY_RATE_COLUMN = "wacc_real"
COUNTRY_RATE_SOURCE = "wacc_source"
PARAMS: dict[str, Param] = {
    "wacc_real": param(
        None,
        "per year, real",
        "investor lens: the country's cost of capital for mini-grids; a country rate "
        "when the country table has it, computed from the components below otherwise",
    ),
    "debt_share": param(
        0.6,
        "share",
        f"debt in the capital structure, ESMAP 2022's 60/40 structure; {PLACEHOLDER}",
    ),
    "cost_of_debt_real": param(
        0.08,
        "per year, real",
        f"hard-currency debt for a mini-grid in the country, real; {PLACEHOLDER}",
    ),
    "cost_of_equity_real": param(
        0.22,
        "per year, real",
        "equity's required return, real; Dato et al. 2025 put the cost of equity near double "
        "the cost of debt in African power; set so the WACC stays near 12%, itself a placeholder; "
        f"{PLACEHOLDER}",
    ),
    "corporate_tax_rate": param(
        0.30,
        "share",
        "corporate income tax, the country table's where it has one, 30% otherwise (placeholder)",
    ),
    "social_rate_real": param(
        0.06,
        "per year, real",
        "public lens: the country's social or sovereign rate, a placeholder until the "
        "country table carries it",
    ),
    "project_years": param(20, "years", "the twenty-year horizon of blocks 3 to 9"),
    # The debt's currency, hard by default (today's)
    "debt_currency": param(
        "hard",
        None,
        "the private models' debt: hard currency at cost_of_debt_real (today's); local, "
        "serviced in local currency at the country table's local_lending_rate_real, refused "
        "with a note where the country has none; or hard currency with a priced hedge, "
        "hedge_cost_points on the debt rate",
        choices=(
            ("hard", "Hard currency (USD)"),
            ("local", "Local currency, at the local lending rate"),
            ("hard_hedged", "Hard currency with a priced hedge"),
        ),
    ),
    "hedge_cost_points": param(
        0.05,
        "real rate points a year",
        "placeholder (D): 5 points a year on the hard-currency debt rate, unsourced; only with "
        "debt_currency hard_hedged ",
    ),
}
COUNTRY_COMPONENTS = (
    "debt_share",
    "cost_of_debt_real",
    "cost_of_equity_real",
    "corporate_tax_rate",
)


def _given(raw: Any) -> bool:
    return raw not in (None, "")


def _country_param(name: str, raw: Any, source: str | None) -> Param:
    return param(
        float(raw),
        PARAMS[name].unit,
        f"country table ({source or 'country-table'})",
        tag=Tag.PROXY,
    )


def components(
    country: Mapping[str, Any] | None = None,
    assumptions: Mapping[str, Any] | None = None,
    country_source: str | None = None,
) -> dict[str, Param]:
    """The finance parameters with the country table's values and the user's edits
    applied: the user's edit, then the country table's column, then the default."""
    base = dict(PARAMS)
    for name in (*COUNTRY_COMPONENTS, "social_rate_real"):
        raw = (country or {}).get(name)
        if _given(raw):
            base[name] = _country_param(name, raw, country_source)
    return resolve(base, assumptions, "finance")


def wacc(p: Mapping[str, Param]) -> float:
    """The after-tax WACC from its components: D kd (1 - t) + (1 - D) ke."""
    d = float(p["debt_share"].value)
    kd = float(p["cost_of_debt_real"].value)
    ke = float(p["cost_of_equity_real"].value)
    t = float(p["corporate_tax_rate"].value)
    return d * kd * (1.0 - t) + (1.0 - d) * ke


def discount_rate(
    lens: Lens,
    country: Mapping[str, Any] | None = None,
    assumptions: Mapping[str, Any] | None = None,
    country_source: str | None = None,
) -> Value:
    """The real discount rate of the run's lens, with its tag, source and a note that
    says where it comes from (see the module)."""
    p = components(country, assumptions, country_source)
    if lens in ("planner", "public"):
        s = p["social_rate_real"]
        return Value(
            value=float(s.value),
            unit=s.unit,
            tag=s.tag,
            sources=(country_source,) if s.tag == Tag.PROXY and country_source else (),
            note=f"planner lens: {s.basis}",
        )
    user = p["wacc_real"]
    if user.value is not None:
        return Value(
            value=float(user.value),
            unit=user.unit,
            tag=user.tag,
            note=f"investor lens: {user.basis}",
        )
    row = country or {}
    if _given(row.get(COUNTRY_RATE_COLUMN)):
        cite = str(row.get(COUNTRY_RATE_SOURCE) or "source not given")
        return Value(
            value=float(row[COUNTRY_RATE_COLUMN]),
            unit="per year, real",
            tag=Tag.PROXY,
            sources=tuple(x for x in (country_source, cite) if x),
            note=f"investor lens: the cost of capital for mini-grids in the country "
            f"({cite}), from the country table; it overrides the components",
        )
    parts = [p[k] for k in COUNTRY_COMPONENTS]
    edited: Tag | None = next((x.tag for x in parts if x.tag in (Tag.USER, Tag.MEASURED)), None)
    tag = edited or (Tag.PROXY if all(x.tag == Tag.PROXY for x in parts) else Tag.DEFAULT)
    d, kd, ke, t = (float(x.value) for x in parts)
    return Value(
        value=round(wacc(p), 6),
        unit="per year, real",
        tag=tag,
        sources=(country_source,)
        if any(x.tag == Tag.PROXY for x in parts) and country_source
        else (),
        note=(
            f"investor lens: WACC = D kd (1 - t) + (1 - D) ke with D {d:g}, kd {kd:g}, "
            f"ke {ke:g}, t {t:g}; {PLACEHOLDER}, the components placeholders "
            "where not from the country table"
        ),
    )


def is_placeholder(rate: Value) -> bool:
    """A rate still waiting for a published value (block 9 prints it on every output)."""
    return rate.tag == Tag.DEFAULT and PLACEHOLDER in (rate.note or "")


def project_years(assumptions: Mapping[str, Any] | None = None) -> int:
    return int(resolve(PARAMS, assumptions, "finance")["project_years"].value)
