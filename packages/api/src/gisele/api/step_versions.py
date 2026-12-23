"""Each step's two versions: the version of the step that computed an output, the graph's
`<step>/<n>` its cache key carries (`spec.code_version`), and the format version the output prints
in its own `code_version` field, which some steps leave at an older number while the step moves on
(block 1 is keyed `block1/18` and prints `block1/17`).

Both are recorded at run time in the step's `index.json`, beside `output.json`, which stays
byte for byte what it was: no stored output, cache key or run key moves. The block endpoint
puts them first in the JSON it serves, and every export that carries block figures names
them (the report's Annex C, the portfolio table and its CSV and zip, the Across schedule, the
verdict). A run computed before this change has none: it serves `step_version: null` with a
note, unless they were written in afterwards from the graph of its commit, marked as
backfilled.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Executor
from typing import Any

from gisele.core import graph

STEP = "step_version"
FORMAT = "output_format_version"
RECORDED = "versions_recorded"
NOTE = "versions_note"
NOT_RECORDED = "not recorded for this run (computed before 3 Nov 2026)"
# a run's index written in afterwards, from the graph at its commit
BACKFILLED = "backfilled from the graph at {sha}"
# what the two export columns hold, in one line (the portfolio zip's README and About sheet), by
# their reader names: no code name
COLUMNS_LINE = (
    "Code version is the version of the tool's code that ran each site's run; "
    "Calculation versions names, for each calculation step behind the site's figures, the "
    "version of the step that computed it and, in brackets where it differs, the format "
    "version its output prints"
)

Index = Mapping[str, Any]
Indexes = Callable[[Sequence[str]], Mapping[str, Index | None]]


def noting[T](read: Callable[[str], T | None], seen: list[str]) -> Callable[[str], T | None]:
    """`read`, noting in `seen` each stored step it found."""

    def reading(name: str) -> T | None:
        out = read(name)
        if out is not None:
            seen.append(name)
        return out

    return reading


def format_of(output: Any) -> str | None:
    """An output's own format version, its `code_version` field, or None where it prints
    none: a model's attribute, or a key of the stored JSON."""
    v = output.get("code_version") if isinstance(output, Mapping) else None
    if v is None and not isinstance(output, Mapping):
        v = getattr(output, "code_version", None)
    return v if isinstance(v, str) and v else None


def fields(step_version: str, output: Any) -> dict[str, Any]:
    """The two fields a step's index records."""
    return {STEP: step_version, FORMAT: format_of(output)}


def recorded(index: Index | None) -> bool:
    return index is not None and isinstance(index.get(STEP), str)


def served(index: Index | None) -> dict[str, Any]:
    """The members the block endpoint puts first in a step's output: the two versions (and
    the backfill's mark where there is one), or nulls and the note for a run that has none."""
    if index is not None and recorded(index):
        out: dict[str, Any] = {FORMAT: index.get(FORMAT), STEP: index[STEP]}
        if index.get(RECORDED):
            out[RECORDED] = index[RECORDED]
        return out
    return {FORMAT: None, STEP: None, NOTE: NOT_RECORDED}


def inject(body: bytes, members: Mapping[str, Any]) -> bytes:
    """`members` as the first members of the JSON object `body`, written in at byte level:
    nothing of `body` is parsed or written again, so every member it holds follows the new
    ones byte for byte. A body that is not an object is returned as it is."""
    start = _skip_space(body, 0)
    if body[start : start + 1] != b"{" or not members:
        return body
    head = ",".join(
        json.dumps(str(k), ensure_ascii=False)
        + ":"
        + json.dumps(v, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)
        for k, v in members.items()
    ).encode("utf-8")
    after = _skip_space(body, start + 1)
    comma = b"" if body[after : after + 1] == b"}" else b","
    # one copy of the body: its bytes after the brace are joined from a view, never sliced
    return b"".join((body[: start + 1], head, comma, memoryview(body)[start + 1 :]))


def _skip_space(body: bytes, at: int) -> int:
    while at < len(body) and body[at] in b" \t\r\n":
        at += 1
    return at


def order(names: Iterable[str]) -> list[str]:
    """Stored step names once each, in the graph's order, a step's lenses in the graph's
    lens order; a name the graph does not know comes last."""
    rank = {n.id: i for i, n in enumerate(graph.nodes(True))}
    lenses = {lens: i for i, lens in enumerate(graph.LENSES)}

    def key(name: str) -> tuple[int, int, str]:
        step, lens = graph.split_branch(name)
        return (rank.get(step, len(rank)), -1 if lens is None else lenses.get(lens, 99), name)

    return sorted(set(names), key=key)


def read_indexes(
    read: Callable[[str], bytes], names: Sequence[str], pool: Executor | None = None
) -> dict[str, Index | None]:
    """Each named step's index, None where it cannot be read; in parallel on `pool`."""

    def one(name: str) -> Index | None:
        try:
            out = json.loads(read(name))
        except Exception:  # a missing or unreadable index reads as not recorded
            return None
        return out if isinstance(out, dict) else None

    got = list(pool.map(one, names)) if pool is not None else [one(n) for n in names]
    return dict(zip(names, got, strict=True))


def part(name: str, index: Index | None) -> str:
    """One step's entry: `block1/18 (format block1/17)`, the format named only where it
    differs; `block1 (not recorded)` for a step whose index has no versions."""
    if index is None or not recorded(index):
        return f"{graph.split_branch(name)[0]} (not recorded)"
    step, fmt = str(index[STEP]), index.get(FORMAT)
    return step if not fmt or fmt == step else f"{step} (format {fmt})"


def compact(entries: Sequence[tuple[str, Index | None]]) -> str | None:
    """The steps' versions as one cell, in the entries' order, each once:
    `block1/18 (format block1/17); block2/14; affordability/21`. None for no step, the note
    for a run that recorded none, and the backfill's mark last where the versions are its."""
    if not entries:
        return None
    if not any(recorded(i) for _, i in entries):
        return NOT_RECORDED
    parts: list[str] = []
    marks: list[str] = []
    for name, index in entries:
        p = part(name, index)
        if p not in parts:
            parts.append(p)
        mark = (index or {}).get(RECORDED)
        if isinstance(mark, str) and mark and mark not in marks:
            marks.append(mark)
    return "; ".join([*parts, *marks])


def of_steps(names: Iterable[str], indexes: Indexes | None) -> str | None:
    """`compact` for stored step names, read through `indexes`; None without a reader."""
    if indexes is None:
        return None
    ordered = order(names)
    got = indexes(ordered) if ordered else {}
    return compact([(n, got.get(n)) for n in ordered])
