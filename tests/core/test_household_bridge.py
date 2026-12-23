"""The desired-service bridge and the seam ("Joint baskets and the desired-service bridge"). Known
answers on synthetic fixtures (C, test only), never real households or country values."""

from __future__ import annotations

import pytest

from gisele.core.block3 import bridge as br
from gisele.core.block3 import library as lib

FIXTURE = "synthetic test fixture, not a source value"


def _bridge(**rows: tuple[float, ...]) -> br.Bridge:
    return br.Bridge(
        version="test-1",
        tag="C",
        basis=FIXTURE,
        levels=("low", "high"),
        rows={(b, "any"): r for b, r in rows.items()},
    )


# ------------------------------------------------------------------ the bridge


def test_the_bridge_mixes_baskets_into_desired_levels() -> None:
    """Basket shares 0.4/0.6 and rows (1, 0) and (0.25, 0.75) give desired (0.55, 0.45)."""
    b = _bridge(radio=(1.0, 0.0), tv=(0.25, 0.75))
    d = br.desired({"radio": 0.4, "tv": 0.6}, b, "any")
    assert d.status == br.EVALUATED
    assert d.levels == pytest.approx({"low": 0.55, "high": 0.45})
    assert d.tag == "C" and d.bridge_version == "test-1"


def test_unmapped_mass_is_not_evaluated_never_a_short_distribution() -> None:
    """Mapped 0.8 and unknown 0.2: not evaluated, never (0.8) passed on as a draw
    distribution, unless a declared D fallback resolves the unknown mass."""
    b = _bridge(radio=(1.0, 0.0), tv=(0.25, 0.75))
    d = br.desired({"radio": 0.4, "tv": 0.4}, b, "any")
    assert d.status == br.NOT_EVALUATED and d.levels is None
    assert d.unmapped == pytest.approx(0.2)
    # a basket with no row is unmapped mass too
    d = br.desired({"radio": 0.4, "fridge": 0.6}, b, "any")
    assert d.status == br.NOT_EVALUATED and d.unmapped == pytest.approx(0.6)
    # a declared fallback row, D with its basis, resolves it, with its provenance
    fb = br.Fallback(row=(1.0, 0.0), tag="D", basis="placeholder: unmapped mass at the low level")
    d = br.desired({"radio": 0.4, "tv": 0.4}, b, "any", fallback=fb)
    assert d.status == br.EVALUATED
    assert d.levels == pytest.approx({"low": 0.4 + 0.1 + 0.2, "high": 0.3})
    assert sum(d.levels.values()) == pytest.approx(1.0)
    assert d.fallback_mass == pytest.approx(0.2)
    assert d.basis == (FIXTURE, "placeholder: unmapped mass at the low level")
    # the result is as weak as its weakest part: a C bridge stays C, a P bridge becomes D
    assert d.tag == "C"
    p = br.Bridge("p-1", "P", "a sourced bridge", ("low", "high"), b.rows)
    assert br.desired({"radio": 0.4, "tv": 0.4}, p, "any", fallback=fb).tag == "D"
    with pytest.raises(lib.InvalidInput):
        br.Fallback(row=(1.0, 0.0), tag="D", basis="")


def test_bridge_rows_must_be_stochastic() -> None:
    with pytest.raises(lib.InvalidInput):
        _bridge(radio=(0.6, 0.6))
    with pytest.raises(lib.InvalidInput):
        _bridge(radio=(1.2, -0.2))
    with pytest.raises(lib.InvalidInput):
        _bridge(radio=(1.0,))  # not one entry per level
    with pytest.raises(lib.InvalidInput):
        br.desired({"radio": 0.7, "tv": 0.6}, _bridge(radio=(1.0, 0.0), tv=(0.0, 1.0)), "any")


def test_desired_over_types_is_weighted_by_type_share() -> None:
    """d(level) = sum over types of s(type) d(level|type)."""
    by_type = {
        "small": br.Desired(br.EVALUATED, {"low": 1.0, "high": 0.0}, tag="C"),
        "large": br.Desired(br.EVALUATED, {"low": 0.5, "high": 0.5}, tag="C"),
    }
    d = br.over_types({"small": 0.4, "large": 0.6}, by_type)
    assert d.levels == pytest.approx({"low": 0.7, "high": 0.3})
    # one type not evaluated makes the whole not evaluated, its mass never dropped
    by_type["large"] = br.Desired(br.NOT_EVALUATED, None, unmapped=0.2)
    assert br.over_types({"small": 0.4, "large": 0.6}, by_type).status == br.NOT_EVALUATED


def test_taken_is_the_lower_of_desired_and_affordable() -> None:
    """Desired 3, affordable 2: taken 2, and desired stays 3."""
    t = br.taken(desired=3, affordable=2)
    assert t == br.Taken(desired=3, affordable=2, taken=2)
    assert br.taken(desired=1, affordable=4).taken == 1


# ------------------------------------------------------------------ The seam


def test_uptake_is_applied_once() -> None:
    """H 20, shares 0.4/0.6, uptake 0.5/0.25: connected 4 and 3; with 1 and 2 kWh per connected
    household, energy 10."""
    masses = lib.type_masses(20.0, {"a": 0.4, "b": 0.6})
    assert masses is not None
    c = br.connected(masses, {"a": 0.5, "b": 0.25})
    assert c == pytest.approx({"a": 4.0, "b": 3.0})
    e = {"a": 1.0, "b": 2.0}
    assert br.energy(c, e) == pytest.approx(10.0)
    assert br.energy({"a": 4.0, "b": 3.0}, e) == pytest.approx(10.0)
    with pytest.raises(lib.InvalidInput):
        br.connected(masses, {"a": 1.5, "b": 0.25})


def test_growth_is_applied_once() -> None:
    """Connected 10 at 1 each: 10; a selected growth of 2 once gives 20, not 40."""
    led = br.Ledger(value=10.0)
    led = br.apply(led, "per-connection growth", 2.0)
    assert led.value == 20.0 and led.applied == ("per-connection growth",)
    with pytest.raises(lib.InvalidInput, match="already applied"):
        br.apply(led, "per-connection growth", 2.0)
    # uptake on counts already connected is the same rule: once
    led = br.Ledger(value=20.0, applied=("uptake",))
    with pytest.raises(lib.InvalidInput):
        br.apply(led, "uptake", 0.5)


# ------------------------------------------------------------------ source fallback


def _share(value: float | None, status: str = lib.OK) -> lib.Share:
    return lib.Share(value, status, tag="C")


def test_a_supported_zero_never_falls_back() -> None:
    cells = {"district/rural": _share(0.0), "province/rural": _share(0.3)}
    r = br.resolve_source("district/rural", cells, parents={"district/rural": "province/rural"})
    assert r.used == "district/rural" and r.share.value == 0.0 and r.path == ("district/rural",)


def test_an_unavailable_cell_falls_back_only_to_a_declared_parent() -> None:
    cells = {
        "district/rural": _share(None, lib.UNAVAILABLE),
        "province/rural": _share(0.3),
        "Province/Rural": _share(0.9),  # a name-alike, never joined by name
    }
    r = br.resolve_source("district/rural", cells, parents={"district/rural": "province/rural"})
    assert r.used == "province/rural" and r.share.value == 0.3
    assert r.path == ("district/rural", "province/rural")
    # no declared parent: unavailable, never a guessed join
    r = br.resolve_source("district/rural", cells, parents={})
    assert r.used is None and r.share.status == lib.UNAVAILABLE


# ------------------------------------------------------------------


def test_a_d_label_never_carries_a_sourced_item_past_its_rights() -> None:
    key = lib.SourceKey("XXX", "s", "1", "2020", "district", "rural", "households", "tv", "owns")
    sourced_d = lib.AggregateItem(
        key=key,
        partition="a",
        numerator=1.0,
        denominator=4.0,
        tag="D",
        basis="placeholder",
        url="https://example.org/table",
        checked="2026-11-02",
    )
    assert lib.share(sourced_d).status == lib.INELIGIBLE
    opened = lib.AggregateItem(**{**vars(sourced_d), "rights": "open"})
    assert lib.share(opened).status == lib.OK and lib.share(opened).tag == "D"


def test_the_source_context_is_mandatory() -> None:
    with pytest.raises(TypeError):
        lib.responses({"yes": 1.0})  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        lib.internal_record({"a": 1.0}, 1.0, 4.0)  # type: ignore[call-arg]


def test_over_types_needs_the_complete_type_distribution() -> None:
    one = br.Desired(br.EVALUATED, {"low": 1.0, "high": 0.0}, tag="C")
    short = br.over_types({"t": 0.8}, {"t": one})
    assert short.status == br.NOT_EVALUATED and short.levels is None
    assert short.unmapped == pytest.approx(0.2)
    with pytest.raises(lib.InvalidInput):
        br.over_types({"t": 1.2}, {"t": one})
    unknown = br.Desired(
        br.EVALUATED,
        {"low": 0.0, "high": 1.0},
        fallback_mass=1.0,
        tag="D",
        basis=("placeholder: the unknown type at the high level",),
    )
    d = br.over_types({"t": 0.8, lib.UNKNOWN: 0.2}, {"t": one, lib.UNKNOWN: unknown})
    assert d.status == br.EVALUATED and d.levels == pytest.approx({"low": 0.8, "high": 0.2})


def test_over_types_keeps_the_bridge_and_fallback_record() -> None:
    b = _bridge(radio=(1.0, 0.0), tv=(0.25, 0.75))
    fb = br.Fallback(row=(1.0, 0.0), tag="D", basis="placeholder: unmapped at low")
    one = br.desired({"radio": 0.4, "tv": 0.4}, b, "any", fallback=fb)
    d = br.over_types({"any": 1.0}, {"any": one})
    assert d.status == br.EVALUATED
    assert d.bridge_version == "test-1" and d.basis == (FIXTURE, "placeholder: unmapped at low")
    assert d.fallback_mass == pytest.approx(0.2) and d.unmapped == pytest.approx(0.2)
    # not evaluated keeps its record too
    missing = br.desired({"radio": 0.4, "tv": 0.4}, b, "any")
    n = br.over_types({"any": 1.0}, {"any": missing})
    assert n.status == br.NOT_EVALUATED and n.bridge_version == "test-1"
    assert n.unmapped == pytest.approx(0.2)


def test_a_missing_uptake_rate_is_unresolved_never_zero() -> None:
    with pytest.raises(lib.InvalidInput, match="no uptake rate"):
        br.connected({"a": 8.0, "b": 12.0}, {"a": 0.5})
    assert br.connected({"a": 8.0, "b": 12.0}, {"a": 0.5, "b": 0.0}) == {"a": 4.0, "b": 0.0}
    assert br.connected({"a": 8.0, "b": 0.0}, {"a": 0.5}) == {"a": 4.0, "b": 0.0}
