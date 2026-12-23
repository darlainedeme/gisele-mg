"""The placeholder register: every parameter, generated from the tables, kept current, and each
row's status read from what its basis and source say."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from gisele.api import register as reg

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "placeholder_register", ROOT / "scripts" / "placeholder_register.py"
)
assert _spec is not None and _spec.loader is not None
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


@pytest.fixture(scope="module")
def table() -> list[dict[str, str]]:
    return reg.rows()


def test_the_committed_register_is_current() -> None:
    """A pull request that adds or changes a parameter regenerates the register."""
    assert script.main(["--check"]) == 0, "run scripts/placeholder_register.py"


def test_every_block_parameter_has_a_row(table: list[dict[str, str]]) -> None:
    from gisele.api.assumptions import param_tables

    keys = {r["key"] for r in table}
    for prefix, (defaults, _) in param_tables({}, "private").items():
        for name in defaults:
            assert f"{prefix}.{name}" in keys, f"{prefix}.{name}"


def test_rows_carry_the_columns_and_a_known_status(table: list[dict[str, str]]) -> None:
    for r in table:
        assert tuple(r) == reg.COLUMNS
        assert r["status"] in reg.STATUSES
        assert not r["key"].startswith(("run.", "supply."))


def test_a_row_the_same_everywhere_is_listed_once(table: list[dict[str, str]]) -> None:
    countries = {r["country"] for r in table}
    assert "all" in countries and {"MOZ", "UGA", "KEN", "RWA", "NGA"} <= countries
    by_key: dict[str, list[str]] = {}
    for r in table:
        by_key.setdefault(r["key"], []).append(r["country"])
    for key, cs in by_key.items():
        assert cs == ["all"] or "all" not in cs, key
    # a block parameter holds in every country; the country table's columns differ
    assert by_key["block5.m2_per_kwp"] == ["all"]
    assert len(by_key["country.diesel_usd_l"]) == 6


@pytest.mark.parametrize(
    ("row", "status"),
    [
        (
            {"key": "block5.x", "note": "placeholder (D): a guess", "source": "default"},
            "placeholder",
        ),
        (
            {"key": "catalogue.x", "note": "item: low 1, high 2 (placeholder)", "source": "quotes"},
            "placeholder",
        ),
        (
            {"key": "country.vat_rate", "value": None, "note": "", "source": "country-table@v0"},
            "missing",
        ),
        (
            {"key": "country.vat_rate", "value": "", "note": "", "source": "country-table@v0"},
            "missing",
        ),
        (
            {"key": "country.vat_rate", "value": 0.16, "note": "", "source": "country-table@v0"},
            "sourced",
        ),
        ({"key": "catalogue.x", "note": "item (sourced)", "source": "irena2026, p.13"}, "sourced"),
        ({"key": "block3.x", "tag": "proxy", "note": "", "source": "default"}, "sourced"),
        ({"key": "block3.x", "tag": "default", "note": "a rule", "source": "default"}, "to check"),
    ],
)
def test_the_status_reads_the_rows_own_words(row: dict[str, object], status: str) -> None:
    assert reg.status_of({"tag": "default", **row}) == status


def test_the_page_lists_every_placeholder_and_every_missing_cell(
    table: list[dict[str, str]],
) -> None:
    text = script.page(table)
    for r in table:
        if r["status"] in ("placeholder", "missing"):
            assert f"`{r['key']}`" in text, r["key"]
    assert "—" not in text  # no em dashes in docs


def test_productive_v2_weights_and_criteria_each_have_a_row(table: list[dict[str, str]]) -> None:
    """Row G2: every weight and every criterion of productive use v2, tagged as the run tags it
    (ASSUMPTION default, else proxy)."""
    import csv
    import io

    from gisele.api import productive_v2 as pv
    from gisele.data import adapters

    _, crit, _ = pv.tables(None)
    weights_text, _ = pv._table_text(None, adapters.PRODUCTIVE_V2_WEIGHTS)
    weight_rows = list(csv.DictReader(io.StringIO(weights_text)))
    v2 = [r for r in table if r["key"].startswith("productive_v2.")]
    assert len(v2) == 3 * len(weight_rows) + len(crit.criteria)
    assert {r["country"] for r in v2} == {"all"}
    by_key = {r["key"]: r for r in v2}
    for w in weight_rows:
        parts = [
            float(by_key[f"productive_v2.weights.{w['group']}.{w['set']}.{p}"]["value"])
            for p in ("resource", "market", "demand")
        ]
        assert sum(parts) == pytest.approx(1.0)
    for c in crit.criteria:
        r = by_key[f"productive_v2.criteria.{c.activity_id}.{c.criterion_id}"]
        assumption = c.quality.strip() == "ASSUMPTION"
        assert r["tag"] == ("default" if assumption else "proxy")
        assert r["status"] == ("placeholder" if assumption else "sourced")
        assert r["used_in"] == "block4" and r["page"] == "productive"
        assert c.feature in r["value"] and f"weight {c.weight:g}" in r["value"]
