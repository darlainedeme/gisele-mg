"""A site's households in each year of a run over today's, from the statistics office's projected
population.

- **Mozambique:** INE's projections 2017-2050 by province and residence (`ine-projections`), the
  series the homestead calibration grows the 2017 census to 2025 with. The site's province comes
  from its district, or its name; the residence is rural unless the run asks for urban, since INE's
  urban is its legally designated cities and towns. The ratio is the population's, so household
  size stays as it is: no official projection of it was found.
- **After 2050** the province's 2045 to 2050 rate holds.
- **A country with no such table:** the World Bank's 2025 rural growth, held, else the UN's national
  one (the history page's rule), a proxy.
- **A number** is a flat yearly rate, the user's. **0** (the default) is no growth: nothing read,
  nothing moved.

Year y of a run is calendar year `run_year` + y - 1; the base is 2025, the year the twin's
households stand at."""

from __future__ import annotations

import csv
import functools
import io
from dataclasses import dataclass
from importlib import resources
from typing import Any

from gisele.core.household_size import plain
from gisele.data import adapters
from gisele.data.adapters import DataContext

BASE_YEAR = 2025  # the homestead calibration's (`gisele.data.homesteads.TARGET_YEAR`)
LAST_YEAR = 2050
HELD_OVER = 5
RURAL, URBAN = "rural", "urban"
MAX_RATE = 0.10  # a flat rate above 10% a year is a percentage typed as a number

INE_SOURCE = (
    "INE, Projecções da população 2017-2050 (Maputo, 2020), by province and residence; adapted "
    "under INE's Open License Agreement"
)
INE_NOTE = (
    "INE's portal timed out, so the series is GISEle's own transcription of INE's summary tables, "
    "checked against 197 published cells"
)
# the provinces' names as a site card gives them, in plain letters (`household_size.plain`)
PROVINCE_CODES = {
    "niassa": "MZ-A",
    "manica": "MZ-B",
    "gaza": "MZ-G",
    "inhambane": "MZ-I",
    "maputo": "MZ-L",
    "maputoprovincia": "MZ-L",
    "nampula": "MZ-N",
    "cabodelgado": "MZ-P",
    "zambezia": "MZ-Q",
    "sofala": "MZ-S",
    "tete": "MZ-T",
}
CAPITAL = "MZ-MPM"


@dataclass(frozen=True)
class Growth:
    values: list[float]  # years 1..H: households over today's
    record: dict[str, Any]


@functools.lru_cache(maxsize=1)
def _series() -> dict[tuple[str, str, int], float]:
    text = adapters.INE_PROJECTIONS.package_text()
    return {
        (r["province_code"], r["residence"], int(r["year"])): float(r["persons"])
        for r in csv.DictReader(io.StringIO(text))
    }


@functools.lru_cache(maxsize=1)
def _districts() -> dict[str, str]:
    text = adapters.INE_DISTRICTS.package_text()
    return {plain(r["district"]): r["province_code"] for r in csv.DictReader(io.StringIO(text))}


def _province(district: str | None, province: str | None) -> str:
    if district:
        code = _districts().get(plain(district))
        if code:
            return code
    if province:
        # "Cidade de Maputo" is the capital, which `plain` would read as the province
        low = province.lower()
        capital = "maputo" in low and ("cidade" in low or "city" in low)
        code = CAPITAL if capital else PROVINCE_CODES.get(plain(province))
        if code:
            return code
    raise ValueError(
        f"population growth: no INE province for district {district!r}, province {province!r}"
    )


def off(choice: Any) -> bool:
    """Whether the parameter asks for no growth."""
    return choice is None or str(choice).strip().lower() in ("", "0", "0.0", "none", "off")


def _ine(
    ctx: DataContext | None,
    district: str | None,
    province: str | None,
    residence: str,
    calendar: list[int],
) -> Growth:
    if ctx is not None:
        adapters.INE_PROJECTIONS.text(ctx)  # the run's record of what it read
    code = _province(district, province)
    s = _series()
    res = residence if s.get((code, residence, BASE_YEAR)) else URBAN
    base = s[(code, res, BASE_YEAR)]
    end = s[(code, res, LAST_YEAR)]
    held = (end / s[(code, res, LAST_YEAR - HELD_OVER)]) ** (1.0 / HELD_OVER)
    values = [
        s[(code, res, y)] / base if y <= LAST_YEAR else end / base * held ** (y - LAST_YEAR)
        for y in calendar
    ]
    rate = values[-1] ** (1.0 / max(calendar[-1] - BASE_YEAR, 1)) - 1.0
    return Growth(
        values,
        {
            "source": INE_SOURCE,
            "tag": "proxy",
            "province_code": code,
            "residence": res,
            "rate_per_year": round(rate, 6),
            "note": f"{INE_SOURCE}: province {code}, {res}, {calendar[0]} to {calendar[-1]} over "
            f"{BASE_YEAR}, {rate:.2%} a year on average; household size held. {INE_NOTE}",
        },
    )


def _flat(rate: float, calendar: list[int], source: str, tag: str) -> Growth:
    return Growth(
        [(1.0 + rate) ** (y - BASE_YEAR) for y in calendar],
        {
            "source": source,
            "tag": tag,
            "rate_per_year": round(rate, 6),
            "note": f"{source}: {rate:.2%} a year from {BASE_YEAR}, held; household size held",
        },
    )


def _proxy(iso3: str, calendar: list[int]) -> Growth:
    tables = resources.files("gisele.data").joinpath("tables")
    wdi = tables.joinpath("wdi_growth_v0.csv").read_text("utf-8")
    for r in csv.DictReader(wdi.splitlines()):
        if r["iso3"] == iso3 and int(r["year"]) == BASE_YEAR and r["rural_pct"]:
            return _flat(
                float(r["rural_pct"]) / 100.0,
                calendar,
                "World Bank WDI, rural population growth 2025 (no statistics office's projection "
                f"held for {iso3})",
                "proxy",
            )
    wpp_text = tables.joinpath("wpp2024_national_v0.csv").read_text("utf-8")
    wpp = {
        int(r["year"]): float(r["pop_thousands"])
        for r in csv.DictReader(wpp_text.splitlines())
        if r["iso3"] == iso3
    }
    a, b = wpp.get(BASE_YEAR), wpp.get(BASE_YEAR + 20)
    if not a or not b:
        raise ValueError(f"population growth: no projection held for {iso3}")
    return _flat(
        (b / a) ** (1 / 20) - 1.0,
        calendar,
        f"UN WPP 2024, national, 2025 to 2045 (no rural figure held for {iso3})",
        "proxy",
    )


def index(
    ctx: DataContext | None,
    iso3: str,
    choice: Any,
    *,
    district: str | None,
    province: str | None,
    run_year: int,
    residence: str = RURAL,
    years: int = 20,
) -> Growth | None:
    """The households of years 1 to `years` over today's, with where they come from; None for
    `choice` 0, no growth."""
    if off(choice):
        return None
    calendar = [int(run_year) + y for y in range(int(years))]
    if str(choice).strip().lower() == "ine":
        if residence not in (RURAL, URBAN):
            raise ValueError(f"population_growth_residence must be rural or urban: {residence!r}")
        if iso3 != "MOZ":
            return _proxy(iso3, calendar)
        return _ine(ctx, district, province, residence, calendar)
    try:
        rate = float(choice)
    except (TypeError, ValueError):
        raise ValueError(
            f"block3.population_growth must be ine, a yearly rate or 0, not {choice!r}"
        ) from None
    if not -MAX_RATE < rate < MAX_RATE:
        raise ValueError(
            f"block3.population_growth is a yearly rate between -0.1 and 0.1 (0.02 for 2%): {rate}"
        )
    return _flat(rate, calendar, "the user's flat rate", "user")
