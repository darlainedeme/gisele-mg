"""Ws07's two settings, at today's values by default.

`ws07.vat_recoverable_share` (0) takes that share of block 8's VAT out of the capex and the
replacements, never the duty and never the public model's; `ws07.revenue_basis` (collected)
at billed records the billed revenue and the uncollected part, the cash unchanged."""

from __future__ import annotations

import json
from typing import Any

from gisele.core.block9.model import run_business
from gisele.core.block9.vat import PARAMS
from tests.core.test_block9 import _inputs


def _run(**kw: object) -> dict[str, Any]:
    out: dict[str, Any] = run_business(_inputs(**kw)).model_dump(mode="json")  # type: ignore[arg-type]
    return out


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_the_defaults_are_todays() -> None:
    assert PARAMS["vat_recoverable_share"].value == 0.0
    assert PARAMS["vat_recoverable_share"].basis.startswith("placeholder (D)")
    assert PARAMS["revenue_basis"].value == "collected"


def test_unset_or_at_default_is_mains_bytes() -> None:
    plain = _run(vat_share_of_capex=0.12)
    at_default = _run(
        vat_share_of_capex=0.12,
        assumptions={"ws07.vat_recoverable_share": 0.0, "ws07.revenue_basis": "collected"},
    )
    assert _same(plain, _run())
    assert _same(plain, at_default)
    assert "vat_recovery" not in plain["toggles"] and "revenue_basis" not in plain["toggles"]


def test_a_recovered_share_takes_that_share_of_the_vat_out_of_the_capex() -> None:
    base = _run(vat_share_of_capex=0.12)
    rec = _run(vat_share_of_capex=0.12, assumptions={"ws07.vat_recoverable_share": 0.5})
    r = rec["toggles"]["vat_recovery"]
    assert r["share"] == 0.5 and r["vat_share_of_capex"] == 0.12
    assert r["recovered_capex_usd"] > 0
    # 6% of the capex is recovered, so the private model's capital gap falls
    assert rec["gap"] != base["gap"]
    # no VAT charged, nothing to recover
    none = _run(vat_share_of_capex=0.0, assumptions={"ws07.vat_recoverable_share": 0.5})
    assert "vat_recovery" not in none["toggles"]


def test_the_public_model_recovers_nothing() -> None:
    a = {"block9.operating_model": "public"}
    base = _run(vat_share_of_capex=0.12, tax_share_of_capex=0.2, assumptions=a)
    rec = _run(
        vat_share_of_capex=0.12,
        tax_share_of_capex=0.2,
        assumptions={**a, "ws07.vat_recoverable_share": 1.0},
    )
    assert "vat_recovery" not in rec["toggles"]
    assert rec["gap"] == base["gap"] and rec["metrics"] == base["metrics"]


def test_billed_records_the_uncollected_part_and_moves_no_number() -> None:
    plain = _run()
    billed = _run(assumptions={"ws07.revenue_basis": "billed"})
    rb = billed["toggles"].pop("revenue_basis")
    assert _same(plain, billed)
    bill, lost, got = rb["billed_usd_real"], rb["uncollected_usd_real"], rb["collected_usd_real"]
    assert len(bill) == len(lost) == len(got)
    assert all(abs(b - (u + c)) < 0.02 for b, u, c in zip(bill, lost, got, strict=True))
    assert sum(lost) > 0 and all(u >= -0.01 for u in lost)


def test_the_drawer_lists_both_and_tags_the_share_a_placeholder() -> None:
    from gisele.api import register

    rows = {r["key"]: r for r in register.rows()}
    assert rows["ws07.vat_recoverable_share"]["status"] == "placeholder"
    assert rows["ws07.revenue_basis"]["value"] == "collected"
