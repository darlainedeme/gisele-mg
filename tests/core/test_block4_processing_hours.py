"""A processing machine's capacity runs on the catalogue's own hours a day.

Every processing machine now reads its hours_day at the case's level; 8 h is only the fallback for a
row without one."""

from __future__ import annotations

import pytest

from gisele.core.block4.v2 import business as bz
from gisele.core.block4.v2.scoring import Feature
from gisele.core.block4.v2.tables import Catalogue, load_catalogue
from gisele.data import adapters

MACHINES = {  # activity: the supply feature its case reads
    "hammer_mill": "staple_t_10km",
    "cassava_grater": "cassava_t_10km",
    "rice_huller": "rice_t_10km",
    "thresher_sheller": "maize_t_10km",
}
PLENTY = {k: Feature(value=1e9, unit="t/yr") for k in MACHINES.values()}


def _text(name: str) -> str:
    return next(a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == name).package_text()


@pytest.fixture(scope="module")
def cat() -> Catalogue:
    return load_catalogue(
        _text("productive_activities_v2.csv"),
        _text("productive_catalogue_v2.csv"),
        _text("productive_shapes_v2.csv"),
    )


@pytest.mark.parametrize("level", ["low", "central", "high"])
@pytest.mark.parametrize("act", sorted(set(MACHINES) - {"hammer_mill"}))
def test_capacity_runs_on_the_catalogue_hours(cat: Catalogue, act: str, level: str) -> None:
    case = bz.processing(cat, act, PLENTY, 0.4, MACHINES[act], level)  # type: ignore[arg-type]
    hours = cat.f(act, "hours_day", level)
    want = cat.f(act, "throughput_kg_h", level) * hours * cat.f(act, "days_year", level) / 1000
    assert case.capacity == pytest.approx(round(want, 3))
    assert case.binding == "capacity"  # supply is ample, so capacity binds
    assert case.hours_day == pytest.approx(hours, abs=1e-3)
    line = next(x for x in case.inputs if x.name == "hours_day")
    assert line.value == hours and line.source == cat.params[(act, "hours_day")].source


def test_the_grater_at_the_catalogue_central_is_750_t(cat: Catalogue) -> None:
    case = bz.processing(cat, "cassava_grater", PLENTY, 0.4, "cassava_t_10km")
    # 1,000 kg/h x 2.5 h x 300 days, where 8 h gave 2,400 t
    assert case.capacity == pytest.approx(750.0)
    assert case.kwh_year == pytest.approx(750.0 * cat.f("cassava_grater", "sec_kwh_t"), rel=1e-6)


def test_the_mill_caps_at_its_hours_or_its_demand(cat: Catalogue) -> None:
    feats = {**PLENTY, "households": Feature(value=1e6, unit="households")}
    case = bz.processing(cat, "hammer_mill", feats, 0.4, "staple_t_10km", demand_bound=True)
    hours = cat.f("hammer_mill", "hours_day")
    want = cat.f("hammer_mill", "throughput_kg_h") * hours * cat.f("hammer_mill", "days_year")
    assert case.capacity == pytest.approx(round(want / 1000, 3))
    assert case.production is not None and case.production <= case.capacity + 1e-9


def test_a_row_without_hours_falls_back_to_8_h_and_says_so(cat: Catalogue) -> None:
    params = {k: v for k, v in cat.params.items() if k != ("rice_huller", "hours_day")}
    bare = Catalogue(cat.version, cat.activities, params, cat.shapes)
    case = bz.processing(bare, "rice_huller", PLENTY, 0.4, "rice_t_10km")
    want = (
        cat.f("rice_huller", "throughput_kg_h") * bz.HOURS_MAX * cat.f("rice_huller", "days_year")
    )
    assert case.capacity == pytest.approx(round(want / 1000, 3))
    line = next(x for x in case.inputs if x.name == "hours_day")
    assert line.value == bz.HOURS_MAX and line.source == "engine default"
