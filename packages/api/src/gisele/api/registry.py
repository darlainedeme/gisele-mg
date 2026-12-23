"""The run registry: sites, runs, block runs, jobs, datasets and the block cache.

SQLite, with the same tables (geometry as GeoJSON text, JSON as text). Only metadata lives here;
block outputs live in run folders.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gisele.api.db import Database, DatabaseError, connect
from gisele.core.types import Provenance
from gisele.data import scope

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS sites (
    site_id text PRIMARY KEY, aoi_hash text NOT NULL, name text, entry_mode text NOT NULL,
    iso3 text, as_of_year integer, buffer_m real NOT NULL, area_km2 real NOT NULL,
    geom text NOT NULL, site_card text NOT NULL, created_at text NOT NULL);
CREATE INDEX IF NOT EXISTS sites_aoi_hash_idx ON sites (aoi_hash);
CREATE TABLE IF NOT EXISTS runs (
    run_id text PRIMARY KEY, site_id text NOT NULL REFERENCES sites (site_id), run_key text NOT NULL,
    profile text NOT NULL, code_version text NOT NULL, git_sha text NOT NULL, seed integer NOT NULL,
    params text NOT NULL, status text NOT NULL, folder_uri text NOT NULL,
    created_at text NOT NULL, updated_at text NOT NULL, moved_to text);
CREATE INDEX IF NOT EXISTS runs_key_idx ON runs (run_key);
CREATE TABLE IF NOT EXISTS block_runs (
    run_id text NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE, block text NOT NULL,
    status text NOT NULL, cache_key text, output_uri text, output_sha256 text,
    started_at text, finished_at text, duration_ms integer, error text,
    PRIMARY KEY (run_id, block));
CREATE TABLE IF NOT EXISTS jobs (
    job_id text PRIMARY KEY, run_id text NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    block text NOT NULL, backend text NOT NULL, backend_ref text, status text NOT NULL, error text,
    created_at text NOT NULL, updated_at text NOT NULL);
CREATE TABLE IF NOT EXISTS run_datasets (
    run_id text NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE, dataset_id text NOT NULL,
    version text NOT NULL, mode text NOT NULL, tag text, uri text, checksum text, licence text,
    retrieved_at text, PRIMARY KEY (run_id, dataset_id, version));
CREATE TABLE IF NOT EXISTS block_cache (
    cache_key text PRIMARY KEY, block text NOT NULL, output_uri text NOT NULL,
    output_sha256 text NOT NULL, created_at text NOT NULL);
"""


# what a saved site is: a study, or one of the tool's own internal runs. The app's entry modes save
# studies; the smoke and overlap runners save "smoke", the probe and acceptance runners "probe".
# Home lists studies, and one switch shows the rest.
SITE_KINDS = ("study", "smoke", "probe", "test")

SITE_STORE_COLUMNS = (
    ("site_hash", "text"),
    ("admin1", "text"),
    ("admin2", "text"),
    ("admin3", "text"),
    ("centroid_lon", "real"),
    ("centroid_lat", "real"),
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def site_name(row: Mapping[str, Any]) -> str | None:
    """A site's name as every page shows it: the registry's `name`, which a rename
    writes, else the card block 0 stored. Every save writes both from the same input, so
    a site never renamed reads as it did."""
    name = row.get("name")
    if name:
        return str(name)
    card = _json(row.get("site_card")) or {}
    return card.get("name") if isinstance(card, dict) else None


def named_card(row: Mapping[str, Any]) -> dict[str, Any]:
    """The site's card as `GET /api/sites/{id}` serves it: block 0's card, unchanged in
    store, with the site's name (`site_name`) in place of the one it was saved with."""
    card = dict(_json(row.get("site_card")) or {})
    card["name"] = site_name(row)
    return card


def _own(alias: str = "") -> tuple[str, tuple[Any, ...]]:
    """The condition that keeps a query to this app's rows. Production's rows carry no app, as every
    row written before previews did; a preview's carry its app's name. Production lists and opens
    only its own rows, and a preview only its own."""
    col = f"{alias}.app" if alias else "app"
    name = scope.app()
    return (f"{col} IS NULL", ()) if name is None else (f"{col} = %s", (name,))


def _json(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


# a finished step of run `r` whose output was kept out of the block cache (a MicroGridsPy
# solve or pass that failed): such a run is shown as it is and never reused
KEPT_OUT = (
    "SELECT 1 FROM block_runs b WHERE b.run_id = r.run_id AND b.status = 'done' "
    "AND b.cache_key IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM block_cache c WHERE c.cache_key = b.cache_key)"
)


class Registry:
    def __init__(self, db: Database) -> None:
        self.db = db

    @classmethod
    def local(cls, path: Path) -> Registry:
        reg = cls(connect(path))
        for stmt in [s for s in SQLITE_SCHEMA.split(";") if s.strip()]:
            reg.db.execute(stmt)
        # a registry from before the runs knew their continuation
        cols = {r["name"] for r in reg.db.query("PRAGMA table_info(runs)")}
        if "moved_to" not in cols:
            reg.db.execute("ALTER TABLE runs ADD COLUMN moved_to text")
        # the site store's columns
        scols = {r["name"] for r in reg.db.query("PRAGMA table_info(sites)")}
        for col, kind in SITE_STORE_COLUMNS:
            if col not in scols:
                reg.db.execute(f"ALTER TABLE sites ADD COLUMN {col} {kind}")
        # the batch a site and its runs belong to
        scols = {r["name"] for r in reg.db.query("PRAGMA table_info(sites)")}
        if "batch_id" not in scols:
            reg.db.execute("ALTER TABLE sites ADD COLUMN batch_id text")
        cols = {r["name"] for r in reg.db.query("PRAGMA table_info(runs)")}
        if "batch_id" not in cols:
            reg.db.execute("ALTER TABLE runs ADD COLUMN batch_id text")
        # what the site is, a study or an internal run
        scols = {r["name"] for r in reg.db.query("PRAGMA table_info(sites)")}
        if "kind" not in scols:
            reg.db.execute("ALTER TABLE sites ADD COLUMN kind text NOT NULL DEFAULT 'study'")
        # the app a row belongs to, none for production's
        for table in ("sites", "runs"):
            tcols = {r["name"] for r in reg.db.query(f"PRAGMA table_info({table})")}
            if "app" not in tcols:
                reg.db.execute(f"ALTER TABLE {table} ADD COLUMN app text")
        return reg

    # ------------------------------------------------------------------ sites
    def upsert_site(
        self,
        site_id: str,
        aoi_hash: str,
        name: str | None,
        entry_mode: str,
        iso3: str | None,
        as_of_year: int | None,
        buffer_m: float,
        area_km2: float,
        geometry: dict[str, Any],
        card: dict[str, Any],
        batch_id: str | None = None,
        kind: str = "study",
    ) -> None:
        if kind not in SITE_KINDS:
            raise ValueError(f"a site's kind is one of {', '.join(SITE_KINDS)}, not {kind!r}")
        self.db.execute(
            "INSERT INTO sites (site_id, aoi_hash, name, entry_mode, iso3, as_of_year, buffer_m, "
            "area_km2, geom, site_card, created_at, batch_id, kind, app) VALUES (%s, %s, %s, %s, %s, "
            "%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (site_id) DO UPDATE SET "
            "name = EXCLUDED.name, site_card = EXCLUDED.site_card, as_of_year = EXCLUDED.as_of_year, "
            # the same outline saved from the app makes the site a study: a study is never
            # hidden because an internal run drew it first
            "kind = CASE WHEN EXCLUDED.kind = 'study' THEN 'study' ELSE sites.kind END",
            (
                site_id,
                aoi_hash,
                name,
                entry_mode,
                iso3,
                as_of_year,
                buffer_m,
                area_km2,
                json.dumps(geometry),
                json.dumps(card),
                now(),
                batch_id,
                kind,
                scope.app(),
            ),
        )

    def set_site_store(
        self,
        site_id: str,
        site_hash: str,
        admin: tuple[str | None, str | None, str | None],
        centroid: tuple[float, float],
    ) -> None:
        """The site store's columns of a site."""
        self.db.execute(
            "UPDATE sites SET site_hash = %s, admin1 = %s, admin2 = %s, admin3 = %s, "
            "centroid_lon = %s, centroid_lat = %s WHERE site_id = %s",
            (site_hash, *admin, centroid[0], centroid[1], site_id),
        )

    def list_studies(self, limit: int = 500, internal: bool = False) -> list[dict[str, Any]]:
        """Saved studies: a site and its runs, the latest run first, with the columns the list
        groups and sorts on. Studies only, unless `internal` adds the tool's own smoke, probe and
        test runs. This app's sites only."""
        own, own_args = _own("s")
        rows = self.db.query(
            "SELECT s.site_id, s.site_hash, s.name, s.iso3, s.admin1, s.admin2, s.admin3, "
            "s.area_km2, s.entry_mode, s.kind, s.created_at, s.centroid_lon, s.centroid_lat, "
            "s.site_card, COUNT(r.run_id) AS run_count, MAX(r.created_at) AS last_run_at "
            "FROM sites s LEFT JOIN runs r ON r.site_id = s.site_id "
            # a batch's sites are its own, kept off Home
            f"WHERE s.batch_id IS NULL AND {own} "
            + ("" if internal else "AND s.kind = 'study' ")
            + "GROUP BY s.site_id, s.site_hash, s.name, s.iso3, s.admin1, s.admin2, s.admin3, "
            "s.area_km2, s.entry_mode, s.kind, s.created_at, s.centroid_lon, s.centroid_lat, "
            "s.site_card ORDER BY MAX(r.created_at) DESC LIMIT %s",
            (*own_args, limit),
        )
        out = [_stringify_times(r) for r in rows]
        latest = self.db.query(
            "SELECT r.site_id, r.run_id, r.status FROM runs r JOIN ("
            "SELECT site_id, MAX(created_at) AS m FROM runs GROUP BY site_id) x "
            "ON x.site_id = r.site_id AND x.m = r.created_at"
        )
        by = {str(r["site_id"]): r for r in latest}
        for r in out:
            # a site saved before the site store's columns: its card has the divisions
            card = _json(r.pop("site_card", None)) or {}
            if isinstance(card, dict):
                for col, key in (("admin1", "province"), ("admin2", "district")):
                    if r.get(col) is None:
                        r[col] = (card.get(key) or {}).get("value")
            last = by.get(str(r["site_id"]))
            r["last_run"] = last["run_id"] if last else None
            r["last_status"] = last["status"] if last else None
            r["run_count"] = int(r.get("run_count") or 0)
        return out

    def rename_site(self, site_id: str, name: str) -> bool:
        """A site's display name: the `name` column only. Block 0's stored card keeps
        the name the site was saved with, so no block's key and no stored output moves.
        False when there is no such site."""
        own, own_args = _own()
        if not self.db.query(
            f"SELECT site_id FROM sites WHERE site_id = %s AND {own}", (site_id, *own_args)
        ):
            return False
        self.db.execute("UPDATE sites SET name = %s WHERE site_id = %s", (name, site_id))
        return True

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        """A site of this app's, or None: another app's site is not found here."""
        own, own_args = _own()
        geom = "geom"
        rows = self.db.query(
            f"SELECT site_id, aoi_hash, name, entry_mode, iso3, as_of_year, buffer_m, area_km2, {geom}, "
            f"site_card FROM sites WHERE site_id = %s AND {own}",
            (site_id, *own_args),
        )
        if not rows:
            return None
        row = rows[0]
        row["geom"] = _json(row["geom"])
        row["site_card"] = _json(row["site_card"])
        return row

    # ------------------------------------------------------------------ runs
    def create_run(
        self,
        run_id: str,
        site_id: str,
        run_key: str,
        profile: str,
        code_version: str,
        git_sha: str,
        seed: int,
        params: dict[str, Any],
        folder_uri: str,
        batch_id: str | None = None,
        *,
        ignore_conflict: bool = False,
    ) -> bool:
        t = now()
        conflict = " ON CONFLICT (run_id) DO NOTHING" if ignore_conflict else ""
        return (
            self.db.execute(
                "INSERT INTO runs (run_id, site_id, run_key, profile, code_version, git_sha, seed, params, "
                "status, folder_uri, created_at, updated_at, batch_id, app) "
                f"VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s){conflict}",
                (
                    run_id,
                    site_id,
                    run_key,
                    profile,
                    code_version,
                    git_sha,
                    seed,
                    json.dumps(params),
                    "running",
                    folder_uri,
                    t,
                    t,
                    batch_id,
                    scope.app(),
                ),
            )
            == 1
        )

    def find_done_run(self, run_key: str) -> str | None:
        """The latest finished run with this key whose every computed step is in the block
        cache. A run holding an output kept out of the cache (a MicroGridsPy solve that
        failed) is shown as it is but never reused, so the same inputs try again. This app's
        runs only."""
        own, own_args = _own("r")
        rows = self.db.query(
            f"SELECT r.run_id FROM runs r WHERE r.run_key = %s AND r.status = 'done' AND {own} "
            f"AND NOT EXISTS ({KEPT_OUT}) ORDER BY r.created_at DESC LIMIT 1",
            (run_key, *own_args),
        )
        return str(rows[0]["run_id"]) if rows else None

    def kept_out_of_cache(self, run_id: str) -> bool:
        """Whether a finished step of the run holds an output kept out of the block cache,
        as a MicroGridsPy solve or pass that failed does: `find_done_run` never reuses such
        a run, and a submitted set of changes never hands it back either."""
        rows = self.db.query(
            f"SELECT r.run_id FROM runs r WHERE r.run_id = %s AND EXISTS ({KEPT_OUT})",
            (run_id,),
        )
        return bool(rows)

    # ------------------------------------------------------------------ jobs
    def put_job(
        self,
        job_id: str,
        run_id: str,
        block: str,
        backend: str,
        backend_ref: str | None,
        status: str,
        error: str | None = None,
    ) -> None:
        """A computation of a run away from the API: the run worker's (block "run")."""
        t = now()
        self.db.execute(
            "INSERT INTO jobs (job_id, run_id, block, backend, backend_ref, status, error, "
            "created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (job_id) DO UPDATE SET backend_ref = EXCLUDED.backend_ref, "
            "status = EXCLUDED.status, error = EXCLUDED.error, updated_at = EXCLUDED.updated_at",
            (job_id, run_id, block, backend, backend_ref, status, error, t, t),
        )

    def touch_job(self, job_id: str, status: str = "running") -> None:
        """The worker's heartbeat, and its last word."""
        self.db.execute(
            "UPDATE jobs SET status = %s, updated_at = %s WHERE job_id = %s",
            (status, now(), job_id),
        )

    def get_jobs(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT job_id, block, backend, backend_ref, status, error, created_at, updated_at "
            "FROM jobs WHERE run_id = %s ORDER BY job_id",
            (run_id,),
        )
        return [_stringify_times(r) for r in rows]

    def set_run_status(self, run_id: str, status: str) -> None:
        self.db.execute(
            "UPDATE runs SET status = %s, updated_at = %s WHERE run_id = %s",
            (status, now(), run_id),
        )

    def set_moved_to(self, run_id: str, to_run: str) -> None:
        """The run continues in `to_run`: block 7 moved the power house, or a batch run's loop
        re-runs on MicroGridsPy."""
        self.db.execute(
            "UPDATE runs SET moved_to = %s, updated_at = %s WHERE run_id = %s",
            (to_run, now(), run_id),
        )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """A run of this app's, or None: another app's run is not found here."""
        own, own_args = _own("r")
        rows = self.db.query(
            "SELECT r.run_id, r.site_id, r.run_key, r.profile, r.code_version, r.git_sha, r.seed, r.params, "
            "r.status, r.folder_uri, r.created_at, r.updated_at, r.moved_to, r.batch_id, s.name, "
            f"s.iso3 FROM runs r JOIN sites s ON s.site_id = r.site_id WHERE r.run_id = %s AND {own}",
            (run_id, *own_args),
        )
        if not rows:
            return None
        row = rows[0]
        row["params"] = _json(row["params"])
        return _stringify_times(row)

    def site_runs(self, site_id: str, limit: int = 10) -> list[str]:
        """A site's run ids, newest first."""
        own, own_args = _own()
        rows = self.db.query(
            f"SELECT run_id FROM runs WHERE site_id = %s AND {own} ORDER BY created_at DESC LIMIT %s",
            (site_id, *own_args, limit),
        )
        return [str(r["run_id"]) for r in rows]

    def list_runs(
        self, limit: int = 50, internal: bool = False, status: str | None = None
    ) -> list[dict[str, Any]]:
        """The latest runs, a batch's left out; `batch_runs` lists those. The runs of studies only,
        unless `internal` adds the internal runs', and only those of `status` when it is given.
        Every filter is applied before the limit, so the list is the newest `limit` of the runs that
        pass. This app's runs only."""
        own, own_args = _own("r")
        rows = self.db.query(
            "SELECT r.run_id, r.site_id, r.status, r.created_at, r.profile, s.name, s.iso3, s.area_km2, "
            "s.entry_mode, s.kind FROM runs r JOIN sites s ON s.site_id = r.site_id "
            f"WHERE r.batch_id IS NULL AND {own} "
            + ("" if internal else "AND s.kind = 'study' ")
            + ("" if status is None else "AND r.status = %s ")
            + "ORDER BY r.created_at DESC LIMIT %s",
            (*own_args, limit) if status is None else (*own_args, status, limit),
        )
        return [_stringify_times(r) for r in rows]

    # ------------------------------------------------------------------ batches
    def list_batches(self) -> list[dict[str, Any]]:
        """Every batch (block 13): its runs by status, first and last activity, and its country,
        read from its sites: `iso3` when every site with a country has the same one, None when they
        differ or none has one. This app's batches only."""
        own, own_args = _own("r")
        rows = self.db.query(
            "SELECT r.batch_id, COUNT(*) AS runs, "
            "SUM(CASE WHEN r.status = 'done' THEN 1 ELSE 0 END) AS done, "
            "SUM(CASE WHEN r.status = 'failed' THEN 1 ELSE 0 END) AS failed, "
            "MIN(r.created_at) AS created_at, MAX(r.updated_at) AS updated_at, "
            "MIN(s.iso3) AS iso3_min, MAX(s.iso3) AS iso3_max "
            "FROM runs r LEFT JOIN sites s ON s.site_id = r.site_id "
            f"WHERE r.batch_id IS NOT NULL AND {own} GROUP BY r.batch_id "
            "ORDER BY MIN(r.created_at) DESC",
            own_args,
        )
        out = []
        for r in rows:
            r = _stringify_times(r)
            for k in ("runs", "done", "failed"):
                r[k] = int(r.get(k) or 0)
            lo, hi = r.pop("iso3_min", None), r.pop("iso3_max", None)
            r["iso3"] = lo if lo == hi else None
            out.append(r)
        return out

    def batch_names(self, batch_id: str) -> dict[str, str]:
        """Each of a batch's runs with its site's name as the registry holds it now, a rename
        included: what the portfolio zip's key reads, so a renamed site's report is drawn again
        rather than served from a zip kept before the rename. A site with no name in the registry is
        left out: its card's name never changes."""
        rows = self.db.query(
            "SELECT r.run_id, s.name FROM runs r JOIN sites s ON s.site_id = r.site_id "
            "WHERE r.batch_id = %s",
            (batch_id,),
        )
        return {str(r["run_id"]): str(r["name"]) for r in rows if r.get("name")}

    def batch_runs(self, batch_id: str) -> list[dict[str, Any]]:
        """A batch's runs with their sites, oldest first: this app's runs only."""
        own, own_args = _own("r")
        rows = self.db.query(
            "SELECT r.run_id, r.site_id, r.status, r.params, r.created_at, r.updated_at, "
            "r.moved_to, r.code_version, r.git_sha, s.name, s.iso3, s.admin1, s.admin2, "
            "s.centroid_lon, s.centroid_lat, s.area_km2, s.entry_mode "
            f"FROM runs r JOIN sites s ON s.site_id = r.site_id WHERE r.batch_id = %s AND {own} "
            "ORDER BY r.created_at",
            (batch_id, *own_args),
        )
        out = []
        for r in rows:
            r["params"] = _json(r["params"])
            out.append(_stringify_times(r))
        return out

    def delete_batch(self, batch_id: str | None) -> dict[str, Any]:
        """Remove a batch's runs and sites, or every batch's when `batch_id` is None ("they can all
        be deleted in one command"). The runs' block rows, jobs and ledgers go with them; a site
        goes too unless a run outside the batches still uses it. Returns the run ids, whose folders
        the caller removes from the bucket, and the counts. The block cache is shared by every run
        and is kept."""
        own, own_args = _own()
        where, args = (
            (f"batch_id IS NOT NULL AND {own}", own_args)
            if batch_id is None
            else (f"batch_id = %s AND {own}", (batch_id, *own_args))
        )
        runs = [
            str(r["run_id"]) for r in self.db.query(f"SELECT run_id FROM runs WHERE {where}", args)
        ]
        sites = [
            str(r["site_id"])
            for r in self.db.query(f"SELECT site_id FROM sites WHERE {where}", args)
        ]
        for table in ("block_runs", "jobs", "run_datasets"):
            self.db.execute(
                f"DELETE FROM {table} WHERE run_id IN (SELECT run_id FROM runs WHERE {where})", args
            )
        self.db.execute(f"DELETE FROM runs WHERE {where}", args)
        self.db.execute(
            f"DELETE FROM sites WHERE {where} AND NOT EXISTS "
            "(SELECT 1 FROM runs r WHERE r.site_id = sites.site_id)",
            args,
        )
        left = self.db.query(f"SELECT COUNT(*) AS n FROM sites WHERE {where}", args)
        kept = int(left[0]["n"]) if left else 0
        return {"runs": runs, "sites": len(sites) - kept, "sites_kept": kept}

    # ------------------------------------------------------------------ blocks
    def upsert_block(self, run_id: str, block: str, status: str, **fields: Any) -> None:
        """A step's row, written or brought up to date. The statement is an upsert, so a failed
        write is tried once more: a worker thread's database connection that the pooler closed while
        the thread was idle fails its first statement, and the connection is opened again on the
        next. A step whose status write failed died before it ran, its row left pending (one run's
        investor lens)."""
        cols = ["run_id", "block", "status", *fields]
        values = [run_id, block, status, *fields.values()]
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in ["status", *fields])
        sql = (
            f"INSERT INTO block_runs ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
            f"ON CONFLICT (run_id, block) DO UPDATE SET {updates}"
        )
        try:
            self.db.execute(sql, values)
        except DatabaseError:
            self.db.execute(sql, values)

    def get_blocks(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT block, status, cache_key, output_uri, output_sha256, started_at, finished_at, "
            "duration_ms, error FROM block_runs WHERE run_id = %s ORDER BY block",
            (run_id,),
        )
        return [_stringify_times(r) for r in rows]

    def similar_sizing_times(self, run_id: str, block: str) -> list[int]:
        """Recent uncached timings for this lens and profile, preferring the same site.

        The site's area is the available size proxy before looking at the outputs. A
        nearby size is within a factor of two, with at most nine samples for the median.
        """
        current, current_args = _own("r")
        own, own_args = _own("p")
        rows = self.db.query(
            "SELECT b.duration_ms FROM runs r JOIN sites s ON s.site_id = r.site_id "
            "JOIN runs p ON p.profile = r.profile AND p.run_id <> r.run_id "
            "JOIN sites ps ON ps.site_id = p.site_id JOIN block_runs b ON b.run_id = p.run_id "
            f"WHERE r.run_id = %s AND {current} AND {own} "
            "AND p.status = 'done' AND p.batch_id IS NULL AND ps.kind = 'study' "
            "AND COALESCE(p.params ->> 'supply_engine', 'preview') = 'preview' "
            "AND (p.site_id = r.site_id OR (s.area_km2 > 0 "
            "AND ps.area_km2 BETWEEN s.area_km2 / 2.0 AND s.area_km2 * 2.0)) "
            "AND b.block = %s AND b.status = 'done' AND b.duration_ms > 0 "
            "ORDER BY CASE WHEN p.site_id = r.site_id THEN 0 ELSE 1 END, p.created_at DESC "
            "LIMIT 9",
            (run_id, *current_args, *own_args, block),
        )
        return [int(row["duration_ms"]) for row in rows]

    def similar_study_times(self, area_km2: float | None) -> tuple[list[int], bool]:
        """Recent finished studies' wall time, ms: their first step's start to their last step's
        finish, the time a user waits and the worker is billed for. Steps run at once in the
        worker's pool, so the sum of their times is about twice that. On sites of half to twice
        `area_km2` (the size proxy `similar_sizing_times` uses), at most nine; else the nine most
        recent studies of any size, flagged. Find sites' estimate before a study starts."""
        own, own_args = _own("p")
        wall = "(julianday(MAX(b.finished_at)) - julianday(MIN(b.started_at))) * 86400000.0"
        base = (
            f"SELECT p.run_id, p.created_at, {wall} AS ms FROM runs p "
            "JOIN sites ps ON ps.site_id = p.site_id JOIN block_runs b ON b.run_id = p.run_id "
            f"WHERE {own} AND p.status = 'done' AND p.batch_id IS NULL AND ps.kind = 'study' "
            "AND COALESCE(p.params ->> 'supply_engine', 'preview') = 'preview' "
            "AND b.status = 'done' AND b.started_at IS NOT NULL AND b.finished_at IS NOT NULL "
            "{size}"
            "GROUP BY p.run_id, p.created_at ORDER BY p.created_at DESC LIMIT 9"
        )
        if area_km2 is not None and area_km2 > 0:
            rows = self.db.query(
                base.format(size="AND ps.area_km2 BETWEEN %s / 2.0 AND %s * 2.0 "),
                (*own_args, area_km2, area_km2),
            )
            got = [int(r["ms"]) for r in rows if r["ms"] and float(r["ms"]) > 0]
            if got:
                return got, False
        rows = self.db.query(base.format(size=""), own_args)
        return [int(r["ms"]) for r in rows if r["ms"] and float(r["ms"]) > 0], True

    # ------------------------------------------------------------------ datasets and cache
    def add_datasets(self, run_id: str, rows: list[Provenance]) -> None:
        if not rows:
            return
        stmts = [
            (
                "INSERT INTO run_datasets (run_id, dataset_id, version, mode, tag, uri, checksum, licence, "
                "retrieved_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (
                    run_id,
                    p.dataset_id,
                    p.version,
                    p.mode.value,
                    p.tag.value,
                    p.uri,
                    p.checksum,
                    p.licence,
                    p.retrieved_at,
                ),
            )
            for p in rows
        ]
        self.db.transaction(stmts)

    def get_datasets(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT dataset_id, version, mode, tag, uri, checksum, licence, retrieved_at FROM run_datasets "
            "WHERE run_id = %s ORDER BY dataset_id, version",
            (run_id,),
        )
        return [_stringify_times(r) for r in rows]

    def cache_get(self, key: str) -> dict[str, Any] | None:
        rows = self.db.query(
            "SELECT block, output_uri, output_sha256 FROM block_cache WHERE cache_key = %s", (key,)
        )
        return rows[0] if rows else None

    def cache_put(self, key: str, block: str, uri: str, sha: str) -> None:
        self.db.execute(
            "INSERT INTO block_cache (cache_key, block, output_uri, output_sha256, created_at) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (cache_key) DO NOTHING",
            (key, block, uri, sha, now()),
        )


def _stringify_times(row: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in row.items():
        out[k] = v.isoformat() if hasattr(v, "isoformat") else v
    return out
