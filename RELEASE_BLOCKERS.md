# Release blockers

What has to be settled before this repository, or a public version of the app,
opens to everyone. Points 1 and 2 come first: until they are settled in writing,
nothing here should be released, whatever else is ready. Point 3 is what a
collaborator with access to the private repository meets on day one.

"Settles it" says who can close the point. The owner is Darlain Edeme.

## A. Rights in the code, first

| | Blocker | What was found | Settles it |
|---|---|---|---|
| 1 | Who holds the copyright | The code was written at Politecnico di Milano. The university may hold rights in it, and its rules on software come first. | The university's technology transfer office, in writing |
| 2 | The network engine's authors | The engine is Aleksandar Dimovski's. It reached this code through a repository under MIT. The paper that presents it names ABB as a funder. | Written agreement from Aleksandar Dimovski and Corrado Caminiti to release under EUPL-1.2 with the credit in the README, and a check that the funding sets no condition |

## B. The tool doesn't run for a newcomer yet

| | Blocker | What was found | Settles it |
|---|---|---|---|
| 3 | A new copy can't finish a study of a real place | Tested on 22 December 2026 with no keys and no access to our storage. The app starts and search works, but the place gets no country and the run stops at the buildings. The code pins Overture's release of 23 September 2026, and Overture now serves only its November and December ones. The prepared copies we use have no public address. | The owner: open a public address for the prepared layers (points 4 to 8 decide which may go in it), or have the tool read Overture's current release directly |
| 4 | Building-level downloads are on | A step's download gives one row per building, with its position. The code has a release setting that gives 100 m cells instead, and it's off by default. | The owner: make the release setting the default |

## C. Data licences

| | Blocker | What was found | Settles it |
|---|---|---|---|
| 5 | HydroSHEDS v1 (HydroRIVERS) | Free to use inside a tool, but never handed out as data on its own, and only under end-user terms at least as protective. EUPL-1.2 alone doesn't give those terms. Every run reads it by default. It must stay out of any public data address. | Terms of use for the app, or written confirmation from HydroSHEDS |
| 6 | MapSPAM 2020, CC BY-SA 4.0 | Share-alike. Every run reads crop tonnages from it by default, for the biomass resource and the farm businesses. | The owner: decide how share-alike applies to a study's outputs, or replace the source |
| 7 | Relative Wealth Index, CC BY-NC 4.0 | Non-commercial. Wealth, consumption and the affordable tariff all derive from it, and developers and lenders are commercial users. | Permission from the data's owner, another source, or a clear research-only notice in the app and report |
| 8 | Overture and OpenStreetMap, ODbL 1.0 | Tables derived from them (homesteads, buildings, cells, grid lines) have to be published under ODbL with attribution, not CC BY. | Licence label on each published table |
| 9 | OpenCelliD, CC BY-SA 4.0 | Phone towers. Has to stay separate from anything published under CC BY 4.0. | Licence label, or leave it out of the public address |
| 10 | Global Wind Atlas | CC BY 4.0, but its terms forbid automatic downloads, and one layer was fetched automatically before those terms were read. | Download that file again by hand |
| 11 | IATI project records | Each record carries its publisher's own licence. | Check the publishers, or show links only |
| 12 | Required notices | INE Mozambique, FEWS NET, HydroSHEDS, IOM and Copernicus each ask for a set sentence wherever their data show. NOTICE has them. | A check that the app, the report and the downloads show them too |
| 13 | Shared online services | Nominatim, OpenFreeMap and PVGIS are free public services with fair-use limits. A public app and many local copies would share them. | Limits per user, and our own search and map tiles if use grows |

## D. Other rights in the code

| | Blocker | What was found | Settles it |
|---|---|---|---|
| 14 | An older public repository in the lineage | NOTICE and the README point to it, and its public history still holds third-party material whose release was never confirmed. | The owner and the material's holder, before the link is public |
| 15 | Web and Python packages | A first pass found no Python package that is GPL only. The web packages haven't been checked. | A licence report for both, kept with each release |

## E. Before the first public tag

| | Blocker | What was found | Settles it |
|---|---|---|---|
| 16 | Placeholder values | Of the 1,128 parameters in the register, 490 are placeholders, 294 have a source still to check, 268 are sourced and 76 country values are still missing. | The app and report keep saying so, and the main cost and demand defaults get a source |
| 17 | Citation | Authors, ORCID and a DOI aren't settled. | The owner, with the co-authors of the engines |
| 18 | Security | Nobody outside has reviewed the server for open use. Credentials used during development have to be replaced. | A review, then new credentials |
| 19 | Name and mark | The repository is called GISEle-MG. The app, the logo and the website still say GISEle-L. The group has used GISEle for its own tool since before this one. | Agreement on the name with the group, then one name everywhere |
| 20 | One test fails, and is known | `tests/api/test_api_runs.py::test_the_served_sensitivity_is_found_by_its_key_and_never_started` fails in this repository and on the demo build it was made from. It studies the invented village on the older price list, then again with the homes near a mapped power line left out, and expects the second study to need no search of other plots for the power house. The second study does need one: the network it keeps has a low-voltage run of about 4.1 km from the power house, past the 1 km reach. The test's settings were fixed on 13 December 2026 and turn off two of the newer default rules. Thirteen more default rules came after that date, and the test was not brought up to date. With those thirteen turned off as well, the test passes. Which of the thirteen moves the network is not known yet. On a slow machine the test can end earlier, with a study that has not finished within the test's 560 s wait. The test stays in the suite as it is. It is not skipped and not deleted. | Find which rule moves the network, then either the test turns it off or it expects the search at today's defaults |
