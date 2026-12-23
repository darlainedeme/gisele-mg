"""Posto de Saúde 1.9 (WHO, p.97, efficient equipment; low confidence, 4.5 the alternative); Centro
de Saúde Rural II 8.334 and Rural I 27.6 (IRENA Tables 4.9 and 4.10; medium, from 36 audits); Urbano
C 8.072, Urbano B 19.94 and Urbano A 35.435 (IRENA; low). The other eight classes keep today's
factor.

A listed centre takes its shape from its class, energy unchanged. Rural I and II have maternity and
inpatient beds by decree (Diploma Ministerial 127/2002, Arts 4 and 5, pp.157 to 159), so HF_T2. An
Urbano centre takes HF_T2 only with a maternity or beds; the list does not say, so HF_T2 with a
flag. A Posto and a Centro de Saúde Mental stay HF_T1. Hospitals keep HF_T3.

Off, both switches leave block 3 as it was before them, bit for bit.
"""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block3 import model as m
from gisele.core.block3 import profiles as prof
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.canonical import digest, normalise
from gisele.core.types import FeatureSet
from tests.core.test_block3 import OFFER, _archetypes, _village

SOURCED = {
    "Posto de Saúde": (1.9, "low"),
    "Centro de Saúde Rural II": (8.334, "medium"),
    "Centro de Saúde Rural I": (27.6, "medium"),
    "Centro de Saúde Urbano C": (8.072, "low"),
    "Centro de Saúde Urbano B": (19.94, "low"),
    "Centro de Saúde Urbano A": (35.435, "low"),
}
BY_CLASS = {
    "Centro de Saúde Rural I": "HF_T2",
    "Centro de Saúde Rural II": "HF_T2",
    "Centro de Saúde Urbano A": "HF_T2",
    "Centro de Saúde Urbano B": "HF_T2",
    "Centro de Saúde Urbano C": "HF_T2",
    "Posto de Saúde": "HF_T1",
    "Centro de Saúde Mental": "HF_T1",
}
ENERGY = {"block3.health_energy_02": True, "block3.health_shape_by_class": False}
SHAPE = {"block3.health_energy_02": False, "block3.health_shape_by_class": True}
OFF = {"block3.health_energy_02": False, "block3.health_shape_by_class": False}


def _listed_village(classes: list[str]) -> FeatureSet:
    """A village whose first buildings are listed health units of the given classes."""
    fs = _village(n=60, public=len(classes))
    n = len(fs)
    cols = dict(fs.columns)
    cols["subtype"] = cols["subtype"].copy()
    src = np.full(n, None, dtype=object)
    fclass = np.full(n, None, dtype=object)
    for i, c in enumerate(classes):
        cols["subtype"][i] = "health"
        src[i] = "misau-health-facilities@2019-03-21"
        fclass[i] = c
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


def _run(fs: FeatureSet, assumptions: dict[str, object] | None = None):  # type: ignore[no-untyped-def]
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs,
            offer=OFFER,
            draws=50,
            archetypes=_archetypes(),
            assumptions=assumptions,
        )
    )


def test_both_switches_ship_on() -> None:
    for name in ("health_energy_02", "health_shape_by_class"):
        p = m.PARAMS[name]
        assert p.value is True and p.unit == "on/off", name


def test_the_default_is_both_on() -> None:
    fs = _listed_village(["Centro de Saúde Rural II", "Centro de Saúde Urbano A"])
    both = {"block3.health_energy_02": True, "block3.health_shape_by_class": True}
    assert digest(normalise(_run(fs).bundles)) == digest(normalise(_run(fs, both).bundles))
    assert _run(fs).load_shapes == _run(fs, both).load_shapes


def test_the_six_sourced_energies_and_their_confidence() -> None:
    assert set(prof.HEALTH_KWH_DAY_02) == set(SOURCED)
    for cls, (kwh, conf) in SOURCED.items():
        row = prof.HEALTH_KWH_DAY_02[cls]
        assert row[0] == kwh and row[1] == conf, cls
    # on: the sourced value with its class, value and confidence in the basis
    for cls, (kwh, conf) in SOURCED.items():
        got = prof.listed_kwh_day("health", None, cls, sourced_health=True)
        assert got is not None and got[0] == pytest.approx(kwh), cls
        assert cls in got[1] and f"{kwh:g}" in got[1] and f"{conf} confidence" in got[1], got
    # the other classes keep today's factor on the 6 kWh placeholder
    base = float(prof.FACILITY_KWH_DAY["health"].value)
    for cls in ("Centro de Saúde Mental", "Hospital Rural", "Hospital Provincial"):
        f = float(prof.HEALTH_CLASS_FACTOR[cls].value)
        got = prof.listed_kwh_day("health", None, cls, sourced_health=True)
        assert got is not None and got[0] == pytest.approx(base * f), cls
    # off: today's factor for every class, the six included
    for cls in SOURCED:
        f = float(prof.HEALTH_CLASS_FACTOR[cls].value)
        assert prof.listed_kwh_day("health", None, cls) == (base * f, f"{cls}, x{f:g}")


def test_the_shape_by_class() -> None:
    arch = _archetypes()
    for cls, want in BY_CLASS.items():
        for size in ("tiny", "small", "medium", "large"):
            got = prof.facility_year_shape(arch, "health", size, cls, by_class=True)[1]
            assert got == want, (cls, size)
    # hospitals keep the inpatient shape either way
    for on in (False, True):
        assert prof.facility_year_shape(arch, "health", "small", "Hospital Rural", by_class=on)[
            1
        ] == ("HF_T3")
    # off: the footprint's rule for a centre, as today
    assert prof.facility_year_shape(arch, "health", "small", "Centro de Saúde Rural II")[1] == (
        "HF_T1"
    )
    assert prof.facility_year_shape(arch, "health", "large", "Posto de Saúde")[1] == "HF_T2"
    # an unlisted health building keeps the footprint's rule whatever the switch
    assert prof.facility_year_shape(arch, "health", "small", None, by_class=True)[1] == "HF_T1"
    assert prof.facility_year_shape(arch, "health", "large", None, by_class=True)[1] == "HF_T2"


def test_off_is_block_3_as_it_was_bit_for_bit() -> None:
    """Off, a listed centre takes the legacy factor and its footprint's shape, as before the
    switches; an unlisted village gives the same result whatever the switches."""
    fs = _listed_village(["Centro de Saúde Rural II", "Centro de Saúde Urbano A"])
    listed = {f.basis: f for f in _run(fs, OFF).bundles["central"].listed_facilities}
    assert listed["Centro de Saúde Rural II, x1"].kwh_day == pytest.approx(6.0)
    assert "health: Centro de Saúde Rural II" not in _run(fs, OFF).load_shapes["facilities"]
    plain = _village(n=60, public=2)
    assert digest(normalise(_run(plain).bundles)) == digest(normalise(_run(plain, OFF).bundles))


def test_a_rural_ii_centre_through_block_3_with_both_on() -> None:
    """A Centro de Saúde Rural II on a small footprint: 6 kWh a day on HF_T1 with both
    switches off; 8.334 on HF_T2 with both switches on."""
    fs = _listed_village(["Centro de Saúde Rural II"])
    today = _run(fs, OFF)
    both = _run(fs)
    t = today.bundles["central"].listed_facilities[0]
    b = both.bundles["central"].listed_facilities[0]
    assert t.kwh_day == pytest.approx(6.0) and b.kwh_day == pytest.approx(8.334)
    assert "medium confidence" in b.basis
    assert both.bundles["central"].public_kwh_day.value == pytest.approx(
        today.bundles["central"].public_kwh_day.value - 6.0 + 8.334
    )
    assert both.load_shapes["facilities"]["health: Centro de Saúde Rural II"] == "HF_T2"
    # the energy switch alone keeps the footprint's shape; the shape switch alone keeps
    # the energy
    e = _run(fs, ENERGY)
    s = _run(fs, SHAPE)
    assert "health: Centro de Saúde Rural II" not in e.load_shapes["facilities"]
    assert e.bundles["central"].listed_facilities[0].kwh_day == pytest.approx(8.334)
    assert s.load_shapes["facilities"]["health: Centro de Saúde Rural II"] == "HF_T2"
    assert s.bundles["central"].listed_facilities[0].kwh_day == pytest.approx(6.0)


def test_an_urbano_centre_is_flagged_and_a_posto_names_its_alternative() -> None:
    fs = _listed_village(["Centro de Saúde Urbano B", "Posto de Saúde"])
    r = _run(fs)
    by_name = {f.basis.split(",")[0]: f for f in r.bundles["central"].listed_facilities}
    urbano, posto = by_name["Centro de Saúde Urbano B"], by_name["Posto de Saúde"]
    assert "maternity or beds unknown" in (urbano.note or "")
    assert r.load_shapes["facilities"]["health: Centro de Saúde Urbano B"] == "HF_T2"
    assert "4.5" in (posto.note or "") and posto.kwh_day == pytest.approx(1.9)
    assert r.load_shapes["facilities"]["health: Posto de Saúde"] == "HF_T1"


def test_the_parameters_say_which_rule_ran() -> None:
    fs = _listed_village(["Centro de Saúde Rural I"])
    both = _run(fs).parameters
    off = _run(fs, OFF).parameters
    assert both["health_energy_02"].value is True and both["health_energy_02"].tag.value == (
        "default"
    )
    assert both["health_shape_by_class"].value is True
    assert off["health_energy_02"].value is False and off["health_energy_02"].tag.value == "user"
    assert off["health_shape_by_class"].value is False
