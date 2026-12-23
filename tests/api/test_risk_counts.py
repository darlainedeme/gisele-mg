"""Block 10's measures on the API side, offline: the conflict window in whole months, the events by
location precision and the cyclone count on one 10-minute wind basis."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pytest

from gisele.api import risks as ar
from gisele.data import risks as dr


def test_the_window_is_whole_months_back_keeping_the_day() -> None:
    """24 months back from 11 Aug 2026 is 11 Aug 2024, not 1 Aug; 18 months is 18, not 12; and a day
    the month lacks falls to its last day."""
    latest = date(2026, 8, 11)
    assert ar.window_start(latest, 24) == date(2024, 8, 11)
    assert ar.window_start(latest, 18) == date(2025, 2, 11)
    assert ar.window_start(latest, 6) == date(2026, 2, 11)
    assert ar.window_start(latest, 0) == latest
    assert ar.window_start(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert ar.window_start(date(2024, 2, 29), 12) == date(2023, 2, 28)
    assert ar.window_start(date(2026, 1, 15), 13) == date(2024, 12, 15)


def _conflict(days: list[str], km: list[float], prec: list[int]) -> dict[str, Any]:
    return {
        "km": np.array(km),
        "date": np.array(days, dtype=object),
        "deaths": np.ones(len(days), dtype=int),
        "type": np.ones(len(days), dtype=int),
        "where_prec": np.array(prec, dtype=int),
        "latest": max(days),
    }


def test_the_conflict_count_uses_the_whole_month_window() -> None:
    """With 18 months to 11 Aug 2026, an event of 1 Mar 2025 is in (it was out when the window kept
    whole years, from 1 Aug 2025), one of 10 Feb 2025 is out; and 24 months leaves out 5 Aug 2024
    (in before, from 1 Aug 2024)."""
    q = _conflict(["2026-08-11", "2025-03-01", "2025-02-10", "2024-08-05"], [5.0] * 4, [1] * 4)
    c18 = ar.conflict_counts(q, 18)
    assert c18["window"] == ("2025-02-11", "2026-08-11")
    assert c18["events"] == {10: 2, 25: 2, 50: 2} and c18["deaths"] == 2
    c24 = ar.conflict_counts(q, 24)
    assert c24["window"] == ("2024-08-11", "2026-08-11")
    assert c24["events"][50] == 3


def test_the_conflict_count_reports_the_location_precision() -> None:
    """The events by UCDP's precision band, at each radius."""
    q = _conflict(
        ["2026-08-01", "2026-07-01", "2026-06-01", "2026-05-01", "2026-04-01"],
        [3.0, 20.0, 20.0, 40.0, 40.0],
        [1, 2, 4, 3, 6],
    )
    c = ar.conflict_counts(q, 24)
    assert c["events"] == {10: 1, 25: 3, 50: 5}
    assert c["by_precision"][25] == {"point": 2, "province": 1}
    assert c["by_precision"][50] == {"coarser": 1, "district": 1, "point": 2, "province": 1}
    # a mirror with no precision recorded
    q.pop("where_prec")
    assert ar.conflict_counts(q, 24)["by_precision"][10] == {"unrecorded": 1}
    assert ar.precision_band(0) == "unrecorded" and ar.precision_band(7) == "coarser"


def test_available_country_data_with_no_local_events_has_zero_counts() -> None:
    q = {"latest": "2026-08-11", "date": [], "km": [], "deaths": []}
    c = ar.conflict_counts(q, 24)
    assert c["window"] == ("2024-08-11", "2026-08-11")
    assert c["events"] == {10: 0, 25: 0, 50: 0} and c["deaths"] == 0
    assert c["by_precision"] == {10: {}, 25: {}, 50: {}}


def test_the_cyclone_count_reads_the_ten_minute_wind() -> None:
    """A storm with only a 1-minute wind is not counted."""
    q = {
        "sid": np.array(["gombe", "gombe", "idai", "old"], dtype=object),
        "season": np.array([2022, 2022, 2019, 1990]),
        "name": np.array(["GOMBE", "GOMBE", "IDAI", "OLD"], dtype=object),
        "wind_kt": np.array([45.0, 50.0, 90.0, np.nan]),
        "wind_1min_kt": np.array([60.0, 70.0, 105.0, 80.0]),
        "basis": dr.BASIS_10MIN,
    }
    c = ar.cyclone_counts(q, 1980, 64.0, 34.0)
    assert c["hurricane"] == 1 and c["tropical"] == 1
    assert c["names"] == ["Idai 2019"]
    assert c["max_kt"] == 90.0 and c["max_1min_kt"] == 105.0
    assert c["only_1min"] == 1 and c["basis"] == dr.BASIS_10MIN
    assert ar.cyclone_counts(q, 2020, 64.0, 34.0)["tropical"] == 1  # since 2020: Gombe only


@pytest.mark.parametrize(
    ("months", "start"), [(24, "2024-08-11"), (18, "2025-02-11"), (6, "2026-02-11")]
)
def test_conflict_boundaries_and_precision_share_one_window(months: int, start: str) -> None:
    q = _conflict(
        [start, "2026-08-11", "2024-08-10", "2026-08-12", "2026-07-01"],
        [10.0, 25.0, 5.0, 5.0, 50.01],
        [1, 4, 3, 2, 1],
    )
    q["latest"] = "2026-08-11"
    c = ar.conflict_counts(q, months)
    assert c["events"] == {10: 1, 25: 2, 50: 2}
    assert c["by_precision"][50] == {"point": 1, "province": 1}
    assert c["deaths"] == 2


def test_cyclone_track_policy_and_incomplete_storms() -> None:
    q = {
        "sid": ["a", "a", "a", "b", "c", "d", "e"],
        "season": [2022] * 7,
        "name": ["A", "A", "A", "B", "C", "D", "E"],
        "wind_kt": [34.0, 64.0, 120.0, 100.0, np.nan, np.nan, 63.0],
        "wind_1min_kt": [50.0, 80.0, 140.0, 120.0, 90.0, np.nan, 90.0],
        "track_type": ["main", "PROVISIONAL", "spur", "PROVISIONAL_spur", "main", "main", "main"],
        "basis": dr.BASIS_10MIN,
    }
    c = ar.cyclone_counts(q, 1980, 64.0, 34.0)
    assert c["hurricane"] == 1 and c["tropical"] == 1
    assert c["names"] == ["A 2022"]
    assert c["max_kt"] == 64.0 and c["max_1min_kt"] == 90.0
    assert c["provisional"] == 1 and c["incomplete"] == 2 and c["only_1min"] == 1
    q["basis"] = dr.BASIS_MIXED
    mixed = ar.cyclone_counts(q, 1980, 64.0, 34.0)
    assert mixed["hurricane"] == mixed["tropical"] == 0
    assert mixed["max_kt"] is None


def test_ibtracs_track_types_as_the_mirror_has_them() -> None:
    """IBTrACS v04r01 writes main, US-PROVISIONAL and spur-other, -split and -merge: the 2024-25
    season's storms (Chido, Dikeledi, Jude) are US-PROVISIONAL and count, flagged provisional, and
    the spurs do not."""
    assert [ar.track_kind(t) for t in ("main", "US-PROVISIONAL", "PROVISIONAL")] == [
        "main",
        "provisional",
        "provisional",
    ]
    assert {ar.track_kind(t) for t in ("spur-other", "spur-split", "spur-merge", "")} == {None}
    q = {
        "sid": ["chido", "chido", "spur", "gombe"],
        "season": [2025, 2025, 2025, 2022],
        "name": ["CHIDO", "CHIDO", "CHIDO", "GOMBE"],
        "wind_kt": [40.0, 75.0, 90.0, 100.0],
        "wind_1min_kt": [45.0, 80.0, 95.0, 110.0],
        "track_type": ["US-PROVISIONAL", "US-PROVISIONAL", "spur-other", "main"],
        "basis": dr.BASIS_10MIN,
    }
    c = ar.cyclone_counts(q, 1980, 64.0, 34.0)
    assert c["hurricane"] == 2 and c["names"] == ["Chido 2025", "Gombe 2022"]
    assert c["provisional"] == 1 and c["max_kt"] == 100.0 and c["max_1min_kt"] == 110.0
