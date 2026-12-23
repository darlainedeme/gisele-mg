"""Known answers on synthetic fixtures (C, test only), never real households or country values."""

from __future__ import annotations

import math
import re
from fractions import Fraction

import pytest

from gisele.core.block3 import library as lib
from gisele.core.household_size import (
    ALL,
    COUNTRY,
    DISTRICT,
    PROVINCE,
    RURAL,
    Cell,
    Census,
    from_census,
)


def _key(**kw: str) -> lib.SourceKey:
    base = {
        "country": "XXX",
        "source_id": "synthetic",
        "edition": "1",
        "period": "2020",
        "geography": "district",
        "residence": "rural",
        "universe": "private households",
        "facet": "tv",
        "measure": "owns",
    }
    return lib.SourceKey(**{**base, **kw})


FIXTURE = {"tag": "C", "basis": "synthetic test fixture, not a source value"}


def _ctx(source: lib.Share | None = None) -> dict:
    """The internal record's mandatory context, synthetic (C)."""
    c = _census(Cell(DISTRICT, "Alpha", "Alpha", "P1", ALL, 10.0, 40.0))
    return {
        "source": source or lib.combine([_item("a", 1.0, 4.0)]),
        "stock": lib.target(20.0),
        "stock_provenance": {"producer": "synthetic", "tag": "C"},
        "size_record": from_census(c, "Alpha", None, ALL),
    }


def _item(part: str, num: float | None, den: float | None, **kw: object) -> lib.AggregateItem:
    args = {**FIXTURE, **kw}
    return lib.AggregateItem(key=_key(), partition=part, numerator=num, denominator=den, **args)  # type: ignore[arg-type]


SRC = lib.AggregateItem(
    key=_key(), partition="src", numerator=None, denominator=None, tag="C", basis="synthetic"
)


# ------------------------------------------------------------------ weighted aggregate


def test_weighted_shares_combine_by_their_masses() -> None:
    """Denominators 1 and 3 with owner shares 1 and 0 combine to 1/4, not 1/2."""
    s = lib.combine([_item("a", 1.0, 1.0), _item("b", 0.0, 3.0)])
    assert s.status == lib.OK and s.value == pytest.approx(0.25)
    # every mass times 10: the same share
    s10 = lib.combine([_item("a", 10.0, 10.0), _item("b", 0.0, 30.0)])
    assert s10.value == pytest.approx(0.25)
    # a published 2/8 with support 100 stays 1/4: support is not a second weight
    s = lib.share(_item("a", 2.0, 8.0, support=100))
    assert s.value == pytest.approx(0.25) and s.support == 100


def test_overlapping_partitions_and_mixed_universes_are_refused() -> None:
    with pytest.raises(lib.InvalidInput, match="partition"):
        lib.combine([_item("a", 1.0, 2.0), _item("a", 1.0, 2.0)])
    other = lib.AggregateItem(
        key=_key(universe="all dwellings"), partition="b", numerator=1.0, denominator=2.0
    )
    with pytest.raises(lib.InvalidInput, match="compatible"):
        lib.combine([_item("a", 1.0, 2.0), other])


# ------------------------------------------------------------------ missing states


def test_a_valid_zero_is_zero_and_a_missing_denominator_is_unavailable() -> None:
    assert lib.share(_item("a", 0.0, 4.0)).value == 0.0
    zero = lib.share(_item("a", 0.0, 0.0))
    assert zero.status == lib.UNAVAILABLE and zero.value is None
    sup = lib.share(_item("a", None, 4.0, suppressed=True))
    assert sup.status == lib.UNAVAILABLE and sup.reason == "suppressed"
    rights = lib.share(_item("a", 1.0, 4.0, tag="P", rights="unknown", url="u", checked="d"))
    assert rights.status == lib.INELIGIBLE and rights.value is None


def test_missing_masses_are_unavailable_and_carried_through_combine() -> None:
    s = lib.share(_item("a", None, 4.0))
    assert s.status == lib.UNAVAILABLE and s.reason == "missing numerator"
    s = lib.share(_item("a", 1.0, None))
    assert s.status == lib.UNAVAILABLE and s.reason == "missing denominator"
    # a present invalid mass is refused even when the other is missing
    with pytest.raises(lib.InvalidInput):
        lib.share(_item("a", None, -4.0))
    with pytest.raises(lib.InvalidInput):
        lib.share(_item("a", math.nan, None))
    c = lib.combine([_item("a", 1.0, 1.0), _item("b", None, 3.0)])
    assert c.status == lib.UNAVAILABLE and c.value is None
    assert [x.partition for x in c.lineage] == ["a", "b"]


def test_evidence_is_admitted_never_by_omission() -> None:
    """Rights are never granted by omission: a bare item is ineligible; a P item needs open
    rights, a URL and a check date; a D or C scenario needs its basis."""
    bare = lib.AggregateItem(key=_key(), partition="a", numerator=1.0, denominator=4.0)
    assert lib.share(bare).status == lib.INELIGIBLE
    p = {"tag": "P", "rights": "open", "url": "https://example.org/table", "checked": "2026-11-01"}
    assert lib.share(_item("a", 1.0, 4.0, **p)).status == lib.OK
    assert lib.share(_item("a", 1.0, 4.0, **{**p, "url": ""})).status == lib.INELIGIBLE
    assert lib.share(_item("a", 1.0, 4.0, basis="")).status == lib.INELIGIBLE
    d = lib.share(_item("a", 1.0, 4.0, tag="D", basis="placeholder until the data session"))
    assert d.status == lib.OK and d.tag == "D"


def test_lineage_and_the_weakest_tag_travel_with_the_result() -> None:
    p = {"tag": "P", "rights": "open", "url": "https://example.org/t", "checked": "2026-11-01"}
    c = lib.combine([_item("a", 1.0, 1.0, **p), _item("b", 0.0, 3.0, tag="D", basis="x")])
    assert c.value == pytest.approx(0.25) and c.tag == "D"
    assert [(x.partition, x.tag) for x in c.lineage] == [("a", "P"), ("b", "D")]
    assert c.lineage[0].url == "https://example.org/t" and c.lineage[0].unit
    r = lib.responses({"yes": 2.0, "no": 4.0, "unknown": 2.0}, _item("a", None, None))
    assert r.lineage[0].tag == "C"
    bare = lib.AggregateItem(key=_key(), partition="a", numerator=None, denominator=None)
    assert lib.responses({"yes": 1.0}, bare).status == lib.INELIGIBLE
    rec = lib.internal_record({"a": 1.0}, households=1.0, h_used=4.0, **_ctx(c))
    assert rec["tag"] == "D" and len(rec["lineage"]) == 2


def test_unknown_responses_stay_apart_from_yes_and_no() -> None:
    """Yes 2, no 4, unknown 2: 2/8 with 2/8 unknown; complete-case 2/6 is its own label."""
    r = lib.responses({"yes": 2.0, "no": 4.0, "unknown": 2.0}, SRC)
    assert r.yes == pytest.approx(2 / 8) and r.unknown == pytest.approx(2 / 8)
    assert r.complete_case == pytest.approx(2 / 6)
    assert r.denominator == "yes, no and unknown responses"
    r = lib.responses({"yes": 1.0, "no": 1.0, "not_collected": 5.0, "outside_universe": 3.0}, SRC)
    assert r.yes == pytest.approx(0.5)
    assert r.other == {"not_collected": 5.0, "outside_universe": 3.0}
    assert lib.responses({"not_collected": 3.0}, SRC).status == lib.UNAVAILABLE


@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf])
def test_invalid_masses_are_refused_never_clipped(bad: float) -> None:
    with pytest.raises(lib.InvalidInput):
        lib.share(_item("a", bad, 4.0))
    with pytest.raises(lib.InvalidInput):
        lib.responses({"yes": bad, "no": 1.0}, SRC)
    with pytest.raises(lib.InvalidInput):
        lib.share(_item("a", 5.0, 4.0))  # a numerator above its denominator
    with pytest.raises(lib.InvalidInput):
        lib.responses({"maybe": 1.0}, SRC)  # not one of the six states


# ------------------------------------------------------------------ unknown joint


def test_an_unknown_joint_is_a_bound_and_independence_a_labelled_d() -> None:
    assert lib.joint_bound(0.5, 0.5) == (0.0, 0.5)
    assert lib.joint_bound(0.7, 0.6) == pytest.approx((0.3, 0.6))
    ind = lib.independence(0.5, 0.5)
    assert ind.value == pytest.approx(0.25) and ind.tag == "D"
    assert "not an observed joint" in ind.basis
    # half both and half neither, or half A only and half B only: same marginals
    both = {("a", "b"): 0.5, ("-", "-"): 0.5}
    apart = {("a", "-"): 0.5, ("-", "b"): 0.5}
    assert lib.marginals(both) == lib.marginals(apart) == (0.5, 0.5)
    lo, hi = lib.joint_bound(0.5, 0.5)
    assert lo <= both[("a", "b")] <= hi and lo <= 0.0 <= hi


# ------------------------------------------------------------------ counts and persons


def test_count_and_person_conservation() -> None:
    """H 20, h 3, shares 0.4/0.6 give 8/12 and 60 persons."""
    t = lib.type_masses(20.0, {"small": 0.4, "large": 0.6})
    assert t == pytest.approx({"small": 8.0, "large": 12.0})
    assert lib.persons(sum(t.values()), 3.0) == pytest.approx(60.0)
    # known shares 0.4/0.4 leave an unknown 4, not 10/10
    t = lib.type_masses(20.0, {"small": 0.4, "large": 0.4})
    assert t == pytest.approx({"small": 8.0, "large": 8.0, lib.UNKNOWN: 4.0})


def test_cells_types_and_persons() -> None:
    """Cell masses 6 and 4, site mean 4: households 10, persons 40; shares 0.6/0.4 give type
    masses 6/4 and persons 24/16. Fractional masses 0.5 and 1.5 give 2, unrounded."""
    h = lib.site_households([6.0, 4.0])
    assert h == 10.0 and lib.persons(h, 4.0) == 40.0
    t = lib.type_masses(h, {"a": 0.6, "b": 0.4})
    assert {k: lib.persons(v, 4.0) for k, v in t.items()} == pytest.approx({"a": 24.0, "b": 16.0})
    assert lib.site_households([0.5, 1.5]) == 2.0
    # a type label's own size is a diagnostic, never the run's size
    d = lib.size_diagnostic({"a": 0.6, "b": 0.4}, {"a": 3.0, "b": 6.0}, h_used=4.0)
    assert d["implied"] == pytest.approx(4.2) and d["used"] == 4.0
    assert lib.persons(h, d["used"]) == 40.0


def test_stock_target_and_exclusions_are_kept_apart() -> None:
    """Stock 12, accepted exclusions 2: target 10; types sum to 10, the 2 recorded."""
    acc = lib.target(12.0, {"grid connected": 2.0})
    assert acc.target == 10.0 and acc.stock == 12.0 and acc.excluded == {"grid connected": 2.0}
    assert sum(lib.type_masses(acc.target, {"a": 0.5, "b": 0.5}).values()) == 10.0
    with pytest.raises(lib.InvalidInput):
        lib.target(2.0, {"x": 3.0})


def test_zero_target_missing_size_and_bad_shares() -> None:
    assert lib.type_masses(0.0, {"a": 0.6, "b": 0.4}) == {"a": 0.0, "b": 0.0}
    assert lib.persons(0.0, None) == 0.0
    assert lib.persons(10.0, None) is None  # unavailable, never zero
    assert lib.type_masses(10.0, None) is None  # no distribution: unavailable
    with pytest.raises(lib.InvalidInput):
        lib.type_masses(10.0, {"a": 0.7, "b": 0.4})  # above one
    with pytest.raises(lib.InvalidInput):
        lib.type_masses(10.0, {"a": -0.1})
    with pytest.raises(lib.InvalidInput):
        lib.site_households([1.0, math.nan])


# ------------------------------------------------------------------


def test_a_parent_ratio_pools_counts_not_means() -> None:
    """Compatible persons/households 8/2 and 6/1 give 14/3, not the mean of means, 5."""
    r = lib.parent_ratio([(8, 2), (6, 1)])
    assert r == Fraction(14, 3) and r != Fraction(5)
    with pytest.raises(lib.InvalidInput):
        lib.parent_ratio([(0, 0)])


def _census(*cells: Cell) -> Census:
    return Census(iso3="XXX", label="synthetic census", year=2017, cells=cells, citation="C")


def test_the_resolver_the_library_reads_is_04s_order() -> None:
    """District rural absent, district/all 4, province rural 5: district/all 4, flagged. A
    zero/zero district is skipped, never a size of zero. The library reads the record."""
    c = _census(
        Cell(DISTRICT, "Alpha", "Alpha", "P1", ALL, 10.0, 40.0),
        Cell(PROVINCE, "P1", "Province 1", "P1", RURAL, 10.0, 50.0),
        Cell(COUNTRY, "XXX", "Country", "", ALL, 100.0, 450.0),
    )
    rec = from_census(c, "Alpha", None, RURAL)
    assert rec is not None and rec.value == 4.0 and rec.level == DISTRICT
    assert rec.residence_basis == ALL and "residence_basis all" in rec.note
    z = _census(
        Cell(DISTRICT, "Beta", "Beta", "P1", RURAL, 0.0, 0.0),
        Cell(PROVINCE, "P1", "Province 1", "P1", RURAL, 10.0, 50.0),
    )
    rec = from_census(z, "Beta", None, RURAL)
    assert rec is not None and rec.value == 5.0 and rec.level == PROVINCE
    assert lib.size_of(rec) == 5.0
    assert lib.size_of(None) is None


# ------------------------------------------------------------------ off and release


def test_only_the_switch_reaches_the_library() -> None:
    """The library's modules are reached by the run only through its switch's source,
    `block3.library_source`, which the runner passes to block 3 with the switch on and the
    Assumptions drawer lists; no other file imports any library module."""
    import pathlib

    library = ("library.py", "bridge.py", "library_profiles.py", "library_release.py")
    import gisele.api

    # the core package and the api package are two trees: scan both
    roots = (pathlib.Path(lib.__file__).parents[2], pathlib.Path(gisele.api.__file__).parent)
    users = {}
    for p in (f for root in roots for f in root.rglob("*.py")):
        if p.name in library or p.name == "library_source.py":
            continue
        text = p.read_text(encoding="utf-8")
        hits = set(
            re.findall(
                r"block3\.(library_source|library_release|library_profiles|library|bridge)\b", text
            )
        )
        if hits:
            users[p.name] = hits
    assert users == {"runner.py": {"library_source"}, "assumptions.py": {"library_source"}}


def test_what_the_library_holds_is_internal_and_never_served_raw() -> None:
    """Type, basket and desired masses stay in the run's internal store; nothing here makes a shared
    payload."""
    t = lib.type_masses(20.0, {"small": 0.4, "large": 0.6})
    rec = lib.internal_record(t, households=20.0, h_used=3.0, **_ctx())
    assert rec["internal"] is True and rec["shareable"] is False
    with pytest.raises(lib.NotShareable):
        lib.shared(rec)
    # a caller cannot mark its own payload shareable: nothing passes before the projection
    with pytest.raises(lib.NotShareable):
        lib.shared({"shareable": True, "type_masses": {"synthetic_type": 10.0}})
    with pytest.raises(lib.NotShareable):
        lib.shared({})


def test_an_explicit_unknown_share_and_the_unclassified_rest_add_up() -> None:
    t = lib.type_masses(10.0, {"a": 0.3, lib.UNKNOWN: 0.2})
    assert t == pytest.approx({"a": 3.0, lib.UNKNOWN: 7.0})
    assert sum(t.values()) == pytest.approx(10.0)
    # a complete vector with an explicit unknown is left as given
    t = lib.type_masses(10.0, {"a": 0.8, lib.UNKNOWN: 0.2})
    assert t == pytest.approx({"a": 8.0, lib.UNKNOWN: 2.0})


def test_the_internal_record_keeps_the_stock_and_the_size_provenance() -> None:
    c = _census(
        Cell(DISTRICT, "Alpha", "Alpha", "P1", ALL, 10.0, 40.0),
        Cell(COUNTRY, "XXX", "Country", "", ALL, 100.0, 450.0),
    )
    size = from_census(c, "Alpha", None, RURAL)
    assert size is not None
    acc = lib.target(12.0, {"grid connected": 2.0})
    prov = {"producer": "block2", "rule": "homestead rule", "tag": "P", "date": "2026-11-01"}
    t = lib.type_masses(acc.target, {"a": 0.5, "b": 0.5})
    rec = lib.internal_record(
        t,
        acc.target,
        lib.size_of(size),
        source=lib.combine([_item("a", 1.0, 4.0)]),
        stock=acc,
        stock_provenance=prov,
        size_record=size,
    )
    assert rec["stock"] == {
        "stock": 12.0,
        "excluded": {"grid connected": 2.0},
        "target": 10.0,
        "provenance": prov,
    }
    assert rec["size"]["value"] == 4.0 and rec["size"]["level"] == DISTRICT
    assert rec["size"]["residence_basis"] == ALL and rec["size"]["requested_residence"] == RURAL
    assert "residence_basis all" in rec["size"]["note"] and rec["size"]["tag"] == "measured"
    assert rec["persons"] == 40.0
    # the producer's dataset and version references are kept as supplied
    versioned = size.model_copy(update={"sources": ("synthetic-census@edition",)})
    rec2 = lib.internal_record(t, acc.target, 4.0, **{**_ctx(), "size_record": versioned})
    assert rec2["size"]["sources"] == ["synthetic-census@edition"]
    with pytest.raises(lib.NotShareable):
        lib.shared(rec)
