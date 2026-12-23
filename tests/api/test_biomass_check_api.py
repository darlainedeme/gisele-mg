"""Tests of biomass check api."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import runner
from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import supply as s6


def _units(chosen: dict[str, float]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = [
        {"kw": {"residues": 0.0, "dung": 0.0}, "no_store_usd": 1000.0, "loose_usd": 1000.0},
        {
            "kw": {"residues": 20.0, "dung": 0.0},
            "no_store_usd": 900.0,
            "loose_usd": 950.0,
            "loose": {"complete": True},
        },
    ]
    return {
        "chosen": chosen,
        "ranking": "r",
        "solves": 3,
        "days": [{"kw": r["kw"], "no_store_usd": r["no_store_usd"]} for r in rows],
        "full_year": rows,
    }


def _block6(
    *, units: bool = True, every: bool = False, genset_units: bool = True
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "parameters": {
            "genset_units": {"value": genset_units},
            "biomass_search_whole_units": {"value": every},
        }
    }
    if units:
        out["biomass"] = {"units": _units({"residues": 0.0, "dung": 0.0})}
    return out


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> Any:
    box: dict[str, Any] = {}
    monkeypatch.setattr(runner, "output_json", lambda state, block: box[block])
    return box


STATE: Any = SimpleNamespace(results={"block6": object()})


@dataclass(frozen=True)
class _Inputs:
    marker: str
    biomass_check_only: bool = False
    wind_held: Any = None


@pytest.mark.parametrize(
    ("kw", "note"),
    [
        ({"units": False}, bs.CHECK_NOT_NEEDED_NONE),
        ({"every": True}, bs.CHECK_NOT_NEEDED_WHOLE),
    ],
)
def test_the_check_is_not_needed_and_solves_nothing(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch, kw: dict[str, Any], note: str
) -> None:
    stored["block6"] = _block6(**kw)

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("the check solved where it was not needed")

    monkeypatch.setattr(runner, "supply_inputs", boom)
    assert runner.block6_biomass_check(STATE).output.model_dump() == {
        "status": "not_needed",
        "note": note,
    }


def test_the_check_holds_the_wind_and_compares_on_the_full_year(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored["block6"] = _block6()
    seen: dict[str, Any] = {}
    monkeypatch.setattr(runner, "supply_inputs", lambda state: _Inputs("block 6's inputs"))
    monkeypatch.setattr(runner, "wind_held", lambda state, hold=False: ("held", hold))

    def run_supply(inp: Any) -> Any:
        seen["inp"] = inp
        return SimpleNamespace(biomass={"units": _units({"residues": 20.0, "dung": 0.0})})

    monkeypatch.setattr(s6, "run_supply", run_supply)
    out = runner.block6_biomass_check(STATE).output.model_dump()
    assert seen["inp"].biomass_check_only is True
    assert seen["inp"].wind_held == ("held", True)
    assert out["status"] == "computed" and out["agrees"] is False
    assert out["gap_basis"] == "full year" and out["gap_usd"] == 50.0
    assert (
        "chose a 20 kWe gasifier genset where this page's quick search chose no biomass"
        in (out["note"])
    )
    assert out["note"].endswith(
        "Re-run with the whole-unit search on these pages to size the system on them."
    )


def test_the_same_units_read_as_agreement() -> None:
    pages = _units({"residues": 20.0, "dung": 0.0})
    rec = bs.check_record(pages, _units({"residues": 20.0}), 1.0)
    assert rec["agrees"] is True and rec["gap_usd"] == 0.0
    assert rec["note"].endswith("chose the same units: a 20 kWe gasifier genset.")


def test_with_whole_generator_units_off_the_check_still_runs(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """E3's clock: the pages leave the full year's candidates with their stores to the check, so it
    runs with whole generator units off too."""
    stored["block6"] = _block6(genset_units=False)
    monkeypatch.setattr(runner, "supply_inputs", lambda state: _Inputs("block 6's inputs"))
    monkeypatch.setattr(runner, "wind_held", lambda state, hold=False: None)
    monkeypatch.setattr(
        s6,
        "run_supply",
        lambda inp: SimpleNamespace(biomass={"units": _units({"residues": 0.0, "dung": 0.0})}),
    )
    out = runner.block6_biomass_check(STATE).output.model_dump()
    assert out["status"] == "computed" and out["agrees"] is True


def test_the_check_names_the_full_years_label_where_the_pages_left_the_store_to_it() -> None:
    """Where the pages built a gasifier on the days' ranking and left its store comparison to
    the check, the check's sentence says what the full year with the store reads."""
    from gisele.core.block6 import biomass_store as st

    pages = {
        **_units({"residues": 20.0, "dung": 0.0}),
        "labels": {"residues": {"label": "not_evaluated", "reason": "after_pages"}},
    }
    check = {
        **_units({"residues": 0.0, "dung": 0.0}),
        "labels": {
            "residues": {"label": "fails_on_storage", "text": st.LABELS["fails_on_storage"]}
        },
    }
    rec = bs.check_record(pages, check, 1.0)
    assert rec["agrees"] is False and rec["check"]["labels"] == {"residues": "fails_on_storage"}
    assert rec["note"].endswith(
        "On the full year with its fuel store, the gasifier genset "
        f"{st.LABELS['fails_on_storage']}."
    )
    # a page that priced its store on the full year itself gets no such sentence
    plain = bs.check_record(_units({"residues": 20.0, "dung": 0.0}), check, 1.0)
    assert "On the full year with its fuel store" not in plain["note"]


def test_the_gap_prices_a_gasifier_only_with_its_complete_store() -> None:
    """A gasifier's full-year cost is its loose store's, priced and complete; where the pages' units
    or the check's lack one, both sides fall back to the days' no-store costs together, never one of
    each."""
    days = [
        {"kw": {"residues": 0.0, "dung": 0.0}, "no_store_usd": 990.0},
        {"kw": {"residues": 20.0, "dung": 0.0}, "no_store_usd": 880.0},
    ]
    check = {**_units({"residues": 0.0, "dung": 0.0}), "days": days}
    # the gasifier's store could not be priced: no loose cost on the full year
    missing = [
        check["full_year"][0],
        {"kw": {"residues": 20.0, "dung": 0.0}, "no_store_usd": 900.0, "loose_usd": None},
    ]
    rec = bs.check_record(
        _units({"residues": 20.0, "dung": 0.0}), {**check, "full_year": missing}, 1.0
    )
    # an earlier version read 900 (no store) against 1,000 (the loose store's) on the full year:
    # -100
    assert rec["gap_basis"] == "representative days" and rec["gap_usd"] == -110.0
    # priced but not complete: flagged, so it cannot rank or price a gap
    flagged = [
        check["full_year"][0],
        {
            "kw": {"residues": 20.0, "dung": 0.0},
            "no_store_usd": 900.0,
            "loose_usd": 960.0,
            "loose": {"complete": False},
        },
    ]
    rec = bs.check_record(
        _units({"residues": 20.0, "dung": 0.0}), {**check, "full_year": flagged}, 1.0
    )
    assert rec["gap_basis"] == "representative days" and rec["gap_usd"] == -110.0
    # complete on both sides: the full year's loose costs
    rec = bs.check_record(_units({"residues": 20.0, "dung": 0.0}), check, 1.0)
    assert rec["gap_basis"] == "full year" and rec["gap_usd"] == -50.0


def test_a_check_with_whole_generator_units_says_it_is_a_limited_search() -> None:
    pages = _units({"residues": 0.0, "dung": 0.0})
    limited = bs.check_record(
        pages, {**_units({"residues": 20.0, "dung": 0.0}), "search": "limited"}, 1.0
    )
    assert limited["check"]["search"] == "limited"
    assert limited["note"].endswith(bs.LIMITED_SEARCH)
    assert "A full check" not in limited["note"]
    same = bs.check_record(pages, {**pages, "search": "limited"}, 1.0)
    assert same["note"].endswith(bs.LIMITED_SEARCH)
    proved = bs.check_record(
        pages, {**_units({"residues": 20.0, "dung": 0.0}), "search": "on_both_grounds"}, 1.0
    )
    assert bs.LIMITED_SEARCH not in proved["note"]
