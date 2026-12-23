"""A finished run's report, built once per deploy and kept.

What a report reads, for a done run: the run's stored outputs and parameters, the tool's own layers
and catalogues, the deploy's code and release mode, and the study's names (a rename changes the
title). So `KeptReports` keeps each report the route built, its bytes and headers exactly as the
route sent them, one object per run, route and query, stamped with the deploy's commit, the digest
of the run's stored outputs (each step's `output_sha256`), the release mode and the names. The
report's cover says "Built on <date> from run <id>", so a kept copy is never taken for a fresh one.
A request whose stamp matches is answered from it; any other stamp lets the route build again and
overwrites the object, so a deploy, outputs written again or a rename never serve an old report, and
copies do not pile up. The routes are untouched: what is kept is their own answer, byte for byte,
including its "generated" minute, the first build's.

Kept only where the image says its commit (`GISELE_GIT_SHA`, set on every hosted deploy):
a source checkout's code changes between requests, so it always builds. And only for a
done run: a running run's report changes as its steps land.

What a kept report does not follow without a deploy:
- a data mirror published in between (the border, grid, water and road layers around the
  site, the hazard editions, the cost catalogue the register and field plan read), or a
  country's rank tables rebuilt over an older edition (`ranks`). Those change with data
  sessions, which deploy. A rank table built where there was none is followed: an answer
  without one is never kept;
- a run's stored files rewritten without its registry rows: the stamp reads each step's
  `output_sha256` from the registry, not the bytes. A re-pin computes new runs (new ids,
  new keys); a tool that rewrites steps' `index.json` in place leaves the hash as it was, so
  restart the server before those reports are read again.

A build that swallowed a failure (a store read that failed, a section that raised, a
public source that did not answer) is sent but never kept: the reader that swallowed it
notes it (`note_hole`), `KeptReports` watches every build it may keep, and the report
routes also mark their answer with `PARTIAL_HEADER`, which never leaves the server.
Equivalent report queries share one copy (`report_query`), and two first readers of one
report in a process build it once.

Storage: one object per run, route and resolved query, gzipped, overwritten on any new stamp, in the
private bucket under `report-cache/`. Nothing removes a copy a run no longer needs: an expiry rule
on the prefix (for example 30 days since written, a copy still read being written again on the next
deploy) is the bucket owner's to set.
"""

from __future__ import annotations

import contextlib
import contextvars
import gzip
import hashlib
import json
import os
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from urllib.parse import parse_qsl, urlencode

import anyio.to_thread
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from gisele.data.storage import NotFound, ObjectStore, StoreError

PREFIX = "report-cache"
VERSION = 1
MAX_BODY = 64 * 1024 * 1024
_REPORT = re.compile(
    r"^/api/runs/(?P<run>[A-Za-z0-9_\-]+)/(?P<name>report|report\.html|report\.pdf)$"
)
# the pages' own routes that compute from the finished run when asked, kept the same way
# under their own prefix (`ranks` 3.8 s, `model3d` 1.2 s, `assumptions` 0.5 s, `dre` 0.4 to 1.0 s,
# `fieldplan` 0.3 to 0.4 s, on every request)
ANSWERS = re.compile(
    r"^/api/runs/(?P<run>[A-Za-z0-9_\-]+)/(?P<name>ranks|model3d|assumptions|dre|fieldplan)$"
)
ANSWERS_PREFIX = "answer-cache"
# the risk register, kept under the same prefix with the hazard and mini-grid editions in its stamp
# (the hazards on the Results map wait for it)
RISKS = re.compile(r"^/api/runs/(?P<run>[A-Za-z0-9_\-]+)/(?P<name>risks)$")
# the Business model's Bankability answer: its default, with no what-if, kept the same way; the
# what-ifs are a reader's own terms, answered as always (`bankability_query`)
BANKABILITY = re.compile(r"^/api/runs/(?P<run>[A-Za-z0-9_\-]+)/(?P<name>bankability)$")
BANKABILITY_WHAT_IFS = ("dscr", "tenor_years", "rate_real", "currency", "gearing_cap")
# Demand's day and year (`/demand/day`, the breakdown in it), the chart Demand opens on: 1.0
# to 1.3 s on a run's first ask on production, 6.9 s on a container's first; kept for the default
# bundle and the page's own `bundle` query only
DEMAND_DAY = re.compile(r"^/api/runs/(?P<run>[A-Za-z0-9_\-]+)/(?P<name>demand/day)$")
DEMAND_BUNDLES = frozenset({"low", "central", "high"})
# the headers a kept answer is given back with; the rest (length, date) are the server's
_KEPT_HEADERS = (b"content-type", b"content-disposition", b"cache-control")

Headers = list[tuple[bytes, bytes]]


class Memory:
    """The kept answers this process last read or built, in front of the bucket: keyed by the object
    and its stamp, so a deploy, outputs written again or a rename miss it as they miss the kept
    copy; bounded in bytes, the least recently used out first; an answer over a quarter of the bound
    is not held. Only what is kept enters it, so a build with a hole never does. A warm container
    then answers a kept answer without the bucket's read."""

    def __init__(self, cap_bytes: int) -> None:
        self.cap = cap_bytes
        self.size = 0
        self._d: OrderedDict[tuple[str, bytes], tuple[Headers, bytes]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _bytes(value: tuple[Headers, bytes]) -> int:
        headers, body = value
        return len(body) + sum(len(h) + len(v) for h, v in headers)

    def clear(self) -> None:
        """Hold nothing, as a new container starts."""
        with self._lock:
            self._d.clear()
            self.size = 0

    def get(self, k: str, want: bytes) -> tuple[Headers, bytes] | None:
        with self._lock:
            got = self._d.get((k, want))
            if got is not None:
                self._d.move_to_end((k, want))
            return got

    def put(self, k: str, want: bytes, headers: Headers, body: bytes) -> None:
        value = (headers, body)
        n = self._bytes(value)
        if n > self.cap // 4:
            return
        with self._lock:
            # one copy per object: another stamp of it (an older deploy, a rename) goes
            for old in [key for key in self._d if key[0] == k]:
                self.size -= self._bytes(self._d.pop(old))
            self._d[(k, want)] = value
            self.size += n
            while self.size > self.cap:
                _, dropped = self._d.popitem(last=False)
                self.size -= self._bytes(dropped)


# what the app tells the middleware about a run: whether it is done, and what beyond the
# finished run a report reads (the names and the release mode)
Lookup = Callable[[str], tuple[bool, Sequence[str | None]]]


def deploy() -> str | None:
    """The hosted image's commit, or None in a source checkout."""
    return os.environ.get("GISELE_GIT_SHA") or None


def key(run_id: str, name: str, query: bytes, prefix: str = PREFIX) -> str:
    """One object per run, route and query (lens, view, download), outside the run's folder."""
    asked = sorted(parse_qsl(query.decode("latin-1"), keep_blank_values=True))
    q = hashlib.sha256(json.dumps(asked).encode()).hexdigest()[:16]
    return f"{prefix}/{run_id}/{name}-{q}"


def stamp(sha: str, names: Sequence[str | None]) -> bytes:
    """What a kept report was built from beyond the finished run."""
    return json.dumps({"v": VERSION, "sha": sha, "names": list(names)}, sort_keys=True).encode()


def pack(st: bytes, headers: list[tuple[bytes, bytes]], body: bytes) -> bytes:
    """The stamp, the headers and the body, gzipped: a kept preview is about 8 MB of HTML."""
    head = json.dumps([[k.decode("latin-1"), v.decode("latin-1")] for k, v in headers]).encode()
    return gzip.compress(st + b"\n" + head + b"\n" + body, compresslevel=6, mtime=0)


def unpack(raw: bytes, want: bytes) -> tuple[list[tuple[bytes, bytes]], bytes] | None:
    """The kept headers and body if they were kept under `want`, else None."""
    try:
        raw = gzip.decompress(raw)
    except (OSError, EOFError):
        return None
    st, sep, rest = raw.partition(b"\n")
    if not sep or st != want:
        return None
    head, sep, body = rest.partition(b"\n")
    if not sep:
        return None
    try:
        headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in json.loads(head)]
    except (ValueError, TypeError):
        return None
    return headers, body


# a build that swallowed a failure (a store read that failed, a section that raised) is never kept:
# the report routes say so with this header, which never leaves the server
PARTIAL_HEADER = b"x-report-partial"
_HOLES: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar(
    "report_holes", default=None
)


@contextlib.contextmanager
def watching() -> Iterator[list[str]]:
    """Collect, while a report or a kept answer is built, the failures it swallows. A watch
    inside another (a report route inside `KeptReports`) passes its holes out to it."""
    outer = _HOLES.get()
    holes: list[str] = []
    token = _HOLES.set(holes)
    try:
        yield holes
    finally:
        _HOLES.reset(token)
        if outer is not None:
            outer.extend(holes)


def note_hole(why: str) -> None:
    """A section of the report that a failure left out; nothing when no build watches."""
    holes = _HOLES.get()
    if holes is not None:
        holes.append(why)


@contextlib.contextmanager
def lightens(what: str) -> Iterator[None]:
    """A section a failure may leave out of the report: swallowed as before, and noted, so
    the build that lost it is not kept."""
    try:
        yield
    except Exception as exc:
        note_hole(f"{what}: {type(exc).__name__}")


def report_query(name: str, query: bytes) -> bytes:
    """The report routes' query as they read it: the lens (the default when none), the view rows as
    a set, and for the HTML whether it is the download. Equivalent queries share one kept copy; a
    parameter the routes do not read is dropped."""
    from pydantic import TypeAdapter, ValidationError

    from gisele.api.report import views_of
    from gisele.core import graph

    asked = dict(parse_qsl(query.decode("latin-1"), keep_blank_values=True))  # last one wins
    out = [("lens", asked.get("lens") or graph.DEFAULT_LENS)]
    out.append(("view", ",".join(sorted(views_of(asked.get("view"))))))
    if name == "report.html":
        # read as the route reads it, with pydantic's bool: `y`, `t` and `on` are true as `1` is. A
        # value it refuses gets 422 from the route, never kept, so the query is given back as it
        # came
        raw = asked.get("download")
        try:
            down = raw is not None and TypeAdapter(bool).validate_python(raw)
        except ValidationError:
            return query
        out.append(("download", "true" if down else "false"))
    return urlencode(out).encode()


def risks_query(name: str, query: bytes) -> bytes | None:
    """The register's query as the route reads it: the lens (the default when none) and the
    closed rows as a set. A threshold edited in place (`t.<name>`) is a reader's what-if, a
    new answer for every value it tries: it is answered as always and never kept (None)."""
    from gisele.core import graph

    asked = parse_qsl(query.decode("latin-1"), keep_blank_values=True)
    if any(k.startswith("t.") for k, _ in asked):
        return None
    got = dict(asked)
    closed = sorted({c for c in (got.get("closed") or "").split(",") if c})
    return urlencode(
        [("lens", got.get("lens") or graph.DEFAULT_LENS), ("closed", ",".join(closed))]
    ).encode()


def bankability_query(name: str, query: bytes) -> bytes | None:
    """The Bankability answer is kept only as its default: a query that names any of the editable
    terms (`BANKABILITY_WHAT_IFS`), even blank, is a reader's what-if, answered by the route as
    always and never kept (None), so a kept copy never changes what a URL answers (a blank term is
    the route's 422). A parameter the route does not read is dropped, so every default ask shares
    one copy."""
    asked = parse_qsl(query.decode("latin-1"), keep_blank_values=True)
    if any(k in BANKABILITY_WHAT_IFS for k, _ in asked):
        return None
    return b""


def demand_day_query(name: str, query: bytes) -> bytes | None:
    """Demand's day is kept for the default bundle (no query) and for one `bundle` the run can hold
    (the page asks `?bundle=<the run's bundle>`); any other query, a second `bundle` or another
    parameter, is answered by the route as always and never kept, so a kept copy never changes what
    a URL answers."""
    asked = parse_qsl(query.decode("latin-1"), keep_blank_values=True)
    if not asked:
        return b""
    if len(asked) == 1 and asked[0][0] == "bundle" and asked[0][1] in DEMAND_BUNDLES:
        return f"bundle={asked[0][1]}".encode()
    return None


def _strip(send: Send) -> Send:
    async def strip(message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != PARTIAL_HEADER]
            message = {**message, "headers": headers}
        await send(message)

    return strip


class KeptReports:
    """Answer a done run's report from the kept copy, or keep what the route builds. With
    `pattern=ANSWERS` and `prefix=ANSWERS_PREFIX`, the same for the pages' own routes that
    compute when asked."""

    def __init__(
        self,
        app: ASGIApp,
        lookup: Lookup,
        store: Callable[[], ObjectStore],
        pattern: re.Pattern[str] = _REPORT,
        prefix: str = PREFIX,
        normalize: Callable[[str, bytes], bytes | None] | None = None,
        memory_mb: float = 16.0,
    ) -> None:
        self.app = app
        self.lookup = lookup
        self.store = store
        self.pattern = pattern
        self.prefix = prefix
        self.normalize = normalize
        # one build at a time per kept object in this process: a second reader of the same report
        # waits for the first build and reads its copy
        self._locks: dict[str, anyio.Lock] = {}
        self.memory = Memory(int(memory_mb * 1024 * 1024))

    async def _read(self, store: ObjectStore, k: str, want: bytes) -> tuple[Headers, bytes] | None:
        held = self.memory.get(k, want)
        if held is not None:
            return held
        try:
            raw = await anyio.to_thread.run_sync(store.get_bytes, k)
        except (NotFound, StoreError, OSError):
            return None
        got = await anyio.to_thread.run_sync(unpack, raw, want)
        if got is not None:
            self.memory.put(k, want, *got)
        return got

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        m = self.pattern.match(scope.get("path", "")) if scope["type"] == "http" else None
        if m is None or scope.get("method") != "GET":
            await self.app(scope, receive, send)
            return
        send = _strip(send)
        sha = deploy()
        if sha is None:
            await self.app(scope, receive, send)
            return
        run_id = m.group("run")
        query: bytes | None = scope.get("query_string", b"")
        if self.normalize is not None and query is not None:
            query = self.normalize(m.group("name"), query)
        if query is None:  # a query whose answer is never kept (a register's what-if)
            await self.app(scope, receive, send)
            return
        try:
            done, names = await anyio.to_thread.run_sync(self.lookup, run_id)
        except Exception:  # the registry unreachable: the route answers as it always did
            await self.app(scope, receive, send)
            return
        if not done:
            await self.app(scope, receive, send)
            return
        k = key(run_id, m.group("name"), query, self.prefix)
        want = stamp(sha, names)
        store = self.store()
        got = await self._read(store, k, want)
        if got is None:
            lock = self._locks.setdefault(k, anyio.Lock())
            try:
                async with lock:
                    got = await self._read(store, k, want)  # kept while this one waited
                    if got is None:
                        await self._build(scope, receive, send, store, k, want)
                        return
            finally:
                if not lock.locked() and lock.statistics().tasks_waiting == 0:
                    self._locks.pop(k, None)
        headers, body = got
        out = [*headers, (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": 200, "headers": out})
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def _build(
        self, scope: Scope, receive: Receive, send: Send, store: ObjectStore, k: str, want: bytes
    ) -> None:
        start: Message | None = None
        chunks: list[bytes] = []
        size = 0
        through = False

        async def wrapped(message: Message) -> None:
            nonlocal start, size, through
            if through:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = {h.lower() for h, _ in message.get("headers", [])}
                if message["status"] != 200 or PARTIAL_HEADER in headers:
                    through = True  # an error or a build with a hole: sent, never kept
                    await send(message)
                    return
                start = message
                await send(message)
                return
            if message["type"] == "http.response.body":
                piece = message.get("body", b"")
                size += len(piece)
                if size > MAX_BODY:
                    through = True
                    chunks.clear()
                else:
                    chunks.append(piece)
                await send(message)
                last = not message.get("more_body", False)
                if last and not through and not holes and start is not None:
                    kept = [
                        (h.lower(), v)
                        for h, v in start.get("headers", [])
                        if h.lower() in _KEPT_HEADERS
                    ]
                    body = b"".join(chunks)
                    self.memory.put(k, want, kept, body)
                    data = await anyio.to_thread.run_sync(pack, want, kept, body)
                    with contextlib.suppress(StoreError, OSError):
                        await anyio.to_thread.run_sync(store.put_bytes, k, data)
                return
            await send(message)

        # any failure the build swallows and notes (`note_hole`), in the route or a reader
        # it calls, keeps its answer from being kept, as the report routes' header does
        with watching() as holes:
            await self.app(scope, receive, wrapped)
