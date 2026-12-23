"""Complete inventory, energy ownership, provenance and unchanged defaults."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import shapely

from gisele.core.block3 import facilities as fac
from gisele.core.block3 import model, profiles
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.block4.productive import run_productive
from gisele.core.canonical import canonical_json
from gisele.core.pins import Pin, units
from gisele.core.types import FeatureSet, Tag
from tests.core.test_block3 import OFFER, _archetypes, _village
from tests.core.test_block4 import _inputs, _twin
from tests.fixtures.same import assert_same

ON = {fac.SWITCH: True}
LEVEL_PEAK_OFF = {"block3.household_peak_by_level": False, "block3.growth_calibrated": False}


def inputs(kinds: list[str], **kwargs: object) -> DemandInputs:
    b = _village(n=max(12, len(kinds)), public=0)
    b.columns["class"][: len(kinds)] = "public"
    b.columns["subtype"][: len(kinds)] = kinds
    b.columns["households"][: len(kinds)] = 0
    b.columns["size_class"][:] = "small"
    return DemandInputs(
        site_id="s", aoi_hash="h", buildings=b, offer=OFFER, draws=10, curves=False, **kwargs
    )  # type: ignore[arg-type]


def test_the_default_matches_the_stored_output_whole() -> None:
    inp = DemandInputs(
        site_id="s",
        aoi_hash="h",
        buildings=_village(n=12),
        offer=OFFER,
        draws=10,
        curves=False,
        archetypes=_archetypes(),
        assumptions=LEVEL_PEAK_OFF,
    )
    before = json.loads(
        (Path(__file__).parents[1] / "fixtures/public_facilities_off.json").read_text()
    )
    assert model.PARAMS[fac.KEY].value is False
    off = replace(inp, assumptions={**LEVEL_PEAK_OFF, fac.SWITCH: False})
    for one in (inp, off):
        assert_same(json.loads(canonical_json(run_demand(one))), before)


def test_every_public_type_has_a_positive_sourced_hourly_load() -> None:
    kinds = [*fac.LABELS, "community_centre"]
    r = run_demand(inputs(kinds, assumptions=ON, archetypes=_archetypes()))
    b = r.bundles["central"]
    assert b.public_facilities == len(kinds)
    assert {x.kind for x in b.facility_loads} == set(kinds)
    for row in b.facility_loads:
        assert row.kwh_day > 0
        assert len(row.daily_kw) == 24
        assert all(x >= 0 and np.isfinite(x) for x in row.daily_kw)
        assert sum(row.daily_kw) == pytest.approx(row.kwh_day, abs=24 * 0.00005)
        assert row.tag.value == ("proxy" if row.energy_source else "default")
        assert row.profile_url.startswith("https://") and row.profile_source
        assert row.energy_basis and row.note and row.label
    total = sum(row.kwh_day for row in b.facility_loads)
    assert b.public_kwh_day.value == pytest.approx(total, abs=0.0005)
    assert r.series["central"]["public"].sum() == pytest.approx(total * 365)
    assert sum(
        sum(v) for k, v in b.daily_by_class_kw["year1"].items() if k.startswith("public")
    ) == pytest.approx(total, abs=0.001)
    assert len(fac.layer(b.facility_loads)["features"]) == len(kinds)


@pytest.mark.parametrize("cls", list(profiles.HEALTH_CLASS_FACTOR))
def test_every_listed_health_class_retains_its_energy_and_timing(cls: str) -> None:
    inp = inputs(["health"], assumptions=ON, archetypes=_archetypes())
    n = len(inp.buildings)
    inp.buildings.columns.update(
        {
            "class_source": np.array(["official-health-list"] + [None] * (n - 1), dtype=object),
            "facility_class": np.array([cls] + [None] * (n - 1), dtype=object),
            "facility_name": np.array(["Test health facility"] + [None] * (n - 1), dtype=object),
            "lon": np.arange(n, dtype=float),
            "lat": np.zeros(n),
        }
    )
    off = run_demand(replace(inp, assumptions={})).bundles["central"]
    on = run_demand(inp).bundles["central"]
    assert on.public_kwh_day.value == off.public_kwh_day.value
    assert on.daily_profile_kw == off.daily_profile_kw
    row = on.facility_loads[0]
    assert row.facility_class == cls and row.label == "Test health facility"
    assert row.profile.startswith("HF_")
    assert bool(row.energy_source) == (cls in profiles.HEALTH_KWH_DAY_02)


def test_missing_library_uses_explicit_screening_schedule() -> None:
    b = run_demand(inputs(["health", "school", "admin"], assumptions=ON)).bundles["central"]
    for row in b.facility_loads:
        assert row.profile.startswith("REopt:")
        assert "Screening proxy" in row.note
    assert all(x > 0 for x in b.facility_loads[0].daily_kw)
    assert np.flatnonzero(b.facility_loads[1].daily_kw).tolist() == list(range(9, 17))


def feature(id: str, category: str, x: float, name: str | None = None, inside: bool = True) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [x, 0]},
        "properties": {"id": id, "category": category, "name": name, "within_site": inside},
    }


def test_points_are_clipped_typed_and_deduplicated_without_losing_neighbours() -> None:
    b = inputs(["school"]).buildings
    features = [
        feature("b0000", "school", 0),
        feature("a", "clinic", 20, "Clinic A"),
        feature("b", "clinic", 20.0001, "Clinic B"),
        feature("duplicate-a", "clinic", 20.0001, "Clinic A"),
        feature("pump", "water", 21),
        feature("outside", "school", 22, inside=False),
        feature("shop", "supermarket", 23),
    ]
    points = fac.unplaced(b, features)
    assert [p.id for p in points] == ["facility:a", "facility:b", "facility:pump"]
    out = run_demand(inputs(["school"], assumptions=ON, facility_points=points))
    bundle = out.bundles["central"]
    assert bundle.public_facilities == 4
    assert len(bundle.pinned_facilities) == 3
    assert [p.tag for p in bundle.pinned_facilities] == [
        r.tag for r in bundle.facility_loads if r.building_id is None
    ]


def test_point_inside_public_compound_is_not_counted_again() -> None:
    b = inputs(["school"]).buildings
    b.geometry[0] = shapely.box(-0.001, -0.001, 0.001, 0.001)
    assert fac.unplaced(b, [feature("poi", "school", 0.0001)]) == ()


def test_market_has_one_load_owner(monkeypatch) -> None:
    from gisele.core.block4 import productive

    monkeypatch.setattr(productive, "CODE_VERSION", "block4/future-cache-version")
    b = _twin(n_res=5, shops=1, untyped=0, mill=False)
    b.columns["class"][-1], b.columns["subtype"][-1] = "public", "market"
    bid = str(b.column("id")[-1])
    inp = _inputs(buildings=b)
    off = run_productive(inp)
    on = run_productive(replace(inp, public_building_ids=frozenset({bid})))
    assert off.code_version == productive.OUTPUT_VERSION
    assert on.code_version == productive.FACILITIES_OUTPUT_VERSION
    assert any(ld.building_id == bid for ld in off.loads)
    assert not any(ld.building_id == bid for ld in on.loads)


def test_user_public_pin_keeps_its_routed_identity_and_override() -> None:
    pins = (
        Pin(kind="milling", source="user"),
        Pin(kind="market", source="survey", kwh_day=12, lon=30, lat=0),
    )
    b = run_demand(inputs([], assumptions=ON, pins=pins)).bundles["central"]
    row = b.facility_loads[0]
    assert row.id == units(pins)[1][0]
    assert row.kwh_day == 12 and row.tag.value == "user"
    assert "survey" in row.energy_basis


def test_pin_without_its_own_energy_tags_the_place_user_and_the_energy_default() -> None:
    """Its place is the user's (U); its energy is not, so it keeps the estimate's D tag and
    basis."""
    pins = (Pin(kind="school", source="survey", lon=30, lat=0),)
    b = run_demand(inputs([], assumptions=ON, pins=pins)).bundles["central"]
    row = b.facility_loads[0]
    assert row.kwh_day == 4.0
    assert (row.place_tag, row.tag) == (Tag.USER, Tag.DEFAULT)
    assert row.energy_basis.startswith("Not yet sourced") and row.energy_source is None
    assert row.model_dump(mode="json")["place_tag"] == "user"
    own = Pin(kind="school", source="survey", lon=30, lat=0, kwh_day=6)
    row = run_demand(inputs([], assumptions=ON, pins=(own,))).bundles["central"].facility_loads[0]
    assert (row.place_tag, row.tag, row.kwh_day) == (Tag.USER, Tag.USER, 6.0)
    # a facility the user did not place carries no place tag in the stored record
    r = run_demand(inputs(["school"], assumptions=ON)).bundles["central"].facility_loads[0]
    assert r.place_tag is None and "place_tag" not in r.model_dump()


def test_existing_productive_pump_owns_its_water_point() -> None:
    pin = Pin(kind="water_pumping", source="user", lon=30, lat=0, kw=1)
    assert not fac.public_pin(pin)
    assert fac.unplaced(FeatureSet.empty(), [feature("water", "water", 30)], [pin]) == ()


def test_pin_on_building_replaces_load_and_inherits_its_map_position() -> None:
    pin = Pin(kind="school", source="survey", building_id="b0000", kwh_day=20)
    b = run_demand(inputs(["school"], assumptions=ON, pins=(pin,))).bundles["central"]
    assert b.public_facilities == 1 and b.public_kwh_day.value == 20
    assert b.facility_loads[0].lon is not None
    assert len(fac.layer(b.facility_loads)["features"]) == 1


@pytest.mark.parametrize(
    "category",
    [
        "supermarket",
        "water_park",
        "waterfall",
        "hotel",
        "food_court",
        "tennis_court",
        "animal_hospital",
        "health_food_store",
        "driving_school",
        "petrol_pump",
        "water_store",
        # Overture v1.18: [business_to_business, business_manufacturing_and_supply, ...]
        "drinking_water_dispenser",
    ],
)
def test_nonpublic_places_do_not_become_public_demand(category: str) -> None:
    assert fac.kind_of(category) is None


def test_inventory_covers_every_public_type_admitted_by_the_twin() -> None:
    from gisele.core.block2.attributes import CLASS_MAP, PLACE_RULES, SUBTYPE_MAP

    categories = {**SUBTYPE_MAP, **CLASS_MAP}
    categories.update({word: pair for words, pair in PLACE_RULES for word in words})
    for category, (klass, kind) in categories.items():
        if klass == "public":
            assert fac.kind_of(category) == kind, category


@pytest.mark.parametrize(
    ("category", "kind"),
    [
        ("public_school", "school"),
        ("community_health_center", "health"),
        ("police_department", "admin"),
        ("buddhist_temple", "religious"),
        ("public_market", "market"),
    ],
)
def test_explicit_overture_categories(category: str, kind: str) -> None:
    assert fac.kind_of(category) == kind


@pytest.mark.parametrize(
    ("category", "kind"),
    [
        # Overture infrastructure classes block 2 stores in its water layer
        ("drinking_water", "water"),
        ("water_well", "water"),
        # Overture v1.18 place values
        ("medical_center", "health"),
        ("religious_organization", "religious"),
        ("fire_department", "admin"),
        # basic-level values block 2 stores as a place's category (`basic_category`),
        # health_post as in tests/fixtures/synthetic.py
        ("health_post", "health"),
        ("place_of_worship", "religious"),
        ("police_station", "admin"),
        ("government_office", "admin"),
    ],
)
def test_common_facility_values_are_admitted_as_block2_stores_them(
    category: str, kind: str
) -> None:
    assert fac.kind_of(category) == kind
    (point,) = fac.unplaced(FeatureSet.empty(), [feature("x", category, 30)])
    assert point.kind == kind and point.id == "facility:x"


def test_water_point_in_commercial_customer_does_not_add_another_pump() -> None:
    b = _twin(n_res=0, shops=1, untyped=0, mill=False)
    b.geometry[0] = shapely.box(-0.001, -0.001, 0.001, 0.001)
    assert run_productive(_inputs(buildings=b)).loads
    assert fac.unplaced(b, [feature("water", "water", 0)]) == ()


@pytest.mark.parametrize("member", [False, True])
def test_school_near_unnamed_footprint_or_institution_member_is_one_customer(member: bool) -> None:
    b = inputs(["school"]).buildings
    b.geometry[0] = shapely.box(-0.0001, -0.0001, 0.0001, 0.0001)
    if member:
        b.columns["class"][0], b.columns["subtype"][0] = "ancillary", "institution"
        b.columns["institution_role"] = np.array(["member"] + [""] * (len(b) - 1))
        b.columns["institution_kind"] = np.array(["school"] + [""] * (len(b) - 1))
    assert fac.unplaced(b, [feature("school", "school", 0.00019)]) == ()
    assert len(fac.unplaced(b, [feature("clinic", "clinic", 0.00019)])) == 1


def test_unnamed_point_beside_named_footprint_joins_it() -> None:
    """Beyond 25 m, or named otherwise, it stays separate."""
    b = inputs(["school"]).buildings
    b.geometry[0] = shapely.box(-0.0001, -0.0001, 0.0001, 0.0001)
    b.columns["facility_name"] = np.array(["Escola A"] + [""] * (len(b) - 1))
    metres = 1 / 111320
    assert fac.unplaced(b, [feature("s", "school", 0.0001 + 10 * metres)]) == ()
    assert len(fac.unplaced(b, [feature("s", "school", 0.0001 + 30 * metres)])) == 1
    assert len(fac.unplaced(b, [feature("s", "school", 0.0001 + 10 * metres, "Escola B")])) == 1
    assert len(fac.unplaced(b, [feature("c", "clinic", 0.0001 + 10 * metres)])) == 1


def test_nearby_differently_named_clinic_is_retained() -> None:
    b = inputs(["health"]).buildings
    b.geometry[0] = shapely.box(-0.0001, -0.0001, 0.0001, 0.0001)
    b.columns["facility_name"] = np.array(["Clinic A"] + [""] * (len(b) - 1))
    assert fac.unplaced(b, [feature("a", "clinic", 0.00019, "Clinic A")]) == ()
    assert len(fac.unplaced(b, [feature("b", "clinic", 0.00019, "Clinic B")])) == 1


def test_display_rounding_and_thin_layer_leave_supply_energy_unrounded() -> None:
    r = run_demand(inputs(["water"], assumptions=ON))
    row = r.bundles["central"].facility_loads[0]
    assert all(x == round(x, 4) for x in row.daily_kw)
    assert r.series["central"]["public"].sum() == pytest.approx(1.021875 * 365, abs=1e-9)
    assert fac.layer([row])["features"][0]["properties"] == {
        "id": row.id,
        "kind": row.kind,
        "label": row.label,
    }


@pytest.mark.parametrize("variant", ["ordinary", "everyone", "lifeline", "share", "later"])
def test_fixed_public_output_formats_preserve_existing_variants(monkeypatch, variant: str) -> None:
    from tests.core.test_block3_lifeline import LOW

    extra = {
        "everyone": {"block3.everyone_connects_from_year": 1},
        # a chosen share, or everyone from a later year, beside the switch
        "share": {f"block3.{model.CONNECTION_SHARE_KEY}": 0.6},
        "later": {"block3.everyone_connects_from_year": 3},
    }
    inp = inputs(["school"], assumptions={**ON, **extra.get(variant, {})})
    if variant == "lifeline":
        inp = replace(inp, offer=LOW)
    monkeypatch.setattr(model, "CODE_VERSION", "block3/future-cache-version")
    expected = {
        "ordinary": model.FACILITIES_OUTPUT_VERSION,
        "everyone": model.FACILITIES_EVERYONE_OUTPUT_VERSION,
        "lifeline": model.FACILITIES_LIFELINE_OUTPUT_VERSION,
        "share": model.FACILITIES_OVERRIDE_OUTPUT_VERSION,
        "later": model.FACILITIES_OVERRIDE_OUTPUT_VERSION,
    }
    assert run_demand(inp).code_version == expected[variant]


def test_facilities_with_household_edits_print_their_own_format(monkeypatch) -> None:
    """Household energy read from a CSV prints block3/50; with the facility records beside
    it the stored output holds both, so it prints its own version, 61. The format follows the edit
    as given, whether or not it matches a household here."""
    from gisele.core.block3 import household_edits as edits

    monkeypatch.setattr(model, "CODE_VERSION", "block3/future-cache-version")
    edit = {edits.KEY: {"value": {"hh_0000000000000000": 37.25}}}
    assert edits.read({**ON, **edit})
    both = run_demand(inputs(["school"], assumptions={**ON, **edit}))
    assert both.code_version == model.FACILITIES_HOUSEHOLD_EDIT_OUTPUT_VERSION == "block3/61"
    alone = run_demand(inputs(["school"], assumptions=dict(edit)))
    assert alone.code_version == model.HOUSEHOLD_EDIT_OUTPUT_VERSION == "block3/50"
    assert model.FACILITIES_OUTPUT_VERSION == "block3/60"
