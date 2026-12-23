"""The catalogue mode switch, 06's lines by default."""

from __future__ import annotations

from pathlib import Path

import pytest

from gisele.core.block8.costing import (
    OPEX_CALIBRATION,
    REVISED_OPEX_CALIBRATION,
    REVISED_TYPICAL_OPEX_USD2025,
    TYPICAL_CONNECTIONS,
    CostInputs,
    mode_defaults,
    run_costs,
)
from gisele.core.canonical import canonical_json
from gisele.core.costs import (
    CATALOGUE_MODES,
    DEFAULT_CATALOGUE_MODE,
    V5_CATALOGUE_MODE,
    apply_edits,
    apply_mode,
    parse_catalogue,
)
from gisele.core.types import Tag
from gisele.data.adapters import COST_CATALOGUE, COST_CATALOGUE_06
from tests.core.test_block8 import D2223_OFF, _typical_site

CALIBRATED_ON = {**D2223_OFF, "block8.development_lines": False}

V5 = parse_catalogue(COST_CATALOGUE.package_text())
TABLES = Path(__file__).resolve().parents[2] / "packages/data/src/gisele/data/tables"
REVISED_TEXT = COST_CATALOGUE_06.package_text()

# Line -> 06's central value
REVISED = {
    "lv_abc_4x16": 1.4398,
    "lv_abc_4x35": 2.9146,
    "lv_abc_4x50": 3.8628,
    "lv_abc_4x70": 5.5484,
    "lv_abc_4x95": 7.5851,
    "lv_ug_nayy_4x50": 7.9510,
    "lv_ug_navy_4x70": 9.3149,
    "lv_ug_nayy_4x120": 16.4959,
    "lv_ug_nayy_4x150": 18.6390,
    "pole_wood_9m": 91.2145,
    "stay": 26.5595,
    "meter_1ph": 67.5623,
    "drop_cable": 1.4755,
    "pv_module": 0.156,
    "battery_lfp": 202.5,
    "battery_inverter": 220.0154,
    "battery_leadacid": 242.0169,
    "mv_conductor_acsr_25": 2173.05,
    "mv_conductor_acsr_50": 2897.40,
    "mv_conductor_acsr_100": 7203.26,
    # One sourced rate for both uses, Uganda NES 2021's 33 kV AAAC 100 mm2 printed total, the
    # sibling rows by their ratios
    "mv_line_single_phase": 18331.99,
    "grid_mv_line_33kv": 25698.89,
    "grid_mv_line_11kv": 18845.85,
    "grid_swer_line": 11237.93,
    "minigrid_mv_line_33kv": 25698.89,
    "minigrid_mv_line_11kv": 18845.85,
    "minigrid_mv_line_single_phase": 18331.99,
    "minigrid_swer_line": 11237.93,
    # terrain at 1.00 in the default draw
    "grid_terrain_multiplier": 1.0,
    "shs_kit_50": 199.10,
    "shs_kit_100": 587.05,
    "shs_payg_uplift": 1.9946,
    "design_engineering": 4.0695,
    "project_development": 4.8834,
    "installation_labour": 17.1472,
    "transport_share": 6.9803,
    "permitting": 0.0,
    "community_engagement": 0.0,
    "staff_technician": 324.63,
    "staff_sales": 252.02,
    "staff_guard": 137.94,
    "staff_manager": 486.95,
}
# a few sources from the same table, by line
SOURCES = {
    "lv_abc_4x16": "pioneernetworknd",
    "pv_module": "irena2026",
    "battery_lfp": "bnef2025",
    "meter_1ph": "ivynetworknd",
    "installation_labour": "esmap2022",
    "staff_technician": "inss2025",
}
STAFF = ("staff_technician", "staff_sales", "staff_guard", "staff_manager")
BANDS = {
    "pv_module": (0.091, 0.351),
    "battery_inverter": (120.0, 450.0),
    "battery_lfp": (100.0, 412.529),
    "battery_leadacid": (150.0, 350.0),
    "lv_abc_4x16": (0.935848, 2.30363),
    "lv_abc_4x35": (1.89452, 4.66344),
    "lv_abc_4x50": (2.51081, 6.18046),
    "lv_abc_4x70": (3.60644, 8.87739),
    "lv_abc_4x95": (2.93112, 12.1362),
    "lv_ug_nayy_4x50": (5.168182173, 11.926574245),
    "lv_ug_nayy_4x120": (10.722319607, 24.743814477),
    "lv_ug_navy_4x70": (6.054673164, 13.972322686),
    "lv_ug_nayy_4x150": (12.115376879, 27.958562028),
    "pole_wood_9m": (59.2894, 164.186),
    "stay": (17.2637, 47.8071),
    "mv_conductor_acsr_25": (1521.14, 3259.58),
    "mv_conductor_acsr_50": (2028.18, 4346.1),
    "mv_conductor_acsr_100": (5042.29, 11992.0),
    "mv_line_single_phase": (15712.28, 28799.69),
    "meter_1ph": (57.7919, 101.343),
    "drop_cable": (0.959094, 2.65595),
    "design_engineering": (2.0, 8.0),
    "permitting": (0.0, 0.0),
    "community_engagement": (0.0, 0.0),
    "project_development": (2.0, 10.0),
    "installation_labour": (10.0, 25.0),
    "transport_share": (3.0, 12.0),
    "staff_technician": (162.317, 486.95),
    "staff_sales": (168.01, 336.02),
    "staff_guard": (137.94, 206.916),
    "staff_manager": (324.633, 811.583),
    "shs_kit_50": (125.0, 400.0),
    "shs_kit_100": (200.0, 900.0),
    "shs_payg_uplift": (1.57, 2.5),
    "grid_mv_line_33kv": (22026.43, 40373.15),
    "grid_mv_line_11kv": (16152.71, 29606.98),
    "grid_swer_line": (9631.99, 17654.88),
    "minigrid_mv_line_33kv": (22026.43, 40373.15),
    "minigrid_mv_line_11kv": (16152.71, 29606.98),
    "minigrid_mv_line_single_phase": (15712.28, 28799.69),
    "minigrid_swer_line": (9631.99, 17654.88),
    "grid_terrain_multiplier": (1.0, 1.6),
}
UNDERGROUND = ("lv_ug_nayy_4x50", "lv_ug_navy_4x70", "lv_ug_nayy_4x120", "lv_ug_nayy_4x150")


# These tests are about the catalogue's modes, not ageing, so the sites they cost set ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}


def _site(**kw: object) -> CostInputs:
    return _typical_site(asset_ageing=NO_AGEING, **kw)


def _mode(mode: str) -> dict[str, object]:
    return {
        "catalogue": apply_mode(V5, mode, REVISED_TEXT),
        "defaults": mode_defaults(mode),
    }


def test_the_three_modes_and_the_default() -> None:
    assert CATALOGUE_MODES == ("current_v5_0147", "revised_recalibrated", "revised_uncalibrated")
    assert DEFAULT_CATALOGUE_MODE == "revised_recalibrated"
    assert V5_CATALOGUE_MODE == "current_v5_0147"


def test_the_revised_table_holds_the_42_lines_in_v5s_units() -> None:
    rev = apply_mode(V5, "revised_recalibrated", REVISED_TEXT)
    changed = {rid for rid in V5 if rev[rid].central != V5[rid].central}
    # every one of the 42 differs from its v5 central but the four underground cables, whose public
    # centrals the base table now carries too, and no other line moves
    assert changed == set(REVISED) - set(UNDERGROUND)
    assert all(rev[r].central == V5[r].central for r in UNDERGROUND)
    for rid, central in REVISED.items():
        assert rev[rid].central == pytest.approx(central, abs=1e-9), rid
        assert rev[rid].unit == V5[rid].unit, rid  # the same unit as the v5 row
    for rid, key in SOURCES.items():
        assert key in rev[rid].source, rid


@pytest.mark.parametrize("mode", ["revised_recalibrated", "revised_uncalibrated"])
def test_a_revised_line_draws_between_its_own_low_and_high(mode: str) -> None:
    rev = apply_mode(V5, mode, REVISED_TEXT)
    assert set(BANDS) == set(REVISED)
    for rid, (low, high) in BANDS.items():
        assert (rev[rid].low, rev[rid].high) == pytest.approx((low, high), abs=1e-9), rid
        assert rev[rid].low <= rev[rid].central <= rev[rid].high, rid
    # the soft costs 06 folds into the management share stay at 0 in every draw
    for rid in ("permitting", "community_engagement"):
        assert (rev[rid].low, rev[rid].central, rev[rid].high) == (0.0, 0.0, 0.0), rid


def test_the_underground_cables_are_public_listings_in_every_mode() -> None:
    """The four underground cables take public listed prices in every mode, with a band of 0.65 and
    1.50 times the central value."""
    for mode in CATALOGUE_MODES:
        cat = apply_mode(V5, mode, REVISED_TEXT)
        for rid in UNDERGROUND:
            r = cat[rid]
            assert (r.low, r.high) == pytest.approx(BANDS[rid], abs=1e-9), (mode, rid)
            assert r.central == pytest.approx(REVISED[rid], abs=1e-9), (mode, rid)
            assert r.low == pytest.approx(0.65 * r.central, rel=1e-4), rid
            assert r.high == pytest.approx(1.50 * r.central, rel=1e-4), rid
            assert r.status == "sourced", rid
            assert "zaehlerschrank2026" in r.source, rid


def test_v5_named_is_the_catalogue_as_it_is() -> None:
    assert apply_mode(V5, V5_CATALOGUE_MODE, REVISED_TEXT) == V5
    assert mode_defaults(V5_CATALOGUE_MODE) == {}


def test_the_default_mode_is_the_revised_lines_at_the_re_solved_factor() -> None:
    assert apply_mode(V5, DEFAULT_CATALOGUE_MODE, REVISED_TEXT) == apply_mode(
        V5, "revised_recalibrated", REVISED_TEXT
    )
    factor, basis = mode_defaults(DEFAULT_CATALOGUE_MODE)["opex_calibration"]
    assert factor == REVISED_OPEX_CALIBRATION == 0.168005 and "27.47" in basis


def test_an_unknown_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="catalogue mode"):
        apply_mode(V5, "revised", REVISED_TEXT)
    with pytest.raises(ValueError, match="catalogue mode"):
        mode_defaults("revised")


@pytest.mark.parametrize("mode", ["revised_recalibrated", "revised_uncalibrated"])
def test_a_revised_line_is_a_sourced_default_not_a_users_edit(mode: str) -> None:
    rev = apply_mode(V5, mode, REVISED_TEXT)
    for rid in REVISED:
        r = rev[rid]
        assert r.tag == Tag.DEFAULT and r.edit_note is None, rid
        assert r.status == "sourced", rid
        assert (r.low, r.high) == pytest.approx(BANDS[rid], abs=1e-9), rid
    for rid in V5.keys() - REVISED.keys():
        assert rev[rid] == V5[rid], rid  # the other lines untouched


def test_a_users_edit_still_wins_over_a_revised_line() -> None:
    rev = apply_mode(V5, "revised_recalibrated", REVISED_TEXT)
    cat = apply_edits(rev, {"catalogue.pv_module": 0.2})
    assert cat["pv_module"].central == 0.2 and cat["pv_module"].tag == Tag.USER
    assert "default 0.156" in (cat["pv_module"].edit_note or "")


def test_the_factor_is_re_solved_on_the_revised_lines() -> None:
    """The method of test_the_typical_site_costs_amda_2024s_opex_per_connection, on 06's lines, to
    USD2025 27.47 a connection a year."""
    assert REVISED_TYPICAL_OPEX_USD2025 == 27.47
    rev = apply_mode(V5, "revised_recalibrated", REVISED_TEXT)
    raw = run_costs(
        _site(catalogue=rev, assumptions={**CALIBRATED_ON, "block8.opex_calibration": 1.0})
    )
    fuel = next(o for o in raw.opex_lines if o.line == "fuel").by_year[4]
    target = REVISED_TYPICAL_OPEX_USD2025 * TYPICAL_CONNECTIONS
    solved = (target - fuel) / (raw.opex_by_year[5] - fuel)
    assert abs(REVISED_OPEX_CALIBRATION - solved) < 5e-4
    assert abs(REVISED_OPEX_CALIBRATION - 0.168005) < 1e-6


def test_revised_recalibrated_costs_the_typical_site_at_amda_in_usd2025() -> None:
    r = run_costs(_site(**_mode("revised_recalibrated"), assumptions=CALIBRATED_ON))
    assert r.parameters["opex_calibration"].value == REVISED_OPEX_CALIBRATION
    assert r.parameters["opex_calibration"].tag == Tag.DEFAULT
    assert "27.47" in (r.parameters["opex_calibration"].note or "")  # the basis says so
    # The factor stays as solved for USD 27.47 on the typical site and falls on the lines other than
    # staff; the staff are paid 06's rates unscaled
    raw = run_costs(
        _site(
            **_mode("revised_uncalibrated"),
            assumptions={**CALIBRATED_ON, "block8.opex_calibration": 1.0},
        )
    )
    y5 = {o.line: o.by_year[4] for o in raw.opex_lines}
    staff = sum(v for k, v in y5.items() if k.startswith("staff_"))
    other = sum(
        v
        for k, v in y5.items()
        if not k.startswith("staff_") and k not in ("fuel", "collection_fees")
    )
    expect = staff + REVISED_OPEX_CALIBRATION * other + y5.get("fuel", 0.0)
    assert r.opex_by_year[5] == pytest.approx(expect, abs=0.05)
    assert r.opex_by_year[5] / TYPICAL_CONNECTIONS > 27.47
    tech = next(o for o in r.opex_lines if o.line == "staff_technician")
    assert "unscaled" in tech.basis and "times 0." not in tech.basis


def test_revised_uncalibrated_runs_the_lines_as_they_are() -> None:
    r = run_costs(_site(**_mode("revised_uncalibrated"), assumptions=CALIBRATED_ON))
    assert r.parameters["opex_calibration"].value == 1.0
    assert r.parameters["opex_calibration"].tag == Tag.DEFAULT
    assert "uncalibrated" in (r.parameters["opex_calibration"].note or "")
    # 4.4 times AMDA 2024's level on the typical site
    assert r.opex_by_year[5] / TYPICAL_CONNECTIONS == pytest.approx(113.91, abs=0.05)


def test_a_users_factor_still_wins_in_a_revised_mode() -> None:
    kw = _mode("revised_recalibrated")
    r = run_costs(_site(assumptions={"block8.opex_calibration": 0.2}, **kw))
    assert r.parameters["opex_calibration"].value == 0.2
    assert r.parameters["opex_calibration"].tag == Tag.USER


def test_v5_named_is_block_8_before_the_flip_bit_for_bit() -> None:
    """Block 8 on the packaged v5 catalogue with its own factor, as before: the named v5
    mode hands it exactly that, so a v5 run is the run it was."""
    today = canonical_json(run_costs(_site()))
    assert canonical_json(run_costs(_site(**_mode(V5_CATALOGUE_MODE)))) == today
    r = run_costs(_site(**_mode(V5_CATALOGUE_MODE)))
    assert r.parameters["opex_calibration"].value == OPEX_CALIBRATION == 0.147


def test_the_mode_reproduces_the_probes_arithmetic() -> None:
    """The switch must give the same capex and opex on the same inputs, so the probes' subsidies
    are the switch's. The probes sent the staff rates times the factor, since a user's rate
    escapes it."""
    k = REVISED_OPEX_CALIBRATION
    a = run_costs(_site(**_mode("revised_recalibrated")))
    edits = {f"catalogue.{r}": v for r, v in REVISED.items()}
    b = run_costs(
        _site(catalogue=apply_edits(V5, edits), assumptions={"block8.opex_calibration": k})
    )
    assert a.capex["total"].value == pytest.approx(b.capex["total"].value, abs=0.01)
    assert len(a.opex_by_year) == len(b.opex_by_year)
    for x, y in zip(a.opex_by_year, b.opex_by_year, strict=True):
        assert x == pytest.approx(y, abs=0.02)
    # and with no factor
    a = run_costs(_site(**_mode("revised_uncalibrated")))
    b = run_costs(
        _site(
            catalogue=apply_edits(V5, {f"catalogue.{r}": v for r, v in REVISED.items()}),
            assumptions={"block8.opex_calibration": 1.0},
        )
    )
    assert a.capex["total"].value == pytest.approx(b.capex["total"].value, abs=0.01)
    for x, y in zip(a.opex_by_year, b.opex_by_year, strict=True):
        assert x == pytest.approx(y, abs=0.02)


def test_block_7_and_block_9_take_one_sourced_mv_rate() -> None:
    """Block 9's grid comparison and block 7's own MV line price the same asset, so both take one
    rate, Uganda NES 2021's 33 kV printed total, with the regional figures as the band (0.857 and
    1.571 times the central). The named earlier mode keeps its own placeholders."""
    from gisele.core.block7.catalogue import MV_LINE_ROW
    from gisele.core.block9.grid import GridInputs

    pairs = {
        "minigrid_mv_line_33kv": "grid_mv_line_33kv",
        "minigrid_mv_line_11kv": "grid_mv_line_11kv",
        "minigrid_mv_line_single_phase": "mv_line_single_phase",
        "minigrid_swer_line": "grid_swer_line",
    }
    assert set(MV_LINE_ROW.values()) == set(pairs)
    for mode in CATALOGUE_MODES:
        cat = apply_mode(V5, mode, REVISED_TEXT)
        for own, grid in pairs.items():
            triple = (cat[own].low, cat[own].central, cat[own].high)
            if mode == V5_CATALOGUE_MODE:
                assert cat[own].status == "placeholder", own
            else:
                assert triple == (cat[grid].low, cat[grid].central, cat[grid].high), own
                assert cat[own].status == "sourced", own
    rev = apply_mode(V5, DEFAULT_CATALOGUE_MODE, REVISED_TEXT)
    assert GridInputs.__dataclass_fields__["mv_row"].default == "grid_mv_line_33kv"
    line = rev["grid_mv_line_33kv"]
    assert (line.low, line.central, line.high) == (22026.43, 25698.89, 40373.15)
    assert line.low / line.central == pytest.approx(0.857, abs=5e-4)
    assert line.high / line.central == pytest.approx(1.571, abs=5e-4)
    assert "Table 54" in line.source
    # the siblings keep the ratios already in use: v5's 11 / 15, the Zimbabwe report's
    # 3,225 / 4,521 and 1,977 / 4,521
    for rid, ratio in (
        ("grid_mv_line_11kv", 11 / 15),
        ("mv_line_single_phase", 3225 / 4521),
        ("grid_swer_line", 1977 / 4521),
    ):
        for end in ("low", "central", "high"):
            want = getattr(line, end) * ratio
            assert getattr(rev[rid], end) == pytest.approx(want, abs=0.02), (rid, end)
    # terrain at 1.00 in the default draw, 1.0 to 1.6 its own sensitivity; v5 keeps 1.2
    t = rev["grid_terrain_multiplier"]
    assert (t.low, t.central, t.high) == (1.0, 1.0, 1.6)
    assert apply_mode(V5, V5_CATALOGUE_MODE, REVISED_TEXT)["grid_terrain_multiplier"].central == 1.2
