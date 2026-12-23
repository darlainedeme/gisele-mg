"""No number moves: block 9 reads the column only where it differs from its default, and a blank
differential was already 0. The Assumptions drawer and the register show each placeholder's note."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from gisele.api import register
from gisele.core.block9.model import run_business
from gisele.data import adapters
from tests.core.test_block9 import _inputs

TABLE = Path(adapters.__file__).parent / "tables" / "country_table_v0.csv"
FIVE = ("UGA", "KEN", "RWA", "TZA", "NGA")


def _rows() -> dict[str, dict[str, str]]:
    return {r["iso3"]: r for r in csv.DictReader(TABLE.open(encoding="utf-8"))}


def _country(**extra: str) -> dict[str, str]:
    base: dict[str, Any] = dict(_inputs().country)  # type: ignore[attr-defined]
    return {**base, **extra}


def test_every_row_has_an_indexation_tagged_placeholder() -> None:
    for iso3, r in _rows().items():
        assert r["tariff_indexation"] in ("local_cpi", "local_fixed", "usd"), iso3
        assert r["tariff_indexation_note"].startswith("placeholder (D)"), iso3
    assert "MYTO" in _rows()["NGA"]["tariff_indexation_note"]


def test_the_five_blank_differentials_are_zero_placeholders_and_mozambique_keeps_its_own() -> None:
    rows = _rows()
    for iso3 in FIVE:
        assert rows[iso3]["inflation_differential"] == "0", iso3
        assert rows[iso3]["inflation_note"].startswith("placeholder (D): 0, parity"), iso3
    assert rows["MOZ"]["inflation_differential"] == "0.0253"
    assert "IMF World Economic Outl" in rows["MOZ"]["inflation_note"]
    # v0-2026-10-31 for this slice; v0-2026-11-15 since MOZ's two titles took their accents;
    # v0-2026-11-16 since the snapshot rows
    assert adapters.COUNTRY_TABLE.version == "v0-2026-11-16"


def test_mozambique_s_titles_are_spelled_as_their_sources_spell_them() -> None:
    """Text only."""
    moz = _rows()["MOZ"]
    assert "Resolução Normativa 1/ARENE-CA/2022" in moz["framework"]
    assert moz["national_plan"].startswith("Plano de Electrificação das Zonas Fora da Rede")
    assert "Resolucao" not in moz["framework"] and "Electrificacao" not in moz["national_plan"]


def _run(**kw: object) -> dict[str, Any]:
    out: dict[str, Any] = run_business(_inputs(**kw)).model_dump(mode="json")  # type: ignore[arg-type]
    return out


def test_block9_reads_the_column_and_its_default_is_mains_bytes() -> None:
    plain = _run()
    cpi = _run(country=_country(tariff_indexation="local_cpi"))
    assert json.dumps(plain, sort_keys=True) == json.dumps(cpi, sort_keys=True)
    fixed = _run(country=_country(tariff_indexation="local_fixed"))
    assert fixed["currency"]["indexation"] == "local_fixed"
    assert fixed["currency"]["tariff_path_local"] != plain["currency"]["tariff_path_local"]
    # the user's edit wins over the column
    edited = _run(
        country=_country(tariff_indexation="local_fixed"),
        assumptions={"block9.tariff_indexation": "usd"},
    )
    assert edited["currency"]["indexation"] == "usd"


def test_the_drawer_and_the_register_show_each_placeholders_note() -> None:
    rows = register.country_rows(["UGA", "MOZ"])

    def basis(iso3: str, key: str) -> str:
        return next(str(r["note"]) for r in rows[iso3] if r["key"] == key)

    assert basis("UGA", "country.inflation_differential").startswith("placeholder (D): 0, parity")
    assert "IMF World Economic Outl" in basis("MOZ", "country.inflation_differential")
    assert basis("UGA", "country.tariff_indexation").startswith("placeholder (D)")
    status = {(r["key"], r["country"]): r["status"] for r in register.rows()}
    for iso3 in FIVE:
        assert status[("country.inflation_differential", iso3)] == "placeholder", iso3
