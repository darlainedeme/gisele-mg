"""Validators and a cache lifetime for a finished run's reads.

A finished run never changes, but the code that renders a route can, and a URL carries no version. A
request that sends the ETag back gets 304 and no body.

Nothing else changes. The body is the route's own, byte for byte. These pass through
untouched: a run that is not done, any status but 200, an answer that sets its own ETag or
says `no-store`, an answer already encoded, one over 8 MB, any method but GET, and every
route whose answer can change after the run ends (the run's own record, renamed with the
study; the field plan's uploads and comparison; the risk register, whose items a reader
closes; the reports, which carry their own headers).

The middleware sits inside GZip, so the ETag is the hash of the uncompressed bytes and is
the same for every encoding: hence a weak validator.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable

import anyio.to_thread
from starlette.types import ASGIApp, Message, Receive, Scope, Send

FINISHED_RUN_CACHE = "private, max-age=300, stale-while-revalidate=86400"
IMMUTABLE_ASSET = "public, max-age=31536000, immutable"
MAX_BODY = 8 * 1024 * 1024
_DONE_KEPT = 4096
NOT_DONE_S = 10.0

# the reads of a run whose answer depends only on the finished run, its stored outputs and
# the code: the steps' outputs, indexes, files, tables and layers, and the pages' own routes
_CACHEABLE = re.compile(
    r"^/api/runs/(?P<run>[A-Za-z0-9_\-]+)/(?:"
    r"blocks/[^/]+(?:/index|/timings|/file/[^/]+|/table/[^/]+)?"
    r"|layers/[^/]+/[^/]+"
    r"|download/[^/]+"
    r"|demand/day|households|households/by-type|pv-siting|site-context|productive_cases"
    r"|manifest|assumptions|assumptions\.csv|minigrids|history|grid-planned"
    r"|model3d|model3d/terrain\.png|land-change|seen|verdict|verdict\.csv"
    r"|profile\.csv|dre|served-areas|ranks|fieldplan|bankability"
    r")$"
)


def cacheable_run(path: str) -> str | None:
    """The run id of a read this middleware may validate, or None."""
    m = _CACHEABLE.match(path)
    return m.group("run") if m else None


def etag_of(body: bytes) -> bytes:
    """A weak validator from the answer's own bytes."""
    return b'W/"' + hashlib.sha256(body).hexdigest()[:32].encode() + b'"'


def matches(if_none_match: bytes, tag: bytes) -> bool:
    """RFC 9110's weak comparison of If-None-Match with the answer's tag."""
    want = if_none_match.strip()
    if want == b"*":
        return True
    bare = tag.removeprefix(b"W/")
    return any(t.strip().removeprefix(b"W/") == bare for t in want.split(b","))


def asset_headers(path: str) -> dict[str, str]:
    """The web app's hashed build files never change under their name: a year, immutable."""
    return {"Cache-Control": IMMUTABLE_ASSET} if path.startswith("assets/") else {}


class FinishedRunCache:
    """ETag, 304 and a cache lifetime for a done run's reads (module docstring)."""

    def __init__(self, app: ASGIApp, is_done: Callable[[str], bool]) -> None:
        self.app = app
        self.is_done = is_done
        # A yes is kept for the process: a done run stays done. The only way back to
        # running is a failed run resumed by its worker (`runner.py`, `set_run_status(...,
        # "running")` after "failed"); `moved_to` is set by the runner's own continuations
        # while the run still runs; a move or a rename started from a done study starts a
        # new run or changes only the run's record, which is not validated here.
        self._done: dict[str, None] = {}
        # A no is kept for NOT_DONE_S, so the reads of a computing run (each step as it lands, a few
        # polled routes) cost one registry query per run per interval, not one per read, and stream
        # through untouched.
        self._not_done: dict[str, float] = {}

    async def _finished(self, run_id: str) -> bool:
        if run_id in self._done:
            return True
        until = self._not_done.get(run_id)
        if until is not None and until > time.monotonic():
            return False
        try:
            done = await anyio.to_thread.run_sync(self.is_done, run_id)
        except Exception:  # the registry unreachable: the answer goes out as it was
            return False
        if done:
            if len(self._done) >= _DONE_KEPT:
                self._done.pop(next(iter(self._done)))
            self._done[run_id] = None
            self._not_done.pop(run_id, None)
        else:
            if len(self._not_done) >= _DONE_KEPT:
                self._not_done.clear()
            self._not_done[run_id] = time.monotonic() + NOT_DONE_S
        return done

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "GET":
            await self.app(scope, receive, send)
            return
        run_id = cacheable_run(scope.get("path", ""))
        if run_id is None or not await self._finished(run_id):
            # a run not done (or not known): its answers go out as they come, streamed
            await self.app(scope, receive, send)
            return
        asked = b""
        for k, v in scope.get("headers", []):
            if k.lower() == b"if-none-match":
                asked = v
        start: Message | None = None
        chunks: list[bytes] = []
        size = 0
        through = False

        async def flush() -> None:
            assert start is not None
            await send(start)
            await send({"type": "http.response.body", "body": b"".join(chunks), "more_body": True})

        async def wrapped(message: Message) -> None:
            nonlocal start, size, through
            if through:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                if (
                    message["status"] != 200
                    or b"etag" in headers
                    or b"content-encoding" in headers
                    or b"no-store" in headers.get(b"cache-control", b"")
                ):
                    through = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] != "http.response.body":
                await send(message)
                return
            chunks.append(message.get("body", b""))
            size += len(chunks[-1])
            if size > MAX_BODY:
                through = True
                await flush()
                chunks.clear()
                if not message.get("more_body", False):
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            if message.get("more_body", False):
                return
            assert start is not None
            body = b"".join(chunks)
            tag = etag_of(body)
            kept = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"cache-control"]
            extra = [(b"etag", tag), (b"cache-control", FINISHED_RUN_CACHE.encode())]
            if asked and matches(asked, tag):
                # a 304 carries the Vary its 200 would have (RFC 9110 15.4.5): GZip, outside, adds
                # it to a compressed 200 but not to an empty 304
                await send(
                    {
                        "type": "http.response.start",
                        "status": 304,
                        "headers": [*extra, (b"vary", b"Accept-Encoding")],
                    }
                )
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send({**start, "headers": kept + extra})
            await send({"type": "http.response.body", "body": body, "more_body": False})

        await self.app(scope, receive, wrapped)
