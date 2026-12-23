"""From household types to service levels: the bridge the household library reads.

- the bridge `ws02.household_type_service_bridge` is a stochastic matrix m(level | basket,
  type) with a version, a tag and a basis; every supported row is non-negative and sums to
  one. d(level | type) = sum over baskets of p(basket | type) m(level | basket, type);
- unmapped mass (a basket with no row, or basket shares summing below one) never enters a
  draw as a short distribution: the result is "not evaluated" unless a declared fallback
  row, tagged D with its basis, resolves it, with its provenance and its mass recorded;
- d(level) = sum over types of s(type) d(level | type); one type not evaluated makes the
  whole not evaluated;
- taken = min(desired, affordable), and desired stays as it was;
- uptake is applied once: C = sum H_t r_t and E = sum C_t e_t; The connected counts are used as they
  are, with no second uptake; growth and any other effect is applied once per ledger;
- a source cell that is supported, a zero included, is used; an unavailable one falls back
  only to a declared parent, never to a name-alike.

No step reads this module yet, so library off is the run as it is. Pure; no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from gisele.core.block3.library import (
    OK,
    SHARE_TOLERANCE,
    UNAVAILABLE,
    InvalidInput,
    Share,
    _mass,
)

EVALUATED = "evaluated"
NOT_EVALUATED = "not evaluated"
_WEAKEST = {"P": 0, "D": 1, "C": 2}


def _stochastic(row: Sequence[float], n: int, what: str) -> tuple[float, ...]:
    if len(row) != n:
        raise InvalidInput(f"{what} has {len(row)} entries for {n} levels")
    r = tuple(_mass(v, what) for v in row)
    if abs(sum(r) - 1.0) > SHARE_TOLERANCE:
        raise InvalidInput(f"{what} sums to {sum(r)}, not one")
    return r


@dataclass(frozen=True)
class Bridge:
    """m(level | basket, type): one row per supported (basket, type), over `levels`."""

    version: str
    tag: str  # P an admitted transfer, D a placeholder, C a comparison or test
    basis: str
    levels: tuple[str, ...]
    rows: Mapping[tuple[str, str], tuple[float, ...]]

    def __post_init__(self) -> None:
        if self.tag not in _WEAKEST or not self.basis:
            raise InvalidInput("a bridge needs a P, D or C tag and its basis")
        for k, row in self.rows.items():
            _stochastic(row, len(self.levels), f"the bridge row {k}")


@dataclass(frozen=True)
class Fallback:
    """A declared row for mass the bridge does not map: a D placeholder with its basis."""

    row: tuple[float, ...]
    tag: str = "D"
    basis: str = ""

    def __post_init__(self) -> None:
        if self.tag not in ("D", "C") or not self.basis:
            raise InvalidInput("a fallback row is a D (or C) scenario with its basis")


@dataclass(frozen=True)
class Desired:
    status: str
    levels: dict[str, float] | None
    unmapped: float = 0.0
    fallback_mass: float = 0.0
    tag: str = ""
    bridge_version: str = ""
    basis: tuple[str, ...] = ()


def desired(
    baskets: Mapping[str, float],
    bridge: Bridge,
    type_: str,
    fallback: Fallback | None = None,
) -> Desired:
    """d(level | type) from p(basket | type) and the bridge, or not evaluated."""
    p = {b: _mass(v, f"the share of basket {b!r}") for b, v in baskets.items()}
    total = sum(p.values())
    if total > 1.0 + SHARE_TOLERANCE:
        raise InvalidInput(f"basket shares sum to {total}, above one")
    out = dict.fromkeys(bridge.levels, 0.0)
    unmapped = max(0.0, 1.0 - total)
    for b, pb in p.items():
        row = bridge.rows.get((b, type_))
        if row is None:
            unmapped += pb
            continue
        for lvl, m in zip(bridge.levels, row, strict=True):
            out[lvl] += pb * m
    tag = bridge.tag
    basis: tuple[str, ...] = (bridge.basis,)
    if unmapped > SHARE_TOLERANCE:
        if fallback is None:
            return Desired(NOT_EVALUATED, None, unmapped, 0.0, bridge.tag, bridge.version)
        row = _stochastic(fallback.row, len(bridge.levels), "the fallback row")
        for lvl, m in zip(bridge.levels, row, strict=True):
            out[lvl] += unmapped * m
        tag = max((tag, fallback.tag), key=lambda t: _WEAKEST[t])
        basis = (*basis, fallback.basis)
        return Desired(EVALUATED, out, unmapped, unmapped, tag, bridge.version, basis)
    return Desired(EVALUATED, out, 0.0, 0.0, tag, bridge.version, basis)


def over_types(shares: Mapping[str, float], by_type: Mapping[str, Desired]) -> Desired:
    """d(level) = sum of s(type) d(level | type). The type shares must be the complete distribution,
    an explicit unknown type included with its own bridge or fallback: shares above one are refused,
    shares below one read not evaluated, never renormalised. The result keeps every contributing
    bridge version and basis and the weighted fallback and unmapped mass, evaluated or not."""
    s = {t: _mass(v, f"the share of type {t!r}") for t, v in shares.items()}
    total = sum(s.values())
    if total > 1.0 + SHARE_TOLERANCE:
        raise InvalidInput(f"type shares sum to {total}, above one")
    parts = {t: by_type[t] for t in s}
    versions = ",".join(sorted({d.bridge_version for d in parts.values() if d.bridge_version}))
    basis = tuple(dict.fromkeys(b for d in parts.values() for b in d.basis))
    unmapped = sum(w * parts[t].unmapped for t, w in s.items()) + max(0.0, 1.0 - total)
    fallback = sum(w * parts[t].fallback_mass for t, w in s.items())
    tag = max((d.tag for d in parts.values() if d.tag), key=lambda t: _WEAKEST[t], default="")
    if total < 1.0 - SHARE_TOLERANCE or any(
        d.status != EVALUATED or d.levels is None for d in parts.values()
    ):
        return Desired(NOT_EVALUATED, None, unmapped, fallback, tag, versions, basis)
    levels: dict[str, float] = {}
    for t, w in s.items():
        for lvl, v in (parts[t].levels or {}).items():
            levels[lvl] = levels.get(lvl, 0.0) + w * v
    return Desired(EVALUATED, levels, unmapped, fallback, tag, versions, basis)


@dataclass(frozen=True)
class Taken:
    desired: int
    affordable: int
    taken: int


def taken(desired: int, affordable: int) -> Taken:
    """The ordered selection: the level taken is the lower of desired and affordable."""
    return Taken(desired, affordable, min(desired, affordable))


def connected(masses: Mapping[str, float], uptake: Mapping[str, float]) -> dict[str, float]:
    """C_t = H_t r_t, once: for eligible masses only, never for counts already connected."""
    out = {}
    for t, h in masses.items():
        if t not in uptake:
            if _mass(h, f"the mass of {t!r}") > 0.0:
                # no evidence gave this type a rate: unresolved, never a silent zero; an explicit
                # zero stays valid
                raise InvalidInput(f"no uptake rate for {t!r}, which has eligible mass")
            out[t] = 0.0
            continue
        r = _mass(uptake[t], f"the uptake of {t!r}")
        if r > 1.0:
            raise InvalidInput(f"the uptake of {t!r} is {r}, above one")
        out[t] = _mass(h, f"the mass of {t!r}") * r
    return out


def energy(connected_: Mapping[str, float], per_connected: Mapping[str, float]) -> float:
    """E = sum C_t e_t, with no further uptake factor."""
    return sum(
        _mass(c, t) * _mass(per_connected[t], f"the energy of {t!r}") for t, c in connected_.items()
    )


@dataclass(frozen=True)
class Ledger:
    """A quantity with the effects already applied to it, so none is applied twice."""

    value: float
    applied: tuple[str, ...] = field(default_factory=tuple)


def apply(ledger: Ledger, effect: str, factor: float) -> Ledger:
    if effect in ledger.applied:
        raise InvalidInput(f"{effect} already applied to this quantity")
    return Ledger(ledger.value * _mass(factor, effect), (*ledger.applied, effect))


@dataclass(frozen=True)
class Resolved:
    used: str | None
    share: Share
    path: tuple[str, ...]


def resolve_source(
    requested: str, cells: Mapping[str, Share], parents: Mapping[str, str]
) -> Resolved:
    """The requested cell's share if it is supported (a zero included); else its declared
    parent's, and so on; else unavailable. Never a join by a similar name."""
    path: list[str] = []
    cell: str | None = requested
    while cell is not None:
        path.append(cell)
        if cell in path[:-1]:
            raise InvalidInput(f"the declared parents loop at {cell!r}")
        s = cells.get(cell)
        if s is not None and s.status == OK:
            return Resolved(cell, s, tuple(path))
        cell = parents.get(cell)
    return Resolved(
        None, Share(None, UNAVAILABLE, "no supported cell or declared parent"), tuple(path)
    )
