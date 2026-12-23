"""Build Find sites' settlement table for a country and store it privately
(`gisele.data.find_sites`).

One row per DRE Atlas settlement, every figure the screens and the ranking read, with a
source column beside each grid distance. Reads data already mirrored: the public bucket, and
the private one for the river tables, so it needs both buckets set
(`GISELE_S3_*`).

    uv run python scripts/find_sites_table.py --iso3 MOZ --limit 300   # smoke, never stored
    uv run python scripts/find_sites_table.py --iso3 MOZ --dry-run
    uv run python scripts/find_sites_table.py --iso3 MOZ

`--communities` builds the community tables from the stored settlement table and the atlas's
outlines (`gisele.data.find_sites_communities`), one at each merge distance, without reading any
other layer or moving the settlement table:

    uv run python scripts/find_sites_table.py --iso3 MOZ --communities --limit 300   # smoke
    uv run python scripts/find_sites_table.py --iso3 MOZ --communities
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

import numpy as np


def context() -> Any:
    """The data context the build reads: the public bucket, and the private one as the point
    cache, where the river tables live (`gisele.data.rivers`). `DataContext.from_env` sets no
    point cache, so without this the rivers would read as unavailable and every settlement's
    cropland near water would be 0."""
    from gisele.data.adapters import DataContext
    from gisele.data.cache import Cache
    from gisele.data.storage import private_store

    ctx = DataContext.from_env(cache=None)
    ctx.point_cache = ctx.point_cache or Cache(private_store())
    return ctx


def summary(loaded: Any) -> dict[str, Any]:
    from gisele.data import find_sites as fs

    t = loaded.table
    info: dict[str, Any] = {
        "version": loaded.version,
        "rows": t.num_rows,
        "coverage": fs.coverage(t),
        "sources": loaded.sources,
    }
    for k in ("mv_km", "hv_km", "substation_km", "num_buildings", "density", "radiance"):
        if k in t.column_names:
            v = np.asarray(fs._f(t.column(k)))
            ok = np.isfinite(v)
            info[f"{k}_p10_50_90"] = (
                np.percentile(v[ok], [10, 50, 90]).round(2).tolist() if ok.any() else []
            )
    for k in ("mv_source", "hv_source", "substation_source"):
        if k in t.column_names:
            vals = t.column(k).to_pylist()
            info[f"{k}_counts"] = {str(s): vals.count(s) for s in sorted(set(map(str, vals)))}
    return info


def community_summary(loaded: Any) -> dict[str, Any]:
    """A community table's counts: communities, members, and how many a study can't combine
    whole."""
    from gisele.api.dre import MAX_PICKS
    from gisele.data import find_sites as fs

    t = loaded.table
    members = np.asarray(fs._f(t.column("members")))
    b = np.asarray(fs._f(t.column("num_buildings")))
    return {
        "version": loaded.version,
        "communities": t.num_rows,
        "settlements": int(members.sum()),
        "with_more_than_one_member": int((members > 1).sum()),
        "largest_members": int(members.max()) if len(members) else 0,
        f"more_than_{MAX_PICKS}_members": int((members > MAX_PICKS).sum()),
        "buildings_p10_50_90": np.percentile(b, [10, 50, 90]).round(1).tolist() if len(b) else [],
        "at_least_100_buildings": int((b >= 100).sum()),
    }


def communities(iso3: str, dry_run: bool, limit: int | None, ctx: Any = None) -> dict[str, Any]:
    """Build (and unless a dry run or a smoke, store) each community table."""
    from gisele.data import find_sites as fs
    from gisele.data import find_sites_communities as fc
    from gisele.data.storage import private_store

    private = private_store()
    info: dict[str, Any] = {}
    for unit, loaded in fc.build(ctx or context(), private, iso3, limit=limit):
        info[unit] = community_summary(loaded)
        if not dry_run and limit is None:
            info[unit]["key"] = fs.write(
                private, iso3, loaded.table, loaded.version, loaded.sources, unit=unit
            )
    return info


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--iso3", default="MOZ")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true", help="build and summarise, store nothing")
    ap.add_argument(
        "--limit", type=int, default=None, help="a smoke table of N settlements, never stored"
    )
    ap.add_argument(
        "--communities",
        action="store_true",
        help="build the community tables from the stored settlement table",
    )
    args = ap.parse_args()
    if args.communities:
        t0 = time.time()
        info = communities(args.iso3, args.dry_run, args.limit)
        info["seconds"] = round(time.time() - t0, 1)
        print(json.dumps(info, indent=2, default=str))
        return
    from gisele.data import find_sites as fs
    from gisele.data.storage import private_store

    ctx = context()
    t0 = time.time()
    loaded = fs.build(ctx, args.iso3, threads=args.threads, limit=args.limit)
    info = summary(loaded)
    if not args.dry_run and args.limit is None:
        info["key"] = fs.write(
            private_store(), args.iso3, loaded.table, loaded.version, loaded.sources
        )
    info["seconds"] = round(time.time() - t0, 1)
    print(json.dumps(info, indent=2, default=str))


if __name__ == "__main__":
    main()
