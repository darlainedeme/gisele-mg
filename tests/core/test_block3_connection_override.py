"""Chosen uptake, then every household, on the original seeded draws."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.api import household_types, households
from gisele.api.runner import _profile_8760
from gisele.core.block3 import model as m
from gisele.core.block3.demand import DemandInputs, run_demand
from tests.core.test_block3 import OFFER, _homesteads, _run, _village

SHARE = f"block3.{m.CONNECTION_SHARE_KEY}"
YEAR = f"block3.{m.EVERYONE_KEY}"


def test_off_is_a_run_that_never_names_the_share() -> None:
    held = {"block3.household_peak_by_level": False}
    off = _run(OFFER, draws=40, assumptions={SHARE: -1, **held})
    absent = _run(OFFER, draws=40, assumptions=held)
    assert off.model_dump(mode="json") == absent.model_dump(mode="json")
    assert _profile_8760(off) == _profile_8760(absent)


@pytest.mark.parametrize("share", [0, 0.25, 0.8, 1])
def test_share_is_used_before_everyone_and_the_model_stays_visible(share: float) -> None:
    default = _run(OFFER, draws=12)
    all_on = _run(OFFER, draws=12, assumptions={YEAR: 1})
    result = _run(OFFER, draws=12, assumptions={SHARE: share, YEAR: 3})
    b = result.bundles["central"]
    counts = result.draws["central"]["connected"]
    whole = all_on.draws["central"]["connected"]
    assert np.all(np.abs(counts[:, :2] - whole[:, :2] * share) <= 0.5)
    assert np.array_equal(counts[:, 2:], whole[:, 2:])
    assert (
        b.by_year[:2]
        == _run(OFFER, draws=12, assumptions={SHARE: share}).bundles["central"].by_year[:2]
    )
    assert b.by_year[2:] == all_on.bundles["central"].by_year[2:]
    assert b.affordability_tariff == default.bundles["central"].affordability_tariff
    assert b.affordability_fee == default.bundles["central"].affordability_fee
    assert result.who_connects == default.who_connects
    assert (
        b.everyone_connects["would_connect"].value
        == default.bundles["central"].connected_households.value
    )
    assert b.connection_override["share"].tag.value == "user"
    assert b.connected_households.tag.value == b.connection_share.tag.value == "user"
    assert b.public_kwh_day == default.bundles["central"].public_kwh_day


@pytest.mark.parametrize("share", [-1, 0.25])
def test_household_records_and_hourly_profiles_follow_the_same_year_boundary(share: float) -> None:
    import io

    import pyarrow.parquet as pq

    result = _run(OFFER, fs=_village(30), draws=8, assumptions={SHARE: share, YEAR: 3})
    record = households.write(result.households)
    info = result.households["central"]["metadata"]
    profile = pq.read_table(io.BytesIO(_profile_8760(result))).to_pandas()
    series = result.series["central"]
    for year in (1, 2, 3, 20):
        for draw in range(8):
            rows, _ = households.read(record, "central", draw, year)
            assert sum(r["connected"] for r in rows) == pytest.approx(
                result.draws["central"]["connected"][draw, year - 1], abs=1e-12
            )
            assert sum(r["demand_kwh_month"] * 12 for r in rows) == pytest.approx(
                result.draws["central"]["residential_kwh"][draw, year - 1]
            )
        summary = household_types.summary(
            record, "central", year, result.load_shapes, protect=False
        )
        assert sum(r["connected"] for r in summary["types"]) == pytest.approx(
            result.draws["central"]["connected"][info["median_draw"], year - 1], abs=1e-12
        )
        shape = series["everyone"]["p50"] if year >= 3 else series["p50"]
        want = (shape * series["factor"][year - 1]).astype(np.float32)
        got = profile[profile["year"] == year]["p50_residential_kw"].to_numpy()
        assert np.array_equal(got, want)


@pytest.mark.parametrize(
    ("key", "value"),
    [(SHARE, x) for x in (-0.1, 1.1, float("nan"), float("inf"), True, "0.5", None)]
    + [(YEAR, x) for x in (-1, 2.5, 21, True, float("inf"), None)],
)
def test_invalid_inputs_are_refused(key: str, value: object) -> None:
    with pytest.raises(ValueError, match=key.split(".")[1]):
        _run(OFFER, draws=2, assumptions={key: value})


def test_no_households_stays_finite_with_the_override() -> None:
    r = _run(OFFER, fs=_village(3, residential=False), draws=3, assumptions={SHARE: 1, YEAR: 2})
    assert all(
        y.connected.p50 == 0 and y.connection_share.p50 == 0 for y in r.bundles["central"].by_year
    )


@pytest.mark.parametrize("kind", ["pinned", "surveyed"])
@pytest.mark.parametrize("share", [0, 0.1, 0.8])
def test_pinned_and_surveyed_connections_are_kept_and_explain_the_floor(
    kind: str, share: float
) -> None:
    fs = _village(50, public=0)
    fs.columns["households"] = np.ones(50, dtype=int)
    chosen = {f"b{i:04d}": True for i in range(10)}
    r = run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=fs,
            offer=OFFER,
            draws=8,
            assumptions={SHARE: share, "block3.households_jitter": 0},
            pinned=chosen if kind == "pinned" else {},
            surveyed=chosen if kind == "surveyed" else {},
        )
    )
    b = r.bundles["central"]
    assert np.all(r.draws["central"]["connected"] == max(10, round(50 * share)))
    selected = [row for row in b.buildings if row.id in chosen]
    assert len(selected) == 10
    assert all(row.connection_probability == 1 for row in selected)
    assert ("floor above the chosen share" in b.connection_override["notice"]) == (share < 0.2)


def test_override_output_version_is_independent_of_future_cache_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(m, "CODE_VERSION", "block3/future")
    assert _run(OFFER, draws=2, assumptions={SHARE: 0.6}).code_version == "block3/47"
    assert _run(OFFER, draws=2, assumptions={YEAR: 3}).code_version == "block3/47"


def test_payment_and_wiring_sensitivities_identify_the_unmodified_model() -> None:
    offer = OFFER.model_copy(update={"instalment_months": 12})
    fs = _homesteads(_village(50), members=3)
    default = _run(offer, fs=fs, draws=4).bundles["central"]
    chosen = _run(offer, fs=fs, draws=4, assumptions={SHARE: 1}).bundles["central"]
    for key in ("connection_payments", "wiring_extra_building"):
        current = chosen.sensitivities[key]
        assert current["modelled_only"] is True
        assert "before the connection-share override" in current["note"]
        assert {
            k: v for k, v in current.items() if k not in ("modelled_only", "note")
        } == default.sensitivities[key]
