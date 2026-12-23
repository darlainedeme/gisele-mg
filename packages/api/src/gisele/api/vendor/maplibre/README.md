# MapLibre GL JS 4.7.1, vendored

The report's HTML draws its maps again for the screen, to pan and zoom. The file must open on its own, from an email attachment with no server and no network, so
the library is laid into the page itself (`gisele.api.report_interactive`), never fetched.

- `maplibre-gl.js` and `maplibre-gl.css` are `dist/` of the npm package `maplibre-gl` 4.7.1,
  the version `packages/web` already depends on, copied unchanged. The page drops the
  source-map comment when it lays the script in, so nothing points outside the file.
- `LICENSE.txt` is the package's licence, BSD-3-Clause, (c) MapLibre contributors (and the
  Mapbox contributors before them). It travels with the files, and the root `NOTICE` names
  the library.
- sha256, its first 16 characters (the repository's secret scan stops whole 64-character
  hex strings): `maplibre-gl.js` be9633c4d870e26f, `maplibre-gl.css` 576b085fdd9487a6.

To update, copy the same three files from a newer `maplibre-gl` package and change the
version here and in `report_interactive.MAPLIBRE_VERSION`; `tests/api/test_report_maps.py`
checks the two agree and the hashes.
