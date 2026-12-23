"""The user-generated data store: what users upload, draw and place.

The tables live in the
registry's SQLite file, named `ugc_<table>`. Files go under `ugc/<site_hash>/` in the private store,
and nowhere else, so the wipe is complete.

`who` is the free-text label the app asks for once per browser; it is not
authentication. Every table has a nullable `user_id` for sign-in at release.
"""

from __future__ import annotations

import contextlib
import json
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from gisele.api.db import Database
from gisele.data.storage import NotFound, ObjectStore, StoreError

PREFIX = "ugc"
TABLES = ("features", "uploads", "assumption_sets")

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS ugc_features (
    id text PRIMARY KEY, site_hash text NOT NULL, kind text NOT NULL, geometry text,
    properties text NOT NULL DEFAULT '{}', who text, user_id text, created text NOT NULL,
    updated text NOT NULL, deleted_at text, source_run text);
CREATE TABLE IF NOT EXISTS ugc_uploads (
    id text PRIMARY KEY, site_hash text NOT NULL, kind text NOT NULL, filename text NOT NULL,
    bucket_key text NOT NULL, schema_version text NOT NULL, who text, user_id text,
    created text NOT NULL, deleted_at text, source_run text, rows integer, summary text);
CREATE TABLE IF NOT EXISTS ugc_assumption_sets (
    id text PRIMARY KEY, site_hash text, name text NOT NULL, who text, user_id text,
    created text NOT NULL, payload text NOT NULL);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def bucket_key(site_hash: str, upload_id: str, filename: str) -> str:
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in filename)[:120] or "file"
    return f"{PREFIX}/{site_hash}/uploads/{upload_id}/{safe}"


@dataclass
class Ugc:
    db: Database
    store: ObjectStore

    def table(self, name: str) -> str:
        return f"ugc_{name}"

    def ensure(self) -> None:
        """Create the tables where they are missing."""
        for stmt in [s for s in SQLITE_SCHEMA.split(";") if s.strip()]:
            self.db.execute(stmt)

    # ------------------------------------------------------------------ uploads
    def add_upload(
        self,
        site_hash: str,
        kind: str,
        filename: str,
        data: bytes,
        schema_version: str,
        who: str | None,
        source_run: str | None,
        rows: int,
        summary: dict[str, Any],
    ) -> dict[str, Any]:
        uid = "u_" + secrets.token_hex(8)
        key = bucket_key(site_hash, uid, filename)
        self.store.put_bytes(key, data, "text/csv")
        created = now()
        self.db.execute(
            f"INSERT INTO {self.table('uploads')} (id, site_hash, kind, filename, bucket_key, "
            "schema_version, who, created, source_run, rows, summary) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                uid,
                site_hash,
                kind,
                filename,
                key,
                schema_version,
                who,
                created,
                source_run,
                rows,
                json.dumps(summary),
            ),
        )
        return self.get_upload(uid) or {}

    def _row(self, r: dict[str, Any]) -> dict[str, Any]:
        s = r.get("summary")
        if isinstance(s, str):
            with contextlib.suppress(ValueError):
                r["summary"] = json.loads(s)
        for k in ("created", "deleted_at"):
            if r.get(k) is not None and not isinstance(r[k], str):
                r[k] = r[k].isoformat()
        return r

    def get_upload(self, uid: str) -> dict[str, Any] | None:
        rows = self.db.query(
            f"SELECT * FROM {self.table('uploads')} WHERE id = %s AND deleted_at IS NULL", (uid,)
        )
        return self._row(rows[0]) if rows else None

    def list_uploads(self, site_hash: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            f"SELECT * FROM {self.table('uploads')} WHERE site_hash = %s AND deleted_at IS NULL "
            "ORDER BY created",
            (site_hash,),
        )
        return [self._row(r) for r in rows]

    def read_upload(self, uid: str) -> bytes | None:
        row = self.get_upload(uid)
        if row is None:
            return None
        try:
            return self.store.get_bytes(str(row["bucket_key"]))
        except (NotFound, StoreError):
            return None

    # ------------------------------------------------------------------ features
    # The map's edits, checked by `gisele.core.edits` before
    # they come here. Every read, change and delete is scoped to its author's `who`
    # until sign-in exists: no visitor sees or touches another's edits.
    def add_feature(
        self,
        site_hash: str,
        kind: str,
        geometry: dict[str, Any],
        properties: dict[str, Any],
        who: str,
        source_run: str | None = None,
    ) -> dict[str, Any]:
        fid = "f_" + secrets.token_hex(8)
        stamp = now()
        self.db.execute(
            f"INSERT INTO {self.table('features')} (id, site_hash, kind, geometry, properties, "
            "who, created, updated, source_run) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                fid,
                site_hash,
                kind,
                json.dumps(geometry),
                json.dumps(properties),
                who,
                stamp,
                stamp,
                source_run,
            ),
        )
        return self.get_feature(fid, who) or {}

    def _feature(self, r: dict[str, Any]) -> dict[str, Any]:
        for k in ("geometry", "properties"):
            if isinstance(r.get(k), str):
                with contextlib.suppress(ValueError):
                    r[k] = json.loads(r[k])
        for k in ("created", "updated", "deleted_at"):
            if r.get(k) is not None and not isinstance(r[k], str):
                r[k] = r[k].isoformat()
        return r

    def get_feature(self, fid: str, who: str) -> dict[str, Any] | None:
        rows = self.db.query(
            f"SELECT * FROM {self.table('features')} WHERE id = %s AND who = %s "
            "AND deleted_at IS NULL",
            (fid, who),
        )
        return self._feature(rows[0]) if rows else None

    def list_features(self, site_hash: str, who: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            f"SELECT * FROM {self.table('features')} WHERE site_hash = %s AND who = %s "
            "AND deleted_at IS NULL ORDER BY created, id",
            (site_hash, who),
        )
        return [self._feature(r) for r in rows]

    def count_features(self, site_hash: str, who: str) -> int:
        """How many live edits this author has on the site (the cap in `gisele.core.edits`)."""
        rows = self.db.query(
            f"SELECT COUNT(*) AS n FROM {self.table('features')} WHERE site_hash = %s "
            "AND who = %s AND deleted_at IS NULL",
            (site_hash, who),
        )
        return int(rows[0]["n"]) if rows else 0

    def live_ids(self, site_hash: str, ids: Iterable[str]) -> set[str]:
        """Which of `ids` are still live on the site, whoever drew them. A run's page asks
        this of its snapshot, which keeps no author label (a link is not an author)."""
        wanted = sorted(set(ids))
        if not wanted:
            return set()
        marks = ", ".join(["%s"] * len(wanted))
        rows = self.db.query(
            f"SELECT id FROM {self.table('features')} WHERE site_hash = %s "
            f"AND deleted_at IS NULL AND id IN ({marks})",
            (site_hash, *wanted),
        )
        return {str(r["id"]) for r in rows}

    def update_feature(
        self, fid: str, who: str, geometry: dict[str, Any], properties: dict[str, Any]
    ) -> dict[str, Any] | None:
        if self.get_feature(fid, who) is None:
            return None
        self.db.execute(
            f"UPDATE {self.table('features')} SET geometry = %s, properties = %s, updated = %s "
            "WHERE id = %s AND who = %s AND deleted_at IS NULL",
            (json.dumps(geometry), json.dumps(properties), now(), fid, who),
        )
        return self.get_feature(fid, who)

    def delete_feature(self, fid: str, who: str) -> bool:
        """A soft delete: the row stays, with `deleted_at`, until the wipe removes it."""
        if self.get_feature(fid, who) is None:
            return False
        stamp = now()
        self.db.execute(
            f"UPDATE {self.table('features')} SET deleted_at = %s, updated = %s "
            "WHERE id = %s AND who = %s",
            (stamp, stamp, fid, who),
        )
        return True

    # ------------------------------------------------------------------ the wipe
    def wipe(
        self,
        site_hash: str | None = None,
        who: str | None = None,
        before: str | None = None,
        kind: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, int]:
        """Delete rows and bucket objects matching every filter given (none: all of it).
        Returns the counts per table and the objects deleted."""
        where, args = [], []
        if site_hash:
            where.append("site_hash = %s")
            args.append(site_hash)
        if who:
            where.append("who = %s")
            args.append(who)
        if before:
            where.append("created < %s")
            args.append(before)
        counts: dict[str, int] = {}
        keys: list[str] = []
        for t in TABLES:
            w = list(where)
            a: list[Any] = list(args)
            if kind:
                if t == "assumption_sets":
                    counts[t] = 0
                    continue
                w.append("kind = %s")
                a.append(kind)
            clause = (" WHERE " + " AND ".join(w)) if w else ""
            rows = self.db.query(f"SELECT * FROM {self.table(t)}{clause}", a)
            counts[t] = len(rows)
            if t == "uploads":
                keys += [str(r["bucket_key"]) for r in rows]
            if not dry_run and rows:
                self.db.execute(f"DELETE FROM {self.table(t)}{clause}", a)
        # objects under the prefix with no row left (a filter on the whole store only)
        if not where and not kind:
            with contextlib.suppress(NotFound, StoreError):
                keys = sorted(set(keys) | set(self.store.list(PREFIX + "/")))
        counts["objects"] = len(keys)
        if not dry_run and keys:
            self.store.delete_many(keys)
        return counts
