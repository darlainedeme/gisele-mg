# 1. Site

The step turns a place into a clean polygon with a country, a district and a
settlement class.

## What it reads

A place enters in one of six ways. There is no other entry.

| Entry | What the user gives |
|---|---|
| `draw` | a polygon drawn on the map |
| `upload` | a file: GeoJSON, KML or KMZ, a zipped shapefile, a GeoPackage, or a CSV of coordinates |
| `search` | a place found by name or by typed coordinates, with its own outline where the search returns one |
| `point_radius` | a point and a radius, 500 m unless the user changes it |
| `point_cluster` | a click on a building. The step draws the outline around its cluster |
| `dre_atlas` | one settlement of the DRE Atlas, as published or edited, or up to 20 settlements joined into one area |

Country and district borders, the GHSL settlement class, the DRE Atlas
settlements and the building count come from the prepared layers.

Uploads are read with shapely, pyproj and pyshp, plus a small KML reader and a
small GeoPackage reader written for the tool. GDAL is not needed. All the
features of a file are joined into one area. A CSV is read as the corners of one
polygon, in the order of its rows.

## How it works

1. Geometries are repaired, 3D coordinates flattened and multipolygons accepted. Only the polygon parts are kept. A shapefile without a projection file is refused, since guessing the projection would put the study somewhere else.
2. The working projection is the UTM zone of the polygon's centroid, and the later steps measure lengths and areas there. The site's own area is the geodesic area on the WGS84 ellipsoid.
3. A click on a building draws the outline around its cluster. Building centroids are grouped with DBSCAN, 150 m between neighbours and at least 20 buildings. The outline is the concave hull (ratio 0.3) of the cluster nearest the click, widened by 75 m, half the DBSCAN distance. If it is larger than 5 km², only the cluster's buildings nearest the click are kept, so that the outline fits under 5 km².
4. Several Atlas settlements become one study area when each lies within 5 km of the first one picked, measured in a straight line between their Atlas points. The user can lower that radius. The joined area is refused above 80 km². It is also refused when one of its parts is farther from the rest than the network step can join: twice its routing buffer of 0.004 degrees plus its longest off-road link of 1,000 m, about 1.9 km in all.
5. The study warns above 5 km² or 8,000 buildings and refuses above 80 km² or 15,000 buildings. The steps after this one check voltages and cash flows for one mini-grid, not for a town. The buildings are counted before the run, from the prepared building table. If that count can't be read, the site is still accepted.
6. A polygon that crosses a border belongs to the country that holds its centroid, and the page says so.
7. Province and district are the ones that hold the centroid. The settlement class is the GHSL cell at the centroid.
8. An outline is matched to a DRE Atlas settlement when the area they share is more than half of the smaller one.

The match of step 8, for the site polygon $P$ and each Atlas outline $S_i$ that
touches it:

$$r_i = \frac{A(S_i \cap P)}{\min\big(A(S_i),\,A(P)\big)}, \qquad \text{match if } \max_i r_i > 0.5$$

$A$ is an area measured on longitude and latitude, in squared degrees. $r_i$ has
no unit. The settlement with the largest $r_i$ is the match.

The panel that sets a study beside the Atlas uses a second test, on buildings.
For each Atlas outline that touches the site, it counts the footprints whose
centre lies in the outline, and how many of those also lie in the site. A share
of 0.5 or more makes that settlement "the site". A lower share makes it a
neighbour. With no footprint in the outline, the share of the outline's area
inside the site is used. The panel then flags a figure where the study and the
Atlas differ by more than 25% for buildings or population, or by more than 1 km
for the distance to the grid.

## The polygon's hash

The polygon gets a hash. Two studies with the same polygon, settings and data
versions share their stored results.

$$h = \text{SHA256}\Big(\text{WKB}\big(\text{norm}(\text{round}_5(P))\big)\ \Vert\ \texttt{"|buffer\_m="}\,b\Big)$$

$\text{round}_5$ rounds every coordinate to 5 decimals of a degree, about 1 m.
$\text{norm}$ fixes where each ring starts and which way it turns, so the same
polygon drawn or uploaded gives the same bytes. $b$ is the road buffer in metres,
written with three decimals, and $\Vert$ joins the bytes. The buffer is part of
the hash, so the same polygon with another buffer is another study area. The
site's id is `s_` and the first 16 characters of $h$. Every stored dataset read
is keyed by the SHA256 of the dataset's id, its version, $h$ and the reader's
code version.

## Thresholds

The names are those of the code. These values are not in
[../parameters.md](../parameters.md), which lists what a run can edit.

| Name | Value | Unit | Tag | Basis |
|---|---:|---|---|---|
| `area_warn_km2` | 5 | km² | D | assumed |
| `area_refuse_km2` | 80 | km² | D | assumed, set so that a circle of 5 km radius (78.5 km²) is accepted |
| `buildings_warn` | 8,000 | buildings | D | placeholder, from how long the pages took in one test run of each size |
| `buildings_refuse` | 15,000 | buildings | D | placeholder, from the memory one test run used |
| `buffer_m` | 200 | m | D, or M when the user sets it | assumed road buffer |
| `radius_m` | 500 | m | D | assumed, changed on the map |
| `cluster_eps_m` | 150 | m | D | the DBSCAN distance of the DRE Atlas, by the code's own note |
| `cluster_min_samples` | 20 | buildings | D | the DBSCAN neighbours of the DRE Atlas, by the code's own note |
| hull ratio of the cluster | 0.3 | none | D | assumed, written in the code |
| area cap of the cluster | 5 | km² | D | reads `area_warn_km2` |
| `atlas_combine_radius_km` | 5 | km | D | assumed, the default and the upper bound |
| `MAX_PICKS` | 20 | settlements | D | assumed |
| Atlas match threshold | 0.5 | share of the smaller area | D | assumed, written in the code |
| panel's site or neighbour threshold | 0.5 | share of buildings | D | assumed, written in the code |
| `DIFF_SHARE`, `DIFF_GRID_KM` | 0.25, 1 | share, km | D | assumed, the panel's flags |
| `HASH_DECIMALS` | 5 | decimals of a degree | D | assumed, about 1 m |

## Limits

The outline decides who is in the study. The network doesn't reach a hamlet left
outside it, and the demand doesn't count it.

Both building limits are placeholders. The area limits, the 0.5 of the Atlas
match and the 0.3 of the hull are assumed, with no source.

The Atlas match compares areas in degrees, not in metres. Only the ratio is
used, and over a site of a few km² it is nearly the ratio of the areas in metres.

Province and district are those of the centroid, so a polygon across two
districts gets one. The settlement class is one GHSL cell of 1 km at the
centroid, for 2020. It is a lookup, not a reading of the whole polygon.

The site record has a field for the census district code that the household
library would use. It is not computed yet, and the field always holds "not yet
computed".

None of the six entries takes a set of your own building, road or line layers.
The buildings, roads and lines of a study come from the prepared open layers.
Single buildings can be added, removed or reclassified at step 3.

A CSV upload is not sorted or wrapped in a hull. Rows out of order give a
crossed outline, which the repair of step 1 then reshapes.

## Code

- `packages/core/src/gisele/core/block0/site.py`: `define_site`, `normalise`, `cluster_polygon`, `dre_settlement`, `EntryMode`, `PARAMS`
- `packages/core/src/gisele/core/block0/parsers.py`: `parse_upload`, `parse_kml`, `parse_shapefile_zip`, `parse_geopackage`, `parse_csv`
- `packages/core/src/gisele/core/geometry.py`: `aoi_hash`, `utm_epsg`, `geodesic_area_km2`, `polygonal`
- `packages/core/src/gisele/core/geocode.py`: `parse_coordinates`
- `packages/api/src/gisele/api/pipeline.py`: `resolve_country`, `guard_context`
- `packages/api/src/gisele/api/dre.py`: `combined_outline`, `block7_reach`, `overlaps`
- `packages/core/src/gisele/core/dre.py`: `compare`
- `packages/data/src/gisele/data/cache.py`: `cache_key`

## References

- Ester, M. et al. (1996). A density-based algorithm for discovering clusters in large spatial databases with noise. *KDD-96*, 226-231.
- European Commission, GHSL Data Package 2023, for the settlement classes.
- VIDA, DRE Atlas settlements.
