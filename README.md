<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/gisele-l-horizontal-on-dark.svg">
    <img src="docs/assets/gisele-l-horizontal-on-white.svg" alt="GISEle-L" width="380">
  </picture>
</p>

<p align="center">
  Draw a village on a map and get a pre-feasibility study of a mini-grid for it,<br>
  from the roofs and roads to the plant, the network, the tariff and the report.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Licence: EUPL-1.2" src="docs/assets/badge-licence.svg"></a>
  <img alt="Status: pre-release" src="docs/assets/badge-status.svg">
  <img alt="Python 3.12" src="docs/assets/badge-python.svg">
  <a href="https://gisele.energy"><img alt="Website: gisele.energy" src="docs/assets/badge-website.svg"></a>
</p>

![How a study runs: fourteen steps from a polygon to a report, with a loop in which the price decides who connects](docs/assets/pipeline.svg)

GISEle-MG reads open data for any polygon and works out who would connect, how
much power they would use, what plant and network would serve them, what that
costs, and what price or support would pay for it. It is made for the stage
before a field visit. Every number in a study carries its source and a tag that
says whether it was measured, estimated from a public dataset or assumed.

The app, the website and the logo still show the working name GISEle-L.

It builds on the GISEle tool developed in Marco Merlo's group at Politecnico di Milano, in particular the work of Aleksandar Dimovski and Corrado Caminiti, and it sizes the plant with MicroGridsPy.

Developed by Darlain Edeme.

## What it does, in 14 steps

| | Step | What it works out |
|---:|---|---|
| 1 | Site | The place, from a polygon you draw, search for or upload |
| 2 | Context | Distance to the grid and to other mini-grids, population, wealth, land cover, hazards and the country's rules |
| 3 | Community | Every building with a class, a household count and a chance it already has power, with the roads and public facilities |
| 4 | Demand | Who connects and at which service level, hour by hour over the project's life, as a range over repeated draws |
| 5 | Productive use | The businesses found in the data and the ones the place could support, each with its own load and business case |
| 6 | Site and resource | The solar yield, the wind, biomass and small hydro on offer, and candidate plots for the plant |
| 7 | Supply | PV, battery, inverter and generator sizes, with wind, biomass or hydro where they pay |
| 8 | Network | Feeders routed along the roads, conductors, poles and transformers, checked with an AC power flow |
| 9 | Costs | Capital, running and replacement costs, line by line |
| 10 | Results map | The whole design drawn on the place |
| 11 | Business model | The cost-reflective and the affordable tariff, uptake, support per connection, cash flow and debt cover, from a planner's and an investor's view |
| 12 | Risks | Screening flags for the site and the project |
| 13 | Field plan | What a visit has to measure, ask and price, with forms for KoboToolbox and ODK |
| 14 | Report | The study as a web page and a PDF, with its sources and assumptions |

Demand, supply, network, costs and price are solved together. The price decides
who connects, who connects decides the cost, and the search repeats until both
settle. Where no price settles, the study reports the affordable price and the
support it would take.

## Quick start

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and Node.js 22.

```bash
git clone https://github.com/darlainedeme/gisele-mg.git
cd gisele-mg
uv sync                                          # Python packages, pinned
npm --prefix packages/web ci                     # web packages, pinned
npm --prefix packages/web run build              # the web app
uv run gisele serve                              # http://127.0.0.1:8765
```

Check the installation on the invented village the tests use. It needs no
network and no key:

```bash
uv run pytest -m "not network"
```

A fresh copy can't study a real place yet. [Status](#status) says why.

No step needs a key. A few optional layers use one if you have it, and
[docs/install.md](docs/install.md) lists them.

## Methods and documentation

- [docs/methods/](docs/methods/) has one page per step, with the method, its equations, its limits and its references.
- [docs/parameters.md](docs/parameters.md) lists every default with its value, unit, tag and basis. It is generated from the code.
- [docs/data-sources.md](docs/data-sources.md) lists every dataset with its version, licence and attribution.
- [docs/install.md](docs/install.md) covers installing, running and the settings.
- [docs/architecture.md](docs/architecture.md) explains how the code is organised and how a run is stored and repeated.
- [CONTRIBUTING.md](CONTRIBUTING.md) covers setting up, testing and proposing a change.

```
packages/core   the model: one module per step, typed inputs and outputs, no network access
packages/data   readers for the open datasets, licences and versions
packages/api    the server, the run engine, the report and the command line
packages/web    the web app (React, MapLibre GL, deck.gl)
library/        scripts that build the published tables, such as the productive-use catalogue
scripts/        checks and generators, such as the parameter list and the example study
tests/          tests on an invented village
```

## Data sources

The main ones are below. The full list, with versions and the attribution each
licence asks for, is in [NOTICE](NOTICE) and `docs/data-sources.md`.

| Used for | Source | Licence |
|---|---|---|
| Buildings, roads, water, borders | Overture Maps, OpenStreetMap | ODbL 1.0 |
| Places and shops | Overture Maps places | CDLA Permissive 2.0 |
| Building heights | Google Open Buildings 2.5D Temporal | CC BY 4.0 and ODbL 1.0 |
| Population and settlement type | WorldPop, GHSL | CC BY 4.0 |
| Households by district | INE Mozambique, 2017 census | INE Open License Agreement |
| Household size | Mozambique DHS 2022-23, published tables only | DHS Program terms, citation |
| Wealth | Relative Wealth Index, Data for Good at Meta | CC BY-NC 4.0 |
| Consumption and prices | World Bank PIP and WDI | CC BY 4.0 |
| Electricity access and the grid | HREA, Gridfinder, OpenStreetMap | CC BY 4.0, ODbL 1.0 |
| Settlements list | DRE Atlas (VIDA) | CC BY 4.0 |
| Schools and health units | INGD, MISAU through HDX | CC BY 4.0, CC0 1.0 |
| Solar | PVGIS 5.3, with NASA POWER as the fallback | EU reuse policy, public domain |
| Wind | Global Wind Atlas 4.0 | CC BY 4.0 |
| Rivers | HydroRIVERS, RiverATLAS | HydroSHEDS v1 licence, CC BY 4.0 |
| Crops and livestock | MapSPAM 2020, GLW4 | CC BY-SA 4.0, CC0 1.0 |
| Land cover and terrain | ESA WorldCover, Copernicus DEM | CC BY 4.0, Copernicus licence |
| Hazards | JRC flood map, IBTrACS, UCDP | CC BY 4.0, public domain, CC BY 4.0 |
| Load shapes | RAMP archetypes for rural users in Sub-Saharan Africa | CC BY 4.0 |

The Relative Wealth Index is for non-commercial use, and a study's wealth
scores and affordable tariff are derived from it, so those results are for
research use.

## Lineage and credits

- The low-voltage network engine (feeder partition, routing and conductor sizing) is Aleksandar Dimovski's, published with Corrado Caminiti and others at [ICCEP 2025](https://doi.org/10.1109/ICCEP65222.2025.11143768). It was ported from [gisele-local](https://github.com/darlainedeme/gisele-local) v0.7.2 (MIT) and extended here with transformers, unbalance, motor starts and conductor datasheets.
- The fast supply model started from the same repository. Its solver is [HiGHS](https://highs.dev).
- [MicroGridsPy](https://github.com/MicroGridsPy/MicroGridsPy) 2.1 (EUPL-1.2) sizes the plant. Its model equations are upstream's code at a pinned commit, run without its files or interface. It is by Nicolò Stevanato, Alessandro Onori, Riccardo Mereu, Emanuela Colombo and contributors, on the original model by Sergio Balderrama and Sylvain Quoilin.
- [RAMP](https://github.com/RAMP-project/RAMP) (EUPL-1.2) gives the load shapes, through the [archetype library](https://doi.org/10.5281/zenodo.22832973) by Nicolò Stevanato (2026) for homes, clinics and schools, and through shapes generated once for each productive activity.
- [pandapower](https://www.pandapower.org) (BSD-3-Clause) solves the AC power flow.

## Status

This is a pre-release, version 0.1.0. Nothing has been released yet.

**A fresh copy can't yet study a real place.** It installs, its tests pass but
for one known failure (point 20 of [RELEASE_BLOCKERS.md](RELEASE_BLOCKERS.md))
and the app opens, but a study of a real polygon gets no country and stops at
the buildings. Two things are missing:

- The map layers a study starts from (borders, buildings, population, the grid) are prepared once per country and kept in a store that has no public address yet.
- Without that store the tool falls back to Overture's own files. It is pinned to the release of 23 September 2026, which Overture no longer serves.

Once the store has a public address, its place is one setting, `GISELE_DATA_URL`.
Until then a fresh copy is for reading the code, running the tests and following
the method on the invented village.

What else to know:

- This repository holds the engine and web app of the demo build, with the 14 steps working and tests on an invented village.
- The demo build runs at [app.gisele.energy](https://app.gisele.energy) and opens with an access key. Mozambique is the first country.
- Planned next are a public address for the prepared map layers, a first tagged release with a DOI, and a review of the defaults country by country. Classifying buildings from imagery and drafting report text with an AI model are also planned. No AI model runs in this version, and every number comes from deterministic code.

What to expect from the results: they screen places before a visit and don't
replace a field survey. Many unit costs and behaviour parameters are still
placeholders. Each one is tagged as assumed on the page where it is used and
listed in `docs/parameters.md`.

## How to cite

Use the "Cite this repository" button, which reads [CITATION.cff](CITATION.cff), or:

> Edeme, D. (2026). *GISEle-MG: a GIS-based pre-feasibility tool for mini-grids* (version 0.1.0) [Computer software]. https://gisele.energy

Please also cite the engines a result rests on: Dimovski et al. (2025) for the
network, MicroGridsPy for the plant sizing and Lombardi et al. (2019) for RAMP.
`CITATION.cff` has the references.

## Licence

The code is under the European Union Public Licence v. 1.2 ([LICENSE](LICENSE)).
[NOTICE](NOTICE) carries the third-party notices. Tables the project publishes
are under CC BY 4.0, except those derived from Overture and OpenStreetMap, which
stay under ODbL 1.0. Every third-party dataset keeps its own licence.

## Contact

Darlain Edeme, Politecnico di Milano, darlainirenee.edeme@polimi.it

Bugs and questions are best opened as an issue in this repository. More about the
tool is at **[gisele.energy](https://gisele.energy)**.
