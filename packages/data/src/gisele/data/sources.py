"""The dataset catalogue's code side.

This is the code side of the catalogue: what each dataset is and where its primary source lives.
The catalogue in the public bucket records the mirrors built from these sources. Adapters consult
both.
"""

from __future__ import annotations

from dataclasses import dataclass

from gisele.core.types import Mode, Tag

OVERTURE_RELEASE = "2026-09-23.0"
OVERTURE_S3 = "overturemaps-us-west-2/release"

HREA_VERSION = "v1.1"
HREA_YEARS = tuple(range(2013, 2021))
HREA_URL = (
    "https://globalnightlight.s3.amazonaws.com/HREAv1.1_COGs/{iso3}/{iso3}/"
    "{var}/{iso3}_{var}_{year}.tif"
)

WORLDPOP_RELEASE = "R2025A"
WORLDPOP_YEAR = 2025
WORLDPOP_URL = (
    "https://data.worldpop.org/GIS/Population/Global_2015_2030/{release}/{year}/"
    "{iso3}/v1/100m/constrained/{iso3l}_pop_{year}_CN_100m_{release}_v1.tif"
)

GHSL_SMOD_VERSION = "R2023A-E2020"
GHSL_SMOD_URL = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_SMOD_GLOBE_R2023A/"
    "GHS_SMOD_E2020_GLOBE_R2023A_4326_30ss/V2-0/GHS_SMOD_E2020_GLOBE_R2023A_4326_30ss_V2_0.zip"
)

# GHS-POP, 3 arc-seconds (about 100 m), epoch 2025 to sit beside WorldPop's 2025: the second gridded
# population the context page compares the twin with
GHSL_POP_VERSION = "R2023A-E2025"
GHSL_POP_TILE_URL = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_POP_GLOBE_R2023A/"
    "GHS_POP_E2025_GLOBE_R2023A_4326_3ss/V1-0/tiles/"
    "GHS_POP_E2025_GLOBE_R2023A_4326_3ss_V1_0_{tile}.zip"
)


def ghsl_pop_tiles(bounds: tuple[float, float, float, float]) -> list[str]:
    """The product's 10-degree tiles over a box: row R counted from 90 N, column C from
    180 W, both from 1 (Mozambique's box gives R11 and R12 by C22 and C23)."""
    x0, y0, x1, y1 = bounds
    rows = range(int((90.0 - y1) // 10) + 1, int((90.0 - y0) // 10) + 2)
    cols = range(int((x0 + 180.0) // 10) + 1, int((x1 + 180.0) // 10) + 2)
    return [f"R{r}_C{c}" for r in rows for c in cols]


WORLDCOVER_VERSION = "v200-2021"
WORLDCOVER_URL = (
    "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
    "ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
)

GRIDFINDER_VERSION = "1.1.1"
GRIDFINDER_URL = "https://zenodo.org/api/records/3628142/files/grid.gpkg/content"

NOMINATIM_URL = "https://nominatim.openstreetmap.org"
OSM_API_URL = "https://api.openstreetmap.org/api/0.6"


LI_NTL_VERSION = "v10"
LI_NTL_YEARS = tuple(range(1992, 2025))
LI_NTL_ARTICLE = "https://api.figshare.com/v2/articles/9828827/versions/10"
BLACK_MARBLE_VERSION = "VNP46A4-C2"
BLACK_MARBLE_YEARS = tuple(range(2012, 2026))
BLACK_MARBLE_URL = "https://ladsweb.modaps.eosdis.nasa.gov/archive/allData/5200/VNP46A4/{year}/001/"
GHSL_EPOCHS = tuple(range(1975, 2035, 5))
GHSL_PROJECTED_FROM = 2025  # GHSL R2023A's 2025 and 2030 epochs are projections
GHSL_POP_EPOCHS = (2020, 2025, 2030)
GHSL_R2023A = "R2023A"
GHSL_TILE_URL = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_{kind}_GLOBE_R2023A/"
    "GHS_{kind}_E{epoch}_GLOBE_R2023A_4326_3ss/V1-0/tiles/"
    "GHS_{kind}_E{epoch}_GLOBE_R2023A_4326_3ss_V1_0_R{row}_C{col}.zip"
)
WORLDPOP_SERIES_YEARS = tuple(range(2015, 2031))
WORLDPOP_AGESEX_YEAR = 2025
WORLDPOP_AGESEX_URL = (
    "https://data.worldpop.org/GIS/AgeSex_structures/Global_2015_2030/{release}/{year}/"
    "{iso3}/v1/100m/constrained/{iso3l}_{sex}_{age:02d}_{year}_CN_100m_{release}_v1.tif"
)
WORLDPOP_AGES = (0, 1, *range(5, 95, 5))
OB_TEMPORAL_VERSION = "v1"
OB_TEMPORAL_YEARS = tuple(range(2016, 2024))
OB_TEMPORAL_BUCKET = "https://storage.googleapis.com/open-buildings-temporal-data/v1"
WPP_VERSION = "WPP2024"
WPP_URL = (
    "https://population.un.org/wpp/assets/Excel%20Files/1_Indicator%20(Standard)/CSV_FILES/"
    "WPP2024_TotalPopulationBySex.csv.gz"
)


@dataclass(frozen=True)
class Source:
    dataset_id: str
    title: str
    mode: Mode
    licence: str
    attribution: str
    homepage: str
    tag: Tag = Tag.PROXY
    needs_key: bool = False


_OVERTURE_ATTR = "© OpenStreetMap contributors, Overture Maps Foundation"

# HydroSHEDS v1's required attribution (Exhibit B of its licence, HydroSHEDS TechDoc v1.4, Appendix
# A), with the tool's name where the statement leaves it blank. It goes with every copy of a
# HydroSHEDS cut and on every page and report that shows a reach
HYDROSHEDS_ATTRIBUTION = (
    "This product GISEle-L incorporates data from the HydroSHEDS version 1 database which is "
    "\u00a9 World Wildlife Fund, Inc. (2006-2022) and has been used herein under license. WWF "
    "has not evaluated the data as altered and incorporated within GISEle-L, and therefore "
    "gives no warranty regarding its accuracy, completeness, currency or suitability for any "
    "particular purpose. Portions of the HydroSHEDS v1 database incorporate data which are "
    "the intellectual property rights of \u00a9 USGS (2006-2008), NASA (2000-2005), ESRI "
    "(1992-1998), CIAT (2004-2006), UNEP-WCMC (1993), WWF (2004), Commonwealth of Australia "
    "(2007), and Her Royal Majesty and the British Crown and are used under license. The "
    "HydroSHEDS v1 database and more information are available at https://www.hydrosheds.org."
)

# RiverATLAS v1.0's attribution in the form the HydroATLAS TechDoc v1.0 (section 4.4) asks for: each
# attribute's own source, then RiverATLAS (Linke et al. 2019). Only groups H01 and P03 come in; the
# reaches stay HydroSHEDS', so HYDROSHEDS_ATTRIBUTION goes with them wherever a reach shows
RIVERATLAS_CITATION = (
    "Linke, S., Lehner, B., Ouellet Dallaire, C., Ariwi, J., Grill, G., Anand, M., Beames, P., "
    "Burchard-Levine, V., Maxwell, S., Moidu, H., Tan, F., Thieme, M. (2019). Global "
    "hydro-environmental sub-basin and river reach characteristics at high spatial resolution. "
    "Scientific Data 6: 283. https://doi.org/10.1038/s41597-019-0300-6"
)
RIVERATLAS_ATTRIBUTION = (
    "Natural discharge data from WaterGAP v2.2 (D\u00f6ll et al. 2003) and stream gradient "
    "data from EarthEnv-DEM90 (Robinson et al. 2014) have been used in the spatial format as "
    "provided by RiverATLAS v1.0 (Linke et al. 2019), CC BY 4.0, "
    "https://www.hydrosheds.org/hydroatlas"
)

# The Global Wind Atlas's own attribution for the release the mirrored folders read
# (`country_tifs_v4`, GWA's terms of use, read 4 Nov 2026), never relabelled: the mirror refuses a
# folder of another release until this names it
GWA_RELEASE = "4"
GWA_ATTRIBUTION = (
    "Data obtained from the Global Wind Atlas version 4.0, a free, web-based application "
    "developed, owned and operated by the Technical University of Denmark (DTU). The Global "
    "Wind Atlas version 4.0 is released in partnership with the World Bank Group, utilizing "
    "data provided by Vortex, using funding provided by the Energy Sector Management "
    "Assistance Program (ESMAP). For additional information: https://globalwindatlas.info"
)

SOURCES: dict[str, Source] = {
    s.dataset_id: s
    for s in (
        Source(
            "minigrids",
            "Existing and planned mini-grids",
            Mode.MIRROR,
            "CC0-1.0",
            "World Bank Group, NRECA and KPLC (Kenya); each point carries its own licence",
            "https://energydata.info/dataset/kenya-overview-of-off-grid-electricity-service-areas",
        ),
        Source(
            "overture-buildings",
            "Overture buildings",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR + ", Microsoft, Google, Esri Community Maps",
            "https://docs.overturemaps.org/guides/buildings/",
        ),
        Source(
            "overture-segments",
            "Overture transportation segments",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR,
            "https://docs.overturemaps.org/guides/transportation/",
        ),
        Source(
            "overture-places",
            "Overture places",
            Mode.MIRROR,
            "CDLA-Permissive-2.0",
            "Overture Maps Foundation, Meta, Microsoft and other place sources",
            "https://docs.overturemaps.org/guides/places/",
        ),
        Source(
            "overture-division-areas",
            "Overture division areas",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR,
            "https://docs.overturemaps.org/guides/divisions/",
        ),
        Source(
            "overture-infrastructure",
            "Overture base infrastructure (OSM power features)",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR,
            "https://docs.overturemaps.org/guides/base/",
        ),
        Source(
            "overture-land-use",
            "Overture base land use (protected areas)",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR,
            "https://docs.overturemaps.org/guides/base/",
        ),
        Source(
            "overture-water",
            "Overture base water",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR,
            "https://docs.overturemaps.org/guides/base/",
        ),
        Source(
            "hrea-lightscore",
            "HREA settlement electrification likelihood (lightscore)",
            Mode.CLOUD,
            "CC-BY-4.0",
            "Min, B. et al., High Resolution Electricity Access (HREA), University of Michigan",
            "https://hrea.isr.umich.edu/",
        ),
        Source(
            "worldpop-pop-100m",
            "WorldPop Global2 constrained population, 100 m",
            Mode.MIRROR,
            "CC-BY-4.0",
            "WorldPop (www.worldpop.org), University of Southampton",
            "https://hub.worldpop.org/",
        ),
        Source(
            "ghsl-smod",
            "GHSL settlement model (degree of urbanisation), 1 km",
            Mode.MIRROR,
            "CC-BY-4.0",
            "European Commission, Joint Research Centre, GHS-SMOD R2023A",
            "https://ghsl.jrc.ec.europa.eu/",
        ),
        Source(
            "gisele-homesteads",
            "Homesteads per building: the household compounds the twin counts",
            Mode.PRECOMPUTE,
            "ODbL-1.0",
            "GISEle-L homesteads from the precompute (Overture buildings, ODbL), GHSL SMOD, "
            "WorldPop and INE's 2017 census. This product was adapted from the Statistical "
            "Office of Mozambique's information, which is licensed under the National "
            "Institute of statistic's Open License Agreement",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.PROXY,
        ),
        Source(
            "gisele-household-check",
            "The household rules' national check: households each rule implies against the census",
            Mode.MIRROR,
            "ODbL-1.0",
            "GISEle-L national check from the precompute (Overture buildings, ODbL) and the "
            "homestead tables, against INE's 2017 census grown to 2025. This product was "
            "adapted from the Statistical Office of Mozambique's information, which is "
            "licensed under the National Institute of statistic's Open License Agreement",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.PROXY,
        ),
        # the homestead calibration; INE's licence asks for this notice on every value-added product
        Source(
            "ine-districts-2017",
            "Households and private-dwelling population by district, 2017 census, INE",
            Mode.MIRROR,
            "INE Open License Agreement (attribution)",
            "This product was adapted from the Statistical Office of Mozambique's information, "
            "which is licensed under the National Institute of statistic's Open License "
            "Agreement. INE, IV RGPH 2017, Quadros 7, 52 and 3",
            "https://www.ine.gov.mz/web/guest/censo-2017",
            tag=Tag.MEASURED,
        ),
        Source(
            "ine-provinces-2017",
            "Households and private-dwelling population by province and residence, 2017 census",
            Mode.MIRROR,
            "INE Open License Agreement (attribution)",
            "This product was adapted from the Statistical Office of Mozambique's information, "
            "which is licensed under the National Institute of statistic's Open License "
            "Agreement. INE, IV RGPH 2017, Quadros 7 and 52",
            "https://www.ine.gov.mz/web/guest/censo-2017",
            tag=Tag.MEASURED,
        ),
        Source(
            "ine-projections",
            "Projected population by province and residence, 2017 to 2050, INE",
            Mode.MIRROR,
            "INE Open License Agreement (attribution)",
            "This product was adapted from the Statistical Office of Mozambique's information, "
            "which is licensed under the National Institute of statistic's Open License "
            "Agreement. INE, Projecções da população 2017-2050",
            "https://www.ine.gov.mz/web/guest/censo-2017",
            tag=Tag.PROXY,
        ),
        Source(
            "ghsl-pop-100m",
            "GHSL population grid (GHS-POP), 3 arc-seconds, epoch 2025",
            Mode.MIRROR,
            "CC-BY-4.0",
            "European Commission, Joint Research Centre, GHS-POP R2023A",
            "https://ghsl.jrc.ec.europa.eu/",
        ),
        Source(
            "meta-rwi",
            "Relative Wealth Index, 2.4 km (zoom-14 tiles)",
            Mode.CLOUD,
            "CC-BY-NC-4.0",
            "Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock (2022), Microestimates "
            "of wealth for all low- and middle-income countries, PNAS 119(3) e2113658119",
            "https://data.humdata.org/dataset/relative-wealth-index",
        ),
        Source(
            "tile-households-z14",
            "Residential buildings and households per zoom-14 tile, all and rural",
            Mode.MIRROR,
            "ODbL-1.0",
            _OVERTURE_ATTR + "; WorldPop (www.worldpop.org), University of Southampton, for the "
            "persons; GHSL SMOD R2023A (European Commission, JRC); GISEle-L precompute",
            "https://github.com/darlainedeme/gisele-mg",
        ),
        Source(
            "pip-quantiles",
            "Consumption per person by percentile, World Bank PIP (2017 PPP)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "World Bank, Poverty and Inequality Platform (pip.worldbank.org), from each "
            "country's national consumption survey as PIP lists it, named in each row's survey "
            "column and, with its producer, in the country's dataset card",
            "https://pip.worldbank.org/",
            tag=Tag.MEASURED,
        ),
        Source(
            "income-prices",
            "PPP factor and consumer prices that carry PIP's dollars to local prices",
            Mode.MIRROR,
            "CC-BY-4.0",
            "World Bank, PIP and World Development Indicators (FP.CPI.TOTL)",
            "https://data.worldbank.org/",
            tag=Tag.MEASURED,
        ),
        Source(
            "household-size",
            "Households by number of members and the mean, DHS",
            Mode.MIRROR,
            "DHS Program terms of use (free, with citation)",
            "The DHS Program, ICF: Mozambique DHS 2022-23, through the DHS Program API",
            "https://api.dhsprogram.com/",
            tag=Tag.MEASURED,
        ),
        Source(
            "esa-worldcover",
            "ESA WorldCover 10 m",
            Mode.MIRROR,
            "CC-BY-4.0",
            "© ESA WorldCover project 2021, contains modified Copernicus Sentinel data (2021)",
            "https://esa-worldcover.org/",
        ),
        Source(
            "grid-lines",
            "Grid lines by voltage and status (national GeoParquet)",
            Mode.MIRROR,
            "ODbL-1.0 (OSM part), CC-BY-4.0 (gridfinder part)",
            _OVERTURE_ATTR + "; Arderne et al. 2020, gridfinder",
            "https://doi.org/10.5281/zenodo.3628142",
        ),
        Source(
            "grid-planned",
            "Dated planned grid lines and substations (national GeoParquet)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "World Bank Group; Uganda Energy Sector GIS Working Group (GIZ)",
            "https://energydata.info/",
        ),
        Source(
            "grid-planned-tiles",
            "Planned grid lines and substations as vector tiles (PMTiles)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "World Bank Group; Uganda Energy Sector GIS Working Group (GIZ)",
            "https://energydata.info/",
        ),
        # block 10's hazard layers, in their own catalogue namespace (gisele.data.risks)
        Source(
            "jrc-flood-rp100",
            "JRC Global Flood Hazard map, 100-year return period, flood depth, about 1 km",
            Mode.MIRROR,
            "CC-BY-4.0",
            "European Commission, Joint Research Centre (2016): Flood hazard map of the "
            "World, 100-year return period (Dottori et al.)",
            "https://data.jrc.ec.europa.eu/collection/id-0054",
        ),
        Source(
            "ucdp-ged",
            "UCDP Georeferenced Event Dataset, global release 26.1 and candidate events",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Uppsala Conflict Data Program: Sundberg and Melander (2013); Davies, Pettersson "
            "and Öberg (2025), UCDP GED version 26.1 and candidate events",
            "https://ucdp.uu.se/downloads/",
        ),
        Source(
            "ibtracs-si",
            "IBTrACS v04r01 tropical cyclone best tracks, South Indian basin",
            Mode.MIRROR,
            "public-domain",
            "Knapp et al. (2010); Gahtan et al. (2024), IBTrACS v04r01, NOAA National "
            "Centers for Environmental Information",
            "https://www.ncei.noaa.gov/products/international-best-track-archive",
        ),
        Source(
            "findex-2025",
            "Global Findex Database: mobile money and any account, % of people aged 15 and over ",
            Mode.MIRROR,
            "CC-BY-4.0",
            "World Bank, Global Findex Database (source 28, last updated 2025-10-06)",
            "https://www.worldbank.org/en/publication/globalfindex",
            tag=Tag.PROXY,
        ),
        Source(
            "iom-dtm-moz-r23",
            "IOM DTM Mozambique, Mobility Tracking Assessment round 23, by district",
            Mode.MIRROR,
            "CC-BY-4.0",
            "International Organization for Migration (IOM), Jan 2026. DTM Mobility Tracking "
            "Assessment. IOM, Mozambique",
            "https://data.humdata.org/dataset/mozambique-displacement-data-baseline-assessment-"
            "northern-mozambique-crisis-iom-dtm",
            tag=Tag.MEASURED,
        ),
        Source(
            "opencellid",
            "OpenCelliD cell positions, by mobile country code",
            Mode.MIRROR,
            "CC-BY-SA-4.0",
            "OpenCelliD Project (Unwired Labs), https://opencellid.org, licensed under CC BY-SA "
            "4.0; shown with this attribution and kept out of the tool's CC BY artefacts",
            "https://opencellid.org/downloads.php",
            tag=Tag.PROXY,
        ),
        Source(
            "map-health-motorised",
            "Travel time to health care, motorised (Malaria Atlas Project, 2020)",
            Mode.MIRROR,
            "CC-BY-3.0",
            "Weiss, D. J. et al. (2020), Global maps of travel time to healthcare facilities, "
            "Nature Medicine 26, 1835-1838; Malaria Atlas Project, https://malariaatlas.org",
            "https://data.malariaatlas.org",
            tag=Tag.PROXY,
        ),
        Source(
            "map-health-walking",
            "Travel time to health care, walking only (Malaria Atlas Project, 2020)",
            Mode.MIRROR,
            "CC-BY-3.0",
            "Weiss, D. J. et al. (2020), Global maps of travel time to healthcare facilities, "
            "Nature Medicine 26, 1835-1838; Malaria Atlas Project, https://malariaatlas.org",
            "https://data.malariaatlas.org",
            tag=Tag.PROXY,
        ),
        Source(
            "wpdx-basic",
            "Water Point Data Exchange, WPdx-Basic",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Water Point Data Exchange (WPdx), https://www.waterpointdata.org, WPdx-Basic "
            "(jfkt-jmqa), with each point's original source (Village Water, Cowater, OCHA and "
            "others) carried in its row",
            "https://data.waterpointdata.org/dataset/Water-Point-Data-Exchange-WPdx-Basic-/jfkt-jmqa",
            tag=Tag.PROXY,
        ),
        Source(
            "iati-dportal",
            "IATI activities with a point location, through d-portal",
            Mode.MIRROR,
            "per publisher (IATI Registry)",
            "International Aid Transparency Initiative (IATI) data, published by each "
            "activity's reporting organisation under its own licence (named in its row), read "
            "through d-portal.org",
            "https://d-portal.org",
            tag=Tag.PROXY,
        ),
        Source(
            "gisele-precompute",
            "Per-building and per-cell attributes (H3 res 8), partitioned by H3 res 5",
            Mode.PRECOMPUTE,
            "ODbL-1.0",
            "GISEle-L precompute from " + _OVERTURE_ATTR + ", HREA, WorldPop and gridfinder",
            "https://github.com/darlainedeme/gisele-mg",
        ),
        Source(
            "grid-lines-tiles",
            "Grid lines and power points as vector tiles (PMTiles), from the grid-lines extract",
            Mode.MIRROR,
            "ODbL-1.0 (OSM part), CC-BY-4.0 (gridfinder part)",
            _OVERTURE_ATTR + "; Arderne et al. 2020, gridfinder",
            "https://doi.org/10.5281/zenodo.3628142",
        ),
        Source(
            "gridfinder",
            "Gridfinder predicted medium-voltage network",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Arderne, C., Zorn, C., Nicolas, C., Koks, E.E. (2020), Scientific Data 7, 19",
            "https://doi.org/10.5281/zenodo.3628142",
        ),
        Source(
            "nominatim",
            "Nominatim geocoder (OpenStreetMap)",
            Mode.API,
            "ODbL-1.0",
            "© OpenStreetMap contributors, geocoding by Nominatim",
            "https://nominatim.org/",
        ),
        Source(
            "country-table",
            "GISEle-L country table",
            Mode.MIRROR,
            "CC-BY-4.0",
            "GISEle-L, country_table_v0.csv and the sources it cites",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.DEFAULT,
        ),
        Source(
            "productive-use-types",
            "GISEle-L productive-use types: sixteen types with loads and hourly shapes",
            Mode.MIRROR,
            "CC-BY-4.0",
            "GISEle-L, library/productive_use_types.py (placeholders; sources to check per row)",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.DEFAULT,
        ),
        Source(
            "cost-catalogue",
            "GISEle-L unit-cost catalogue: supply, network, connections, soft costs, opex, "
            "lifetimes and grid extension, low, central and high",
            Mode.MIRROR,
            "CC-BY-4.0",
            "GISEle-L, cost_catalogue_v9.csv; placeholders where no source is confirmed, the "
            "source to check is named per row",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.DEFAULT,
        ),
        Source(
            "dre-atlas-settlements",
            "DRE Atlas settlements (VIDA, 2025 release)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Distributed Renewable Energy (DRE) Atlas, produced by VIDA, commissioned and "
            "funded by ESMAP, the World Bank and IFC; published on Source Cooperative "
            "(vida/dre-atlas)",
            "https://source.coop/vida/dre-atlas",
        ),
        Source(
            "misau-health-facilities",
            "Mozambique master health facility list (MISAU, SIS-MA)",
            Mode.MIRROR,
            "CC0-1.0",
            "Ministério da Saúde de Moçambique (MISAU), master health facility list from the "
            "SIS-MA health information system; published by OCHA Mozambique on the "
            "Humanitarian Data Exchange (mozambique-health-facilities)",
            "https://data.humdata.org/dataset/mozambique-health-facilities",
        ),
        Source(
            "ingd-schools",
            "Mozambique national school network (INGD-CENOE, Rede Escolar)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Instituto Nacional de Gestão e Redução do Risco de Desastres (INGD), CENOE, "
            "Mozambique school network (Rede Escolar); published by OCHA Mozambique on the "
            "Humanitarian Data Exchange (mozambique-school-data), CC BY",
            "https://data.humdata.org/dataset/mozambique-school-data",
        ),
        Source(
            "global-wind-atlas",
            "Global Wind Atlas, mean wind speed at 50 m (screening flag)",
            Mode.MIRROR,
            "CC-BY-4.0",
            GWA_ATTRIBUTION,
            "https://globalwindatlas.info/",
        ),
        Source(
            "global-wind-atlas-10m",
            "Global Wind Atlas, mean wind speed at 10 m (with the 50 m layer)",
            Mode.MIRROR,
            "CC-BY-4.0",
            GWA_ATTRIBUTION,
            "https://globalwindatlas.info/",
        ),
        Source(
            "hydrorivers",
            "HydroRIVERS v1.0, river reaches with their mean discharge (cut to the country and "
            "kept in the private bucket, never published)",
            Mode.MIRROR,
            "HydroSHEDS-v1-License (WWF): free for commercial and non-commercial use; no "
            "stand-alone distribution",
            HYDROSHEDS_ATTRIBUTION,
            "https://www.hydrosheds.org/products/hydrorivers",
        ),
        Source(
            "riveratlas",
            "RiverATLAS v1.0 (HydroATLAS), the reaches' natural discharge (group H01: the "
            "long-term mean and the lowest and highest month) and stream gradient (group P03), "
            "joined to HydroRIVERS by reach ID (cut to the country and kept in the private "
            "bucket, never published)",
            Mode.MIRROR,
            "CC-BY-4.0 (HydroATLAS's collective database; groups H01, WaterGAP v2.2, and P03, "
            "EarthEnv-DEM90, each CC BY 4.0 in its own right; the reaches stay under the "
            "HydroSHEDS v1 licence)",
            RIVERATLAS_ATTRIBUTION,
            "https://www.hydrosheds.org/hydroatlas",
        ),
        Source(
            "osm-way-history",
            "OpenStreetMap API: the power ways at a point and their version history (dates)",
            Mode.API,
            "ODbL-1.0",
            "© OpenStreetMap contributors",
            "https://wiki.openstreetmap.org/wiki/API_v0.6",
        ),
        Source(
            "pvgis",
            "PVGIS hourly PV simulation, typical meteorological year and horizon (v5.3)",
            Mode.API,
            "PVGIS reuse policy (EU Commission Decision 2011/833/EU), acknowledgement",
            "PVGIS \u00a9 European Union, 2001-2026, EU Joint Research Centre",
            "https://joint-research-centre.ec.europa.eu/"
            "photovoltaic-geographical-information-system-pvgis_en",
        ),
        Source(
            "nasa-power",
            "NASA POWER hourly irradiance and temperature (fallback for PVGIS), and the hourly "
            "wind speed at 50 m, WS50M (the wind reading's hours where the solar year is NASA "
            "POWER's)",
            Mode.API,
            "public domain, acknowledgement requested",
            "Data from the NASA Langley Research Center (LaRC) POWER Project, funded through the "
            "NASA Earth Science/Applied Science Program",
            "https://power.larc.nasa.gov/",
        ),
        Source(
            "global-solar-atlas",
            "Global Solar Atlas 2.0, annual PVOUT and GHI (sanity check)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Global Solar Atlas 2.0, a free, web-based application developed and operated by "
            "Solargis s.r.o. on behalf of the World Bank Group, using Solargis data, with "
            "funding by ESMAP",
            "https://globalsolaratlas.info/",
        ),
        Source(
            "copernicus-dem-glo30",
            "Copernicus DEM GLO-30 (30 m), for slope",
            Mode.CLOUD,
            "Copernicus DEM licence (free, with attribution)",
            "\u00a9 DLR e.V. 2010-2014 and \u00a9 Airbus Defence and Space GmbH 2014-2018, "
            "provided under COPERNICUS by the European Union and ESA; all rights reserved",
            "https://registry.opendata.aws/copernicus-dem/",
        ),
        Source(
            "open-buildings-25d-temporal",
            "Google Open Buildings 2.5D Temporal, building height (0.5 m pixels, ~4 m effective)",
            Mode.CLOUD,
            "CC-BY-4.0 and ODbL-1.0",
            "Google Open Buildings 2.5D Temporal (Sirko et al. 2023, High-Resolution Building "
            "and Road Detection from Sentinel-2), Google Research",
            "https://sites.research.google/gr/open-buildings/temporal/",
        ),
        Source(
            "io-lulc-annual",
            "Impact Observatory 10 m annual land use and land cover (9-class), 2017 to 2024",
            Mode.CLOUD,
            "CC-BY-4.0",
            "Impact Observatory, Microsoft and Esri, 10 m annual land use and land cover "
            "(9-class) v02 (Karra et al. 2021, Global land use/land cover with Sentinel 2 and "
            "deep learning, IGARSS)",
            "https://www.impactobservatory.com/global_maps",
        ),
        Source(
            "hansen-gfc",
            "Hansen Global Forest Change v1.11: tree cover 2000 and loss year 2001 to 2023",
            Mode.CLOUD,
            "CC-BY-4.0",
            "Hansen, M. C., Potapov, P. V., Moore, R. et al. (2013), High-Resolution Global "
            "Maps of 21st-Century Forest Cover Change, Science 342, 850-853; data "
            "GFC-2023-v1.11, University of Maryland",
            "https://storage.googleapis.com/earthenginepartners-hansen/GFC-2023-v1.11/download.html",
        ),
        Source(
            "glad-glclu",
            "GLAD Global Land Cover and Land Use 2000 to 2020 v2, every 5 years, 30 m",
            Mode.CLOUD,
            "CC-BY-4.0",
            "Potapov, P., Hansen, M. C., Pickens, A. et al. (2022), The global 2000-2020 land "
            "cover and land use change dataset derived from the Landsat archive: first "
            "results, Front. Remote Sens. 3: 856903; GLAD, University of Maryland",
            "https://storage.googleapis.com/earthenginepartners-hansen/GLCLU2000-2020/v2/download.html",
        ),
        Source(
            "ramp-archetypes",
            "RAMP load-demand archetypes for rural users in Sub-Saharan Africa, hourly (v1.0.0)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Stevanato, N. (2026), Load-demand archetypes for rural users in Sub-Saharan "
            "Africa, v1.0.0, Zenodo, doi 10.5281/zenodo.22832973 (data CC BY 4.0, code "
            "EUPL-1.2); method: Stevanato, Sangiorgio, Mereu and Colombo, 2023 IEEE PES/IAS "
            "PowerAfrica, doi 10.1109/POWERAFRICA57932.2023.10363287; RAMP: Lombardi et al. "
            "(2019), Energy 177, 433-444",
            "https://doi.org/10.5281/zenodo.22832973",
        ),
        # productive use v2: the artefacts and the datasets its geography engine reads. None enters
        # a run's key: the preview is outside the run
        Source(
            "productive-catalogue",
            "GISEle-L productive-use catalogue v2: 37 activities, parameters with their source "
            "and quality tag, RAMP hourly shapes",
            Mode.MIRROR,
            "CC-BY-4.0",
            "GISEle-L, library/productive_catalogue_v2.py, from the productive-use literature "
            "review of 28 Sept 2026; shapes generated with RAMP (rampdemand "
            "0.5.2, EUPL-1.2, Lombardi et al. 2019)",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.DEFAULT,
        ),
        Source(
            "productive-criteria",
            "GISEle-L productive-use criteria v2: criteria, normalising functions, gates, "
            "weights, placement and the seven archetypes",
            Mode.MIRROR,
            "CC-BY-4.0",
            "GISEle-L, library/productive_criteria_v2.py",
            "https://github.com/darlainedeme/gisele-mg",
            tag=Tag.DEFAULT,
        ),
        Source(
            "productive-cells",
            "GISEle-L productive-use precompute per H3 cell (res 7): travel time to towns of "
            "10,000, 20,000, 50,000 and 100,000 over the road network, and economic mass",
            Mode.PRECOMPUTE,
            "ODbL-1.0",
            "GISEle-L, derived from Overture transportation (ODbL, "
            + _OVERTURE_ATTR
            + "), the DRE Atlas settlements (VIDA, ESMAP and IFC, CC BY 4.0) and the CCG "
            "downscaled economic activity (Schlosser and Russell 2026, CC BY 4.0)",
            "https://github.com/darlainedeme/gisele-mg",
        ),
        Source(
            "productive-fishing-rank",
            "GISEle-L national ranking of fishing settlements: the fishing archetype's trigger "
            "and strength terms for every DRE Atlas settlement within 2 km of fishable water",
            Mode.PRECOMPUTE,
            "ODbL-1.0",
            "GISEle-L, derived from Overture water, infrastructure, places and buildings (ODbL "
            "and CDLA Permissive 2.0, "
            + _OVERTURE_ATTR
            + "), the DRE Atlas settlements (VIDA, ESMAP and IFC, CC BY 4.0) and AfTS-Db ports "
            "(Colombo et al. 2026, CC BY 4.0)",
            "https://github.com/darlainedeme/gisele-mg",
        ),
        Source(
            "productive-calendar",
            "Mozambique seasonal calendar by zone (planting, green and main harvest)",
            Mode.MIRROR,
            "FEWS NET data and information use and attribution policy (reuse with attribution, "
            "the requirement passed on)",
            "Famine Early Warning Systems Network, Mozambique Seasonal Calendar (October 2024), "
            "https://fews.net/southern-africa/mozambique; terms "
            "https://help.fews.net/fdp/data-and-information-use-and-attribution-policy. FEWS NET "
            "does not endorse this use",
            "https://fews.net/southern-africa/mozambique",
        ),
        Source(
            "ccg-economic-activity",
            "Downscaled Spatial Economic Activity for Africa (pre-release v1, H3 res 7)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Schlosser, I. and Russell, T. (2026), Downscaled Spatial Economic Activity for "
            "Africa, pre-release, Zenodo, doi 10.5281/zenodo.19354168, Oxford ECI, CCG programme",
            "https://doi.org/10.5281/zenodo.19354168",
        ),
        Source(
            "afts-ports",
            "African Transport Systems Database: maritime ports and inland ports and docking "
            "sites (nodes)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Colombo et al. (2026), The African Transport Systems Database, Zenodo, doi "
            "10.5281/zenodo.17861120, CCG programme; derived in part from OpenStreetMap (ODbL)",
            "https://doi.org/10.5281/zenodo.17861120",
        ),
        Source(
            "mapspam-2020",
            "MapSPAM 2020 v2r2: crop production by crop, 5 arc-minutes",
            Mode.MIRROR,
            "CC-BY-SA-4.0",
            "International Food Policy Research Institute (IFPRI) (2024), Global Spatially-"
            "Disaggregated Crop Production Statistics Data for 2020 Version 2.0 Release 2, "
            "Harvard Dataverse, doi 10.7910/DVN/SWPENT, version 6. This data was provided by "
            "the International Food Policy Research Institute (IFPRI). IFPRI bears no "
            "responsibility for the analyses or interpretations of the data presented here.",
            "https://doi.org/10.7910/DVN/SWPENT",
        ),
        Source(
            "glw4",
            "Gridded Livestock of the World 4: cattle 2015, 5 arc-minutes",
            Mode.MIRROR,
            "CC0-1.0",
            "Gilbert, M. et al. (2022), Global cattle distribution in 2015 (5 minutes of arc), "
            "FAO, Harvard Dataverse, doi 10.7910/DVN/LHBICE",
            "https://doi.org/10.7910/DVN/LHBICE",
        ),
        Source(
            "ggcmi-crop-calendar",
            "GGCMI Phase 3 crop calendar, rainfed, 0.5 degrees",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Jaegermeyr, J. et al. (2021), GGCMI Phase 3 crop calendar, Zenodo, doi "
            "10.5281/zenodo.5062513",
            "https://doi.org/10.5281/zenodo.5062513",
        ),
        Source(
            "ntl-li-harmonised",
            "Harmonised DMSP and VIIRS night lights, 1 km, annual (Li et al. 2020, v10)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Li, X., Zhou, Y., Zhao, M., Zhao, X. (2020), A harmonized global nighttime light "
            "dataset 1992-2018, Scientific Data 7, 168; figshare doi 10.6084/m9.figshare.9828827 "
            "(v10, 1992 to 2024)",
            "https://doi.org/10.6084/m9.figshare.9828827",
        ),
        Source(
            "ntl-black-marble",
            "NASA Black Marble VNP46A4 annual night-time radiance, 500 m (collection 2)",
            Mode.MIRROR,
            "NASA Earth science data, no restrictions on reuse, citation requested",
            "Román, M.O. et al. (2018), NASA's Black Marble nighttime lights product suite, "
            "Remote Sensing of Environment 210, 113-143; VNP46A4 from NASA LAADS DAAC, "
            "doi 10.5067/VIIRS/VNP46A4.002",
            "https://ladsweb.modaps.eosdis.nasa.gov/missions-and-measurements/products/VNP46A4/",
        ),
        Source(
            "ntl-join",
            "Quantile maps from Black Marble radiance to the Li DN scale, per overlap year",
            Mode.MIRROR,
            "CC-BY-4.0",
            "GISEle-L, derived from Li et al. (2020, v10) and NASA Black Marble VNP46A4",
            "https://github.com/darlainedeme/gisele-mg",
        ),
        Source(
            "ghsl-built-s",
            "GHSL built-up surface, 100 m, epochs 1975 to 2030 (2025 and 2030 projected)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Pesaresi, M., Politis, P. (2023): GHS-BUILT-S R2023A, GHS built-up surface grid, "
            "multitemporal (1975-2030). European Commission, Joint Research Centre (JRC)",
            "https://ghsl.jrc.ec.europa.eu/",
        ),
        Source(
            "ghsl-pop",
            "GHSL population grid, 100 m, epochs 2020, 2025 and 2030 (2025 and 2030 projected)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "Schiavina, M., Freire, S., Carioli, A., MacManus, K. (2023): GHS-POP R2023A, GHS "
            "population grid multitemporal (1975-2030). European Commission, JRC",
            "https://ghsl.jrc.ec.europa.eu/",
        ),
        Source(
            "worldpop-series",
            "WorldPop Global2 constrained population, 100 m, annual 2015 to 2030",
            Mode.MIRROR,
            "CC-BY-4.0",
            "WorldPop (www.worldpop.org), University of Southampton, Global2 R2025A",
            "https://hub.worldpop.org/",
        ),
        Source(
            "worldpop-agesex",
            "WorldPop Global2 constrained age and sex structures, summed to 1 km",
            Mode.MIRROR,
            "CC-BY-4.0",
            "WorldPop (www.worldpop.org), University of Southampton, Global2 R2025A age and "
            "sex structures",
            "https://hub.worldpop.org/",
        ),
        Source(
            "ob-temporal",
            "Google Open Buildings 2.5D Temporal, building counts by year, 4 m",
            Mode.CLOUD,
            "CC-BY-4.0",
            "Sirko, W. et al. (2023), High-resolution building and road detection from "
            "Sentinel-2, arXiv 2310.11622; Google Open Buildings 2.5D Temporal dataset",
            "https://sites.research.google/gr/open-buildings/temporal/",
        ),
        Source(
            "wdi-growth",
            "World Bank WDI rural, urban and total population growth (from UN WUP)",
            Mode.MIRROR,
            "CC-BY-4.0",
            "World Bank, World Development Indicators, SP.RUR.TOTL.ZG, SP.URB.GROW and "
            "SP.POP.GROW (rural and urban split from UN World Urbanization Prospects)",
            "https://data.worldbank.org/",
            tag=Tag.PROXY,
        ),
        Source(
            "un-wpp",
            "UN World Population Prospects 2024, national totals, medium variant",
            Mode.MIRROR,
            "CC-BY-3.0-IGO",
            "United Nations, Department of Economic and Social Affairs, Population Division "
            "(2024). World Population Prospects 2024",
            "https://population.un.org/wpp/",
            tag=Tag.PROXY,
        ),
        Source(
            "gisele-precompute",
            "GISEle-L per-building and per-cell precompute",
            Mode.PRECOMPUTE,
            "ODbL-1.0",
            "GISEle-L, derived from Overture, HREA, WorldPop and the grid lines",
            "https://github.com/darlainedeme/gisele-mg",
        ),
    )
}


# the v2 artefacts published as one table each share their family's source
for _id, _base in (
    ("productive-activities", "productive-catalogue"),
    ("productive-shapes", "productive-catalogue"),
    ("productive-weights", "productive-criteria"),
    ("productive-placement", "productive-criteria"),
    ("productive-archetypes", "productive-criteria"),
):
    SOURCES[_id] = Source(
        _id,
        SOURCES[_base].title,
        SOURCES[_base].mode,
        SOURCES[_base].licence,
        SOURCES[_base].attribution,
        SOURCES[_base].homepage,
        tag=SOURCES[_base].tag,
    )


def source(dataset_id: str) -> Source:
    return SOURCES[dataset_id]
