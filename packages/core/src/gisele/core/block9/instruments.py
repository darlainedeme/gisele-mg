"""Dated, user-priced instrument receipts and an additional loan book."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from gisele.core.block9 import cashflow as cf
from gisele.core.params import Param, param, resolve, values
from gisele.core.types import Tag

SOURCE = "docs/methods/11-business-model.md"
SCENARIOS = (
    ("none", "None"),
    ("rbf", "DARES-type results-based grant"),
    ("vgf", "Viability-gap grant"),
    ("concessional", "Concessional debt"),
    ("guarantee", "Guarantee"),
    ("hedge", "Currency hedge"),
    ("combined", "Combined dated instruments"),
)


def _user(unit: str, rule: str) -> Param:
    return param(
        None, unit, f"{SOURCE}: user contract input, blank until supplied. {rule}", Tag.USER
    )


PARAMS = {
    "instrument_scenario": param(
        "none", None, f"{SOURCE}: none preserves the existing model", choices=SCENARIOS
    ),
    "dares_reference_receipt_rule": param(
        "commissioning_80_performance_20",
        None,
        f"{SOURCE}: RBF reference only, 80% at commissioning, 20% within 12 months "
        "at 30 kWh per verified connection; reservations are gates, not payment dates.",
        Tag.REFERENCE,
    ),
    "grant_receipt_by_year": _user(
        "USD2025 by model year, 0..H",
        "Dated receipts for vgf/combined; for rbf the ledger is derived from DARES months. "
        "A supplied RBF ledger must agree with that rule. Grants enter cash once, never capex.",
    ),
    # No legacy toggle's placeholder supplies any of them.
    "grant_rate": _user("USD2025/verified connection", "Grant rate."),
    "grant_ceiling": _user("USD2025", "Project grant ceiling."),
    "available_award": _user("USD2025", "Available award."),
    "bridge_rate": _user("per year, real", "Contract loan rate before any quoted saving."),
    "guarantee_coverage": _user("share", "Share of outstanding loan guaranteed, 0..1."),
    "guarantee_fee": _user("per year", "Annual fee on the guaranteed opening balance."),
    "spread_saving": _user("real rate points", "0.015 means 1.5 points, applied once to debt."),
    "approved_tariff": _user("USD2025/kWh", "Recorded with approval_id; no approval inferred."),
    "approval_id": _user("identifier", "Contract/regulator approval reference."),
    "verified_connections": _user("connections", "Connections verified for this single award."),
    "signing_month": _user("model month, 0..12H", "Signing date on the model time axis."),
    "commissioning_month": _user("model month, 0..12H", "Within 12 months of signing for RBF."),
    "performance_month": _user("model month, 0..12H", "Within 12 months of commissioning."),
    "verified_sales_kwh": _user("kWh", "Verified sales at performance, at least 30 x connections."),
    "loan_amount": _user("USD2025", "Additional loan, not baseline debt; 0 explicitly means none."),
    "loan_draw_year": _user("model year, 0..H", "Single funded draw at the start of this year."),
    "loan_tenor_years": _user("years", "Contract maturity after the draw."),
    "loan_principal_by_year": _user(
        "USD2025 by model year, 0..H", "Contract principal instalments, totalling loan_amount."
    ),
    "grant_assignment_share": _user(
        "share", "Contract share of grant receipts assigned to repay the additional loan, 0..1."
    ),
    "hedge_cash_by_year": _user(
        "USD2025 by model year, 0..H", "Signed net contract settlements, including premiums."
    ),
}


@dataclass(frozen=True)
class InstrumentSupport(cf.Support):
    # Only selected cases use this subclass, keeping default financial sidecars identical.
    grant_receipt_by_year: tuple[float, ...] = ()
    loan_book: dict[str, list[float]] = field(default_factory=dict)
    instrument_cash_by_year: tuple[float, ...] = ()


def _number(p: Mapping[str, Any], key: str, missing: list[str], *, integer: bool = False) -> float:
    raw = p[key]
    try:
        v = float(raw) if not isinstance(raw, bool) else math.nan
    except (TypeError, ValueError):
        v = math.nan
    if not math.isfinite(v) or v < 0 or (integer and not v.is_integer()):
        missing.append(f"ws07.{key}")
        return 0.0
    return v


def _ledger(
    raw: Any, years: int, key: str, missing: list[str], *, signed: bool = False
) -> list[float]:
    if not isinstance(raw, list) or len(raw) != years + 1:
        missing.append(f"ws07.{key} (list of {years + 1} annual amounts)")
        return [0.0] * (years + 1)
    try:
        out = [float(v) if not isinstance(v, bool) else math.nan for v in raw]
    except (TypeError, ValueError):
        out = [math.nan]
    if any(not math.isfinite(v) or (v < 0 and not signed) for v in out):
        missing.append(f"ws07.{key} (finite {'signed' if signed else 'nonnegative'} amounts)")
        return [0.0] * (years + 1)
    return out


def loan_book(
    amount: float,
    rate: float,
    draw_year: int,
    receipts: list[float],
    coverage: float,
    fee: float,
    principal_by_year: list[float],
) -> dict[str, list[float]]:
    """Real USD: a single draw, opening-balance interest and assigned grant prepayments."""
    book = {
        key: [0.0] * len(receipts) for key in ("draw", "interest", "principal", "balance", "fee")
    }
    balance = 0.0
    for year, receipt in enumerate(receipts):
        opening = balance
        draw = amount if year == draw_year else 0.0
        balance += draw
        # Draw at year start; interest begins that year except model year 0 (an instant).
        book["interest"][year] = (opening + draw) * rate if year > 0 else 0.0
        book["fee"][year] = (opening + draw) * coverage * fee if year > 0 else 0.0
        scheduled = principal_by_year[year]
        principal = min(balance, max(receipt, scheduled))
        balance = max(balance - principal, 0.0)
        book["draw"][year] = draw
        book["principal"][year] = principal
        book["balance"][year] = balance
    return book


def select(
    case: cf.Case, years: int, assumptions: Mapping[str, Any] | None
) -> tuple[cf.Case, dict[str, Any] | None]:
    params = resolve(PARAMS, assumptions, "ws07")
    p = values(params)
    name = str(p["instrument_scenario"])
    if name == "none":
        return case, None
    missing: list[str] = []
    out: dict[str, Any] = {
        "scenario": name,
        "status": "not_computed",
        "source": SOURCE,
        "unit": "USD2025",
        "parameters": {k: v.as_value().model_dump(mode="json") for k, v in params.items()},
    }
    grant = name in ("rbf", "vgf", "combined")
    borrowing = name in ("concessional", "guarantee", "combined")
    guarantee = name in ("guarantee", "combined")
    hedge = name in ("hedge", "combined")
    if name not in dict(SCENARIOS):
        missing.append("ws07.instrument_scenario (unknown instrument)")
    receipts = [0.0] * (years + 1)
    award = 0.0
    if grant:
        rate = _number(p, "grant_rate", missing)
        ceiling = _number(p, "grant_ceiling", missing)
        available = _number(p, "available_award", missing)
        connections = _number(p, "verified_connections", missing, integer=True)
        award = min(rate * connections, ceiling, available)
        if name == "rbf":
            if p["dares_reference_receipt_rule"] != "commissioning_80_performance_20":
                missing.append("ws07.dares_reference_receipt_rule (unknown DARES rule)")
            signing = _number(p, "signing_month", missing, integer=True)
            commissioning = _number(p, "commissioning_month", missing, integer=True)
            performance = _number(p, "performance_month", missing, integer=True)
            sales = _number(p, "verified_sales_kwh", missing)
            if not 0 <= commissioning - signing <= 12:
                missing.append("ws07.commissioning_month (must be within 12 months of signing)")
            if not 0 <= performance - commissioning <= 12:
                missing.append("ws07.performance_month (must be within 12 months of commissioning)")
            if sales < 30 * connections:
                missing.append("ws07.verified_sales_kwh (must reach 30 kWh x verified connections)")
            if performance > 12 * years or commissioning > 12 * years:
                missing.append("ws07.performance_month (receipts must fit the model horizon)")
            if not missing:
                # Model year 0 is the build instant; months 1..12 belong to year 1.
                receipts[math.ceil(commissioning / 12)] += 0.8 * award
                receipts[math.ceil(performance / 12)] += 0.2 * award
            if p["grant_receipt_by_year"] is not None:
                given = _ledger(p["grant_receipt_by_year"], years, "grant_receipt_by_year", missing)
                if any(
                    not math.isclose(a, b, rel_tol=0, abs_tol=0.005)
                    for a, b in zip(given, receipts, strict=True)
                ):
                    missing.append("ws07.grant_receipt_by_year (must agree with DARES timing)")
            out["receipt_rule"] = "commissioning_80_performance_20"
        else:
            receipts = _ledger(p["grant_receipt_by_year"], years, "grant_receipt_by_year", missing)
            if not math.isclose(sum(receipts), award, rel_tol=0, abs_tol=0.005):
                missing.append("ws07.grant_receipt_by_year (must total grant_awarded)")
            out["receipt_rule"] = "actual_dated_receipts"
    amount = _number(p, "loan_amount", missing)
    borrowing = borrowing or amount > 0
    book = loan_book(0, 0, 0, receipts, 0, 0, [0.0] * (years + 1))
    if borrowing:
        rate = _number(p, "bridge_rate", missing)
        draw = int(_number(p, "loan_draw_year", missing, integer=True))
        tenor = int(_number(p, "loan_tenor_years", missing, integer=True))
        principal = _ledger(p["loan_principal_by_year"], years, "loan_principal_by_year", missing)
        assigned_share = 0.0
        if grant:
            assigned_share = _number(p, "grant_assignment_share", missing)
            if assigned_share > 1:
                missing.append("ws07.grant_assignment_share (must be 0..1)")
        coverage = fee = saving = 0.0
        if amount <= 0:
            missing.append("ws07.loan_amount (must be positive for a debt instrument)")
        if tenor < 1 or draw + tenor > years:
            missing.append("ws07.loan_tenor_years (positive and repaid within the model horizon)")
        if guarantee:
            coverage = _number(p, "guarantee_coverage", missing)
            fee = _number(p, "guarantee_fee", missing)
            saving = _number(p, "spread_saving", missing)
            if coverage > 1 or saving > rate:
                missing.append(
                    "ws07.guarantee_coverage or ws07.spread_saving (outside contract bounds)"
                )
        if not math.isclose(sum(principal), amount, rel_tol=0, abs_tol=0.005):
            missing.append("ws07.loan_principal_by_year (must total loan_amount)")
        if any(v and not draw < year <= draw + tenor for year, v in enumerate(principal)):
            missing.append("ws07.loan_principal_by_year (payments must follow draw and fit tenor)")
        if not missing:
            book = loan_book(
                amount,
                rate - saving,
                draw,
                [r * assigned_share for r in receipts],
                coverage,
                fee,
                principal,
            )
    cash = [0.0] * (years + 1)
    if hedge:
        cash = _ledger(p["hedge_cash_by_year"], years, "hedge_cash_by_year", missing, signed=True)
    # Approval is a paired record, not permission inferred from an instrument selection.
    if name == "combined" or p["approved_tariff"] is not None or p["approval_id"] not in (None, ""):
        _number(p, "approved_tariff", missing)
        if not isinstance(p["approval_id"], str) or not p["approval_id"].strip():
            missing.append("ws07.approval_id")
    toggles = (assumptions or {}).get("block9.toggles", [])
    if isinstance(toggles, Mapping):
        toggles = toggles.get("value", [])
    if toggles:
        missing.append("block9.toggles (clear legacy placeholder toggles for a dated scenario)")
    if missing:
        out.update(
            missing_inputs=list(dict.fromkeys(missing)),
            message="Not computed: " + ", ".join(dict.fromkeys(missing)),
        )
        return case, out
    support_terms = asdict(case.support)
    if grant:
        support_terms.update(capital_grant_share=0.0, capital_grant_phased=0.0, rbf_usd=0.0)
    support = InstrumentSupport(
        **support_terms,
        grant_receipt_by_year=tuple(receipts),
        loan_book=book,
        instrument_cash_by_year=tuple(c - f for c, f in zip(cash, book["fee"], strict=True)),
    )
    out.update(
        status="computed",
        grant_awarded=award,
        grant_receipt_by_year=receipts,
        loan_book=book,
        capital_grant_share=support.capital_grant_share,
        message="Dated receipts enter grants once. "
        "Additional loan cash is separate from baseline debt. "
        "This is a contract scenario, not a programme eligibility or tariff approval.",
    )
    return replace(case, support=support), out
