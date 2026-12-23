"""The wealth tables: each country's PIP quantiles, its price row and its relative wealth index
entry."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import numpy as np
import pytest

from gisele.data import wealth
from gisele.data.adapters import INCOME_PRICES, PIP_QUANTILES

TABLES = Path(wealth.__file__).parent / "tables"
RELEASE = "20260922_2017_01_02_PROD"
# Mozambique's percentile grid: 0.02 to 0.99 by 0.01, and 0.995 (PIP's search
# stops at USD 0.25 a day below the 2nd percentile)
GRID = [round(0.01 * k, 2) for k in range(2, 100)] + [0.995]
# each country's survey, as PIP's release names it
SURVEYS = {
    "MOZ": ("IOF", "2022.08", "2022"),
    "NGA": ("LSS", "2022.71", "2022"),
    "UGA": ("UNHS", "2023.17", "2023"),
    "RWA": ("EICV7", "2023.77", "2023"),
    "KEN": ("KCHS", "2022.67", "2022"),
}


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def test_each_country_has_the_full_grid_from_one_survey_and_monotone() -> None:
    rows = _rows(PIP_QUANTILES.package_text())
    countries = sorted({r["iso3"] for r in rows})
    assert countries == sorted(SURVEYS)
    for iso3 in countries:
        mine = [r for r in rows if r["iso3"] == iso3]
        assert [float(r["p"]) for r in mine] == GRID, iso3
        surveys = {(r["survey"], r["survey_year"], r["reporting_year"]) for r in mine}
        assert surveys == {SURVEYS[iso3]}
        assert {(r["pip_release"], r["ppp_version"], r["welfare_type"]) for r in mine} == {
            (RELEASE, "2017", "consumption")
        }
        day = np.array([float(r["usd_2017ppp_day"]) for r in mine])
        assert np.all(np.diff(day) >= 0), iso3


def test_each_country_has_one_price_row_with_a_rising_cpi() -> None:
    prices = _rows(INCOME_PRICES.package_text())
    assert sorted(r["iso3"] for r in prices) == sorted(SURVEYS)
    for r in prices:
        assert float(r["ppp_lcu_per_usd_2017"]) > 0
        assert float(r["cpi_latest"]) > float(r["cpi_2017"])
        assert r["cpi_latest_year"] == "2025"
        assert "FP.CPI.TOTL" in r["cpi_source"] and RELEASE in r["ppp_source"]


def test_mozambique_reads_its_rows_of_the_table() -> None:
    old = [
        r for r in _rows((TABLES / "pip_quantiles_v5.csv").read_text("utf-8")) if r["iso3"] == "MOZ"
    ]
    dist = wealth.consumption_distribution(None, "MOZ", 63.82, "MZN").payload
    assert dist is not None
    assert dist.p.tolist() == [float(r["p"]) for r in old]
    assert dist.ppp_day.tolist() == [float(r["usd_2017ppp_day"]) for r in old]
    assert dist.ppp_lcu_per_usd == 21.988
    assert dist.survey.startswith("IOF 2022.08 (PIP 20260922_2017_01_02_PROD")


def test_nigeria_s_median_person_by_hand() -> None:
    """2.579 PPP dollars a day (PIP, LSS 2022, p = 0.5) x 123.6724 naira per PPP dollar x
    the CPI ratio 860.3237 / 214.2273 = 4.0159 x 365.25 / 12 days = 38,987.03 naira a month,
    USD 29.34 at the country table's 1,328.6."""
    dist = wealth.consumption_distribution(None, "NGA", 1328.6, "NGN").payload
    assert dist is not None
    assert dist.survey.startswith("LSS 2022.71 (PIP 20260922_2017_01_02_PROD, 2017 PPP")
    lcu = float(dist.household_month_lcu(np.array([0.5]), 1.0)[0])
    assert lcu == pytest.approx(38987.03, abs=0.01)
    usd = float(dist.household_month_usd(np.array([0.5]), 1.0)[0])
    assert usd == pytest.approx(29.34, abs=0.005)


def test_the_index_entries_are_hdx_files_with_their_hashes() -> None:
    assert sorted(wealth.RWI_FILES) == sorted(SURVEYS)
    for iso3, (version, url, sha) in wealth.RWI_FILES.items():
        assert version == "2021-04-08"
        assert url.startswith(
            "https://data.humdata.org/dataset/76f2a2ea-ba50-40f5-b79c-db95d668b843/"
        )
        assert url.endswith(f"/{iso3.lower()}_relative_wealth_index.csv")
        assert re.fullmatch(r"[0-9a-f]{64}", sha)


def test_a_registered_index_is_metadata_only_and_non_commercial() -> None:
    for iso3 in wealth.RWI_FILES:
        entry = wealth.register_rwi(iso3)
        assert entry.uri.startswith("https://data.humdata.org/")  # never the public bucket
        assert entry.size_bytes is None
        assert "NC" in entry.licence
        assert "never mirrored to the public bucket" in entry.notes


def test_uganda_s_median_person_by_hand() -> None:
    """2.7082 PPP dollars a day (PIP, UNHS 2023, p = 0.5) x 1221.0876 per PPP dollar x the
    CPI ratio 224.6753 / 166.7788 = 1.3471 x 365.25 / 12 days = 135,597.30
    Ugandan shillings a month, USD 34.36 at the country table's 3,946."""
    dist = wealth.consumption_distribution(None, "UGA", 3946, "UGX").payload
    assert dist is not None
    assert dist.survey.startswith("UNHS 2023.17 (PIP 20260922_2017_01_02_PROD, 2017 PPP")
    lcu = float(dist.household_month_lcu(np.array([0.5]), 1.0)[0])
    assert lcu == pytest.approx(135597.3, abs=0.01)
    usd = float(dist.household_month_usd(np.array([0.5]), 1.0)[0])
    assert usd == pytest.approx(34.36, abs=0.005)


def test_rwanda_s_median_person_by_hand() -> None:
    """3.0915 PPP dollars a day (PIP, EICV7 2023, p = 0.5) x 293.705 per PPP dollar x the
    CPI ratio 251.1847 / 146.6293 = 1.7131 x 365.25 / 12 days = 47,343.68
    Rwandan francs a month, USD 32.22 at the country table's 1,469.5."""
    dist = wealth.consumption_distribution(None, "RWA", 1469.5, "RWF").payload
    assert dist is not None
    assert dist.survey.startswith("EICV7 2023.77 (PIP 20260922_2017_01_02_PROD, 2017 PPP")
    lcu = float(dist.household_month_lcu(np.array([0.5]), 1.0)[0])
    assert lcu == pytest.approx(47343.68, abs=0.01)
    usd = float(dist.household_month_usd(np.array([0.5]), 1.0)[0])
    assert usd == pytest.approx(32.22, abs=0.005)


def test_kenya_s_median_person_by_hand() -> None:
    """2.6588 PPP dollars a day (PIP, KCHS 2022, p = 0.5) x 41.6348 per PPP dollar x the
    CPI ratio 267.8259 / 172.4282 = 1.5533 x 365.25 / 12 days = 5,233.54
    Kenyan shillings a month, USD 40.43 at the country table's 129.45."""
    dist = wealth.consumption_distribution(None, "KEN", 129.45, "KES").payload
    assert dist is not None
    assert dist.survey.startswith("KCHS 2022.67 (PIP 20260922_2017_01_02_PROD, 2017 PPP")
    lcu = float(dist.household_month_lcu(np.array([0.5]), 1.0)[0])
    assert lcu == pytest.approx(5233.54, abs=0.01)
    usd = float(dist.household_month_usd(np.array([0.5]), 1.0)[0])
    assert usd == pytest.approx(40.43, abs=0.005)
