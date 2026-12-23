"""The wealth rows name the run's own country and survey: Mozambique's sentence is the one it always
was, and a Nigerian run's names Nigeria."""

from __future__ import annotations

import numpy as np

from gisele.core import wealth as cw
from gisele.core.block1.people import distribution_words


def _dist(iso3: str, survey: str) -> cw.ConsumptionDistribution:
    return cw.ConsumptionDistribution(
        iso3=iso3,
        p=np.array([0.02, 0.5, 0.995]),
        ppp_day=np.array([0.3, 1.4, 21.0]),
        ppp_lcu_per_usd=1.0,
        cpi_ratio=1.0,
        price_year=2025,
        fx_per_usd=1.0,
        currency="X",
        survey=survey,
    )


def test_mozambique_reads_as_before() -> None:
    survey = "IOF 2022.08 (PIP 20260922_2017_01_02_PROD, 2017 PPP, consumption per person)"
    words = distribution_words(_dist("MOZ", survey))
    assert words == f"distribution for Mozambique ({survey})"


def test_each_new_country_is_named() -> None:
    for iso3, name in (("NGA", "Nigeria"), ("UGA", "Uganda"), ("RWA", "Rwanda"), ("KEN", "Kenya")):
        assert distribution_words(_dist(iso3, "S")) == f"distribution for {name} (S)"


def test_a_country_outside_the_map_reads_by_its_code() -> None:
    assert distribution_words(_dist("TZA", "S")) == "distribution for TZA (S)"


# ---------------------------------------------------------- The condition 5


def _rows(size: object, country_size: object, blank: bool = False) -> tuple[dict, dict | None]:
    """Block 1's wealth rows on block 3's test village, with the site's households at one
    a residential building."""
    from gisele.core.block1.people import wealth_rows
    from gisele.core.block2.household_rule import Precomputed
    from gisele.core.types import Artefact, Status
    from tests.core.test_block3 import _site_wealth, _village

    fs = _village()
    inputs, _ = _site_wealth(fs)
    if blank:  # no building with an index cell within two cells: no consumption per person
        from dataclasses import replace

        inputs = replace(inputs, p_cell=np.full(len(inputs.p_cell), np.nan))
    res = fs.column("class") == "residential"
    counted = Precomputed(
        households=res.astype(np.int64),
        homestead=np.zeros(len(res), dtype=bool),
        rule="footprint",
        label="One household a residential building",
    )
    dist = _dist("UGA", "UNHS 2023.17")
    rows: dict = {}

    def add(key: str, _section: str, _label: str, value: object) -> None:
        rows[key] = value

    panel = wealth_rows(
        add,
        "people",
        fs,
        Artefact(payload=inputs, provenance=()),
        Artefact(payload=dist, provenance=()),
        size  # type: ignore[arg-type]
        if size is not None
        else Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note="no row"),
        0.5,
        counted,
        country_size=country_size,  # type: ignore[arg-type]
    )
    return rows, panel


def test_a_country_without_a_survey_row_reads_its_own_country_table_size() -> None:
    """Where the survey has no row for the country, the consumption rows read the site's own
    country's persons per household in the country table, named with its note and tagged a
    default in the record; with no country figure the rows stay unavailable, as before."""
    rows, panel = _rows(None, None)
    assert panel is None and rows["place.consumption"].value is None
    assert "place.consumption_median" not in rows

    note = "2024 census 4.4 (4.7 in 2014); urban and rural unverified"
    rows, panel = _rows(None, (4.4, note, ("country-table@v0",)))
    assert panel is not None
    cons = panel["consumption"]
    assert cons["persons_per_household"] == 4.4 and cons["persons_tag"] == "default"
    want = f"the country table's persons per household for the site's country: {note}"
    assert cons["persons_source"] == want
    median = rows["place.consumption_median"]
    assert f"times 4.4 persons ({want}, a default)." in median.note
    assert "country-table@v0" in median.sources


def test_a_survey_row_comes_first_and_its_record_is_as_before() -> None:
    """With the survey's row the country table's figure is never read: the record has no
    persons_source, so a Mozambican site's stored rows are byte for byte what they were."""
    from gisele.core.types import Artefact

    hs = cw.HouseholdSize(mean=5.0, shares=(1.0,), label="Cabo Delgado", source="DHS 2022-23")
    size = Artefact(payload=hs, provenance=())
    with_country, p1 = _rows(size, (4.4, "x", ("country-table@v0",)))
    without, p2 = _rows(size, None)
    assert p1 == p2 and p1 is not None and "persons_source" not in p1["consumption"]
    assert {k: v.model_dump() for k, v in with_country.items()} == {
        k: v.model_dump() for k, v in without.items()
    }


def test_no_building_with_a_consumption_per_person_leaves_the_rows_unavailable() -> None:
    """The rows say the consumption is unavailable, at a valid size, never a non-finite
    consumption."""
    rows, panel = _rows(None, (4.4, "the note", ("country-table@v0",)), blank=True)
    assert panel is None
    v = rows["place.consumption"]
    assert v.value is None and v.status.value == "unavailable"
    assert "no building on the site has a consumption per person" in v.note
    assert not any(k.startswith("place.consumption_") for k in rows)
    # the same site with its cells reads a finite consumption
    rows, _ = _rows(None, (4.4, "the note", ("country-table@v0",)))
    assert all(
        np.isfinite(rows[k].value)
        for k in ("place.consumption_p20", "place.consumption_median", "place.consumption_p80")
    )


def test_a_consumption_read_is_usable_only_when_finite_and_above_zero() -> None:
    """`wealth.consumption_usable`, the one predicate blocks 1 and 3 apply before a consumption read
    leaves them."""
    good = {"household_month_usd": [53.12, 85.07, 140.53], "persons_per_household": 4.4}
    assert cw.consumption_usable(good)
    nan, inf = float("nan"), float("inf")
    for usd in (
        [nan, nan, nan],
        [53.12, nan, 140.53],
        [None, None, None],
        [0.0, 85.07, 140.53],
        [-1.0, 85.07, 140.53],
        [53.12, inf, 140.53],
        [True, 85.07, 140.53],
        [],
    ):
        assert not cw.consumption_usable({**good, "household_month_usd": usd}), usd
    for size in (nan, inf, -inf, 0.0, -1.0, None, True, "4.4"):
        assert not cw.consumption_usable({**good, "persons_per_household": size}), size
    assert not cw.consumption_usable(None)
    assert not cw.consumption_usable({})


def test_only_a_finite_size_above_zero_reaches_the_consumption_read() -> None:
    """NaN, infinity, zero, a negative, a blank, text or no figure leave the rows unavailable, never
    a non-finite consumption; a default's tag never makes one valid."""
    import math
    from types import SimpleNamespace

    from gisele.core import household_size as hsz
    from gisele.core.block1.context import _country_size

    note = "2024 census 4.4 (4.7 in 2014)"

    def size(raw: object) -> object:
        row = {"persons_per_household_note": note}
        if raw is not None:
            row["persons_per_household"] = raw  # type: ignore[assignment]
        return _country_size(SimpleNamespace(country=row, country_source="country-table@v0"))  # type: ignore[arg-type]

    assert size("4.4") == (4.4, note, ("country-table@v0",))
    bad_rows = ("nan", "NaN", "inf", "+inf", "-inf", "infinity", "0", "0.0", "-1", "", " ", "four")
    for bad in (*bad_rows, None):
        assert size(bad) is None, bad
    assert _country_size(SimpleNamespace(country=None, country_source="x")) is None  # type: ignore[arg-type]
    for bad_value in (math.nan, math.inf, -math.inf, 0.0, -2.5, None, True, "x"):
        assert hsz.usable_size(bad_value) is None, bad_value
    assert hsz.usable_size(5.6) == 5.6 and hsz.usable_size("3.9") == 3.9
    # and the rows: a non-finite figure gives no consumption, the valid one gives a finite one
    rows, panel = _rows(None, None)
    assert panel is None and rows["place.consumption"].value is None
    rows, panel = _rows(None, (4.4, note, ("country-table@v0",)))
    assert panel is not None
    assert all(math.isfinite(x) for x in panel["consumption"]["household_month_usd"])
