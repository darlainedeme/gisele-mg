"""The household demand library: its aggregate inputs, their checks and the household count kept.

- only published aggregates enter, never household records: a share is a published weighted
  numerator over its denominator, and disjoint comparable partitions combine by their
  masses, `sum(W_j p_j) / sum(W_j)`, never by an equal average;
- six response states stay apart: yes, no, unknown, not collected, outside the universe and
  unresolved by the adapter. A valid zero is zero; a zero denominator, a suppressed cell or
  unknown rights is unavailable or ineligible, never zero;
- invalid masses (negative, not finite, a numerator above its denominator, overlapping
  partitions, mixed universes) are refused, never clipped or normalised;
- an unknown joint is the bound `max(0, pA + pB - 1) <= pAB <= min(pA, pB)`; independence
  is an optional, labelled D, never an observed joint;

What it holds is internal: type, basket and desired masses may stay in the run's own store and are
never served raw; what is shared goes through the 100 m cell projection, a later slice. No step
reads this module yet, so library off is the run as it is. Every function is pure; no I/O.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

OK = "ok"
UNAVAILABLE = "unavailable"
INELIGIBLE = "ineligible"
UNKNOWN = "unknown"
STATES = ("yes", "no", "unknown", "not_collected", "outside_universe", "unresolved")
# how far a share vector may sum above one from float rounding before it is refused: a named
# implementation control, D, with no source
SHARE_TOLERANCE = 1e-9


class InvalidInput(ValueError):
    """An aggregate or an accounting input that breaks the method's validation rules."""


class NotShareable(PermissionError):
    """A library record asked for in a shared payload."""


def _mass(x: float | None, what: str) -> float:
    if x is None or isinstance(x, bool) or not math.isfinite(float(x)) or float(x) < 0.0:
        raise InvalidInput(f"{what} must be a finite non-negative mass, got {x!r}")
    return float(x)


@dataclass(frozen=True)
class SourceKey:
    """What makes two published items comparable: the same country, source, edition, period,
    geography level, residence, household universe, facet and measure."""

    country: str
    source_id: str
    edition: str
    period: str
    geography: str
    residence: str
    universe: str
    facet: str
    measure: str


@dataclass(frozen=True)
class AggregateItem:
    """One published weighted numerator and denominator for one partition (an area, a
    residence) of a source item, with its unweighted support, its rights and its lineage.

    An item is evidence only when it is admitted: tag P with rights "open", a URL and the date it
    was checked; or a labelled scenario, tag D (a placeholder) or C (a comparison or test fixture),
    with its one-line basis. Anything else, an omitted field included, is ineligible: rights are
    never granted by omission, and a D or C label grants no publication or redistribution right
    either."""

    key: SourceKey
    partition: str
    numerator: float | None
    denominator: float | None
    support: int | None = None
    suppressed: bool = False
    rights: str = "unverified"  # open, or anything else: not operative evidence
    url: str = ""
    checked: str = ""  # the date the publication was checked
    tag: str = "P"  # P an admitted transfer, D a placeholder scenario, C a comparison or test
    basis: str = ""  # the one-line basis of a D or C scenario
    unit: str = "share of households"


@dataclass(frozen=True)
class Lineage:
    """Where a share came from: carried on every result, combined ones included."""

    key: SourceKey
    partition: str
    tag: str
    rights: str
    url: str
    checked: str
    basis: str
    unit: str


def lineage(item: AggregateItem) -> Lineage:
    return Lineage(
        item.key,
        item.partition,
        item.tag,
        item.rights,
        item.url,
        item.checked,
        item.basis,
        item.unit,
    )


def admitted(item: AggregateItem) -> str | None:
    """Why an item is not admitted, or None when it is. An item with a source URL is a sourced item
    whatever its tag: a D or C label never carries it past its rights check."""
    if item.url and item.rights != "open":
        return f"a sourced item with rights {item.rights}"
    if item.tag == "P":
        if item.rights != "open":
            return f"rights {item.rights}"
        if not item.url or not item.checked:
            return "no source URL or check date"
        return None
    if item.tag in ("D", "C"):
        return None if item.basis else f"a {item.tag} scenario without its basis"
    return f"unknown tag {item.tag!r}"


# C over D over P: a result is as weak as its weakest part
_WEAKEST = {"P": 0, "D": 1, "C": 2}


@dataclass(frozen=True)
class Share:
    value: float | None
    status: str
    reason: str = ""
    support: int | None = None
    mass: float = 0.0  # the published denominator mass behind the share
    tag: str = ""  # P, D or C: the weakest of the parts behind it
    lineage: tuple[Lineage, ...] = ()


def share(item: AggregateItem) -> Share:
    """A published item's share, or why it has none: not admitted is ineligible, a
    suppressed cell, a missing mass or a zero denominator is unavailable, never zero."""
    src = (lineage(item),)
    why = admitted(item)
    if why is not None:
        return Share(None, INELIGIBLE, why, item.support, lineage=src)
    if item.suppressed:
        return Share(None, UNAVAILABLE, "suppressed", item.support, lineage=src)
    # a present mass is validated even when the other is missing
    for v, what in ((item.numerator, "a numerator"), (item.denominator, "a denominator")):
        if v is not None:
            _mass(v, what)
    if item.numerator is None or item.denominator is None:
        what = "numerator" if item.numerator is None else "denominator"
        return Share(None, UNAVAILABLE, f"missing {what}", item.support, lineage=src)
    den = _mass(item.denominator, "a denominator")
    num = _mass(item.numerator, "a numerator")
    if den == 0.0:
        return Share(None, UNAVAILABLE, "zero denominator", item.support, lineage=src)
    if num > den:
        raise InvalidInput(f"numerator {num} above its denominator {den}")
    return Share(num / den, OK, "", item.support, den, item.tag, src)


def combine(items: Sequence[AggregateItem]) -> Share:
    """Disjoint comparable partitions combined by their masses (`sum W_j p_j / sum W_j`).
    Any unavailable or ineligible part makes the whole unavailable: it is not dropped. The
    result carries every part's lineage and the weakest tag among them."""
    if not items:
        return Share(None, UNAVAILABLE, "no item")
    if len({i.partition for i in items}) != len(items):
        raise InvalidInput("overlapping partitions: each partition may enter once")
    if len({i.key for i in items}) != 1:
        raise InvalidInput("items are not compatible: one source key is required")
    parts = [share(i) for i in items]
    src = tuple(lin for p in parts for lin in p.lineage)
    bad = [p for p in parts if p.status != OK]
    if bad:
        return Share(None, bad[0].status, f"a partition is {bad[0].reason}", lineage=src)
    den = sum(p.mass for p in parts)
    if den == 0.0:
        return Share(None, UNAVAILABLE, "zero denominator", lineage=src)
    num = sum((p.value or 0.0) * p.mass for p in parts)
    support = sum(p.support for p in parts if p.support is not None) or None
    tag = max((p.tag for p in parts), key=lambda t: _WEAKEST[t])
    return Share(num / den, OK, "", support, den, tag, src)


@dataclass(frozen=True)
class Responses:
    """Yes, no and unknown over their sum, with the complete-case share as its own figure
    and the three states outside the denominator carried apart."""

    status: str
    yes: float | None = None
    no: float | None = None
    unknown: float | None = None
    complete_case: float | None = None
    denominator: str = "yes, no and unknown responses"
    other: dict[str, float] = field(default_factory=dict)
    lineage: tuple[Lineage, ...] = ()
    reason: str = ""


def responses(masses: Mapping[str, float], source: AggregateItem) -> Responses:
    """The six states' masses as shares; `source` is the published item they come from, mandatory,
    carried as the result's lineage and admitted as `share` admits it."""
    if source is None:
        raise InvalidInput("responses need the item they come from")
    src = (lineage(source),)
    if (why := admitted(source)) is not None:
        return Responses(INELIGIBLE, lineage=src, reason=why)
    for k in masses:
        if k not in STATES:
            raise InvalidInput(f"{k!r} is not one of the six response states")
    m = {k: _mass(v, f"the {k} mass") for k, v in masses.items()}
    y, n, u = m.get("yes", 0.0), m.get("no", 0.0), m.get("unknown", 0.0)
    other = {k: v for k, v in m.items() if k not in ("yes", "no", "unknown")}
    total = y + n + u
    if total == 0.0:
        return Responses(UNAVAILABLE, other=other, lineage=src)
    return Responses(
        OK,
        yes=y / total,
        no=n / total,
        unknown=u / total,
        complete_case=y / (y + n) if y + n > 0 else None,
        other=other,
        lineage=src,
    )


def joint_bound(pa: float, pb: float) -> tuple[float, float]:
    """The feasible range of P(A and B) from the marginals alone (Frechet bounds)."""
    for p in (pa, pb):
        if not 0.0 <= _mass(p, "a marginal") <= 1.0:
            raise InvalidInput(f"a marginal must lie in [0, 1], got {p}")
    return max(0.0, pa + pb - 1.0), min(pa, pb)


@dataclass(frozen=True)
class Labelled:
    value: float
    tag: str
    basis: str


def independence(pa: float, pb: float) -> Labelled:
    """The optional independence scenario, D: never an observed joint."""
    lo, hi = joint_bound(pa, pb)
    v = pa * pb
    assert lo - 1e-12 <= v <= hi + 1e-12
    return Labelled(
        v,
        "D",
        "independence of the two marginals, a labelled scenario, unvalidated, not an "
        "observed joint",
    )


def marginals(joint: Mapping[tuple[str, str], float]) -> tuple[float, float]:
    """P(A) and P(B) of a joint over (A or "-", B or "-")."""
    pa = sum(v for (a, _), v in joint.items() if a != "-")
    pb = sum(v for (_, b), v in joint.items() if b != "-")
    return pa, pb


# ------------------------------------------------------------------ The accounting


@dataclass(frozen=True)
class Target:
    stock: float
    excluded: dict[str, float]
    target: float


def target(stock: float, excluded: Mapping[str, float] | None = None) -> Target:
    """The accepted stock less its recorded exclusions: `0 <= H_target <= H_stock`."""
    s = _mass(stock, "the household stock")
    ex = {k: _mass(v, f"the exclusion {k!r}") for k, v in (excluded or {}).items()}
    t = s - sum(ex.values())
    if t < 0.0:
        raise InvalidInput(f"exclusions {sum(ex.values())} exceed the stock {s}")
    return Target(s, ex, t)


def site_households(masses: Iterable[float]) -> float:
    """The site's household mass from its units' masses, summed, never rounded."""
    return sum(_mass(m, "a household mass") for m in masses)


def type_masses(households: float, shares: Mapping[str, float] | None) -> dict[str, float] | None:
    """`H_t = H s_t` for each type, with the unclassified rest kept as `UNKNOWN` mass, never
    spread over the known types. None where no distribution is given (unavailable)."""
    h = _mass(households, "the household mass")
    if shares is None:
        return None
    s = {k: _mass(v, f"the share of {k!r}") for k, v in shares.items()}
    total = sum(s.values())
    if total > 1.0 + SHARE_TOLERANCE:
        raise InvalidInput(f"type shares sum to {total}, above one")
    out = {k: h * v for k, v in s.items()}
    rest = 1.0 - total
    if rest > SHARE_TOLERANCE and h > 0.0:
        # an explicit unknown share and the unclassified rest are both unknown mass: added, never
        # one overwriting the other
        out[UNKNOWN] = out.get(UNKNOWN, 0.0) + h * rest
    return out


def persons(households: float, size: float | None) -> float | None:
    """Modelled persons, `H h`; unavailable (None) where households are positive and the
    size is missing, zero where there are no households."""
    h = _mass(households, "the household mass")
    if h == 0.0:
        return 0.0
    if size is None:
        return None
    return h * _mass(size, "the household size")


def size_diagnostic(
    shares: Mapping[str, float], type_sizes: Mapping[str, float], h_used: float
) -> dict[str, Any]:
    """The mean size the type labels would imply."""
    implied = sum(_mass(shares[k], k) * _mass(type_sizes[k], k) for k in shares)
    return {"implied": implied, "used": h_used, "note": "diagnostic, household size kept"}


def parent_ratio(cells: Iterable[tuple[float, float]]) -> Fraction:
    """A compatible parent's persons per household from its children's (persons,
    households): their sums' ratio, never the mean of their means."""
    p = n = Fraction(0)
    for persons_, households_ in cells:
        p += Fraction(_mass(persons_, "persons"))
        n += Fraction(_mass(households_, "households"))
    if n == 0 or p == 0:
        raise InvalidInput("a parent ratio needs positive persons and households")
    return p / n


def size_of(record: Any) -> float | None:
    """The one resolved household size the library reads (`household_size.PersonsPerHousehold`),
    never a lookup of its own; None where the run has none."""
    if record is None or getattr(record, "own", False):
        return None
    return float(record.value)


# ------------------------------------------------------------------


def internal_record(
    types: Mapping[str, float] | None,
    households: float,
    h_used: float | None,
    *,
    source: Share,
    stock: Target,
    stock_provenance: Mapping[str, Any],
    size_record: Any,
) -> dict[str, Any]:
    """Share lineage is not the stock's or the size's provenance, so each is kept as its producer
    gave it; none is looked up here. All three are mandatory: the wiring supplies them, never a
    null."""
    for name, v in (
        ("source", source),
        ("stock", stock),
        ("stock_provenance", stock_provenance),
        ("size_record", size_record),
    ):
        if v is None:
            raise InvalidInput(f"the internal record needs its {name}")
    size = None
    if size_record is not None:
        size = {
            k: getattr(size_record, k, None)
            for k in (
                "value",
                "tag",
                "switch",
                "basis",
                "level",
                "area",
                "residence_basis",
                "requested_residence",
                "source",
                "sources",
                "note",
                "problems",
            )
        }
        size["sources"] = list(size["sources"] or ())
        size["tag"] = getattr(size["tag"], "value", size["tag"])
        size["problems"] = list(size["problems"] or ())
    return {
        "internal": True,
        "shareable": False,
        "tag": None if source is None else source.tag,
        "lineage": [] if source is None else [vars(x) for x in source.lineage],
        "stock": None
        if stock is None
        else {
            "stock": stock.stock,
            "excluded": dict(stock.excluded),
            "target": stock.target,
            "provenance": dict(stock_provenance or {}),
        },
        "size": size,
        "households": households,
        "persons": persons(households, h_used),
        "type_masses": None if types is None else dict(types),
    }


def shared(record: Any) -> dict[str, Any]:
    """The only door from the library to a shared payload: a 100 m cell projection
    (`library_release.Release`), served through its allowlist, or nothing. A mapping, an internal
    record or anything else is refused, whatever flags it carries: a caller cannot mark its own
    payload shareable."""
    from gisele.core.block3.library_release import Release, payload

    if isinstance(record, Release):
        return payload(record)
    raise NotShareable(
        "library records stay in the run's internal store; shared output is the 100 m cell "
        "projection only"
    )


__all__ = [
    "INELIGIBLE",
    "OK",
    "SHARE_TOLERANCE",
    "STATES",
    "UNAVAILABLE",
    "UNKNOWN",
    "AggregateItem",
    "InvalidInput",
    "Labelled",
    "Lineage",
    "NotShareable",
    "Responses",
    "Share",
    "SourceKey",
    "Target",
    "admitted",
    "combine",
    "independence",
    "internal_record",
    "joint_bound",
    "lineage",
    "marginals",
    "parent_ratio",
    "persons",
    "responses",
    "share",
    "shared",
    "site_households",
    "size_diagnostic",
    "size_of",
    "target",
    "type_masses",
]
