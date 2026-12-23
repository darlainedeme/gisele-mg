"""The scripts' request policy: a polling GET with no answer in time is sent again after 0.5, 1 and
2 s, each retry logged with its time and endpoint; a request that creates a run is sent once; a
slow-by-design GET has a long timeout and no fast retry."""

from __future__ import annotations

import socket
import threading
from collections.abc import Iterator

import httpx
import pytest

from gisele.api import http_retry as hr


@pytest.fixture
def hanging_server() -> Iterator[tuple[str, list[int]]]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    accepted: list[int] = []
    held: list[socket.socket] = []
    stop = threading.Event()

    def serve() -> None:
        sock.settimeout(0.05)
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            accepted.append(1)
            held.append(conn)  # read nothing back, answer nothing

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}", accepted
    finally:
        stop.set()
        t.join(1)
        for c in held:
            c.close()
        sock.close()


def test_a_hanging_poll_is_sent_again_after_the_backoffs_and_each_retry_is_logged(
    hanging_server: tuple[str, list[int]],
) -> None:
    base, accepted = hanging_server
    waits: list[float] = []
    log = hr.RetryLog(echo=False)
    # the poll policy with a short wait for the answer, so the test takes a second
    quick = hr.Policy("poll", 0.2, hr.POLL.retries, hr.POLL.backoff_s)
    with httpx.Client() as c, pytest.raises(httpx.ReadTimeout):
        hr.get(c, f"{base}/api/runs/r_1", policy=quick, log=log, sleep=waits.append)
    assert len(accepted) == 4  # the first and 3 retries
    assert waits == [0.5, 1.0, 2.0]
    assert [e["attempt"] for e in log.entries] == [1, 2, 3]
    assert all(e["endpoint"] == "/api/runs/r_1" and e["method"] == "GET" for e in log.entries)
    assert all(e["reason"] == "no answer in 0.2 s" for e in log.entries)
    assert all(e["at"].endswith("+00:00") for e in log.entries)  # UTC timestamps


def test_a_poll_answered_on_its_second_attempt_returns_that_answer() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if len(seen) == 1:
            raise httpx.ReadTimeout("held", request=request)
        return httpx.Response(200, json={"run": {"status": "done"}})

    log = hr.RetryLog(echo=False)
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        r = hr.get(c, "http://x/api/runs/r_1", log=log, sleep=lambda s: None)
    assert r.json() == {"run": {"status": "done"}}
    assert len(seen) == 2 and len(log.entries) == 1 and log.entries[0]["wait_s"] == 0.5


def test_a_request_that_starts_a_run_is_sent_once() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        raise httpx.ReadTimeout("held", request=request)

    log = hr.RetryLog(echo=False)
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as c,
        pytest.raises(httpx.ReadTimeout),
    ):
        hr.post(c, "http://x/api/runs", json={"site_id": "s_1"}, log=log, sleep=lambda s: None)
    assert seen == ["POST"] and log.entries == []


@pytest.mark.parametrize(
    ("method", "path", "policy"),
    [
        ("GET", "/api/runs/r_1", hr.POLL),
        ("GET", "/api/runs/r_1/blocks/block7?lens=planner", hr.POLL),
        ("GET", "/api/health", hr.POLL),
        ("GET", "/api/config", hr.POLL),
        ("GET", "/api/search?q=Marlow", hr.POLL),
        ("GET", "/api/runs/r_1/report.pdf?lens=planner", hr.REPORT),
        ("GET", "/api/runs/r_1/report.html?lens=investor", hr.REPORT),
        ("GET", "/api/runs/r_1/history", hr.HISTORY),
        ("POST", "/api/sites", hr.ONCE),
        ("POST", "/api/runs", hr.ONCE),
        ("POST", "/api/runs/r_1/move", hr.ONCE),
    ],
)
def test_each_endpoint_gets_its_policy(method: str, path: str, policy: hr.Policy) -> None:
    assert hr.policy_for(method, f"https://example.test{path}") == policy


def test_slow_by_design_gets_are_never_sent_again_at_once() -> None:
    for policy in (hr.REPORT, hr.HISTORY, hr.SLOW, hr.WAKE, hr.ONCE):
        assert policy.retries == 0
    assert hr.REPORT.first_byte_s == 60.0 and hr.HISTORY.first_byte_s == 30.0
    assert hr.POLL.first_byte_s == 8.0 and hr.POLL.backoff_s == (0.5, 1.0, 2.0)


class _Clock:
    """A clock the fake server and the wait's sleeps move forward."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def _health(clock: _Clock, answers: list[object]) -> httpx.MockTransport:
    """Each health check takes the next answer: an exception (after the policy's 30 s,
    as a hold would) or a git sha."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/health"
        a = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(a, Exception):
            clock.t += hr.CODE_TRY.first_byte_s
            raise a
        clock.t += 0.2
        return httpx.Response(200, json={"status": "ok", "git_sha": a})

    return httpx.MockTransport(handler)


NEW, OLD = "b" * 40, "a" * 40


def test_the_wait_for_the_code_ends_when_the_new_sha_answers() -> None:
    # The deploy waits for the new code before the smoke
    clock = _Clock()
    hold = httpx.ReadTimeout("held")
    said: list[str] = []
    with httpx.Client(transport=_health(clock, [hold, hold, OLD, OLD, NEW])) as c:
        w = hr.wait_for_code(
            c, "http://app", lambda s: s == NEW, clock=clock, sleep=clock.sleep, say=said.append
        )
    assert w.ok and w.sha == NEW and w.tries == 5
    assert w.seconds == pytest.approx(2 * 30 + 3 * 0.2 + 4 * 5)
    assert w.first_answer_s == pytest.approx(2 * 30 + 0.2 + 2 * 5)  # the old code answered first
    # each change of state said once, the old code's sha among them
    assert said == [
        "waiting for the code: no answer in 30 s (30 s)",
        "waiting for the code: aaaaaaa answers, not the code waited for (70 s)",
    ]


def test_the_wait_for_the_code_gives_up_after_15_minutes() -> None:
    clock = _Clock()
    with httpx.Client(transport=_health(clock, [httpx.ReadTimeout("held")])) as c:
        w = hr.wait_for_code(
            c, "http://app", lambda s: True, clock=clock, sleep=clock.sleep, say=lambda _: None
        )
    assert not w.ok and w.sha is None and w.first_answer_s is None
    assert hr.CODE_WAIT_S - hr.CODE_EVERY_S <= w.seconds <= hr.CODE_WAIT_S + 30
    assert w.tries == 26 and "no answer in 30 s" in w.reason


def test_old_code_answering_for_15_minutes_is_no_deploy() -> None:
    clock = _Clock()
    with httpx.Client(transport=_health(clock, [OLD])) as c:
        w = hr.wait_for_code(
            c, "http://app", lambda s: s == NEW, clock=clock, sleep=clock.sleep, say=lambda _: None
        )
    assert not w.ok and w.sha == OLD and w.first_answer_s == pytest.approx(0.2)


def test_a_proxy_that_refuses_the_url_ends_the_wait_at_once() -> None:
    clock = _Clock()
    with httpx.Client(transport=_health(clock, [httpx.ProxyError("403")])) as c:
        w = hr.wait_for_code(
            c, "http://app", lambda s: True, clock=clock, sleep=clock.sleep, say=lambda _: None
        )
    assert not w.ok and w.tries == 1 and "proxy" in w.reason


def test_only_the_old_code_answering_for_two_minutes_ends_the_wait() -> None:
    # The deploy then stops the old containers instead of waiting 15 minutes
    clock = _Clock()
    with httpx.Client(transport=_health(clock, [OLD])) as c:
        w = hr.wait_for_code(
            c,
            "http://app",
            lambda s: s == NEW,
            clock=clock,
            sleep=clock.sleep,
            say=lambda _: None,
            other_s=120.0,
        )
    assert not w.ok and w.sha == OLD
    assert 120.0 <= w.seconds < 130.0
    assert w.reason == "only aaaaaaa answered for 120 s"


def test_an_error_between_old_answers_starts_the_two_minutes_again() -> None:
    clock = _Clock()
    answers = [OLD] * 20 + [httpx.ReadTimeout("held")] + [OLD] * 30 + [NEW]
    with httpx.Client(transport=_health(clock, answers)) as c:
        w = hr.wait_for_code(
            c,
            "http://app",
            lambda s: s == NEW,
            clock=clock,
            sleep=clock.sleep,
            say=lambda _: None,
            other_s=120.0,
        )
    assert not w.ok and w.reason == "only aaaaaaa answered for 120 s"
    # 20 old answers (about 100 s), the held one (30 s), then a fresh 120 s of old ones
    assert w.seconds > 100 + 30 + 120
