# PV fitter source

Written for this project as a stand-alone tool and imported here. The repository's
EUPL-1.2 licence applies. No example data,
recordings, rendered images, command-line entry point or renderer was imported.

The packing, orientation, house, access, drainage and trench algorithms are
retained. Import edits are formatting, two geometry casts after geometry-type
validation, a route variable rename for type inference, and annotations on the
hydrology entry point called by the data adapter. The supplied
synthetic tests, including the site-allowance suite, are under
`tests/core/pv_layout`. Only the legacy example-file case and renderer-dependent
cases are outside this port. The exact arithmetic of
three invented plots is pinned in `tests/core/test_pv_siting.py`.

The original internal functions are partly annotated. The narrow mypy override
retains that boundary without suppressing errors in annotated functions. All
new engine/data/API interfaces are checked under the repository's strict rules.
`gisele.data.pv_siting.compute` prepares raster/CRS artefacts and orchestrates
pure core fitting, ranking and costing. No rasterio or pyproj import is added to core.

The source's 0.5.0 provenance label is retained as printed by that revision.
The integration records the source commit separately and uses `pv-siting/4`
for its own cache. A future fitter change must bump that integration version.

`pv-siting/4` adds an access-width screen ahead of the layout
(`cost_siting.py:61`, `accessible_components`, in `gisele.core.pv_siting.access_corridors`)
and fits the kept candidates on spawned worker processes. The fitter is unchanged.
The screen's necessity rests on the fitter's track geometry (`infrastructure.py`: a
centreline buffered by half the track width with flat ends, mitre joins, and at most
1e-6 m2 of overlap with exclusions) and on the data layer's 0.001 m2 check: a change
to either must be checked against `tests/core/test_pv_siting.py`'s access tests.
