"""Known synthetic outages, including midnight and the chronology's boundaries."""

import numpy as np
import pytest

from gisele.core.block6.continuity import ServiceContinuity, service_continuity
from gisele.core.types import Tag


def test_known_outages_and_hour_of_day_totals() -> None:
    load = np.full(72, 10.0)
    unserved = np.zeros(72)
    unserved[0:2] = [1.0, 2.0]  # outage already in progress at the start
    unserved[22:27] = [3.0, 4.0, 5.0, 6.0, 7.0]  # five hours across midnight
    unserved[48] = 0.5  # a partial shortage still counts as one hour
    unserved[-3:] = [8.0, 9.0, 10.0]  # outage still in progress at the end
    original = unserved.copy()
    r = service_continuity(load, unserved, period="synthetic 72 hours")
    assert r.status == "computed" and r.period == "synthetic 72 hours"
    assert r.demand_kwh.value == 720.0
    assert r.unserved_kwh.value == 55.5
    assert r.unserved_percent.value == 100.0 * 55.5 / 720.0
    assert r.hours_with_unserved_load.value == 11
    assert r.longest_outage_hours.value == 5
    expected = [6.5, 8.0, 7.0] + [0.0] * 18 + [8.0, 12.0, 14.0]
    assert [v.value for v in r.unserved_by_hour_kwh] == expected
    assert sum(expected) == r.unserved_kwh.value
    assert all(v.tag == Tag.DEFAULT and v.unit == "kWh" for v in r.unserved_by_hour_kwh)
    assert r.unserved_percent.unit == "%" and r.hours_with_unserved_load.unit == "h"
    assert "Customer-level continuity is not evaluated" in r.note
    assert np.array_equal(original, unserved)


@pytest.mark.parametrize("outage", [False, True])
def test_no_outage_and_whole_period_outage(outage: bool) -> None:
    load = np.ones(48)
    r = service_continuity(load, load if outage else np.zeros(48), period="48 hours")
    assert r.unserved_kwh.value == (48 if outage else 0)
    assert r.unserved_percent.value == (100 if outage else 0)
    assert r.hours_with_unserved_load.value == (48 if outage else 0)
    assert r.longest_outage_hours.value == (48 if outage else 0)


def test_zero_demand_has_no_percentage_and_missing_chronology_has_no_zero_metrics() -> None:
    r = service_continuity(np.zeros(24), np.zeros(24), period="empty demand")
    assert r.unserved_kwh.value == 0 and r.longest_outage_hours.value == 0
    assert r.unserved_percent.value is None and r.unserved_percent.status == "unavailable"
    missing = ServiceContinuity().model_dump(mode="json")
    assert missing["status"] == "not_evaluated"
    assert missing["hours_with_unserved_load"]["value"] is None
    assert missing["longest_outage_hours"]["value"] is None
    assert missing["unserved_by_hour_kwh"] == []


def test_period_ends_are_separate_and_any_positive_shortage_counts() -> None:
    unserved = np.array([1.0, 0.0, -1e-12, 1e-12, 2.0])
    r = service_continuity(np.ones(5) * 2, unserved, period="five hours")
    assert r.hours_with_unserved_load.value == 3
    assert r.longest_outage_hours.value == 2
    assert r.unserved_kwh.value == unserved[0] + unserved[3] + unserved[4]


@pytest.mark.parametrize(
    ("load", "unserved"),
    [([], []), ([1], [0, 1]), ([[1]], [[0]]), ([np.nan], [0]), ([1], [np.inf])],
)
def test_invalid_chronology_is_rejected(load: list, unserved: list) -> None:
    with pytest.raises(ValueError, match="Continuity needs"):
        service_continuity(np.array(load), np.array(unserved), period="invalid")
