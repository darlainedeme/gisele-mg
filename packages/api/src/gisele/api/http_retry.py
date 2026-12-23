"""The request policy of the smoke and overlap scripts, the web client's
(packages/web/src/api.ts) in Python.

A host's web layer can hold one request in a few hundred for over two minutes, before the request
reaches the app. So:

- a status or polling GET (a run's status, a step's result, the health check, the config,
  a search) whose answer has not started in 8 s is sent again, up to 3 more times, after
  0.5, 1 and 2 s;
- a GET that is slow by design (the report's HTML and PDF, 60 s; a site's history, 30 s;
  any other measured over 5 s) has a long timeout and is not sent again at once;
- a request that creates or reruns a run is sent once: POST /api/runs returns a finished
  run with the same key but starts a second one while the first is still running, so it is
  not idempotent on the run key, and POST /api/sites makes a new site every time.

Every retry is written to the log with its time (UTC) and endpoint.

`wait_for_code` polls the health endpoint until a git sha the caller accepts answers, for up to 15
minutes: the deploy script before the smoke, the batch's `run` before its first site.
"""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

FIRST_BYTE_S = 8.0
BACKOFF_S = (0.5, 1.0, 2.0)
CONNECT_S = 10.0


@dataclass(frozen=True)
class Policy:
    """How long to wait for an answer to start, and how many times to send again."""

    name: str
    first_byte_s: float
    retries: int = 0
    backoff_s: tuple[float, ...] = ()

    def timeout(self) -> httpx.Timeout:
        # the read timeout bounds the wait for the answer's first byte (and any later
        # pause inside it); writing and connecting have their own short bounds
        return httpx.Timeout(self.first_byte_s, connect=CONNECT_S, write=60.0, pool=CONNECT_S)


POLL = Policy("poll", FIRST_BYTE_S, len(BACKOFF_S), BACKOFF_S)
REPORT = Policy("report", 60.0)
HISTORY = Policy("history", 30.0)
SLOW = Policy("slow", 60.0)
WAKE = Policy("wake", 60.0)
ONCE = Policy("once", 120.0)

# GETs slow by design: no fast retry. Timing every GET the pages make on a finished run of the live
# app, twice each, found only the report over 5 s (PDF about 18 s, HTML 6 to 7 s); the other 102
# answered in under 0.6 s. SLOW is kept for the next one measured over 5 s.
SLOW_GETS: tuple[tuple[re.Pattern[str], Policy], ...] = (
    (re.compile(r"/api/runs/[^/]+/report\.(html|pdf)$"), REPORT),
    (re.compile(r"/api/runs/[^/]+/history$"), HISTORY),
)


def policy_for(method: str, url: str) -> Policy:
    """The policy for a request: POSTs once, slow GETs long and once, the rest polled."""
    if method.upper() != "GET":
        return ONCE
    path = urlsplit(url).path
    for pattern, policy in SLOW_GETS:
        if pattern.search(path):
            return policy
    return POLL


@dataclass
class RetryLog:
    """Every retry, with its time and endpoint; printed to stderr as it happens."""

    entries: list[dict[str, Any]] = field(default_factory=list)
    echo: bool = True

    def add(self, method: str, url: str, attempt: int, wait_s: float, reason: str) -> None:
        entry = {
            "at": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "method": method.upper(),
            "endpoint": urlsplit(url).path,
            "attempt": attempt,
            "wait_s": wait_s,
            "reason": reason,
        }
        self.entries.append(entry)
        if self.echo:
            print(
                f"retry {entry['at']} {entry['method']} {entry['endpoint']}: {reason}; "
                f"attempt {attempt + 1} after {wait_s:g} s",
                file=sys.stderr,
                flush=True,
            )


LOG = RetryLog()


def request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    policy: Policy | None = None,
    log: RetryLog | None = None,
    sleep: Callable[[float], None] = time.sleep,
    **kwargs: Any,
) -> httpx.Response:
    """Send a request under its policy; a GET with no answer in time is sent again as the
    policy allows, each retry logged. The last failure is raised as it came."""
    policy = policy or policy_for(method, url)
    log = log or LOG
    for attempt in range(policy.retries + 1):
        try:
            return client.request(method, url, timeout=policy.timeout(), **kwargs)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            if attempt >= policy.retries:
                raise
            wait = policy.backoff_s[min(attempt, len(policy.backoff_s) - 1)]
            reason = (
                f"no answer in {policy.first_byte_s:g} s"
                if isinstance(exc, httpx.ReadTimeout)
                else f"{type(exc).__name__}"
            )
            log.add(method, url, attempt + 1, wait, reason)
            sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover


def get(client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
    return request(client, "GET", url, **kwargs)


def post(client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
    return request(client, "POST", url, **kwargs)


CODE_WAIT_S = 900.0
CODE_EVERY_S = 5.0
# one health check of the wait: 30 s for its answer to start, then the next after 5 s
CODE_TRY = Policy("code", 30.0)


@dataclass(frozen=True)
class Waited:
    """How a wait for the code went: whether an accepted sha answered, after how long, the
    last sha that answered (None when nothing did) and when the first answer came."""

    ok: bool
    seconds: float
    sha: str | None
    tries: int
    first_answer_s: float | None
    reason: str


def _say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def wait_for_code(
    client: httpx.Client,
    url: str,
    accept: Callable[[str], bool],
    *,
    timeout_s: float = CODE_WAIT_S,
    every_s: float = CODE_EVERY_S,
    policy: Policy = CODE_TRY,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    say: Callable[[str], None] = _say,
    other_s: float | None = None,
) -> Waited:
    """Poll `{url}/api/health` until the git sha it answers with is accepted, for up to
    `timeout_s`. Says each change of state (no answer, an error, another sha) as it comes.
    A proxy that refuses the URL ends the wait at once: waiting would not change it. With
    `other_s`, a run of answers from another sha alone that lasts that long ends it too:
    the old code still serving, which waiting does not change either."""
    t0 = clock()
    tries = 0
    sha: str | None = None
    first: float | None = None
    said = ""
    other_since: float | None = None  # when the run of answers from another sha began
    while True:
        tries += 1
        try:
            resp = client.get(f"{url}/api/health", timeout=policy.timeout())
            body = resp.json() if resp.status_code == 200 else None
            got = body.get("git_sha") if isinstance(body, dict) else None
            if isinstance(got, str) and got:
                sha = got
                first = clock() - t0 if first is None else first
                if accept(got):
                    took = clock() - t0
                    return Waited(True, took, got, tries, first, f"{got[:7]} answered")
                state = f"{got[:7]} answers, not the code waited for"
                other_since = clock() - t0 if other_since is None else other_since
                if other_s is not None and clock() - t0 - other_since >= other_s:
                    took = clock() - t0
                    return Waited(
                        False, took, got, tries, first, f"only {got[:7]} answered for {other_s:g} s"
                    )
            else:
                other_since = None
                state = f"the health check answered {resp.status_code}"
        except httpx.ProxyError as exc:
            took = clock() - t0
            return Waited(False, took, sha, tries, first, f"the proxy refused the URL: {exc}")
        except httpx.ReadTimeout:
            other_since = None
            state = f"no answer in {policy.first_byte_s:g} s"
        except (httpx.HTTPError, ValueError) as exc:
            other_since = None
            state = type(exc).__name__
        took = clock() - t0
        if state != said:
            say(f"waiting for the code: {state} ({took:.0f} s)")
            said = state
        if took + every_s >= timeout_s:
            return Waited(False, took, sha, tries, first, f"{state} after {took:.0f} s")
        sleep(every_s)
