"""Block 5's biomass reading behind `block5.biomass_option`, off."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gisele.api import productive_v2 as pv
from gisele.api.sitedata import SiteData
from gisele.core.block5 import biomass, siting
from gisele.core.params import resolve
from gisele.core.types import Artefact, Mode, Provenance, Status, Tag
from tests.core.test_block5 import _inputs, data  # noqa: F401  (the module's fixture)
from tests.fixtures.sources import SOURCES_OFF

# this source alone on, the others named off (all four are on by default)
ON = {**SOURCES_OFF, "block5.biomass_option": True}
LON0, LAT0 = 36.5, -15.2
CELL = biomass.CELL_DEG


def _prov(dataset: str, version: str, licence: str) -> Provenance:
    return Provenance(
        dataset_id=dataset,
        version=version,
        mode=Mode.MIRROR,
        tag=Tag.PROXY,
        licence=licence,
        attribution=f"{dataset} test attribution",
        uri=f"memory://{dataset}",
        retrieved_at="2026-11-04T00:00:00Z",
    )


SPAM = _prov("mapspam-2020", "2020-v2r2", "CC-BY-SA-4.0")
GLW = _prov("glw4", "2015-cattle-dvn-LHBICE-v1", "CC0-1.0")


def _p(**edits: object) -> dict[str, object]:
    # the annual reading these tests check: the seasonal residue limit, on by default since the
    # flip, is named off unless a test names it
    edits.setdefault("residue_seasonal", False)
    return resolve(siting.PARAMS, {f"block5.{k}": v for k, v in edits.items()}, "block5")


def _cells(spam: dict[str, list[float]] | None, glw: dict[str, list[float]] | None) -> Artefact:
    payload: dict[str, object] = {"cell_deg": CELL}
    prov = []
    if spam is not None:
        payload["mapspam"] = spam
        prov.append(SPAM)
    if glw is not None:
        payload["glw4"] = glw
        prov.append(GLW)
    return Artefact(payload=payload, provenance=tuple(prov))


def _one_cell(**t: float) -> dict[str, list[float]]:
    """One MapSPAM cell on the centre, every cereal column, zero where not given."""
    cols = [c for cs in biomass.CEREALS.values() for c in cs]
    return {"lon": [LON0], "lat": [LAT0], **{c: [t.get(c, 0.0)] for c in cols}}


def test_residues_and_biogas_follow_the_formula_to_the_kwh() -> None:
    cells = _cells(
        _one_cell(maize_t=100, rice_t=20, sorghum_t=10, pearl_millet_t=5, small_millet_t=5),
        {"lon": [LON0], "lat": [LAT0], "cattle_heads": [200.0]},
    )
    r, warnings = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(biomass_option=True))
    assert warnings == []
    # a 5 km disk round the cell's centre holds all of a 9 km cell's middle: the weight
    w = biomass.circle_weight(LON0, LAT0, 5.0, np.array([LON0]), np.array([LAT0]), CELL)[0]
    assert 0 < w < 1
    cereals = 140 * w
    assert r.residues.resource == pytest.approx(cereals, abs=1e-3)
    assert r.residues.by_crop["millet"] == pytest.approx(10 * w, abs=1e-3)
    # 140 t x w x 1.0 x 0.25 recoverable x 1,000 kg/t / 1.3 kg/kWh
    assert r.residues.fuel_amount == pytest.approx(cereals * 0.25, abs=1e-3)
    assert r.residues.kwh_year == pytest.approx(cereals * 0.25 * 1000 / 1.3, abs=0.06)
    # 200 heads x w x 10 kg x 0.25 x 0.04 m3/kg x 365 days, x 1.8 kWh/m3
    heads = 200 * w
    assert r.biogas.resource == pytest.approx(heads, abs=1e-3)
    assert r.biogas.fuel_amount == pytest.approx(heads * 10 * 0.25 * 0.04 * 365, abs=1e-3)
    assert r.biogas.kwh_year == pytest.approx(heads * 10 * 0.25 * 0.04 * 365 * 1.8, abs=0.06)
    assert r.residues.tag == r.biogas.tag == Tag.PROXY
    assert r.radius_km == 5.0 and r.disk_km2 == pytest.approx(math.pi * 25, abs=1e-3)


def test_a_whole_cell_inside_the_disk_counts_whole_and_the_ratios_apply_per_crop() -> None:
    # a 50 km disk holds the whole cell: 100 t of maize and 100 t of rice at ratios 2 and 0.5
    cells = _cells(_one_cell(maize_t=100, rice_t=100), None)
    p = _p(
        biomass_option=True,
        biomass_radius_km=50.0,
        residue_ratio={"maize": 2.0, "rice": 0.5, "sorghum": 1.0, "millet": 1.0},
    )
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), 0.0, p)
    assert r.residues.by_crop == {"maize": 100.0, "rice": 100.0, "sorghum": 0.0, "millet": 0.0}
    # (100 x 2 + 100 x 0.5) x 0.25 = 62.5 t of dry residue, / 1.3 kg/kWh = 48,076.9 kWh
    assert r.residues.fuel_amount == 62.5
    assert r.residues.kwh_year == pytest.approx(62_500 / 1.3)  # full precision, shown rounded


def test_a_cell_counts_by_its_share_in_the_disk_the_weight_productive_use_uses() -> None:
    rng = np.random.default_rng(7)
    lon = LON0 + rng.uniform(-0.2, 0.2, 200)
    lat = LAT0 + rng.uniform(-0.2, 0.2, 200)
    for r_km in (3.0, 5.0, 10.0):
        ours = biomass.circle_weight(LON0, LAT0, r_km, lon, lat, CELL)
        theirs = pv._circle_weight(LON0, LAT0, r_km, lon, lat, CELL)
        assert np.array_equal(ours, theirs)
    # a cell whose centre sits on the disk's edge is about half inside: 10 of the 5 x 5
    # samples on its inner side (and the middle one on the edge itself), never all or none
    edge = LON0 + 5.0 / (111.32 * math.cos(math.radians(LAT0)))
    w = biomass.circle_weight(LON0, LAT0, 5.0, np.array([edge]), np.array([LAT0]), CELL)[0]
    assert w in (10 / 25, 11 / 25)
    cells = _cells({**_one_cell(maize_t=100), "lon": [edge]}, None)
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(biomass_option=True))
    assert r.residues.resource == pytest.approx(100 * w, abs=1e-3)


WIDE = {"biomass_option": True, "biomass_radius_km": 50.0}  # a disk that holds the whole cell


def _uniform_area_error(r_km: float, lat0: float, steps: int = 12) -> np.ndarray:
    """The sampler's area over the disk's true area, less one, on a uniform field of 5
    arc-minute cells, for disk centres on a steps x steps grid across one cell."""
    span = math.ceil(r_km / (111.32 * math.cos(math.radians(lat0))) / CELL) + 3
    i = np.arange(-span, span + 1)
    lon, lat = np.meshgrid(LON0 + (i + 0.5) * CELL, lat0 + (i + 0.5) * CELL)
    out = []
    for fx in (np.arange(steps) + 0.5) / steps:
        for fy in (np.arange(steps) + 0.5) / steps:
            clon, clat = LON0 + fx * CELL, lat0 + fy * CELL
            w = biomass.circle_weight(clon, clat, r_km, lon.ravel(), lat.ravel(), CELL)
            kx = 111.32 * math.cos(math.radians(clat))
            area = float((w * (CELL * kx) * (CELL * 110.57)).sum())
            out.append(area / (math.pi * r_km**2) - 1.0)
    return np.asarray(out)


def test_the_samplers_error_on_a_uniform_field_is_the_one_printed() -> None:
    """A 5 km disk, the smallest the reading draws, reads between 12% under and 13% over depending
    on where it sits on the grid, about right on average; larger disks come closer. The panel prints
    these bounds."""
    for lat0 in (-15.2, 0.0):
        e5 = _uniform_area_error(5.0, lat0)
        assert e5.min() >= -0.125 and e5.max() <= 0.135
        assert abs(e5.mean()) < 0.01
        assert np.abs(_uniform_area_error(10.0, lat0)).max() <= 0.06
        assert np.abs(_uniform_area_error(15.0, lat0)).max() <= 0.03
    text = biomass.SAMPLER_ERROR
    for words in ("5 x 5 grid", "12% under and 13% over", "10 km disk within 6%", "within 3%"):
        assert words in text
    cells = _cells(_one_cell(maize_t=100), None)
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(biomass_option=True))
    assert r.sampler == text


def test_a_cut_that_does_not_reach_the_disk_is_not_evaluated_never_zero() -> None:
    far = LON0 + 1.0  # about 107 km east, far outside a 5 km disk
    spam = {**_one_cell(maize_t=100), "lon": [far]}
    glw = {"lon": [far], "lat": [LAT0], "cattle_heads": [500.0]}
    r, warns = biomass.read_biomass(_cells(spam, glw), (LON0, LAT0), 0.0, _p(biomass_option=True))
    for fuel, name in ((r.residues, "MapSPAM 2020"), (r.biogas, "GLW4")):
        assert fuel.available is False and fuel.kwh_year == 0.0 and fuel.cells == 0
        assert fuel.note.startswith("not evaluated:") and name in fuel.note
        assert "lies in the disk" in fuel.note
        assert any("lies in the disk" in str(o.get("reason")) for o in fuel.not_evaluated)
    assert sum("lies in the disk" in w for w in warns) == 2
    # a cell in the disk with zero tonnes is a measured zero, and reads available
    zero = biomass.read_biomass(_cells(_one_cell(), None), (LON0, LAT0), 0.0, _p(**WIDE))[0]
    assert zero.residues.available is True and zero.residues.kwh_year == 0.0


def test_known_answer_to_the_last_digit() -> None:
    """100 t of maize at 0.5 and 40 t of rice at 0.25 give 60 t; x 0.25 recoverable, 15 t of dry
    residue; / 1.3 kg/kWh, 11,538.4615 kWh, kept at full precision for the consumer."""
    cells = _cells(_one_cell(maize_t=100, rice_t=40), None)
    ratio = {"maize": 0.5, "rice": 0.25, "sorghum": 1.0, "millet": 1.0}
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(**WIDE, residue_ratio=ratio))
    assert r.residues.mass_t_year == pytest.approx(15.0, abs=1e-9)
    assert r.residues.kwh_year == pytest.approx(11_538.4615, abs=1e-4)
    assert r.residues.fuel_id == "residues" and r.residues.contract == biomass.CONTRACT
    assert r.residues.mass_basis == "dry residue, t a year"
    assert "dry residue per t of MapSPAM's reported product" in r.residues.ratio_basis
    assert "applied once" in r.residues.recovery_scope
    conv = r.residues.conversion
    assert conv["id"] == "gasifier-net-electric" and conv["value"] == 1.3
    assert "net electrical" in conv["boundary"] and "D scenario" in conv["boundary"]
    assert r.residues.reference_year == 2020


def test_dung_keeps_its_fresh_mass_and_a_365_day_year() -> None:
    """100 weighted cattle give 250 fresh kg a day collected, 18 kWh a day and 6,570 kWh over
    the 365-day typical year; an actual year's 366 days (6,588 kWh) is declared unsupported, not
    computed."""
    cells = _cells(None, {"lon": [LON0], "lat": [LAT0], "cattle_heads": [100.0]})
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(**WIDE))
    g = r.biogas
    assert g.resource == pytest.approx(100.0)
    assert g.mass_t_year == pytest.approx(250.0 * 365 / 1000.0)  # fresh dung collected
    assert g.mass_basis == "fresh dung collected, t a year"
    assert g.gas_m3_year == pytest.approx(250.0 * 0.04 * 365)
    assert g.kwh_year == pytest.approx(18.0 * 365) == pytest.approx(6_570.0)
    assert g.year_days == 365 and "366-day conversion is not supported" in g.year_basis
    assert g.conversion["id"] == "biogas-net-electric" and g.conversion["value"] == 1.8
    assert "raw biogas" in g.conversion["boundary"] and "not methane" in g.conversion["boundary"]
    assert g.reference_year == 2015 and g.fuel_id == "dung"
    # both fuels say chronology is not evaluated here, and why, in reader words: the
    # seasonal residue limit reads it
    for fuel in (g, r.residues):
        assert fuel.seasonal["status"] == "not evaluated"
        assert "seasonal residue limit" in fuel.seasonal["reason"]


def test_a_crop_with_tonnes_and_no_ratio_is_not_evaluated_by_name() -> None:
    cells = _cells(
        _one_cell(maize_t=100, rice_t=40), {"lon": [LON0], "lat": [LAT0], "cattle_heads": [10.0]}
    )
    r, warnings = biomass.read_biomass(
        cells, (LON0, LAT0), 0.0, _p(**WIDE, residue_ratio={"rice": 0.25})
    )
    assert r.residues.available
    assert r.residues.mass_t_year == pytest.approx(40 * 0.25 * 0.25)
    assert r.residues.not_evaluated == [
        {"crop": "maize", "cereal_t": 100.0, "reason": "no residue ratio for this crop"}
    ]
    assert any("leaves out maize" in w for w in warnings)
    assert r.biogas.available and r.biogas.kwh_year > 0
    # no crop with tonnes has a ratio: the residues are not evaluated, and say why
    r2, _ = biomass.read_biomass(
        cells, (LON0, LAT0), 0.0, _p(**WIDE, residue_ratio={"sorghum": 1.0})
    )
    assert not r2.residues.available and r2.residues.kwh_year == 0.0
    assert "no crop with tonnes in the disk has a residue ratio" in r2.residues.note
    assert r2.biogas.available


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        ({"residue_recoverable_share": 2.0}, "residue_recoverable_share = 2.0 is refused"),
        ({"dung_collected_share": -0.1}, "dung_collected_share = -0.1 is refused"),
        ({"gasifier_kg_per_kwh": 0.0}, "gasifier_kg_per_kwh = 0.0 is refused"),
        ({"dung_kg_per_head_day": -10.0}, "dung_kg_per_head_day = -10.0 is refused"),
        ({"biogas_kwh_per_m3": float("nan")}, "biogas_kwh_per_m3 = nan is refused"),
        ({"residue_ratio": {"maize": -1.0}}, "residue_ratio\\['maize'\\] = -1.0 is refused"),
    ],
)
def test_a_setting_outside_its_domain_is_refused_by_name(
    edit: dict[str, object], match: str
) -> None:
    cells = _cells(_one_cell(maize_t=100), {"lon": [LON0], "lat": [LAT0], "cattle_heads": [10.0]})
    with pytest.raises(ValueError, match=match):
        biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(**WIDE, **edit))


def test_bad_source_cells_are_left_out_and_counted() -> None:
    spam = _one_cell(maize_t=100)
    spam = {k: [*v, v[0]] for k, v in spam.items()}  # a second cell on the centre
    spam["maize_t"] = [100.0, -50.0]
    glw = {"lon": [LON0, LON0], "lat": [LAT0, LAT0], "cattle_heads": [10.0, float("nan")]}
    r, warnings = biomass.read_biomass(_cells(spam, glw), (LON0, LAT0), 0.0, _p(**WIDE))
    assert r.residues.by_crop["maize"] == pytest.approx(100.0)
    assert {"cells": 1, "reason": "MapSPAM cells with a missing or negative value, left out"} in (
        r.residues.not_evaluated
    )
    assert r.biogas.resource == pytest.approx(10.0) and r.biogas.not_evaluated[0]["cells"] == 1
    assert len(warnings) == 2
    bad = {**_one_cell(maize_t=100), "lat": [LAT0, LAT0]}  # two latitudes, one longitude
    r2, _ = biomass.read_biomass(_cells(bad, glw), (LON0, LAT0), 0.0, _p(**WIDE))
    assert not r2.residues.available and "not aligned" in r2.residues.note
    assert r2.biogas.available


def test_the_disk_is_the_outlines_equivalent_radius_plus_the_reach() -> None:
    cells = _cells(_one_cell(maize_t=10), None)
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), math.pi * 4.0, _p(biomass_option=True))
    assert r.radius_km == pytest.approx(7.0)  # 2 km equivalent radius + 5 km


def test_a_missing_dataset_says_so_and_reads_the_other() -> None:
    cells = _cells(None, {"lon": [LON0], "lat": [LAT0], "cattle_heads": [50.0]})
    r, warnings = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(biomass_option=True))
    assert not r.residues.available and r.residues.kwh_year == 0.0
    assert r.biogas.available and r.biogas.kwh_year > 0
    assert warnings == ["the biomass reading has no MapSPAM 2020 cells for the site"]
    none = Artefact(payload={}, provenance=(), status=Status.UNAVAILABLE, note="no cut")
    r2, w2 = biomass.read_biomass(none, (LON0, LAT0), 0.0, _p(biomass_option=True))
    assert not r2.residues.available and not r2.biogas.available and len(w2) == 2


def test_the_reading_names_each_datasets_licence_and_attribution() -> None:
    cells = _cells(_one_cell(maize_t=10), {"lon": [LON0], "lat": [LAT0], "cattle_heads": [1.0]})
    r, _ = biomass.read_biomass(cells, (LON0, LAT0), 0.0, _p(biomass_option=True))
    assert r.attributions == [
        {
            "dataset": "glw4@2015-cattle-dvn-LHBICE-v1",
            "licence": "CC0-1.0",
            "attribution": "glw4 test attribution",
        },
        {
            "dataset": "mapspam-2020@2020-v2r2",
            "licence": "CC-BY-SA-4.0",
            "attribution": "mapspam-2020 test attribution",
        },
    ]
    assert r.residues.source == "mapspam-2020@2020-v2r2"
    assert r.biogas.source == "glw4@2015-cattle-dvn-LHBICE-v1"


def test_every_ratio_and_yield_is_a_placeholder() -> None:
    for k, prm in biomass.PARAMS.items():
        if k != "biomass_option":
            assert prm.tag == Tag.DEFAULT and "placeholder (D)" in prm.basis, k
    # on by default, provisional
    assert biomass.PARAMS["biomass_option"].value is True
    assert "provisional" in biomass.PARAMS["biomass_option"].basis


def _site_cells(data: SiteData) -> Artefact:  # noqa: F811
    c = data.aoi.shape().centroid
    return _cells(
        {**_one_cell(maize_t=100), "lon": [float(c.x)], "lat": [float(c.y)]},
        {"lon": [float(c.x)], "lat": [float(c.y)], "cattle_heads": [100.0]},
    )


def test_off_is_mains_bytes(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    dumped = off.model_dump(mode="json")
    assert "biomass" not in dumped
    assert dumped["code_version"] == siting.UNSELECTED_OUTPUT_VERSION
    assert not any(k in dumped["parameters"] for k in biomass.PARAMS)
    # with cells handed in, off still reads nothing
    same = siting.run_siting(
        _inputs(data, assumptions=SOURCES_OFF, biomass_cells=_site_cells(data))
    )
    assert same.model_dump(mode="json") == dumped


def test_on_reads_both_fuels_and_leaves_everything_else(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data, assumptions=SOURCES_OFF))
    on = siting.run_siting(_inputs(data, assumptions=ON, biomass_cells=_site_cells(data)))
    assert on.code_version == siting.SOURCES_OUTPUT_VERSION == "block5/25"
    assert on.biomass is not None
    assert on.biomass.residues.available and on.biomass.residues.kwh_year > 0
    assert on.biomass.biogas.available and on.biomass.biogas.kwh_year > 0
    # the old flag no longer says parked under the reading
    assert "parked" in str(off.flags["biomass"].note)
    assert on.flags["biomass"].note is not None
    assert "parked" not in on.flags["biomass"].note
    assert "Biomass around the site" in on.flags["biomass"].note
    assert set(biomass.PARAMS) <= set(on.parameters)
    a, b = on.model_dump(mode="json"), off.model_dump(mode="json")
    for k in ("biomass", "code_version", "parameters", "warnings"):
        a.pop(k, None)
        b.pop(k, None)
    a["flags"].pop("biomass")
    b["flags"].pop("biomass")
    assert a == b


def test_on_without_cells_warns_and_reads_nothing(data: SiteData) -> None:  # noqa: F811
    on = siting.run_siting(_inputs(data, assumptions=ON))
    assert on.biomass is None
    assert "the biomass reading has no MapSPAM 2020 or GLW4 cells for the site" in on.warnings
    # nothing was read, so the flag doesn't point at a reading
    assert (
        on.flags["biomass"]
        == siting.run_siting(_inputs(data, assumptions=SOURCES_OFF)).flags["biomass"]
    )
