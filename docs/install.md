# Install and run

## What you need

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node.js 22
- Pango, for the PDF of the report (`apt install libpango-1.0-0 libpangoft2-1.0-0` on Debian and Ubuntu, `brew install pango` on macOS)
- About 3 GB of disk for the packages, and 8 GB of memory for a full study

## Install

```bash
git clone https://github.com/darlainedeme/gisele-mg.git
cd gisele-mg
uv sync
npm --prefix packages/web ci
npm --prefix packages/web run build
```

The last command writes the web app into `packages/api/src/gisele/api/static`,
where the server looks for it.

## Run

```bash
uv run gisele serve
```

The app opens at http://127.0.0.1:8765. Studies are kept in `~/.gisele`. Set
`GISELE_HOME` for another folder and use `--port` for another port. The server
has no login, so keep it on your own machine unless you put one in front of it.

## Check it works

```bash
uv run pytest -m "not network"
npm --prefix packages/web test
```

Both run on an invented village and need no network. The web tests take a few
minutes. The Python tests are slow, because the server tests run whole studies.
On four cores and 16 GB, measured on 22 December 2026, `tests/core`, `tests/data`
and the two files beside them took about three quarters of an hour, and
`tests/api` took several hours. To check an installation quickly, run one folder:

```bash
uv run pytest tests/core -m "not network"
```

A few tests compare stored numbers with a reference file to the last digit, or
wait a fixed time for a study to finish. The first kind can fail on another
machine's arithmetic library, and the second on a small or busy machine,
without anything being wrong. Run a failed one again by itself, and look at
the size of the difference, before reading it as a fault.

## What a fresh copy can't do yet

It can't study a real place. The prepared map layers have no public address, and
the Overture release the code falls back to is no longer served. The app opens
and the search works, but a real polygon gets no country and the run stops at
the buildings. Point 3 of [RELEASE_BLOCKERS.md](../RELEASE_BLOCKERS.md) says what
is needed.

## Settings

Everything is an environment variable, and none is needed to start.

| Variable | What it does |
|---|---|
| `GISELE_HOME` | Folder for studies and caches, `~/.gisele` unless set |
| `GISELE_DATA_URL` | Public address of the prepared map layers. There is none yet |
| `GISELE_VIEW` | `release` replaces single buildings with 100 m cells in downloads, the field plan and the report. Unset shows single buildings |
| `GISELE_S3_ENDPOINT`, `GISELE_S3_KEY_ID`, `GISELE_S3_SECRET` | Your own S3 storage, to prepare and read layers from a bucket |
| `GISELE_S3_PUBLIC_BUCKET`, `GISELE_S3_PRIVATE_BUCKET` | The buckets for the prepared layers and for studies |
| `GISELE_CORS_ORIGINS` | Web addresses allowed to call the server, separated by commas |
| `GISELE_MGPY_WORKERS`, `GISELE_BLOCK7_WORKERS`, `GISELE_PV_SITING_WORKERS` | Processes for the plant sizing, the network search and the solar plot search |

## Optional keys

No step needs one.

| Variable | What it adds |
|---|---|
| `SATELLITE_TILES_KEY` | A satellite background on the maps, from the provider the code names |
| `EARTHDATA_TOKEN` | NASA Black Marble night lights, only when you prepare the history layers yourself |

## Prepare the layers of a country

With your own storage set, `uv run gisele mirror run <name> --country MOZ` copies
one dataset at a time, and `uv run gisele precompute` works out the tables for
every building. A country takes hours and tens of gigabytes. Check each
dataset's licence in [data-sources.md](data-sources.md) before you make a copy
public, and never publish HydroRIVERS.
