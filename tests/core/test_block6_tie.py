"""The tie line rated from the power it carries: known answers at catalogue v9's central costs."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from gisele.core.block6 import tie as tl
from gisele.core.block6 import wind_supply as ws
from gisele.core.costs import parse_catalogue

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = parse_catalogue(
    (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
)
RULES = tl.TieRules()


@pytest.mark.parametrize(
    ("kw", "need", "rating", "each"),
    [
        (5.0, 6.9, 10, 3300.0),
        (20.0, 27.8, 50, 6500.0),
        (50.0, 69.4, 100, 10500.0),
        (100.0, 138.9, 160, 15300.0),
    ],
)
def test_the_end_transformers_follow_the_wind_built(
    kw: float, need: float, rating: int, each: float
) -> None:
    t = tl.rated_tie(4000.0, kw, CATALOGUE, RULES)
    assert t["kind"] == "MV"
    assert t["kva"] / 0.80 == pytest.approx(need, abs=0.05)
    assert t["transformer_kva"] == rating
    assert t["transformer_usd_each"] == pytest.approx(each)
    assert t["transformers"] == 2


def test_five_kw_over_a_kilometre_at_400_v_takes_abc_4x35() -> None:
    """5 kW at 400 V over 1,000 m carries 8.0 A. ABC 4x16 passes on current but drops 6.1%,
    past the 5% margin; ABC 4x35 drops 2.9% and passes, so the tie is LV, no transformer."""
    t = tl.rated_tie(1000.0, 5.0, CATALOGUE, RULES)
    assert t["kind"] == "LV"
    assert t["current_a"] == pytest.approx(8.0, abs=0.05)
    assert t["failed"] == [{"conductor": "ABC 4x16", "fails": "voltage drop", "drop_pct": 6.12}]
    assert t["conductor"] == "ABC 4x35"
    assert t["drop_pct"] == pytest.approx(2.9, abs=0.05)
    assert t["transformers"] == 0
    # 1,000 m of ABC 4x35 at USD 8 and 25 poles at USD 150 + 40
    assert t["capex_usd"] == pytest.approx(1000 * 8.0 + 25 * 190.0)


def test_a_hypothetical_candidate_buys_two_10_kva_ends() -> None:
    """1.7 kW on MV: 1.889 kVA, so 10 kVA at each end, 0.099 A at 11 kV on ACSR 25. The two
    ends cost USD 6,600 against 22,920 under the old rule, rated at the 100 kW cap."""
    t = tl.rated_tie(2500.0, 1.7, CATALOGUE, RULES)
    assert t["kind"] == "MV"
    assert t["kva"] == pytest.approx(1.889, abs=5e-4)
    assert t["transformer_kva"] == 10
    assert t["current_a"] == pytest.approx(0.099, abs=5e-4)
    assert t["conductor"] == "ACSR 25 Gopher"
    assert 2 * t["transformer_usd_each"] == pytest.approx(6600.0)
    old = ws.tie_line(2500.0, 100.0, CATALOGUE, {**_wind_p()})
    assert old["capex_usd"] - 2.5 * 11000.0 == pytest.approx(22920.0)
    # the line itself, 2.5 km of the 11 kV row at USD 11,000 a km
    assert t["capex_usd"] == pytest.approx(2.5 * 11000.0 + 6600.0)


def _wind_p() -> dict[str, object]:
    return {k: v.value for k, v in ws.WIND_PARAMS.items()}


def test_none_built_buys_no_tie() -> None:
    t = tl.rated_tie(2500.0, 0.0, CATALOGUE, RULES)
    assert t["kind"] == "none"
    assert t["capex_usd"] == 0.0
    assert t["transformers"] == 0


def test_lv_fails_on_current_and_the_tie_goes_mv() -> None:
    """100 kW at 400 V is 160 A: past ABC 4x16's 75 A, and over 800 m the larger sections
    drop more than 5%, so the tie goes MV within the LV screen."""
    t = tl.rated_tie(800.0, 100.0, CATALOGUE, RULES)
    assert t["kind"] == "MV"
    assert t["lv_tried"] is True
    assert t["failed"][0] == {"conductor": "ABC 4x16", "fails": "current", "ampacity_a": 75.0}
    assert {f["conductor"] for f in t["failed"]} >= {"ABC 4x16", "ABC 4x95"}


def test_an_export_cap_holds_the_rating() -> None:
    t = tl.rated_tie(4000.0, 100.0, CATALOGUE, RULES, cap_kw=20.0)
    assert t["power_kw"] == 20.0
    assert t["transformer_kva"] == 50


def test_a_sourced_line_row_is_an_installed_total() -> None:
    """A line row the catalogue prices as a sourced installed total holds its own labour and soft
    costs: the tie splits it from the hardware, as block 8 reads it."""
    row = CATALOGUE["minigrid_mv_line_11kv"]
    cat = {**CATALOGUE, "minigrid_mv_line_11kv": replace(row, status="sourced")}
    t = tl.rated_tie(3000.0, 20.0, cat, RULES)
    assert t["installed_total_usd"] == pytest.approx(3.0 * 11000.0)
    assert t["hardware_usd"] == pytest.approx(2 * 6500.0)
    assert t["installed_total_rows"] == ["minigrid_mv_line_11kv"]
