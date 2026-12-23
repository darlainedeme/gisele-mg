"""The two sizing engines agree on biomass.

Both carry the same gasifier and biogas kW, and neither counts a biomass genset toward the floor."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import supply as s6
from gisele.core.block6.supply import PARAMS as P6
from gisele.core.finance import discount_rate
from gisele.core.params import resolve, values
from tests.core.test_block6_biomass_supply import CATALOGUE, DIESEL, num

ROOT = Path(__file__).resolve().parents[2]
FIX = json.loads((ROOT / "tests/fixtures/village_biomass.json").read_text())
TABLE = pq.read_table(ROOT / "tests/fixtures/typical_year_supply.parquet")
# a village of 26 kW at its peak
LOAD = TABLE["load_kw"].to_numpy().astype(np.float64) / 10.0
PV = TABLE["pv_kw_per_kwp"].to_numpy().astype(np.float64)
YEAR = int(FIX["design_year"])


def millbrook_biomass() -> bs.BiomassInputs:
    r, d = FIX["residues"], FIX["dung"]
    residues = bs.BiomassFuel(
        "residues",
        r["budget_kwh"],
        r["fuel_amount"],
        r["fuel_unit"],
        r["kg_per_kwh"],
        source=r["source"],
        cohorts=tuple(
            bs.FuelCohort(
                crop=c["crop"],
                released=c["released"],
                expires=c["expires"],
                kwh=c["kwh"],
                release=c["release_index"],
                usable=c["usable_days"],
            )
            for c in r["cohorts"]
        ),
        opening=r["opening"],
        seasonal=True,
    )
    dung = bs.BiomassFuel(
        "dung", d["budget_kwh"], d["fuel_amount"], d["fuel_unit"], d["kg_per_kwh"], d["source"]
    )
    return bs.BiomassInputs(fuels=(residues, dung), note="Millbrook")


# the floor read off the load the supply serves, the households' part taken as all of it and
# block 3's factor at 1, the uplift's default: the night's peak
FLOOR = s6.FloorInputs(
    residential_by_year={YEAR: LOAD},
    households_by_year={YEAR: 41.0},
    coincidence_by_year={YEAR: 1.0},
    source="Millbrook's fixture (the served load)",
)


@pytest.fixture(scope="module")
def preview() -> s6.SupplyResult:
    return s6.run_supply(
        s6.SupplyInputs(
            site_id="millbrook",
            load_by_year={YEAR: LOAD},
            pv_per_kwp=PV,
            catalogue=CATALOGUE,
            diesel_usd_l=DIESEL,
            discount_rate=discount_rate("planner"),
            resolution="full",
            lite=True,
            power_floor=FLOOR,
            biomass=millbrook_biomass(),
        )
    )


def _gensets(record: dict) -> dict[str, dict]:
    return {g["pool"]: g for g in record["gensets"]}


def test_both_engines_carry_the_same_units_and_no_floor_credit(
    preview: s6.SupplyResult,
) -> None:
    assert preview.status == "computed", preview.message
    assert preview.code_version == s6.BIOMASS_OUTPUT_VERSION
    units = preview.biomass["units"]
    chosen = {pool: float(units["chosen"].get(pool, 0.0)) for pool in ("residues", "dung")}
    sizes6 = {
        "residues": num(preview.sizes["gasifier_kw"]),
        "dung": num(preview.sizes["biogas_kw"]),
    }
    assert sizes6 == pytest.approx(chosen, abs=1e-6)
    # the floor binds, and block 6 counts no biomass genset toward it
    assert bool(preview.power_floor["binds"].value) is True
    assert {p: g["firm_credit_kw"] for p, g in _gensets(preview.biomass).items()} == {
        "residues": 0.0,
        "dung": 0.0,
    }
    floor = float(preview.power_floor["floor_kw"].value or 0.0)
    detailed = mb.MgpyInputs(
        site_id="millbrook",
        load_by_year={1: LOAD},
        pv_per_kwp=PV,
        catalogue=CATALOGUE,
        diesel_usd_l=DIESEL,
        discount_rate=discount_rate("planner"),
        block6=values(resolve(P6, {}, "block6")),
        project_years=1,
        preview={
            "pv_kwp": num(preview.sizes["pv_kwp"]),
            "battery_kwh": num(preview.sizes["battery_kwh_usable"]),
            "genset_kw": num(preview.sizes["genset_kw"]),
            "gasifier_kw": sizes6["residues"],
            "biogas_kw": sizes6["dung"],
            "npc_usd": float(preview.npc["total"].value or 0.0),
        },
        tariff={"kind": "fixed_point", "tariff_usd_kwh": 0.4, "rule": "where they meet"},
        # the floor checked, not carried, so the engines compare as they did and the version is
        # group 3's
        assumptions={
            "mgpy.representative_days": 4,
            "mgpy.reduced_year_days": 8,
            "mgpy.power_floor_enforced": False,
        },
        power_floor_by_year={1: floor},
        biomass=millbrook_biomass(),
        biomass_held_kw=chosen,
    )
    result, _ = mb.run_mgpy(detailed)
    assert result.status == "computed", result.message
    # a biomass genset prints group 3's version (mgpy/30); it holds no hydro scheme
    assert result.code_version == mb.BIOMASS_OUTPUT_VERSION
    sizes = {
        "residues": float(result.sizes["gasifier_kw"].value or 0.0),
        "dung": float(result.sizes["biogas_kw"].value or 0.0),
    }
    # the gasifier size matches: MicroGridsPy holds block 6's units, never a season-blind size
    assert sizes == pytest.approx(sizes6, abs=1e-6)
    gens = _gensets(result.biomass)
    assert {p: g["held_kw"] for p, g in gens.items()} == pytest.approx(chosen)
    # and the floor credit matches: zero in both
    assert {p: g["firm_credit_kw"] for p, g in gens.items()} == {"residues": 0.0, "dung": 0.0}


def test_without_the_held_units_micro_gridspy_would_size_its_own(
    preview: s6.SupplyResult,
) -> None:
    """The rule's other side: held units are what make the engines
    agree. Without them MicroGridsPy sizes the biomass gensets itself, blind to the season:
    the payload holds no units."""
    free = mb.MgpyInputs(
        site_id="millbrook",
        load_by_year={1: LOAD},
        pv_per_kwp=PV,
        catalogue=CATALOGUE,
        diesel_usd_l=DIESEL,
        discount_rate=discount_rate("planner"),
        block6=values(resolve(P6, {}, "block6")),
        project_years=1,
        biomass=millbrook_biomass(),
    )
    held = dataclasses.replace(free, biomass_held_kw={"residues": 0.0, "dung": 0.0})
    assert "held_w" not in mb.payload(free)[0]["biomass"]
    assert mb.payload(held)[0]["biomass"]["held_w"] == {"2": 0.0, "3": 0.0}
