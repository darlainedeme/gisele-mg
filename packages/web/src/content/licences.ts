// The Relative Wealth Index's one credit, word for word wherever a page shows a value read from the
// index: RwiLicence, its form for a block of many sites, and RwiMark's title all read it. On a
// page, "Relative Wealth Index" links the data and "CC BY-NC 4.0" the licence's legal code.
export const RWI_CREDIT =
  "Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock (2022), PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and used as a demand input). Non-commercial use only.";
export const RWI_LICENCE = RWI_CREDIT;

// the credit on a block of many sites: every site whose households read the index, which is every
// site where the index exists, since block 3's default wealth source is the index; the server's
// files say the same (`rwi_credit.WHERE`)
export const RWI_WHERE_LEAD = "For each site whose households read the index: ";
export const RWI_CREDIT_WHERE = `${RWI_WHERE_LEAD}${RWI_CREDIT}`;

export const RWI_PAPER_URL = "https://doi.org/10.1073/pnas.2113658119";
export const RWI_DATA_URL = "https://data.humdata.org/dataset/relative-wealth-index";
export const CC_BY_NC_URL = "https://creativecommons.org/licenses/by-nc/4.0/legalcode";

// MapSPAM 2020's licence: its crop tonnages are share-alike data, so wherever one is shown it
// carries IFPRI's attribution and CC BY-SA 4.0
export const MAPSPAM_LICENCE =
  "Crop tonnages from MapSPAM 2020 v2r2 (IFPRI 2024), CC BY-SA 4.0: shared alike. IFPRI bears no responsibility for the analyses or interpretations presented here.";
export const MAPSPAM_DATA_URL = "https://doi.org/10.7910/DVN/SWPENT";
export const CC_BY_SA_URL = "https://creativecommons.org/licenses/by-sa/4.0/legalcode.en";

/** Whether a list of source ids ("dataset@version") names MapSPAM. */
export function readsMapspam(sources: readonly (string | null | undefined)[] | undefined): boolean {
  return (sources ?? []).some((s) => typeof s === "string" && s.split(/,\s*/).some((p) => p.startsWith("mapspam-2020@")));
}

// HydroSHEDS v1's Exhibit B statement and RiverATLAS v1.0's attribution and citation, carried
// wherever a licensed reach shows. Each is `sources.py`'s own text, and
// tests/api/test_hydro_credits_text.py keeps them equal.
export const HYDROSHEDS_ATTRIBUTION =
  "This product GISEle-L incorporates data from the HydroSHEDS version 1 database which is © World Wildlife Fund, Inc. (2006-2022) and has been used herein under license. WWF has not evaluated the data as altered and incorporated within GISEle-L, and therefore gives no warranty regarding its accuracy, completeness, currency or suitability for any particular purpose. Portions of the HydroSHEDS v1 database incorporate data which are the intellectual property rights of © USGS (2006-2008), NASA (2000-2005), ESRI (1992-1998), CIAT (2004-2006), UNEP-WCMC (1993), WWF (2004), Commonwealth of Australia (2007), and Her Royal Majesty and the British Crown and are used under license. The HydroSHEDS v1 database and more information are available at https://www.hydrosheds.org.";
export const RIVERATLAS_ATTRIBUTION =
  "Natural discharge data from WaterGAP v2.2 (Döll et al. 2003) and stream gradient data from EarthEnv-DEM90 (Robinson et al. 2014) have been used in the spatial format as provided by RiverATLAS v1.0 (Linke et al. 2019), CC BY 4.0, https://www.hydrosheds.org/hydroatlas";
export const RIVERATLAS_CITATION =
  "Linke, S., Lehner, B., Ouellet Dallaire, C., Ariwi, J., Grill, G., Anand, M., Beames, P., Burchard-Levine, V., Maxwell, S., Moidu, H., Tan, F., Thieme, M. (2019). Global hydro-environmental sub-basin and river reach characteristics at high spatial resolution. Scientific Data 6: 283. https://doi.org/10.1038/s41597-019-0300-6";
