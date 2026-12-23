""" "Everyone connects from year N".

The switch is block3.everyone_connects_from_year.

Off (0, the default) block 3 is what it was, byte for byte. On, every household connects from
year N at the service level it would choose or the lowest, with no adoption ramp from then, and
who would choose to connect is still computed and reported beside it, never enforced.
"""

from __future__ import annotations

import io

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block3 import model as m
from gisele.core.canonical import digest, normalise
from tests.core.test_block3 import OFFER, _run

KEY = f"block3.{m.EVERYONE_KEY}"
DRAWS = 40


def _json(r: object) -> str:
    return digest(normalise(r.model_dump(mode="json")))  # type: ignore[attr-defined]


@pytest.fixture(scope="module")
def runs() -> dict[str, object]:
    return {
        "default": _run(OFFER, draws=DRAWS),
        "zero": _run(OFFER, draws=DRAWS, assumptions={KEY: 0}),
        "from1": _run(OFFER, draws=DRAWS, assumptions={KEY: 1}),
        "from3": _run(OFFER, draws=DRAWS, assumptions={KEY: 3}),
    }


def test_off_is_the_default_run_byte_for_byte(runs: dict) -> None:
    d, z = runs["default"], runs["zero"]
    assert _json(d) == _json(z)
    assert d.code_version == m.OUTPUT_CODE_VERSION == "block3/42"
    assert m.EVERYONE_KEY not in d.parameters
    dumped = d.model_dump(mode="json")
    assert "everyone_connects" not in dumped["bundles"]["central"]
    s = d.series["central"]
    assert not any(k.startswith("everyone") for k in s)
    for k in ("p10", "p50", "p90", "public", "factor"):
        assert np.array_equal(np.asarray(s[k]), np.asarray(z.series["central"][k]))
    for k in ("connected", "residential_kwh"):
        assert np.array_equal(d.draws["central"][k], z.draws["central"][k])


def test_from_year_1_every_household_connects_every_year(runs: dict) -> None:
    r, d = runs["from1"], runs["default"]
    b, bd = r.bundles["central"], d.bundles["central"]
    assert r.code_version == m.EVERYONE_OUTPUT_VERSION == "block3/43"
    assert r.parameters[m.EVERYONE_KEY].value == 1
    for row in b.by_year:
        assert row.connected.p50 == row.households
        assert row.connection_share.p10 == row.connection_share.p90 == 1.0
    assert b.connection_share.value == 1.0
    # every active household in every draw, every year: no ramp
    conn = r.draws["central"]["connected"]
    assert np.allclose(conn, conn[:, :1])
    # every residential building is in the network's set
    res = [x for x in b.buildings if x.customer_class == "residential" and x.households > 0]
    assert res and all(x.connection_probability == 1.0 for x in res)
    # the model's take-up, reported beside it on the same draws, never enforced
    e = b.everyone_connects
    assert e["from_year"] == 1
    assert e["would_connect_share"].value == bd.connection_share.value < 1.0
    assert e["would_connect"].value == bd.connected_households.value
    assert e["notice"] == (
        "This sizes the system for the whole community. It is unlikely that every household "
        "can pay from year 1."
    )
    # who would connect at other tariffs and fees: the model's curves, unchanged
    assert b.affordability_tariff == bd.affordability_tariff
    assert b.affordability_fee == bd.affordability_fee
    assert r.who_connects == d.who_connects
    # more households, more energy: never less than the model's in any year
    for a, x in zip(b.by_year, bd.by_year, strict=True):
        assert a.residential_kwh.p50 >= x.residential_kwh.p50


def test_from_year_3_the_first_two_years_are_the_models(runs: dict) -> None:
    r, d = runs["from3"], runs["default"]
    b, bd = r.bundles["central"], d.bundles["central"]
    for y in (0, 1):
        assert b.by_year[y] == bd.by_year[y]
        got, base = r.draws["central"]["connected"], d.draws["central"]["connected"]
        assert np.array_equal(got[:, y], base[:, y])
    for row in b.by_year[2:]:
        assert row.connected.p50 == row.households
        assert row.connection_share.p50 == 1.0
    s = r.series["central"]
    assert s["everyone_from"] == 3
    # the factor holds the model's ramp before year 3 and none from it
    assert np.allclose(s["factor"][:2], d.series["central"]["factor"][:2])
    growth = np.asarray(d.series["central"]["factor"]) / np.array(
        [0.60, 0.85] + [1.0] * (len(s["factor"]) - 2)
    )
    assert np.allclose(s["factor"][2:], growth[2:])
    assert b.everyone_connects["notice"].endswith("from year 3.")


def test_the_hourly_year_reads_every_household_from_year_n(runs: dict) -> None:
    from gisele.api.runner import _profile_8760

    for name, n in (("from1", 1), ("from3", 3)):
        r = runs[name]
        t = pq.read_table(io.BytesIO(_profile_8760(r))).to_pandas()
        s = r.series["central"]
        for year in (1, 2, 5):
            got = t[t["year"] == year]["p50_residential_kw"].to_numpy(dtype=np.float64)
            shape = s["everyone"]["p50"] if year >= n else s["p50"]
            want = (np.asarray(shape) * float(s["factor"][year - 1])).astype(np.float32)
            assert np.array_equal(got.astype(np.float32), want), (name, year)
    # off: no everyone column or shape anywhere, the default's file byte for byte
    assert _profile_8760(runs["default"]) == _profile_8760(runs["zero"])


def test_a_year_beyond_the_horizon_is_refused() -> None:
    with pytest.raises(ValueError, match=m.EVERYONE_KEY):
        _run(OFFER, draws=5, assumptions={KEY: 21})
