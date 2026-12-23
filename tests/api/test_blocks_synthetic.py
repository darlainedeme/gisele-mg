"""Blocks 0, 1 and 2 end to end on the synthetic site (offline)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import shapely

from gisele.api.pipeline import make_site, new_pool, run_context, run_twin
from gisele.api.sitedata import SiteData
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block2.twin import Override
from gisele.core.types import Status
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
BOX = shapely.box(LON0 - 0.02, LAT0 - 0.02, LON0 + 0.02, LAT0 + 0.02)


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> DataContext:
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("synthetic_blocks"))


@pytest.fixture(scope="module")
def data(ctx: DataContext) -> SiteData:
    site = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="test"))
    assert site.ok and site.aoi and site.card
    sd = SiteData(ctx.for_run(), site.aoi, site.card, new_pool())
    sd.prefetch()
    return sd


def test_site_card(data: SiteData) -> None:
    card = data.card
    assert card.country.value == "MOZ"
    assert card.province.value == "Inhambane"
    assert card.district.value == "Funhalouro"
    assert card.settlement_class.value == "rural cluster (village)"
    assert card.stratum.value == "rural"
    assert card.dre_settlement.value == "kgbsufj9cb"  # inside the site: overlap 100%
    assert 17 < card.area_km2.value < 19  # type: ignore[operator]


def test_context_flags_and_indicators(data: SiteData) -> None:
    sheet, layers = run_context(data)
    flags = {f.key: f for f in sheet.flags}
    assert flags["protected_area"].state == "yes"
    assert any("Reserva de teste" in e for e in flags["protected_area"].evidence)
    assert flags["grid_arriving"].state == "not_yet_computed"
    assert flags["already_electrified"].state in {"yes", "no"}
    keys = {i.key for i in sheet.indicators}
    for must in (
        "grid.mv.centroid_km",
        "grid.hv.centroid_km",
        "grid.substation.centroid_km",
        "served.share_buildings",
        "people.population_worldpop",
        "people.population",  # the twin's number and range, or why there is none
        "people.households_twin",
        "place.settlement_class",
        "protected.within_1km",
        "as_of.hrea_year",
        "grid.planned.centroid_km",
        "place.wealth_index",
        "dre.crosscheck",
    ):
        assert must in keys, must
    by = {i.key: i.value for i in sheet.indicators}
    assert by["grid.planned.centroid_km"].status == Status.NOT_YET_COMPUTED
    assert by["grid.mv.centroid_km"].value == pytest.approx(
        2.99, abs=0.1
    )  # MV line 0.027 deg north
    assert by["as_of.hrea_year"].value == 2020
    assert by["people.population_worldpop"].value > 0
    # nothing silently missing: every indicator has a status, and a note when not computed
    for i in sheet.indicators:
        if i.value.status != Status.COMPUTED:
            assert i.value.note, i.key
    assert layers["grid"]["features"]
    assert layers["protected"]["features"]


def test_tariffs_as_set_in_meticais(data: SiteData) -> None:
    """The EDM domestic tariff shows as set (MZN 6.63) beside its USD figure, and so does the
    mini-grid tariff FUNAE charges, the same class."""
    sheet, _ = run_context(data)
    by = {i.key: i for i in sheet.indicators}
    edm = by["regulation.utility_tariff"]
    assert edm.label == "EDM domestic tariff" and edm.value.value == 0.104
    edm_mzn = by["regulation.utility_tariff_local"]
    assert edm_mzn.value.value == 6.63 and edm_mzn.value.unit == "MZN/kWh"
    assert edm_mzn.label == "EDM domestic tariff, as set in MZN"
    assert by["regulation.utility_lifeline_local"].value.value == 1.07
    # FUNAE's tariff is the EDM domestic one as ARENE sets it
    assert by["regulation.minigrid_tariff"].value.value == pytest.approx(0.1039)
    mg = by["regulation.minigrid_tariff_local"].value
    assert mg.value == 6.63 and mg.unit == "MZN/kWh"


def test_twin_sections_cover_the_site(data: SiteData) -> None:
    twin = run_twin(data)
    secs = [shapely.geometry.shape(f["geometry"]) for f in twin.layers["sections"]["features"]]
    union = shapely.union_all(secs)
    aoi = data.aoi.shape()
    assert union.symmetric_difference(aoi).area < 1e-9
    total = sum(s.area for s in secs)
    assert total == pytest.approx(aoi.area, rel=1e-6)  # no overlaps
    b = twin.layers["buildings"]["features"]
    assert b and all(0 <= f["properties"]["section"] < len(secs) for f in b)
    assert 1 <= len(secs) <= 8
    school = next(f for f in b if f["properties"]["id"] == "b0000")
    assert school["properties"]["class"] == "public"
    assert twin.summary.roof_material.status == Status.NOT_YET_COMPUTED
    assert sum(twin.audit.values()) == len(b)


def test_manual_override_survives_rerun(data: SiteData) -> None:
    overrides = {"b0000": Override(klass="residential", subtype="house", households=2)}
    for _ in range(2):
        twin = run_twin(data, overrides)
        f = next(
            f for f in twin.layers["buildings"]["features"] if f["properties"]["id"] == "b0000"
        )
        assert f["properties"]["class"] == "residential"
        assert f["properties"]["households"] == 2
        assert f["properties"]["class_rule"] == "manual"
        assert twin.overrides_applied == 1


def test_empty_site_runs(ctx: DataContext) -> None:
    far = shapely.box(LON0 + 0.2, LAT0 + 0.2, LON0 + 0.21, LAT0 + 0.21)  # no buildings
    site = make_site(ctx, far, SiteInput(mode=EntryMode.DRAW))
    assert site.ok and site.aoi and site.card
    sd = SiteData(ctx.for_run(), site.aoi, site.card, new_pool())
    sheet, _ = run_context(sd)
    twin = run_twin(sd)
    assert twin.summary.buildings.value == 0
    assert len(twin.layers["sections"]["features"]) == 1
    by = {i.key: i.value for i in sheet.indicators}
    assert by["served.share_buildings"].status == Status.UNAVAILABLE


def test_coastal_site_with_centroid_in_the_sea_resolves_from_its_polygon(tmp_path: Path) -> None:
    """A site whose centroid lies in a bay goes to the country its polygon overlaps,
    without the live division lookup."""
    import shapely

    from gisele.api import pipeline
    from gisele.data import adapters

    ctx = synthetic.build(tmp_path)
    border = adapters.country_border(ctx, "MOZ")
    assert border is not None
    # a ring straddling the border's east edge: centroid outside, polygon overlapping
    x1 = border.bounds[2]
    ring = shapely.box(x1 - 0.01, synthetic.LAT0 - 0.01, x1 + 0.03, synthetic.LAT0 + 0.01)
    c = ring.centroid
    assert not border.contains(c)
    iso3, _, source = pipeline.resolve_country(ctx, c.x, c.y, ring)
    assert iso3 == "MOZ"
    assert source is not None
    assert "live" not in source


@pytest.mark.parametrize(
    ("source", "kv", "state"),
    [("gridfinder", None, "likely"), ("osm", None, "yes"), ("osm", 220.0, "no")],
)
def test_a_line_through_a_lit_village(
    data: SiteData, source: str, kv: float | None, state: str
) -> None:
    """A lit village with a gridfinder line through it reads "likely", with an
    OSM-mapped distribution line "yes"; both tagged proxy (public datasets), with served buildings
    above zero and their count tagged proxy. A 220 kV transmission line through it is context, not
    evidence: the flag reads "no"."""
    import dataclasses

    import numpy as np

    from gisele.core.block1.context import ContextInputs, compute_context
    from gisele.core.types import FeatureSet, Tag

    base = run_context(data)[0]
    buildings, _cells, _path = data.get("attributes")
    lit = dataclasses.replace(
        buildings,
        payload=FeatureSet(
            geometry=buildings.payload.geometry,
            columns={
                **buildings.payload.columns,
                "hrea_lightscore": np.full(len(buildings.payload), 0.9),
            },
        ),
    )
    line = shapely.LineString([(LON0 - 0.05, LAT0 + 0.001), (LON0 + 0.05, LAT0 + 0.001)])
    grid = dataclasses.replace(
        data.get("grid"),
        payload=FeatureSet(
            geometry=np.array([line], dtype=object),
            columns={
                "id": np.array([f"{source}:0"], dtype=object),
                "feature": np.array(["line"], dtype=object),
                "source": np.array([source], dtype=object),
                "voltage_class": np.array(["MV" if kv is None else "HV"], dtype=object),
                "voltage_kv": np.array([np.nan if kv is None else kv]),
                "status": np.array(["existing"], dtype=object),
            },
        ),
    )
    no_power = dataclasses.replace(data.get("infrastructure"), payload=FeatureSet.empty())
    row, row_prov = data.get("country")
    sheet = compute_context(
        ContextInputs(
            aoi=data.aoi,
            card=data.card,
            grid=grid,
            infrastructure=no_power,
            buildings=lit,
            worldpop=data.get("worldpop"),
            worldcover=data.get("worldcover"),
            protected=data.get("protected"),
            country=row,
            country_source=f"{row_prov.dataset_id}@{row_prov.version}",
            hrea_year=base.hrea_year,
            as_of_year=base.as_of_year,
        )
    )
    flag = next(f for f in sheet.flags if f.key == "already_electrified")
    assert flag.state == state
    assert flag.tag == Tag.PROXY
    served = next(i for i in sheet.indicators if i.key == "served.buildings")
    other = next(i for i in sheet.indicators if i.key == "served.osm_other_line_near")
    assert len(sheet.served_building_ids) == served.value.value
    if kv is not None:
        assert served.value.value == 0 and other.value.value is True
        assert any("context, not evidence of service" in e for e in flag.evidence)
        return
    assert served.value.value > 0  # type: ignore[operator]
    assert served.value.tag == Tag.PROXY
    assert other.value.value is False


def test_dre_tier_and_crosscheck(data: SiteData) -> None:
    sheet, _ = run_context(data)
    by = {i.key: i.value for i in sheet.indicators}
    # Mozambique's release has no mini-grid field: tier 3 is checked and finds nothing
    assert by["served.dre_minigrid"].value is False
    assert "no mini-grid distance field" in (by["served.dre_minigrid"].note or "")
    assert by["dre.crosscheck"].value == 1
    assert by["dre.buildings"].value == 150
    assert by["dre.nightlight"].value is True
    assert by["dre.existing_lines_km"].value == 2.9
    assert by["dre.crosscheck"].sources[0].startswith("dre-atlas-settlements@2025-06-10")


def test_worldcover_reads_the_mirror(data: SiteData) -> None:
    wc = data.get("worldcover")
    assert wc.available
    assert wc.provenance[0].mode.value == "mirror"
    assert set(np.unique(wc.payload.data)) <= {10, 30, 40, 50, 80}


def test_grid_source_rule(data: SiteData) -> None:
    import dataclasses

    from gisele.core.block1.context import (
        HV_CORRIDOR,
        ContextInputs,
        compute_context,
        hv_mask,
        mapped_candidates,
    )
    from gisele.core.types import FeatureSet, Tag

    base = run_context(data)[0]
    km = 1 / 111.0  # about a km of latitude, in degrees

    def y(lat_km: float) -> float:
        return LAT0 + 0.02 + lat_km * km

    def line(lat_km: float) -> shapely.LineString:
        return shapely.LineString([(LON0 - 0.3, y(lat_km)), (LON0 + 0.3, y(lat_km))])

    ids = ["osm:new-hv", "osm:sub", "osm:66kv", "osm:old-mv", "gridfinder:1"]
    grid = dataclasses.replace(
        data.get("grid"),
        payload=FeatureSet(
            geometry=np.array(
                [line(30), shapely.Point(LON0, y(40)), line(45), line(50), line(5)], dtype=object
            ),
            columns={
                "id": np.array(ids, dtype=object),
                "feature": np.array(["line", "substation", "line", "line", "line"], dtype=object),
                "source": np.array(["osm"] * 4 + ["gridfinder"], dtype=object),
                "voltage_class": np.array(["HV", "HV", "HV", "MV", "MV"], dtype=object),
                "voltage_kv": np.array([400.0, 110.0, 66.0, np.nan, np.nan]),
                "name": np.array(["New line", "Sub", "None", "None", "None"], dtype=object),
                "status": np.array(["existing"] * 5, dtype=object),
            },
        ),
    )
    row, row_prov = data.get("country")
    card = data.card.model_copy(update={"run_year": 2026})

    def sheet(as_of: int, dates: dict[str, str | None] | None) -> dict[str, object]:
        s = compute_context(
            ContextInputs(
                aoi=data.aoi,
                card=card,
                grid=grid,
                infrastructure=data.get("infrastructure"),
                buildings=data.get("attributes")[0],
                worldpop=data.get("worldpop"),
                worldcover=data.get("worldcover"),
                protected=data.get("protected"),
                country=row,
                country_source=f"{row_prov.dataset_id}@{row_prov.version}",
                hrea_year=base.hrea_year,
                as_of_year=as_of,
                line_dates=dates,
            )
        )
        return {
            **{i.key: i.value for i in s.indicators},
            **{f.key: f for f in s.flags},
            "targets": s.grid_targets,
        }

    cands = mapped_candidates(grid.payload, data.aoi, 6)
    assert [c["id"] for c in cands] == ["osm:sub", "osm:old-mv"]
    assert [c["kind"] for c in cands] == ["substation", "line"]
    assert np.flatnonzero(hv_mask(grid.payload)).tolist() == [0, 2]  # 400 kV and 66 kV
    today = sheet(2026, None)
    head = today["grid.mapped.edge_km"]
    assert head.value == pytest.approx(40.0, abs=0.5)  # type: ignore[attr-defined]
    assert "substation 'Sub'" in head.note  # type: ignore[attr-defined]
    hv = today["grid.hv_corridor.edge_km"]
    assert hv.value == pytest.approx(30.0, abs=0.5)  # type: ignore[attr-defined]
    assert HV_CORRIDOR in hv.note and "New line" in hv.note  # type: ignore[attr-defined]
    assert today["grid.mapped_asof.edge_km"].value == head.value  # type: ignore[attr-defined]
    # the features behind each distance, for block 9's route along the roads
    assert today["targets"] == {
        "current": ["osm:sub", "osm:old-mv"],
        "as_of": ["osm:sub", "osm:old-mv"],
        "hv_corridor": ["osm:new-hv"],
        "gridfinder": ["gridfinder:1"],
    }
    flag = today["grid_location_uncertain"]
    assert flag.state == "yes" and flag.tag == Tag.PROXY  # type: ignore[attr-defined]
    assert "connection point" in flag.evidence[0]  # type: ignore[attr-defined]
    dates = {
        "osm:sub": "2025-02-01T00:00:00Z",
        "osm:66kv": "2024-01-10T00:00:00Z",
        "osm:old-mv": "2019-08-05T11:21:53Z",
        "osm:new-hv": "2024-05-26T09:47:37Z",
    }
    back = sheet(2023, dates)
    assert back["targets"]["as_of"] == ["osm:old-mv"]  # type: ignore[index]
    asof = back["grid.mapped_asof.edge_km"]
    assert asof.value == pytest.approx(50.0, abs=0.5)  # type: ignore[attr-defined]
    assert "created 2019-08-05" in asof.note and "mapped later" in asof.note  # type: ignore[attr-defined]
    corridor = back["grid.hv_corridor.edge_km"].note  # type: ignore[attr-defined]
    assert "created 2024-05-26" in corridor and "not in the back-cast's grid" in corridor
    # without the dates the as-of distance says why it is missing
    assert back["grid.mapped_asof.edge_km"].status == Status.COMPUTED  # type: ignore[attr-defined]
    missing = sheet(2023, None)["grid.mapped_asof.edge_km"]
    assert missing.status != Status.COMPUTED and "dates were not read" in missing.note  # type: ignore[attr-defined]
    # no HV line nearer than the connection point: the corridor is not reported
    far = dataclasses.replace(
        grid,
        payload=FeatureSet(
            geometry=np.array([line(60), line(50)], dtype=object),
            columns={k: v[[0, 3]] for k, v in grid.payload.columns.items()},
        ),
    )
    grid = far
    assert sheet(2026, None)["grid.hv_corridor.edge_km"].status != Status.COMPUTED  # type: ignore[attr-defined]


def _rule(data: SiteData, **edits: object) -> tuple[object, dict[str, object]]:
    twin = run_twin(data, None, {f"block2.{k}": v for k, v in edits.items()})
    return twin, twin.household_rule


def test_the_household_rule_is_the_users_choice(data: SiteData) -> None:
    """Homesteads by default; each residential building a household as before them; or each building
    of at least a set area one household. The synthetic site has no homestead table, so the default
    falls back to the rule before them."""
    base, r0 = _rule(data)
    assert r0["chosen"] == "homesteads" and r0["used"] == "buildings" and r0["fallback"]
    assert str(r0["warning"]).startswith("No homestead table reaches this site")
    old, r2 = _rule(data, household_rule="buildings")
    assert r2["chosen"] == r2["used"] == "buildings" and not r2["fallback"]
    assert old.summary.households.value == base.summary.households.value  # type: ignore[attr-defined]
    assert old.summary.households.tag.value == "user"  # type: ignore[attr-defined]
    # the national check from the package's table: Mozambique's households under the rule
    assert r2["national"] and r2["national"]["ratio"] > 1.5  # type: ignore[index]
    assert "times as many" in str(r2["warning"])
    assert str(old.summary.households.note).startswith("Households by residential footprint")  # type: ignore[attr-defined]
    # the fallback says what the rule counts, never that each building is a household
    assert "none in other buildings" in str(r0["note"])
    assert "each building is a household" not in str(r0["note"]).lower()

    t15, r15 = _rule(data, household_rule="buildings_min_area")
    t30, r30 = _rule(data, household_rule="buildings_min_area", household_min_area_m2=30)
    t5, _ = _rule(data, household_rule="buildings_min_area", household_min_area_m2=5)
    tab = t15.table  # type: ignore[attr-defined]
    hh = tab.column("households")
    res = tab.column("class") == "residential"
    area = tab.column("area_m2")
    assert set(np.unique(hh[res]).tolist()) <= {0, 1}
    assert (hh[res & (area >= 15)] == 1).all() and (hh[area < 15] == 0).all()
    assert tab.column("households_fixed")[hh > 0].all()
    assert r15["min_area_m2"] == 15.0 and r15["counted"] == int(hh.sum())
    assert "(under 15 m2)" in str(r15["warning"])
    n5, n15, n30 = (int(t.summary.households.value) for t in (t5, t15, t30))  # type: ignore[attr-defined]
    assert n5 > n15 > n30
    # under 15 m2 the untagged small buildings count too, as houses now
    small = t5.table  # type: ignore[attr-defined]
    got = (small.column("area_m2") < 15) & (small.column("households") == 1)
    assert got.any() and (small.column("class")[got] == "residential").all()
    assert r30["national"]["households"] < r15["national"]["households"]  # type: ignore[index]
    # no homesteads layer or meters under a building rule
    assert not t15.layers["homesteads"]["features"]  # type: ignore[attr-defined]
    assert "household_rule" in t15.parameters  # type: ignore[attr-defined]


def test_an_institutional_compound_is_one_customer(data: SiteData) -> None:
    """An institution the homestead tables carve out (h2) is one customer on its seed; the buildings
    that belong to it hold no household, are no customer of their own, and the map outlines it. The
    synthetic site gets its tables here: every residential building its own homestead, and a school
    compound of four buildings."""
    import dataclasses

    from gisele.api.pipeline import official_lists
    from gisele.core.block2.twin import TwinInputs, build_twin
    from gisele.core.types import FeatureSet

    buildings, _cells, _path = data.get("attributes")
    b = buildings.payload
    n = len(b)
    klass = b.column("class").astype(str)
    res = np.flatnonzero(klass == "residential")
    seed, members = int(res[0]), [int(i) for i in res[1:4]]
    inst = [seed, *members]
    area = b.column("area_m2").astype(float)
    cols = dict(b.columns)
    cols["homestead_found"] = np.ones(n, dtype=bool)
    cols["homestead"] = np.array(
        [f"h{i}" if klass[i] == "residential" else "" for i in range(n)], dtype=object
    )
    cols["homestead_role"] = np.array(
        ["head" if klass[i] == "residential" else "other" for i in range(n)], dtype=object
    )
    cols["homestead_households"] = (klass == "residential").astype(np.int64)
    cols["homestead_dropped"] = np.zeros(n, dtype=bool)
    cols["homestead_buildings"] = (klass == "residential").astype(np.int64)
    cols["homestead_area_m2"] = np.where(klass == "residential", area, 0.0)
    cols["homestead_d_m"] = np.full(n, 10.0)
    cols["settlement"] = np.zeros(n, dtype=np.int64)
    for c in ("homestead", "homestead_role"):
        cols[c][inst] = "" if c == "homestead" else "other"
    cols["homestead_households"][inst] = 0
    cols["institution"] = np.full(n, "", dtype=object)
    cols["institution"][inst] = f"i{b.column('id')[seed]}"
    cols["institution_kind"] = np.where(cols["institution"] != "", "school", "").astype(object)
    cols["institution_role"] = np.full(n, "", dtype=object)
    cols["institution_role"][seed], cols["institution_role"][members] = "seed", "member"
    cols["institution_buildings"] = np.where(cols["institution"] != "", 4, 0).astype(np.int64)
    cols["institution_area_m2"] = np.where(cols["institution"] != "", area[inst].sum(), 0.0)
    patched = dataclasses.replace(buildings, payload=FeatureSet(geometry=b.geometry, columns=cols))
    row, _ = data.get("country")
    twin = build_twin(
        TwinInputs(
            aoi=data.aoi,
            card=data.card,
            buildings=patched,
            roads=data.get("roads"),
            infrastructure=data.get("infrastructure"),
            places=data.get("places"),
            water=data.get("water"),
            grid=data.get("grid"),
            persons_per_household=float(row["persons_per_household"]),
            official=official_lists(data),
        )
    )
    t = twin.table
    k = t.column("class")
    hh = t.column("households")
    assert k[seed] == "public" and t.column("subtype")[seed] == "school" and hh[seed] == 0
    assert (k[members] == "ancillary").all() and (
        t.column("subtype")[members] == "institution"
    ).all()
    assert (hh[inst] == 0).all()
    assert t.column("institution_buildings")[seed] == 4
    # every other residential building keeps its household
    others = np.setdiff1d(res, inst)
    assert (hh[others] == 1).all()
    layer = twin.layers["institutions"]["features"]  # type: ignore[index]
    assert len(layer) == 1 and layer[0]["properties"]["buildings"] == 4
    assert "1 institutional compounds (school) carved out first: 4 buildings" in str(
        twin.summary.households.note
    )
