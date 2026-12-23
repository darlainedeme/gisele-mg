"""Sourced operating days and assumed weights in the productive catalogue. One switch,
`block4.productive_sources_bp3`, on by default; off, the catalogue as before.

- E4I and NREL 2018 (Booth et al., NREL/TP-7A40-71663, the Energy 4 Impact edition):
  - Table 12 p.31, egg incubator: 100 W, 24 hours a day, 2.40 kWh a day, 21 operational days a
    month. The catalogue's 2.4 kWh a day is this table's; its days were the engine's 365.
  - Table 6 p.25 and its footnote, a freezer-based ice and cold-drinks business: 180 W, 0.36 kWh a
    day, operated 24 days a month. The chest freezer's days were the engine's 365; the ice maker's
    read 25 days a month, which the page does not say. The page gives no ice output.
- Prevalence per 1,000 households: no published source gives it for any activity. The weights keep
  their values and are tagged assumed; the counts they came from are named.

The daily energy of a case that runs on fewer days than the year is carried as its year's average
day, so the year's energy is the days' and the hourly day keeps its shape.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from gisele.core.params import Param, param, resolve
from gisele.core.types import Tag

CODE_VERSION = "productive-sources-bp3/1"
SWITCH = "block4.productive_sources_bp3"
E4I = (
    "E4I and NREL 2018, "
    "https://www.energy4impact.org/sites/default/files/2024-09/productive_use_of_energy_in_african_micro-grids.pdf"
)
WEIGHTS_NOTE = (
    "Assumed: no published source gives productive users per 1,000 "
    "households for any activity; the value is kept from "
)
# (activity, operating days a year, the page, the case's daily kWh basis)
DAYS: dict[str, tuple[float, str]] = {
    "egg_incubator": (252.0, "E4I Table 12 p.31: 21 operational days a month"),
    "chest_freezer": (288.0, "E4I Table 6 p.25, footnote: operated 24 days a month"),
    "ice_maker": (288.0, "E4I Table 6 p.25, footnote: operated 24 days a month (not 25)"),
}

IOF = (
    "INE 2021, Inquerito sobre Orcamento Familiar IOF 2019/20, Quadro 7.1 p.64: households by "
    "the main material of their walls, 2019/20, column Bloco de Cimento, 14 Dec 2026"
)
WALL_SHARE: dict[str, float] = {
    "niassa": 0.013,
    "cabo delgado": 0.053,
    "nampula": 0.117,
    "zambezia": 0.038,
    "tete": 0.045,
    "manica": 0.128,
    "sofala": 0.312,
    "inhambane": 0.222,
    "gaza": 0.382,
    "maputo provincia": 0.859,
    "maputo cidade": 0.914,
}
RURAL = 0.069
WALL_NOTE = (
    "Proxy: the share of households whose walls are cement block, a stock of existing houses, not "
    "the flow of new ones; Quadro 7.1 keeps adobe or adobe block and fired brick block (Bloco de "
    "Tijolo) in their own columns, and prints no soil-cement block. All areas by province; the "
    "national rural share, 6.9%, where the site's province is not in the table."
)

PARAMS: dict[str, Param] = {
    "productive_sources_bp3": param(
        True,
        None,
        "the operating days E4I's business cases give for the egg incubator, the chest freezer "
        "and the ice maker, and every activity's weight per 1,000 households tagged assumed. On "
        "in the release set; off, the catalogue as before.",
        sources=(E4I,),
    ),
    "brick_wall_share_by_province": param(
        {**WALL_SHARE, "rural (national)": RURAL},
        "share of households",
        WALL_NOTE,
        tag=Tag.PROXY,
        sources=(IOF,),
    ),
}
KEYS = tuple(f"block4.{k}" for k in PARAMS)


def _plain(name: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().strip()
    s = s.replace("cidade de maputo", "maputo cidade").replace("maputo city", "maputo cidade")
    return "maputo provincia" if s in ("maputo", "maputo province") else s


def wall_share(province: str | None, table: Mapping[str, float] | None = None) -> tuple[float, str]:
    """The site's block-wall share from IOF 2019/20's Quadro 7.1 and which row gave it: the
    province's all-areas share, or the national rural share where the table has no row for it."""
    rows = dict(table or WALL_SHARE)
    key = _plain(province or "")
    if key in rows:
        return float(rows[key]), f"{province}, all areas (IOF 2019/20 Quadro 7.1 p.64)"
    return RURAL, "the national rural share (IOF 2019/20 Quadro 7.1 p.64): no row for the province"


def is_on(edits: Mapping[str, Any] | None) -> bool:
    return resolve(PARAMS, edits or {}, "block4")["productive_sources_bp3"].value is True


def validate(edits: Mapping[str, Any]) -> None:
    if not isinstance(resolve(PARAMS, edits, "block4")["productive_sources_bp3"].value, bool):
        raise ValueError(f"{SWITCH} must be true or false")


def _scaled(v: float | None, share: float) -> float | None:
    return None if v is None else round(v * share, 4)


def catalogue(cat: Any) -> Any:
    """A case with a daily energy and fewer operating days carries its year's average day; one sized
    on its days (the ice maker) takes the days. The version says so."""
    from gisele.core.block4.v2.tables import Catalogue, Triple

    params = dict(cat.params)
    for act, (days, page) in DAYS.items():
        key = (act, "days_year")
        params[key] = Triple(
            low=None,
            central=days,
            high=None,
            text="",
            unit="days/yr",
            source=f"{page}",
            quality="reference",
        )
        daily = params.get((act, "daily_kwh"))
        if daily is not None:
            share = days / 365.0
            params[(act, "daily_kwh")] = replace(
                daily,
                low=_scaled(daily.low, share),
                central=_scaled(daily.central, share),
                high=_scaled(daily.high, share),
                source=f"{daily.source}; on {days:g} operating days a year ({page}), carried as "
                "the year's average day",
            )
    duty = params.get(("egg_incubator", "duty_cycle"))
    if duty is not None:
        params[("egg_incubator", "duty_cycle")] = replace(
            duty,
            low=None,
            central=1.0,
            high=None,
            source="E4I Table 12 p.31: 100 W for 24 hours, 2.40 kWh a day",
            quality="reference",
        )
    for (act, name), t in list(params.items()):
        if name == "units_per_1000_households":
            params[(act, name)] = replace(t, source=WEIGHTS_NOTE + t.source, quality="ASSUMPTION")
    return Catalogue(
        version=f"{cat.version}+bp3",
        activities=dict(cat.activities),
        params=params,
        shapes=cat.shapes,
        shape_seeds=dict(cat.shape_seeds),
    )
