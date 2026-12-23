"""The solar year's spread between years, beside the typical year: the P values against a hand
computation, NASA POWER's one year as not available, never zero, and the Study options switch off
taking the labels away and moving no number."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gisele.core import canonical
from gisele.core.block5 import siting
from gisele.core.block5.solar_range import STACK, yield_range
from gisele.core.types import Artefact, Mode, Provenance, Status, Tag

# nineteen made-up annual yields, kWh/kWp, and an SD_y of PVGIS's kind
YIELDS = [
    1591.8, 1565.4, 1574.8, 1544.6, 1505.4, 1551.7, 1571.4, 1593.4, 1522.1, 1569.1,
    1610.1, 1531.9, 1554.8, 1582.9, 1540.5, 1568.3, 1532.7, 1545.6, 1542.9,
]  # fmt: skip
SD_Y = 26.63
TYPICAL = 1510.28


def _payload(by_year: dict[str, float] | None = None, sd: float | None = SD_Y) -> dict[str, object]:
    return {
        "source": "pvgis",
        "database": "PVGIS-SARAH3",
        "years_available": [2005, 2023],
        "annual_kwh_per_kwp_by_year": (
            {str(2005 + i): y for i, y in enumerate(YIELDS)} if by_year is None else by_year
        ),
        "sd_y_kwh_per_kwp": sd,
    }


def _hand_percentile(xs: list[float], q: float) -> float:
    """Hyndman and Fan's type 7 by hand: h = (n - 1) q, between the order statistics."""
    s = sorted(xs)
    h = (len(s) - 1) * q
    lo = math.floor(h)
    return s[lo] + (h - lo) * (s[min(lo + 1, len(s) - 1)] - s[lo])


def test_the_p_values_against_a_hand_computation() -> None:
    r = yield_range(_payload(), TYPICAL, Tag.MEASURED, ("pvgis@5.3-PVGIS-SARAH3",))
    assert r.status == "computed" and r.shown and r.n_years == 19 and r.years == [2005, 2023]
    mean = sum(YIELDS) / 19
    assert r.mean.value == round(mean, 2) == 1557.86
    assert r.typical_over_mean.value == round(TYPICAL / mean, 4)
    assert r.sd_y.value == SD_Y
    # empirical: P90 is the 10th percentile, the yield exceeded in 9 years out of 10
    s = sorted(YIELDS)
    assert r.empirical["P50"].value == round(s[9], 2)  # the median of 19
    p90 = s[1] + 0.8 * (s[2] - s[1])  # h = 18 x 0.10 = 1.8
    assert r.empirical["P90"].value == round(p90, 2) == round(_hand_percentile(YIELDS, 0.10), 2)
    assert r.empirical["P95"].value == round(s[0] + 0.9 * (s[1] - s[0]), 2)  # h = 0.9
    assert r.empirical["P99"].value == round(s[0] + 0.18 * (s[1] - s[0]), 2)  # h = 0.18
    # normal: the mean less z SD_y, z the standard normal quantile
    z = {50: 0.0, 90: 1.2815515655446004, 95: 1.6448536269514722, 99: 2.3263478740408408}
    for p, zp in z.items():
        assert r.normal[f"P{p}"].value == round(mean - zp * SD_Y, 2)
    # combined: root-sum-square of SD_y over the mean, 5% satellite, 2% model, 2% loss
    sigma = math.sqrt((SD_Y / mean) ** 2 + 0.05**2 + 0.02**2 + 0.02**2)
    assert {k: s for k, (s, _w) in STACK.items()} == {
        "satellite": 0.05,
        "model": 0.02,
        "loss": 0.02,
    }
    assert r.combined_sigma.value == round(sigma, 4)
    for p, zp in z.items():
        assert r.combined[f"P{p}"].value == round(mean * (1 - zp * sigma), 2)
    # the tags: the years' own sets the solar year's, the combined stack default
    assert all(v.tag == Tag.MEASURED for v in (*r.empirical.values(), *r.normal.values()))
    assert all(v.tag == Tag.DEFAULT for v in r.combined.values())
    assert r.stack["satellite"].tag == Tag.DEFAULT and r.stack["interannual"].tag == Tag.MEASURED
    assert "exceeded in 90% of years: the 10th percentile" in (r.empirical["P90"].note or "")
    assert "the 1st percentile" in (r.empirical["P99"].note or "")
    # ordered: P50 >= P90 >= P95 >= P99 in every set
    for st in (r.empirical, r.normal, r.combined):
        vals = [float(st[k].value) for k in ("P50", "P90", "P95", "P99")]  # type: ignore[arg-type]
        assert vals == sorted(vals, reverse=True)


def test_one_year_gives_no_p_value_never_zero() -> None:
    """NASA POWER's fallback year is one year: every P value is reported as not available,
    with why, never as 0; the typical year is still reported."""
    nasa = {"source": "nasa-power", "database": "NASA POWER 2023", "years_available": [2023, 2023]}
    r = yield_range(nasa, 1490.0, Tag.PROXY, ("nasa-power@hourly-2023",))
    assert r.status == "not_available" and r.n_years == 1 and r.years == [2023, 2023]
    assert "NASA POWER 2023 gives one year here" in r.note and "not zero" in r.note
    assert r.typical_year.value == 1490.0 and r.typical_year.tag == Tag.PROXY
    for st in (r.empirical, r.normal, r.combined):
        assert set(st) == {"P50", "P90", "P95", "P99"}
        assert all(v.status == Status.UNAVAILABLE and v.value is None for v in st.values())
    assert r.mean.value is None and r.sd_y.value is None
    # a PVGIS record that keeps no year says so
    old = yield_range({"source": "pvgis", "database": "PVGIS-SARAH3"}, 1500.0, Tag.MEASURED, ())
    assert old.status == "not_available" and "keeps no year's yield" in old.note
    # without SD_y, the years' own P values and no normal or combined ones
    no_sd = yield_range(_payload(sd=None), TYPICAL, Tag.MEASURED, ())
    assert no_sd.empirical["P90"].value is not None
    assert no_sd.normal["P90"].status == Status.UNAVAILABLE
    assert no_sd.combined["P90"].status == Status.UNAVAILABLE


def test_the_switch_off_takes_the_labels_and_moves_no_number() -> None:
    """Study options, Solar yield P50 to P99 (block5.solar_uncertainty), off: no P value
    anywhere in block 5's output; the typical year, the series block 6 sizes on and every
    other field of the summary are the same bytes."""
    from gisele.data import resource
    from tests.fixtures.pvgis_fake import FakeSolarApis

    payload = resource.pvgis_point(-23.06, 34.73, "MOZ", FakeSolarApis())
    prov = Provenance(
        dataset_id="pvgis",
        version="5.3-PVGIS-SARAH3",
        mode=Mode.API,
        tag=Tag.MEASURED,
        licence="CC BY 4.0",
        attribution="PVGIS",
        uri="u",
        retrieved_at="t",
    )
    solar = Artefact(payload=payload, provenance=(prov,))
    atlas: Artefact[dict[str, object]] = Artefact(payload={}, provenance=())
    on, s_on = siting.summarise_resource(solar, atlas)
    off, s_off = siting.summarise_resource(solar, atlas, uncertainty=False)
    assert on is not None and off is not None
    assert on.yield_range is not None and off.yield_range is not None
    assert on.yield_range.status == "computed" and off.yield_range.status == "off"
    assert not off.yield_range.empirical and not off.yield_range.normal
    assert not off.yield_range.combined and not off.yield_range.stack
    stored = canonical.canonical_json(off.yield_range)
    assert all(f'"P{p}"'.encode() not in stored for p in (50, 90, 95, 99))
    assert b"10th percentile" not in stored  # nor the method that names them
    # the mean, SD_y and the typical year stay: they are not probability labels
    assert off.yield_range.mean == on.yield_range.mean
    assert off.yield_range.typical_year == on.yield_range.typical_year
    assert set(s_on) == set(s_off)
    for k in s_on:
        assert np.array_equal(s_on[k], s_off[k])
    strip = {"yield_range"}
    assert canonical.canonical_json(on.model_dump(exclude=strip)) == canonical.canonical_json(
        off.model_dump(exclude=strip)
    )
    assert on.annual_kwh_per_kwp == off.annual_kwh_per_kwp
    assert len(on.annual_kwh_per_kwp_by_year) == 19


def test_the_switch_is_block_5_s_parameter_on_by_default() -> None:
    p = siting.PARAMS["solar_uncertainty"]
    assert p.value is True
    assert "50, 90, 95 and 99% of years" in p.basis and "no number moves" in p.basis


@pytest.mark.parametrize(("p", "nth"), [(50, "50th"), (90, "10th"), (95, "5th"), (99, "1st")])
def test_ordinals(p: int, nth: str) -> None:
    from gisele.core.block5.solar_range import _nth

    assert _nth(p) == nth
