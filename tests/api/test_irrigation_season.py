"""The irrigation case's dry season: its `days_year` days end the day before its calendar zone's
first planting month, as twelve monthly factors, and the hourly year built from them carries the
case's daily kWh on each full month's days, none outside the season, and the case's year."""

from __future__ import annotations

import numpy as np

from gisele.api.productive_wiring import irrigation_season, season_words
from gisele.core.block4.season import HOUR_MONTH, MONTH_DAYS, year_8760

ZAMBEZIA = {"zone": "central", "province": "Zambezia", "planting_months": [11, 12]}


def test_zambezias_150_days_end_the_day_before_november() -> None:
    se = irrigation_season(150, ZAMBEZIA)
    assert se["days"] == 150 and (se["first_day"], se["last_day"]) == ("4 June", "31 October")
    f = np.asarray(se["factors"])
    assert f[5] == 27 / 30 and list(f[6:10]) == [1.0, 1.0, 1.0, 1.0]
    assert f[:5].sum() == 0 and f[10:].sum() == 0
    assert float(np.dot(MONTH_DAYS, f)) == 150.0


def test_the_hourly_year_carries_the_daily_kwh_on_its_days_and_the_cases_year() -> None:
    daily = 754.86
    day = np.zeros(24)
    day[8:17] = daily / 9
    se = irrigation_season(150, ZAMBEZIA)
    avg = day * (se["days"] / 365.0)  # the candidate's day: the year's average
    year = year_8760(avg, [(avg, se["factors"])])
    by_day = year.reshape(365, 24).sum(axis=1)
    month_of_day = HOUR_MONTH[::24]
    assert np.allclose(by_day[month_of_day == 6], daily)  # July
    assert np.allclose(by_day[month_of_day == 9], daily)  # October
    assert np.allclose(by_day[(month_of_day < 5) | (month_of_day > 9)], 0.0)
    assert abs(year.sum() - daily * 150) < 1e-6  # 113,229 kWh, not 275,524


def test_a_season_wraps_over_the_new_year_and_a_full_year_is_every_day() -> None:
    se = irrigation_season(60, {"planting_months": [1]})
    assert (se["first_day"], se["last_day"]) == ("2 November", "31 December")
    assert np.allclose(irrigation_season(365, ZAMBEZIA)["factors"], 1.0)


def test_the_note_names_the_days_the_calendar_and_the_year() -> None:
    se = {**irrigation_season(150, ZAMBEZIA), "fallback": False, "daily_kwh": 754.86}
    words = season_words(se)
    assert "its case's 150 days a year only, 4 June to 31 October" in words
    assert "the days before planting (November, December)" in words
    assert "113,229 kWh a year" in words
    fallback = season_words({**se, "fallback": True})
    assert "Zambezia's calendar (FEWS NET, central zone), the site's having no planting" in fallback
