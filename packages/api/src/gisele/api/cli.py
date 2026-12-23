"""The `gisele` command line.

`gisele serve` runs the local profile: the same API and web app as the hosted
instance, with SQLite for the run registry and a local folder for runs.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gisele.core.version import CODE_VERSION, __version__


def _cmd_batch_inclusion_probabilities(args: argparse.Namespace) -> int:
    """Replay an already eligible local Atlas frame, without reading a bucket or running sites."""
    import csv

    import numpy as np

    from gisele.core import batch

    columns = (
        "geohash",
        "village_name",
        "admin_cgaz_1",
        "num_buildings",
        "distance_to_existing_transmission_lines",
    )
    try:
        if args.frame.resolve() == args.output.resolve():
            raise ValueError("output must differ from the input frame")
        with args.frame.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            missing = set(columns) - set(reader.fieldnames or [])
            if missing:
                raise ValueError("missing frame columns: " + ", ".join(sorted(missing)))
            rows = list(reader)
        ids = [row["geohash"] for row in rows]
        if any(not site_id for site_id in ids) or len(set(ids)) != len(ids):
            raise ValueError("geohash must be non-empty and unique for every site")
        probabilities = batch.inclusion_probabilities(
            [row["admin_cgaz_1"] for row in rows],
            np.array([float(row["num_buildings"]) for row in rows]),
            np.array([float(row["distance_to_existing_transmission_lines"]) for row in rows]),
            batch.named([row["village_name"] for row in rows]),
            args.n,
            draws=args.draws,
            seed=args.seed,
        )
        with args.output.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(("site_id", "name", "probability", "draws"))
            for row, probability in zip(rows, probabilities, strict=True):
                writer.writerow((row["geohash"], row["village_name"], probability, args.draws))
    except (OSError, ValueError, TypeError, csv.Error) as exc:
        print(f"inclusion probabilities: {exc}", file=sys.stderr)
        return 2
    print(
        f"{len(rows)} sites, {args.draws} draws, seeds {args.seed} to "
        f"{args.seed + args.draws - 1}: {args.output}"
    )
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from gisele.api.app import create_app

    app = create_app(profile="local")
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


def _cmd_ugc_wipe(args: argparse.Namespace) -> int:
    """Delete user-generated rows and files: every filter given must match."""
    import os
    from pathlib import Path

    from gisele.api.registry import Registry
    from gisele.api.ugc import Ugc
    from gisele.data.storage import LocalStore

    filters = (args.site, args.who, args.before, args.kind)
    if args.all and any(filters):
        print("--all takes no other filter")
        return 2
    if not args.all and not any(filters):
        print("say what to wipe: --all, --site, --who, --before or --kind")
        return 2
    if args.all and not args.yes and not args.dry_run:
        print("refusing --all without --yes (or try --dry-run)")
        return 2
    home = Path(args.home or os.environ.get("GISELE_HOME", "~/.gisele")).expanduser()
    reg = Registry.local(home / "registry.sqlite")
    store = LocalStore(home)
    ug = Ugc(reg.db, store)
    ug.ensure()
    counts = ug.wipe(args.site, args.who, args.before, args.kind, dry_run=args.dry_run)
    what = "would delete" if args.dry_run else "deleted"
    print(f"ugc wipe {what}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


def _cmd_mirror_run(args: argparse.Namespace) -> int:
    import json
    import time

    from gisele.api.jobs import execute
    from gisele.data.catalogue import Catalogue, CatalogueEntry
    from gisele.data.storage import public_store

    payload: dict[str, object] = {"name": args.name, "iso3": args.country}
    if args.themes:
        payload["themes"] = args.themes.split(",")
    if args.bounds:
        payload["bounds"] = [float(v) for v in args.bounds.split(",")]
    started = time.perf_counter()
    result = execute("mirror", payload)
    wall = time.perf_counter() - started
    store = public_store()
    if store is None:
        print("no public bucket configured, catalogue not updated")
        return 1
    entries = [CatalogueEntry(**e) for e in result.get("entries", [])]
    from gisele.api.jobs import HISTORY_MIRRORS, RISK_MIRRORS

    if args.name == "minigrids":
        from gisele.data import minigrids

        minigrids.publish(store, entries)
    elif args.name == "grid-planned":
        from gisele.data import grid_planned

        grid_planned.publish(store, entries)
    elif args.name in RISK_MIRRORS:
        # block 10's hazards keep their own namespace too
        from gisele.data import risks as dr

        dr.publish(store, entries)
    elif args.name in HISTORY_MIRRORS:
        # the time series keep their own namespace, never the shared index
        from gisele.data import history as dh

        dh.publish(store, entries)
    else:
        catalogue = Catalogue.load(store)
        for e in entries:
            catalogue.add(e)
        catalogue.publish(store, entries)
    record = {
        "job": f"mirror:{args.name}",
        "iso3": args.country,
        "wall_s": round(wall, 1),
        "entries": [f"{e.dataset_id}@{e.version}" for e in entries],
    }
    summary = {k: v for k, v in result.items() if k not in ("entries", "log")}
    print(json.dumps({**record, "result": summary}, indent=2, default=str))
    return 0


def _cmd_catalogue_publish_tables(args: argparse.Namespace) -> int:
    """Put the project's own tables (shipped in the package) in the public bucket."""
    import hashlib

    from gisele.data import adapters, layout
    from gisele.data.catalogue import Catalogue, CatalogueEntry, now_iso
    from gisele.data.sources import source
    from gisele.data.storage import public_store

    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    catalogue = Catalogue.load(store)
    entries = []
    for table in adapters.PUBLISHED_TABLES:
        body = table.package_text().encode("utf-8")
        key = layout.table(table.id, table.version, table.filename)
        store.put_bytes(key, body, "text/csv")
        src = source(table.id)
        entry = CatalogueEntry(
            dataset_id=table.id,
            version=table.version,
            iso3=None,
            released=table.version,
            retrieved=now_iso(),
            mode=src.mode,
            uri=store.uri(key),
            format="csv",
            licence=src.licence,
            attribution=src.attribution,
            checksum="sha256:" + hashlib.sha256(body).hexdigest(),
            size_bytes=len(body),
            notes=src.title,
        )
        catalogue.add(entry)
        entries.append(entry)
        print(f"{table.id}@{table.version} -> {key} ({len(body)} bytes)")
        if table.supersedes and catalogue.pinned(table.id, table.supersedes) is not None:
            catalogue.supersede(table.id, table.supersedes, table.version)
            old = catalogue.pinned(table.id, table.supersedes)
            if old is not None:
                entries.append(old)
            print(f"{table.id}@{table.supersedes} superseded by {table.version}")
    catalogue.publish(store, entries)
    return 0


def _cmd_wealth_tiles(args: argparse.Namespace) -> int:
    """The national tile table the wealth index's cells are ranked by (households per tile)."""
    import json
    import time

    from gisele.data import wealth
    from gisele.data.adapters import DataContext
    from gisele.data.catalogue import Catalogue, CatalogueEntry
    from gisele.data.storage import public_store

    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    started = time.perf_counter()
    result = wealth.build_tiles(DataContext.from_env(), args.country)
    catalogue = Catalogue.load(store)
    entries = [CatalogueEntry(**e) for e in result["entries"]]
    for e in entries:
        catalogue.add(e)
    catalogue.publish(store, entries)
    record = {
        "job": "wealth:tiles",
        "iso3": args.country,
        "where": "local",
        "wall_s": round(time.perf_counter() - started, 1),
        "usd_estimate": 0.0,
        "entries": [f"{e.dataset_id}@{e.version}" for e in entries],
    }
    print(json.dumps({**record, **{k: v for k, v in result.items() if k != "entries"}}, indent=2))
    return 0


def _cmd_wealth_register_rwi(args: argparse.Namespace) -> int:
    """The relative wealth index's catalogue entry: metadata only, the data stays at HDX."""
    from gisele.data import wealth
    from gisele.data.catalogue import Catalogue
    from gisele.data.storage import public_store

    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    entry = wealth.register_rwi(args.country)
    catalogue = Catalogue.load(store)
    catalogue.add(entry)
    catalogue.publish(store, [entry])
    print(f"{entry.dataset_id}@{entry.version} {entry.iso3}: {entry.licence}, {entry.uri}")
    return 0


def _cmd_wealth_cache_rwi(args: argparse.Namespace) -> int:
    """A copy of a country's index file into the private cache, checked against the registered hash:
    HDX no longer serves the file to automated clients."""
    from pathlib import Path

    from gisele.data import wealth
    from gisele.data.storage import private_store

    key = wealth.cache_rwi(private_store(), args.country, Path(args.file).read_bytes())
    print(f"{args.country.upper()}: the registered index file, cached privately at {key}")
    return 0


def _cmd_hydro_rivers(args: argparse.Namespace) -> int:
    """HydroRIVERS cut to a country into the private bucket only, or with --dry-run into a local
    folder. --zip reads the Africa shapefile's zip, fetched by hand, from disk."""
    from pathlib import Path

    from gisele.data.mirror import hydrorivers
    from gisele.data.storage import LocalStore, private_store

    store = LocalStore(Path(args.dry_run)) if args.dry_run else private_store()
    manifest = hydrorivers.run(store, args.country, zip_bytes=Path(args.zip).read_bytes())
    print(
        f"{manifest['iso3']}: {manifest['reaches']:,} reaches, {manifest['bytes']:,} bytes, "
        f"sha256 {manifest['sha256'][:12]}, from {manifest['source_sha256'][:12]} "
        f"({manifest['source_bytes']:,} bytes)"
    )
    return 0


def _cmd_hydro_atlas(args: argparse.Namespace) -> int:
    """RiverATLAS's discharge and gradient columns joined to the country's HydroRIVERS cut, into the
    private bucket only, or with --dry-run into a local folder. The reaches are read from the
    private bucket either way. --zip reads the upload from disk; without it the upload is copied
    from the private bucket's incoming/riveratlas/."""
    from pathlib import Path

    from gisele.data.mirror import riveratlas
    from gisele.data.storage import LocalStore, private_store

    bucket = private_store()
    store = LocalStore(Path(args.dry_run)) if args.dry_run else bucket
    zip_path = Path(args.zip) if args.zip else None
    manifest = riveratlas.run(store, args.country, zip_path=zip_path, reaches=bucket)
    print(
        f"{manifest['iso3']}: {manifest['reaches']:,} reaches joined, {manifest['bytes']:,} "
        f"bytes, sha256 {manifest['sha256'][:12]}, from {manifest['source_sha256'][:12]} "
        f"({manifest['source_bytes']:,} bytes)"
    )
    return 0


def _cmd_catalogue_rebuild(args: argparse.Namespace) -> int:
    from gisele.data.catalogue import Catalogue
    from gisele.data.storage import public_store

    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    catalogue = Catalogue.rebuild(store)
    for e in catalogue.entries:
        print(f"  {e.dataset_id:28s} {e.version:24s} {e.iso3 or '-':4s} {e.format:10s} {e.uri}")
    print(f"{len(catalogue)} entries in the index")
    return 0


def _precompute_plan(iso3: str) -> list[list[str]]:
    """Partitions covering the country, grouped by resolution-3 parent for locality."""
    import h3

    from gisele.data import adapters
    from gisele.data.adapters import DataContext
    from gisele.data.precompute import country_partitions

    ctx = DataContext.from_env()
    border = adapters.country_border(ctx, iso3)
    if border is None:
        raise SystemExit(f"no border for {iso3}")
    parts = country_partitions(border)
    groups: dict[str, list[str]] = {}
    for part in parts:
        groups.setdefault(h3.cell_to_parent(part, 3), []).append(part)
    return [sorted(g) for _, g in sorted(groups.items())]


def _cmd_homesteads_survey(args: argparse.Namespace) -> int:
    """The national homestead pass and its calibration tables (no writing): per province and
    district, the distance whose homesteads come closest to the census households grown to 2025, and
    the factor left."""
    import json

    from gisele.data import homesteads
    from gisele.data.adapters import DataContext

    ctx = DataContext.from_env()
    p = homesteads.run(ctx, args.country, log=lambda s: print(s, flush=True))
    result = homesteads.calibrate(p, ctx, variant=args.variant)
    result["seconds"] = p.seconds
    text = json.dumps(result, indent=2)
    if args.out:
        Path(args.out).write_text(text)
    else:
        print(text)
    return 0


def _cmd_homesteads_check(args: argparse.Namespace) -> int:
    """What each household rule gives across the country against the census: one pass over the
    precompute and the homestead side tables, written to the data package's table that the pages
    read beside the two building rules."""
    from gisele.data import adapters, homesteads
    from gisele.data.adapters import DataContext

    ctx = DataContext.from_env()
    if ctx.public is None:
        print("no public bucket configured")
        return 1
    rows = homesteads.check(ctx, args.country, log=lambda s: print(s, flush=True))
    out = args.out or (
        Path(homesteads.__file__).parent / "tables" / adapters.HOUSEHOLD_CHECK.filename
    )
    homesteads.write_check(rows, args.name, out)
    for r in rows[:2]:
        print(f"{r['rule']}: {r['households']:,} households, {r['ratio']:.2f}x the census")
    at15 = next(r for r in rows if r["min_area_m2"] == "15")
    print(f"{at15['rule']} at 15 m2: {at15['households']:,}, {at15['ratio']:.2f}x; wrote {out}")
    return 0


def _cmd_homesteads_publish(args: argparse.Namespace) -> int:
    """The catalogue entry for side tables already written (`build` writes both): it switches the
    homesteads on for every run in the country, so it waits for the word, and needs no second
    pass."""
    import json

    from gisele.data import homesteads, layout
    from gisele.data.adapters import DataContext
    from gisele.data.catalogue import Catalogue
    from gisele.data.precompute import PRECOMPUTE_VERSION

    ctx = DataContext.from_env()
    store = ctx.public
    if store is None:
        print("no public bucket configured")
        return 1
    iso3 = args.country.upper()
    table = f"homesteads-{homesteads.HOMESTEADS_VERSION}"
    root = f"{layout.PRECOMPUTE}/{iso3}/{PRECOMPUTE_VERSION}/{table}"
    try:
        cal = json.loads(store.get_bytes(f"{root}/calibration.json"))
    except Exception:
        print(f"no side tables at {root}: run `gisele homesteads build` first")
        return 1
    entry = homesteads.register(ctx, iso3, root, int(cal["households"]), int(cal["dropped"]))
    catalogue = Catalogue.load(store)
    catalogue.add(entry)
    catalogue.publish(store, [entry])
    print(f"published {entry.dataset_id}@{entry.version} for {iso3}: {entry.notes}")
    return 0


def _cmd_homesteads_build(args: argparse.Namespace) -> int:
    """The homesteads for a country: the pass, the calibration, the per-building side tables
    beside the precompute's, and the catalogue entry that switches them on."""
    import json

    from gisele.data import homesteads
    from gisele.data.adapters import DataContext
    from gisele.data.catalogue import Catalogue

    ctx = DataContext.from_env()
    store = ctx.public
    if store is None:
        print("no public bucket configured")
        return 1
    p = homesteads.run(ctx, args.country, log=lambda s: print(s, flush=True))
    cal = homesteads.calibrate(p, ctx, variant=args.variant)
    a = homesteads.assign_all(p, cal, args.variant)
    out = homesteads.write(ctx, args.country, p, a, cal, log=lambda s: print(s, flush=True))
    entry = homesteads.register(ctx, args.country, out["root"], out["households"], out["dropped"])
    catalogue = Catalogue.load(store)
    catalogue.add(entry)
    catalogue.publish(store, [entry])
    print(json.dumps({**out, "entry": f"{entry.dataset_id}@{entry.version}"}, indent=2))
    return 0


def _cmd_precompute(args: argparse.Namespace) -> int:
    """The per-building and per-cell tables of a country, partition by partition, here."""
    import json
    import time

    from gisele.api.jobs import execute
    from gisele.data.precompute import PRECOMPUTE_VERSION
    from gisele.data.storage import public_store

    chunks = _precompute_plan(args.country)
    n_parts = sum(len(c) for c in chunks)
    print(f"{args.country}: {n_parts} resolution-5 partitions in {len(chunks)} groups")
    if args.command_mode == "plan":
        return 0
    started = time.perf_counter()
    results = [execute("precompute", {"iso3": args.country, "partitions": c}) for c in chunks]
    manifest = {
        "iso3": args.country,
        "version": PRECOMPUTE_VERSION,
        "partitions": sum(r["partitions"] for r in results),
        "buildings": sum(r["buildings"] for r in results),
        "cells": sum(r["cells"] for r in results),
        "wall_seconds": round(time.perf_counter() - started, 1),
        "finished_at": time.time(),
    }
    store = public_store()
    if store is not None:
        _publish_precompute(store, args.country, manifest)
    print(json.dumps(manifest, indent=2))
    return 0


def _publish_precompute(store: Any, iso3: str, manifest: dict[str, Any]) -> None:
    """The manifest next to the partitions, and a catalogue entry, so run and block
    cache keys (which hash the catalogue) change with the precompute version."""
    import hashlib
    import json

    from gisele.data import layout
    from gisele.data.catalogue import Catalogue, CatalogueEntry, now_iso
    from gisele.data.precompute import PRECOMPUTE_VERSION
    from gisele.data.sources import source

    key = layout.precompute_manifest(iso3, PRECOMPUTE_VERSION)
    body = json.dumps(manifest, indent=2).encode()
    store.put_bytes(key, body, "application/json")
    src = source("gisele-precompute")
    entry = CatalogueEntry(
        dataset_id="gisele-precompute",
        version=PRECOMPUTE_VERSION,
        iso3=iso3,
        retrieved=now_iso(),
        mode=src.mode,
        uri=store.uri(key),
        format="geoparquet-partitions",
        crs="EPSG:4326",
        licence=src.licence,
        attribution=src.attribution,
        checksum=f"sha256:{hashlib.sha256(body).hexdigest()}",
        size_bytes=len(body),
        notes="per building and per H3 resolution-8 cell, partitioned by H3 resolution 5",
        extra={k: manifest[k] for k in ("partitions", "buildings", "cells")},
    )
    catalogue = Catalogue.load(store)
    catalogue.add(entry)
    catalogue.publish(store, [entry])


def build_parser() -> argparse.ArgumentParser:
    from gisele.api.jobs import HISTORY_MIRRORS, RISK_MIRRORS

    parser = argparse.ArgumentParser(
        prog="gisele",
        description="GISEle-L, GIS-based pre-feasibility for mini-grids.",
    )
    parser.add_argument(
        "--version", action="version", version=f"gisele {__version__} (code {CODE_VERSION})"
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    batch = sub.add_parser("batch", help="local batch selection diagnostics")
    bsub = batch.add_subparsers(dest="batch_command", metavar="<batch command>")
    inclusion = bsub.add_parser(
        "inclusion-probabilities", help="replay a fixed eligible Atlas CSV frame over seeds"
    )
    inclusion.add_argument("frame", type=Path, help="eligible rows in their original draw order")
    inclusion.add_argument("--output", type=Path, required=True, help="destination CSV")
    inclusion.add_argument("--n", type=int, default=19, help="sites per draw (default: 19)")
    inclusion.add_argument("--draws", type=int, default=1000, help="seed replays (default: 1000)")
    inclusion.add_argument("--seed", type=int, default=0, help="first replay seed (default: 0)")
    inclusion.set_defaults(func=_cmd_batch_inclusion_probabilities)

    serve = sub.add_parser("serve", help="run the local profile (API and web app)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--log-level", default="info")
    serve.set_defaults(func=_cmd_serve)

    ugc = sub.add_parser("ugc", help="the user-generated data store")
    usub = ugc.add_subparsers(dest="ugc_command", metavar="<ugc command>")
    wipe = usub.add_parser("wipe", help="delete user-generated rows and files")
    wipe.add_argument("--all", action="store_true", help="everything (needs --yes)")
    wipe.add_argument("--site", default=None, help="a site hash")
    wipe.add_argument("--who", default=None, help="an edit label")
    wipe.add_argument("--before", default=None, help="created before this ISO date")
    wipe.add_argument("--kind", default=None, help="an upload or feature kind")
    wipe.add_argument("--dry-run", action="store_true", help="count, delete nothing")
    wipe.add_argument("--yes", action="store_true", help="confirm --all")
    wipe.add_argument("--home", default=None, help="a local profile's home")
    wipe.set_defaults(func=_cmd_ugc_wipe)

    mirror = sub.add_parser("mirror", help="build mirrors into the public bucket")
    msub = mirror.add_subparsers(dest="mirror_command", metavar="<mirror command>")
    mrun = msub.add_parser("run", help="run one mirror job and publish its catalogue entries")
    mrun.add_argument(
        "name",
        choices=[
            "overture",
            "minigrids",
            "worldpop",
            "ghsl",
            # the 100 m raster for the shared index; `ghsl-pop` is the history series
            "ghsl-pop-100m",
            "grid",
            "grid-planned",
            "tiles",
            "worldcover",
            "gsa",
            "dre",
            "wind",
            "wind10",
            "ramp",
            "misau",
            "ingd",
            *HISTORY_MIRRORS,
            *RISK_MIRRORS,
        ],
    )
    mrun.add_argument("--country", default="MOZ")
    mrun.add_argument("--themes", default=None, help="comma-separated Overture themes")
    mrun.add_argument("--bounds", default=None, help="xmin,ymin,xmax,ymax to restrict a test run")
    mrun.set_defaults(func=_cmd_mirror_run)

    mmini = msub.add_parser("minigrids", help="build a country mini-grid list in its own namespace")
    mmini.add_argument("--iso3", dest="country", required=True)
    mmini.set_defaults(func=_cmd_mirror_run, name="minigrids", themes=None, bounds=None)
    planned = msub.add_parser("grid-planned", help="build the planned grid in its own namespace")
    planned.add_argument("--iso3", dest="country", required=True)
    planned.set_defaults(func=_cmd_mirror_run, name="grid-planned", themes=None, bounds=None)

    wealth = sub.add_parser("wealth", help="the relative wealth index's national tables")
    wsub = wealth.add_subparsers(dest="wealth_command", metavar="<wealth command>")
    wtiles = wsub.add_parser(
        "tiles", help="households per zoom-14 tile from the precompute, into the public bucket"
    )
    wtiles.add_argument("--country", default="MOZ")
    wtiles.set_defaults(func=_cmd_wealth_tiles)
    wreg = wsub.add_parser(
        "register-rwi", help="the relative wealth index's catalogue entry (metadata, no data)"
    )
    wreg.add_argument("--country", default="MOZ")
    wreg.set_defaults(func=_cmd_wealth_register_rwi)
    wcache = wsub.add_parser(
        "cache-rwi",
        help="a copy of the index file into the private cache, checked against its hash",
    )
    wcache.add_argument("--country", required=True)
    wcache.add_argument("--file", required=True, help="the country's index CSV")
    wcache.set_defaults(func=_cmd_wealth_cache_rwi)

    hydro = sub.add_parser("hydro", help="the hydro reading's private data")
    hsub = hydro.add_subparsers(dest="hydro_command", metavar="<hydro command>")
    hriv = hsub.add_parser(
        "rivers", help="HydroRIVERS cut to a country, into the private bucket only"
    )
    hriv.add_argument("--country", default="MOZ")
    hriv.add_argument(
        "--zip",
        required=True,
        help="HydroRIVERS_v10_af_shp.zip fetched by hand (the scripted download is not repeated)",
    )
    hriv.add_argument("--dry-run", help="write the cut to this local folder, not the bucket")
    hriv.set_defaults(func=_cmd_hydro_rivers)
    hatl = hsub.add_parser(
        "atlas",
        help="RiverATLAS's discharge and gradient joined to HydroRIVERS, private only",
    )
    hatl.add_argument("--country", default="MOZ")
    hatl.add_argument("--zip", help="RiverATLAS_Data_v10.gdb.zip on disk, instead of the upload")
    hatl.add_argument("--dry-run", help="write the table to this local folder, not the bucket")
    hatl.set_defaults(func=_cmd_hydro_atlas)

    cat = sub.add_parser("catalogue", help="the dataset catalogue in the public bucket")
    csub = cat.add_subparsers(dest="catalogue_command", metavar="<catalogue command>")
    crb = csub.add_parser("rebuild", help="rebuild the index from the per-version entries")
    crb.set_defaults(func=_cmd_catalogue_rebuild)
    cpt = csub.add_parser("publish-tables", help="publish the project's tables to the bucket")
    cpt.set_defaults(func=_cmd_catalogue_publish_tables)

    home = sub.add_parser("homesteads", help="the twin's households as homesteads")
    hsub = home.add_subparsers(dest="homesteads_command", metavar="<homesteads command>")
    for name, fn, helptext in (
        ("survey", _cmd_homesteads_survey, "the calibration tables, nothing written"),
        ("build", _cmd_homesteads_build, "the side tables and the catalogue entry"),
    ):
        hp = hsub.add_parser(name, help=helptext)
        hp.add_argument("--country", default="MOZ")
        hp.add_argument("--variant", choices=("cut15", "cut8"), default="cut15")
        if name == "survey":
            hp.add_argument("--out", default=None, help="write the JSON here")
        hp.set_defaults(func=fn)
    hc = hsub.add_parser(
        "check", help="the household rules' national check, into the data package's table"
    )
    hc.add_argument("--country", default="MOZ")
    hc.add_argument("--name", default="Mozambique", help="the country's name, as pages print it")
    hc.add_argument("--out", default=None, help="the table to write (the package's by default)")
    hc.set_defaults(func=_cmd_homesteads_check)
    hpub = hsub.add_parser("publish", help="the catalogue entry for side tables already written")
    hpub.add_argument("--country", default="MOZ")
    hpub.set_defaults(func=_cmd_homesteads_publish)

    pre = sub.add_parser("precompute", help="nationwide per-building and per-cell precompute")
    pre.add_argument("command_mode", choices=["plan", "run"])
    pre.add_argument("--country", default="MOZ")
    pre.set_defaults(func=_cmd_precompute)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    result: int = args.func(args)
    return result


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
