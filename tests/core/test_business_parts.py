"""A business case stored in parts that don't move with the tariff gives, priced at any tariff, the
case built at that tariff, for every activity in the catalogue, on every fixture site."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gisele.core.block4.v2 import business
from gisele.core.block4.v2.scoring import Feature
from gisele.core.block4.v2.tables import Catalogue, load_catalogue
from gisele.data import adapters

ROOT = Path(__file__).resolve().parents[2]
TARIFFS = (0.0, 0.104, 0.30, 0.90, 2.50)
REFS = {"AMDA": 0.38, "day": 0.05, "diesel parity": 1.20}


def _text(name: str) -> str:
    return next(a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == name).package_text()


@pytest.fixture(scope="module")
def cat() -> Catalogue:
    return load_catalogue(
        _text("productive_activities_v2.csv"),
        _text("productive_catalogue_v2.csv"),
        _text("productive_shapes_v2.csv"),
    )


def _sites() -> dict[str, dict[str, Feature]]:
    out = {}
    for f in ("productive_v2_sites.json", "productive_v2_runs.json"):
        for k, v in json.loads((ROOT / "tests/fixtures" / f).read_text())["sites"].items():
            out[f"{f}:{k}"] = {n: Feature(**x) for n, x in v["features"].items()}
    return out


SITES = _sites()


@pytest.mark.parametrize("site", sorted(SITES))
def test_a_stored_case_priced_again_is_the_case_built_at_that_tariff(
    cat: Catalogue, site: str
) -> None:
    feats = SITES[site]
    for act in cat.activities:
        for t in TARIFFS:
            stored: dict[str, Any] = business.build(cat, act, feats, t, "central", REFS).model_dump(
                mode="json"
            )
            for t2 in TARIFFS:
                again = business.priced(stored, t2, REFS)
                built = business.build(cat, act, feats, t2, "central", REFS)
                assert again == built, (act, t, t2)


def test_only_the_tariff_moves_a_venture_and_by_its_kwh(cat: Catalogue) -> None:
    """Decision 2.1's check on the v2 tests' two sites: revenue, kWh, capex and production
    stay; the margin falls by exactly the kWh times the tariff's rise."""
    for site in ("productive_v2_runs.json:village_a", "productive_v2_runs.json:village_b"):
        for act in cat.activities:
            low = business.build(cat, act, SITES[site], 0.30)
            if low.parts is None or low.parts.kind != "venture":
                continue
            high = business.priced(low, 0.90)
            for f in ("revenue_usd", "kwh_year", "capex_usd", "production"):
                assert getattr(high, f) == getattr(low, f), (act, f)
            drop = low.parts.kwh_year * 0.60
            assert abs((low.margin_usd or 0) - (high.margin_usd or 0) - drop) <= 0.01, act


def test_a_service_carries_a_bill_and_never_a_margin(cat: Catalogue) -> None:
    feats = SITES["productive_v2_runs.json:village_a"]
    seen = 0
    for act in cat.activities:
        c = business.build(cat, act, feats, 0.30)
        if c.parts is None or c.parts.kind != "service":
            continue
        seen += 1
        p = business.priced(c, 0.60)
        assert p.margin_usd is None and p.payback_months is None
        assert p.bill_usd_month == round((c.parts.month_kwh or 0) * 0.60, 2)
    assert seen >= 3


def test_a_payback_past_the_machines_life_is_flagged(cat: Catalogue) -> None:
    feats = SITES["productive_v2_runs.json:village_a"]
    c = business.build(cat, "hammer_mill", feats, 0.30)
    assert c.lifetime_years == 12.0  # the catalogue's central life
    assert c.payback_months is not None
    assert c.beyond_life is (c.payback_months / 12.0 > 12.0)
    # at a tariff where the margin barely stays positive the payback outruns the life
    t = (c.breakeven_tariff_usd_kwh or 0.0) - 1e-4
    late = business.priced(c, t)
    assert late.payback_months is not None and late.payback_months / 12.0 > 12.0
    assert late.beyond_life is True
    # past the breakeven the margin never pays the machine back
    never = business.priced(c, (c.breakeven_tariff_usd_kwh or 0.0) + 0.5)
    assert never.payback_months is None and never.beyond_life is None
