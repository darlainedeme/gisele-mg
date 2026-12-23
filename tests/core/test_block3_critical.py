"""The public facilities' critical subset, behind block3.critical_screen (off by default)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block3 import critical as crit
from gisele.core.block3 import model as m
from gisele.core.block3 import profiles as prof
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.canonical import canonical_json
from gisele.core.types import FeatureSet
from tests.core.test_block3 import OFFER, _archetypes, _village

ON = {"block3.critical_screen": True}


def _health_village() -> FeatureSet:
    """_village's school (0), footprint health unit (1) and church (2), and two listed
    health units: a Rural II centre (3) and a rural hospital (4)."""
    fs = _village(n=60, public=3)
    n = len(fs)
    cols = dict(fs.columns)
    cols["class"] = cols["class"].copy()
    cols["subtype"] = cols["subtype"].copy()
    src = np.full(n, None, dtype=object)
    fclass = np.full(n, None, dtype=object)
    for i, c in ((3, "Centro de Saúde Rural II"), (4, "Hospital Rural")):
        cols["class"][i], cols["subtype"][i] = "public", "health"
        src[i], fclass[i] = "misau-health-facilities@2019-03-21", c
    cols |= {
        "class_source": src,
        "classrooms": np.full(n, np.nan),
        "facility_class": fclass,
        "facility_name": np.full(n, None, dtype=object),
        "facility_part": np.zeros(n, dtype=bool),
        "lon": 34.0 + 0.001 * np.arange(n),
        "lat": np.full(n, -24.0),
    }
    return FeatureSet(geometry=fs.geometry, columns=cols)


def _run(assumptions: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_health_village(),
            offer=OFFER,
            draws=50,
            archetypes=_archetypes(),
            assumptions=assumptions,
        )
    )


@pytest.fixture(scope="module")
def off() -> Any:
    return _run()


@pytest.fixture(scope="module")
def on() -> Any:
    return _run(ON)


def test_the_switch_ships_off() -> None:
    p = m.PARAMS["critical_screen"]
    assert p.value is False and p.unit == "on/off"
    assert "placeholder (D)" in m.PARAMS["critical_unclassed_health_share"].basis


def test_off_is_mains_bytes(off: Any) -> None:
    """Unset or written out as off, the output carries neither the record nor the
    parameters, and the hourly files carry no critical series."""
    named = _run({"block3.critical_screen": False})
    assert canonical_json(off) == canonical_json(named)
    dumped = off.model_dump(mode="json")
    assert "critical" not in dumped
    assert not set(crit.PARAM_KEYS) & set(dumped["parameters"])
    assert all("critical" not in s for s in off.series.values())


def test_the_screen_adds_no_energy(off: Any, on: Any) -> None:
    """The public series and every residential series are the same with the screen on."""
    for name in off.series:
        for q in ("p10", "p50", "p90", "public"):
            assert np.array_equal(off.series[name][q], on.series[name][q])
    assert canonical_json(off.bundles) == canonical_json(on.bundles)


def test_each_health_unit_takes_its_classs_share(on: Any) -> None:
    rec = on.model_dump(mode="json")["critical"]
    assert rec["status"] == "computed" and rec["screen"] == crit.SCREEN
    rows = {r["class"]: r for r in rec["facilities"]}
    rural2 = rows["Centro de Saúde Rural II"]
    assert rural2["share"] == 0.6028 and not rural2["pinned"]
    assert rural2["critical_kwh_day"] == pytest.approx(0.6028 * rural2["kwh_day"], abs=1e-4)
    assert rows["Hospital Rural"]["share"] == 1.0
    assert "whole-total" in rows["Hospital Rural"]["basis"]
    # the footprint health unit has no class: the placeholder share, whole by default
    assert rows[None]["share"] == 1.0 and "placeholder (D)" in rows[None]["basis"]
    # the school and the church are not designated
    assert rec["not_designated_facilities"] == 2 and len(rec["facilities"]) == 3
    total = sum(r["critical_kwh_day"] for r in rec["facilities"])
    assert rec["kwh_day"]["value"] == pytest.approx(total, abs=1e-3)
    params = on.model_dump(mode="json")["parameters"]
    assert params["critical_screen"]["value"] is True


def test_the_critical_series_nests_in_the_public_series(on: Any) -> None:
    for s in on.series.values():
        c, p = np.asarray(s["critical"]), np.asarray(s["public"])
        assert c.shape == p.shape == (prof.HOURS,)
        assert (c >= 0).all() and (c <= p + 1e-9).all() and (c < p).any()
    rec = on.model_dump(mode="json")["critical"]
    c = np.asarray(next(iter(on.series.values()))["critical"])
    assert rec["kwh_day"]["value"] == pytest.approx(float(c.sum()) / 365.0, abs=1e-3)


def test_the_unclassed_share_is_an_edit() -> None:
    half = _run({**ON, "block3.critical_unclassed_health_share": 0.5})
    rows = {r["class"]: r for r in half.model_dump(mode="json")["critical"]["facilities"]}
    assert rows[None]["share"] == 0.5
    assert rows["Centro de Saúde Rural II"]["share"] == 0.6028
    with pytest.raises(ValueError, match="between 0 and 1"):
        _run({**ON, "block3.critical_unclassed_health_share": 1.5})


# The known answers, section 5, "Nesting and off" --------------------------------


def test_p3_c1_gives_n2_and_a_total_of_3() -> None:
    p, c = np.array([3.0]), np.array([1.0])
    crit.check(c, p)
    assert float((p - c).sum()) == 2.0 and float(p.sum()) == 3.0


def test_c4_inside_p3_is_rejected_never_clipped() -> None:
    with pytest.raises(ValueError, match="within its total"):
        crit.check(np.array([4.0]), np.array([3.0]))
    with pytest.raises(ValueError, match="within its total"):
        crit.check(np.array([-0.5]), np.array([3.0]))
    with pytest.raises(ValueError, match="clock"):
        crit.check(np.zeros(2), np.zeros(3))


def test_the_screen_by_kind() -> None:
    assert crit.screen("school", None, 1.0).share == 0.0
    assert crit.screen("health", "Centro de Saúde Urbano A", 1.0).share == 0.7716
    assert crit.screen("health", "Posto de Saúde", 0.3).share == 1.0
    assert crit.screen("health", None, 0.3).share == 0.3
    # the five proportional classes and the nine whole ones are block 3's fourteen
    assert set(crit.PROPORTIONAL) < set(prof.HEALTH_CLASS_FACTOR)
    assert len(prof.HEALTH_CLASS_FACTOR) == 14
