"""Which space of the stores a process reads and writes.

Two copies of the app can share one registry and one private bucket, such as a server and a
trial copy of newer code. Without separate spaces they would also share every store a run finds
by key: the step cache, the finished runs a run reuses, the site rows, the point cache and the
site store. A trial of unreleased code that reused a version number could then write an output
under a key the server later computes, and the server would serve it with no error.

A copy whose `GISELE_STORE_SPACE` names a space other than `main` keys every such store by it:
`key` salts a digest with the space's name, `Scoped` moves the private bucket's step cache,
point cache, site store and batch folders under `<root>-preview/<space>/`, and the registry
marks each row with its space (`gisele.api.registry`). Without the variable, every key, path
and row is the plain one.

The bucket's paths move in `Scoped`, where the API opens the private bucket, and not in
`gisele.data.layout`: every step reads the layout, so a change there would move every step's
code hash.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gisele.data import layout

APP_ENV = "GISELE_STORE_SPACE"
PRODUCTION = "main"


def app() -> str | None:
    """This process's space, or None for the main one."""
    name = os.environ.get(APP_ENV) or PRODUCTION
    return None if name == PRODUCTION else name


def key(value: str) -> str:
    """A store key as this app reads and writes it: the key itself for the main space, and for
    another the same key salted with its name, a sha256 hex digest that no main key can equal."""
    name = app()
    if name is None:
        return value
    return hashlib.sha256(f"{name}|{value}".encode()).hexdigest()


def site_id(value: str) -> str:
    """A site's id as this app registers it: production's `s_<16 hex>` for production, and
    for a preview an id of the same form from the salted key, so the preview's site rows are
    its own and production's site cards never take a preview's writes."""
    if app() is None:
        return value
    return f"s_{key(value)[:16]}"


def prefix(root: str) -> str:
    """A bucket prefix as this app reads and writes it: `root` for production, and
    `<root>-preview/<app>` for a preview."""
    name = app()
    return root if name is None else f"{root}-preview/{name}"


# a step's or a point's cache entry is `cache/<sha256 hex>/...` (`gisele.data.cache`); the
# mirrored sources beside them (`cache/sources/...`, `cache/reference/...`) are inputs every
# app reads where production wrote them
_ENTRY = re.compile(r"[0-9a-f]{64}")


def scoped_key(key: str) -> str:
    """A private-bucket key as this app reads and writes it: unchanged for production, and for
    a preview its cache entries, site store and batch folders under `<root>-preview/<app>/`.
    Run folders keep their key (a run id is the preview's own), and so do mirrored sources."""
    if app() is None:
        return key
    root, sep, rest = key.partition("/")
    if root == layout.CACHE:
        return f"{prefix(root)}/{rest}" if _ENTRY.fullmatch(rest.split("/", 1)[0]) else key
    if root in (layout.SITES, layout.BATCHES):
        return f"{prefix(root)}{sep}{rest}"
    return key


def _logical(key: str) -> str:
    """A listed key back as the caller named it (the inverse of `scoped_key`)."""
    for root in (layout.CACHE, layout.SITES, layout.BATCHES):
        moved = prefix(root)
        if moved != root and (key == moved or key.startswith(moved + "/")):
            return root + key[len(moved) :]
    return key


class Scoped:
    """The private bucket as this app sees it: every call maps its key with
    `scoped_key`, decided when the call is made, so production's calls reach the store
    unchanged. The API (`create_app`) and the run worker open the private bucket through it."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)

    def uri(self, key: str) -> str:
        return str(self.store.uri(scoped_key(key)))

    def get_bytes(self, key: str) -> bytes:
        return bytes(self.store.get_bytes(scoped_key(key)))

    def get_range(self, key: str, start: int, length: int) -> bytes:
        return bytes(self.store.get_range(scoped_key(key), start, length))

    def get_tail(self, key: str, length: int) -> tuple[bytes, int]:
        data, size = self.store.get_tail(scoped_key(key), length)
        return bytes(data), int(size)

    def size(self, key: str) -> int:
        return int(self.store.size(scoped_key(key)))

    def exists(self, key: str) -> bool:
        return bool(self.store.exists(scoped_key(key)))

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        self.store.put_bytes(scoped_key(key), data, content_type)

    def upload_file(self, key: str, path: Path, content_type: str | None = None) -> None:
        self.store.upload_file(scoped_key(key), path, content_type)

    def list(self, prefix_: str) -> list[str]:
        return [_logical(k) for k in self.store.list(scoped_key(prefix_))]

    def delete(self, key: str) -> None:
        self.store.delete(scoped_key(key))

    def delete_many(self, keys: Sequence[str]) -> int:
        return int(self.store.delete_many([scoped_key(k) for k in keys]))
