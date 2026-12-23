# Architecture

## Packages

One Python distribution, `gisele-mg`, spreads the package `gisele` over three
folders. The web app is a fourth.

| Folder | Python name | What it does | What it may import |
|---|---|---|---|
| `packages/core` | `gisele.core` | The model. One module per step, typed inputs and outputs, no network and no files | numerical libraries only |
| `packages/data` | `gisele.data` | Readers for the open datasets, their licences and versions, storage and the adapter cache | `core` |
| `packages/api` | `gisele.api` | The server, the run engine, the report and the command line | `core`, `data` |
| `packages/web` | | The web app, in React with MapLibre GL and deck.gl | the server's HTTP answers |

`tests/core/test_layering.py` fails when `core` imports a cloud library, a web
framework or one of the other two packages.

## A run

A study is a polygon, and a run is one computation of it with one set of
settings. Starting a run asks for steps in the order of their dependencies,
declared in `core/graph.py`. Steps that don't depend on each other run at the
same time, and the app shows each one as it lands.

A step gets typed inputs and returns a typed result. Every number in a result is
a value with a unit, a tag and a source. A step that can't get a dataset records
the reason in place of the number and lets the rest go on when it can.

Three loops sit on top of the graph:

- between the plot and the solar field, once at most
- between the tariff and the demand, up to eight passes and up to eight more once the answer is bracketed
- MicroGridsPy at the end, once per view, in its own process

## Repeating a run

The key of a run is the SHA-256 of the polygon's hash, the settings, the dataset
versions and the version of each step's code. The same request returns the stored
run. Each step has its own key too, so a new tariff reruns the demand and what
follows it, and leaves the buildings alone.

Random draws come from the study's seed and from the identifier of what they
belong to, such as a building. Adding a house doesn't change the numbers of the
others.

`tests/code_versions.lock.json` holds a fingerprint of each step's code. The test
fails when the code of a step changes and its version doesn't, because an old
stored result would then be served as new.

## Storage

Everything is in one folder, `~/.gisele` by default.

| Path | Content |
|---|---|
| `registry.sqlite` | sites, runs, steps, versions |
| `runs/<run>/` | the manifest and each step's result, as JSON, Parquet and GeoJSON |
| `cache/` | what the dataset readers fetched, by polygon |
| `sites/<site>/` | what is computed once for a polygon |

A bucket can replace the folder (see [install.md](install.md)). Prepared layers
are read by byte range, so a study fetches only the part of a country it needs.

## Datasets

`packages/data/src/gisele/data/sources.py` describes each dataset, its licence
and its attribution. `data-sources.md` is printed from it. Each reader is a class
in `adapters.py` with one method that takes a polygon. A dataset version is never
deleted from the catalogue, so an old run can still name what it read.

## The web app

The app asks the server for each step's result and draws it. It holds no model.
Words that name a step, a class or a field live in `packages/web/src/content/`.
`packages/web/example/` has the recorded answers of the invented village, which
the web tests read. `scripts/record_example.py` records them again.
