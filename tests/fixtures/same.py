"""Two stored outputs compared field by field: text, keys and order of lists exactly, numbers to
twelve digits, since the last digit of a power or a sum depends on the processor."""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from typing import Any


def differences(got: Any, want: Any, at: str = "") -> Iterator[str]:
    """Each place the two differ, in words."""
    if isinstance(got, Mapping) and isinstance(want, Mapping):
        for key in sorted({*got, *want}, key=str):
            if key not in got or key not in want:
                yield f"{at}/{key}: only in the {'new' if key in got else 'stored'} output"
            else:
                yield from differences(got[key], want[key], f"{at}/{key}")
    elif isinstance(got, Sequence) and isinstance(want, Sequence) and not isinstance(got, str):
        if len(got) != len(want):
            yield f"{at}: {len(got)} items, {len(want)} stored"
        for i, (x, y) in enumerate(zip(got, want, strict=False)):
            yield from differences(x, y, f"{at}[{i}]")
    elif type(got) is not type(want):
        yield f"{at}: {got!r}, {want!r} stored"
    elif isinstance(got, float):
        if not math.isclose(got, want, rel_tol=1e-12, abs_tol=1e-15):
            yield f"{at}: {got!r}, {want!r} stored"
    elif got != want:
        yield f"{at}: {got!r}, {want!r} stored"


def assert_same(got: Any, want: Any) -> None:
    found = list(differences(got, want))
    assert not found, "\n".join(found[:20])
