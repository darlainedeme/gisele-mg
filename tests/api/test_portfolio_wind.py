"""Tests of portfolio wind."""

from __future__ import annotations

from gisele.api import portfolio as pf

B6 = {
    "wind": {
        "default": {"placement": "plot", "kw": 12.5},
        "optimistic": {
            "label": "optimistic case",
            "status": "computed",
            "chosen": "wind",
            "classes": [{"hub_mean_ms": 5.1}, {"hub_mean_ms": 5.9}],
            "sizes": {"pv_kwp": 40.0, "wind_kw": 30.0},
            "lcoe_usd_kwh": 0.41,
        },
    }
}


def test_no_wind_record_no_columns() -> None:
    assert pf.wind_columns(None) == {}
    assert pf.wind_columns({"sizes": {}}) == {}


def test_the_default_and_the_optimistic_case_columns() -> None:
    cols = pf.wind_columns(B6)
    assert cols == {
        "wind_kw": 12.5,
        "wind_optimistic_passes": True,
        "wind_optimistic_hub_mean_ms": 5.9,
        "wind_optimistic_chosen": "wind",
        "wind_optimistic_pv_kwp": 40.0,
        "wind_optimistic_wind_kw": 30.0,
        "wind_optimistic_lcoe_usd_kwh": 0.41,
    }
    none = pf.wind_columns({"wind": {"default": {"kw": 0.0}, "optimistic": {"status": "none"}}})
    assert none["wind_optimistic_passes"] is False
    assert none["wind_optimistic_lcoe_usd_kwh"] is None


def test_the_csv_carries_wind_columns_only_when_a_row_has_them() -> None:
    th = {"label": "x", "basis": "y"}
    plain = pf.to_csv([{"site_id": "a"}], th)
    assert "wind_" not in plain
    windy = pf.to_csv([{"site_id": "a", "wind_kw@planner": 12.5}], th)
    assert "wind_kw@planner" in windy.splitlines()[-2]


def test_the_optimistic_columns_read_the_wind_check_after_the_pages() -> None:
    """block6/32: block 6 leaves the optimistic case to its wind check after the pages; the columns
    read the check, the same numbers, and until it reports the chosen branch says so in words, so no
    column is blank without its reason."""
    after = {
        "wind": {
            **B6["wind"],
            "optimistic": {"label": "optimistic case", "status": "after_pages", "note": "x"},
        }
    }
    check = {"status": "not_needed", "sides": {"optimistic": B6["wind"]["optimistic"]}}
    assert pf.wind_columns(after, None, check) == pf.wind_columns(B6)
    waiting = pf.wind_columns(after, None, None)
    assert waiting["wind_optimistic_chosen"] == pf.OPTIMISTIC_PENDING
    assert "not evaluated yet" in pf.OPTIMISTIC_PENDING
    assert waiting["wind_optimistic_passes"] is None
    assert waiting["wind_optimistic_lcoe_usd_kwh"] is None
    assert waiting["wind_kw"] == 12.5
    # an older run's block 6 holds the case itself, and the check is never read for it
    assert pf.wind_columns(B6, None, {"sides": {"optimistic": {"status": "none"}}}) == (
        pf.wind_columns(B6)
    )
