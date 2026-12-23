"""Random numbers keyed by what they belong to, not by their position.

Block 3 drew its numbers from one generator in the order of the buildings, so two runs that differ
in one building (a house an official list makes the school) gave every later household different
numbers, and every comparison between scenarios carried that noise. Here a column of draws comes
from the run's seed, the block, the stream's name, the call's number and the column's key (a
building's id, or a household in it), and from nothing else: a building's households get the same
numbers whichever buildings run beside them, and in whatever order.

Each column is a SplitMix64 sequence (Steele, Lea and Flood 2014, "Fast splittable
pseudorandom number generators", OOPSLA) seeded by mixing its key with the stream,
so draw d of a column is that generator's (d + 1)th output. A key is the first 8
bytes of the id's BLAKE2b digest. A change to how the numbers come out changes
every result that uses them: bump the CODE_VERSION of each block that imports this.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from typing import Protocol

import numpy as np
from scipy.special import ndtri

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_MUL1 = np.uint64(0xBF58476D1CE4E5B9)
_MUL2 = np.uint64(0x94D049BB133111EB)
# values per chunk: rows that fit in the cache, several times faster than one pass
_CHUNK = 1 << 16


class Draws(Protocol):
    """What a block's draw functions use: numpy's Generator, or `KeyedDraws`."""

    def random(self, size: tuple[int, int], /) -> np.ndarray: ...

    def standard_normal(self, size: tuple[int, int], /) -> np.ndarray: ...


def _hash64(text: str) -> int:
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=8).digest(), "little")


def _mix(z: np.ndarray) -> np.ndarray:
    """SplitMix64's output function, in place on a uint64 array."""
    z ^= z >> np.uint64(30)
    z *= _MUL1
    z ^= z >> np.uint64(27)
    z *= _MUL2
    z ^= z >> np.uint64(31)
    return z


def keys(ids: Iterable[object]) -> np.ndarray:
    """A 64-bit key per id. An id that repeats has its occurrence added, so two
    buildings never share their draws."""
    seen: Counter[str] = Counter()
    out: list[int] = []
    for i in ids:
        s = str(i)
        k = seen[s]
        seen[s] += 1
        out.append(_hash64(s if k == 0 else f"{s}#{k}"))
    return np.array(out, dtype=np.uint64)


def sub_keys(parent: np.ndarray, rank: np.ndarray) -> np.ndarray:
    """A key per (parent, rank): household r of a building keeps its key whatever
    the building's other households or the other buildings are."""
    with np.errstate(over="ignore"):
        z = (
            np.asarray(parent, dtype=np.uint64)
            + (np.asarray(rank, dtype=np.uint64) + np.uint64(1)) * _GOLDEN
        )
        return _mix(np.atleast_1d(z))


class KeyedDraws:
    """Draws for columns keyed by id: `random((draws, len(keys)))` gives column j from
    key j alone, and draw d the same whatever the number of draws. Each call is a
    new stream, numbered in the order of the calls, so a function that draws twice
    (the household source: level, then tenancy) gets different numbers each time."""

    def __init__(self, seed: int, block: int, stream: str, column_keys: np.ndarray) -> None:
        self._name = f"{int(seed)}/{int(block)}/{stream}"
        self._keys = np.asarray(column_keys, dtype=np.uint64)
        self._calls = 0

    def random(self, size: tuple[int, int], /) -> np.ndarray:
        """Uniforms in (0, 1), never 0 or 1, one row per draw and column per key."""
        draws, cols = size
        if cols != len(self._keys):
            raise ValueError(f"{cols} columns asked of {len(self._keys)} keys")
        base = np.uint64(_hash64(f"{self._name}/{self._calls}"))
        self._calls += 1
        out = np.empty((draws, cols))
        rows = max(1, _CHUNK // max(cols, 1))
        with np.errstate(over="ignore"):
            state = _mix(self._keys ^ base)
            for r0 in range(0, draws, rows):
                r1 = min(draws, r0 + rows)
                step = np.arange(r0 + 1, r1 + 1, dtype=np.uint64) * _GOLDEN
                z = _mix(state[None, :] + step[:, None])
                # the top 52 bits, centred in their interval: (m + 0.5) / 2**52 is exact
                np.multiply(z >> np.uint64(12), 2.0**-52, out=out[r0:r1])
                out[r0:r1] += 2.0**-53
        return out

    def standard_normal(self, size: tuple[int, int], /) -> np.ndarray:
        """Standard normals, the inverse of the normal CDF at `random`'s uniforms."""
        out: np.ndarray = ndtri(self.random(size))
        return out
