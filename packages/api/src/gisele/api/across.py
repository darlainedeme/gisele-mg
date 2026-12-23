"""The countries side by side, read from each country's batch table and nothing else.

- Each country's figures are its own batch's: the key (the subsidy per connection at the
  site's affordable tariff, present value, the figure the clearing rule reads) as P10, P50
  and P90 over its finished sites, the share that clears against its own threshold, and
  its connections, what its sites are paid and their surplus.
- The coverage line names each Mozambique-only input the country lacks, read from the project's own
  tables and the mirror's catalogue.
- The flips and the rank correlation are between two scenarios over the same sites.
  The pair every batch carries is the two lenses, planner and investor; the rate scenarios are
  not carried.
- The supply curve per country and pooled, on one lens, built as the Programme tab builds a batch's
  (`packages/web/src/programme.ts`, `curve`): finished sites with both figures, cheapest per
  connection first, connections whole (half up), each site's need its subsidy per connection times
  its stored connections. Each site is paid its need where that is positive and nothing where it is
  negative, and the negative need is reported as the site's surplus, never used to fund another
  site. The curve's heights per connection stay signed. The pooled curve is the countries' sites in
  one order, labelled as pooled; it never merges their rankings.
- The schedule is the pooled curve as rows: site, country, connections, the grant per connection,
  what the site is paid and its surplus, the cumulative connections and paid amount, and the rule
  each site's affordable tariff came from. Its header carries the page's warnings: 19-site samples
  per country on partial inputs, not national estimates or a programme ranking across countries, and
  the index's CC BY-NC licence.
- Each step is an observation of a site, its identity the site id block 0 derives from its area (the
  polygon and its buffer, `geometry.aoi_hash`). A site already on a curve, the same area in another
  batch, is labelled a repeat, never dropped: the totals count scenario observations, not unique
  settlements or customers.

No model runs here, and nothing is stored: every figure is read off stored rows.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from gisele.api import portfolio as pf
from gisele.api import rwi_credit
from gisele.core import batch as cb

VERSION = 3
LENS = "planner"  # the programme's lens (programme.ts, PROGRAMME_LENS): public money
PAIR = ("planner", "investor")  # the scenario pair every batch carries
KEY = pf.COMPARED  # grant_at_affordable_usd, per connection
CONNECTIONS = "connections_at_affordable"
QUANTILES = (0.1, 0.5, 0.9)
POOLED = "pooled: the countries' sites in one order, each ranked within its own country"
# A saved file loses the page's labels, so the schedule carries the banner's warning and the index's
# credit (`rwi_credit`, with its two links written out).
PIPELINE_CHECK = (
    "19-site samples per country on partial inputs, not national estimates or a programme "
    "ranking across countries"
)
RWI_LICENCE_WHERE = rwi_credit.WHERE
# A site whose need is negative is paid zero and reported as a surplus, never used to fund other
# sites. The Programme tab pays the same (programme.ts), and both read
# tests/fixtures/programme_paid.json
NEED_RULE = {
    "rule": "paid: each site is paid its need, its subsidy per connection times its "
    "connections, where that need is positive, and nothing where it is negative; the totals "
    "sum what is paid",
    "beside": "surplus_usd sums the negative needs, reported and never used to fund another "
    "site; surplus_sites counts those sites; need_signed_usd is the signed sum, for the record",
    "tag": "default",
    "basis": "a site whose "
    "need is negative is paid zero and reported as a surplus, never used to fund other sites.",
}

# the rule a site's affordable tariff came from, the batch table's `affordable_basis@<lens>`
# (portfolio.AFFORDABLE_COLUMNS): "consumption" or "take_up"; None for a table built before it
BASIS = "affordable_basis"
TAKE_UP = "take_up"
TAKE_UP_WORDS = (
    "affordable_basis: consumption, the 5% rule on the site's median household's consumption; "
    "take_up, the 90% take-up rule, where the site's households had no consumption read (no "
    "wealth index cell within reach); empty where the batch's table predates the column. "
    "Take-up rows stay in the figures"
)
# what the schedule's two provenance columns hold
VERSIONS_WORDS = (
    "code_sha: the commit of the code that ran the site's run; step_versions: for each step "
    "its figures come from, the version of the step that computed it and, in brackets where "
    "it differs, the format version its output prints; empty where the batch's table "
    "predates the columns"
)

NAMES = {
    "MOZ": "Mozambique",
    "UGA": "Uganda",
    "KEN": "Kenya",
    "RWA": "Rwanda",
    "NGA": "Nigeria",
}

# the inputs only Mozambique carried at first: where a country lacks one, its sites run on the
# country-neutral default, with the note the block already writes. The wealth inputs read what a run
# reads, the registered index and the published tiles, never the code's list of index files, so a
# country lacks them until it is activated Each input its own key and name, so one present never
# hides another missing: the consumption distribution apart from the price tables, the health
# facility list apart from the school list.
INPUTS: tuple[tuple[str, str], ...] = (
    ("census", "census households by district"),
    ("wealth", "the registered relative wealth index"),
    ("tiles", "the published wealth tiles"),
    ("consumption", "the consumption distribution"),
    ("prices", "the price tables"),
    ("size", "a household size for the consumption read"),
    ("health", "the official health facility list"),
    ("schools", "the official school list"),
)


# ---------------------------------------------------------------------------- figures


def quantile(values: Sequence[float], q: float) -> float | None:
    """The q-quantile by linear interpolation between order statistics (numpy's default,
    type 7), None for no values."""
    xs = sorted(values)
    if not xs:
        return None
    h = (len(xs) - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def _done(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [r for r in rows if r.get("status") == "done"]


def _key(r: Mapping[str, Any], lens: str) -> float | None:
    return pf.row_figure(r, lens)


def threshold_of(iso3: str | None, user: float | None) -> dict[str, Any]:
    """The country's own clearing threshold, or the user's for every country."""
    th = pf.threshold_default(iso3)
    if user is None:
        return th
    return {
        **th,
        "value": float(user),
        "tag": "user",
        "label": f"USD {user:,.0f} per connection (user)",
    }


def clearing(
    rows: Sequence[Mapping[str, Any]], lens: str, threshold: float | None
) -> dict[str, Any]:
    """How many finished sites clear on a lens, by the clearing rule (`batch.clears`)."""
    verdicts = [cb.clears(_key(r, lens), threshold) for r in _done(rows)]
    yes = sum(1 for v in verdicts if v is True)
    no = sum(1 for v in verdicts if v is False)
    judged = yes + no
    return {
        "clear": yes if threshold is not None else None,
        "not": no if threshold is not None else None,
        "judged": judged if threshold is not None else None,
        "share": (yes / judged) if threshold is not None and judged else None,
    }


def lens_figures(
    rows: Sequence[Mapping[str, Any]], lens: str, threshold: float | None
) -> dict[str, Any]:
    """A country's key on one lens: P10, P50 and P90 over its finished sites, the
    clearing, and its connections, paid amount and surplus, as its curve counts them."""
    values = [v for r in _done(rows) if (v := _key(r, lens)) is not None]
    steps = curve(rows, lens)
    return {
        "lens": lens,
        "sites": len(values),
        **{f"p{round(q * 100)}": quantile(values, q) for q in QUANTILES},
        **clearing(rows, lens, threshold),
        **needs(steps),
    }


def needs(steps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """A curve's connections and what its sites are paid (NEED_RULE): each site its need where that
    is positive, nothing where it is negative. Beside it the surplus of the sites at a negative
    need, never used to fund another site, how many they are, and the signed sum for the record.
    Beside them, what the totals count: the observations, how many repeat a site already on the
    curve, and how many carry no site id, so a repeat among them can't be ruled out. Then the sites
    whose affordable tariff is the take-up rule's, counted and named, still in the totals, and how
    many carry no basis."""
    take_up = [s for s in steps if s.get("basis") == TAKE_UP]
    return {
        "connections": int(steps[-1]["to"]) if steps else 0,
        "paid_usd": float(steps[-1]["cum_paid"]) if steps else 0.0,
        "surplus_usd": sum(float(s["surplus"]) for s in steps),
        "surplus_sites": sum(1 for s in steps if float(s["surplus"]) > 0),
        "need_signed_usd": float(steps[-1]["cum_need"]) if steps else 0.0,
        "observations": len(steps),
        "repeats": sum(1 for s in steps if s.get("repeat_of") is not None),
        "unidentified": sum(1 for s in steps if s.get("site_id") is None),
        "take_up": len(take_up),
        "take_up_sites": [str(s["name"]) for s in take_up],
        "basis_unrecorded": sum(1 for s in steps if s.get("basis") is None),
    }


# ---------------------------------------------------------------------------- coverage


def inputs_of(iso3: str, entry: Callable[[str, str], Any] | None = None) -> dict[str, bool]:
    """Which Mozambique-only inputs a country has, each read apart: the census, the consumption
    distribution, the price tables and a household size from the project's own tables; the
    registered index, the published tiles, the health facility list and the school list from the
    mirror's catalogue (`entry(dataset_id, iso3)`). The household size is the census or the survey's
    row, else the country table's own figure when it is a finite number above zero
    (`household_size.usable_size`): available as a default, not a measured size. Today's catalogue
    and tables, not the inputs an older stored batch used."""
    import csv as _csv

    from gisele.core import household_size as hsz
    from gisele.data import adapters, wealth

    def rows(table: Any) -> bool:
        try:
            text, _ = table.text(None)
        except Exception:  # an unreadable table counts as missing
            return False
        return any(r.get("iso3") == iso3 for r in _csv.DictReader(io.StringIO(text)))

    def listed(dataset: str) -> bool:
        if entry is None:
            return False
        try:
            return entry(dataset, iso3) is not None
        except Exception:  # a catalogue that cannot be read counts as missing
            return False

    def own_size() -> bool:
        try:
            row, _ = adapters.COUNTRY_TABLE.row(None, iso3)
        except Exception:  # an unreadable row counts as missing
            return False
        return row is not None and hsz.usable_size(row.get("persons_per_household")) is not None

    census = rows(adapters.INE_DISTRICTS)
    return {
        "census": census,
        "wealth": listed(wealth.RWI_ID),
        "tiles": listed(wealth.TILES_ID),
        "consumption": rows(adapters.PIP_QUANTILES),
        "prices": rows(adapters.INCOME_PRICES),
        "size": census or rows(adapters.HOUSEHOLD_SIZE) or own_size(),
        "health": listed(adapters.HEALTH_FACILITIES.id),
        "schools": listed(adapters.SCHOOLS.id),
    }


def coverage(iso3: str | None, has: Mapping[str, bool]) -> dict[str, Any]:
    """The coverage line: each Mozambique-only input the country lacks."""
    lacks = [label for key, label in INPUTS if not has.get(key)]
    name = NAMES.get(iso3 or "", iso3 or "this country")
    if not lacks:
        line = f"{name}: every Mozambique-only input on record"
    else:
        line = (
            f"{name} lacks {_joined(lacks)}; its sites use the country-neutral "
            + ("default" if len(lacks) == 1 else "defaults")
            + " with notes"
        )
    return {
        "inputs": [{"key": k, "label": label, "has": bool(has.get(k))} for k, label in INPUTS],
        "lacks": lacks,
        "line": line,
    }


def _joined(items: Sequence[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


SECONDARY = "from a secondary source"
CENSUS_NOTE = (
    "census households by district (INE 2017): each site reads its own district's persons per "
    "household, else its province's, as block 2 resolves it"
)


def size_basis(
    iso3: str | None,
    has: Mapping[str, bool],
    row_of: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """The household size a country's sites count with: the census households of each site's
    district where the country has the census by district (Mozambique), tagged measured; else the
    country table's national figure (`persons_per_household`, its note beside it), a default,
    flagged `secondary` where its note says it is from a secondary source. `row_of(iso3)` reads the
    country table's row (default: `adapters.COUNTRY_TABLE`)."""
    from gisele.core import household_size as hsz

    if has.get("census"):
        return {
            "basis": "census",
            "value": None,
            "note": CENSUS_NOTE,
            "tag": "measured",
            "secondary": False,
        }
    row: Mapping[str, Any] | None = None
    if iso3:
        try:
            row = (row_of or _country_row)(iso3)
        except Exception:  # an unreadable row reads as none on record
            row = None
    note = str((row or {}).get("persons_per_household_note") or "").strip()
    value = hsz.usable_size((row or {}).get("persons_per_household"))
    return {
        "basis": "country_table" if value is not None else None,
        "value": value,
        "note": note or "no household size on record in the country table",
        "tag": "default",
        "secondary": value is not None and SECONDARY in note.lower(),
    }


def _country_row(iso3: str) -> Mapping[str, Any] | None:
    from gisele.data import adapters

    return adapters.COUNTRY_TABLE.row(None, iso3)[0]


def size_words(basis: Mapping[str, Any] | None) -> str:
    """A country's household-size basis in words, as the schedule's header writes it."""
    b = basis or {}
    if b.get("basis") == "census":
        return "household size: the census households of each site's district (M)"
    if b.get("value") is None:
        return "household size: none on record in the country table"
    tail = ", from a secondary source" if b.get("secondary") else ""
    return (
        f"household size: {float(b['value']):.1f} persons, the country table's national default "
        f"(D){tail}; its note: {b['note']}"
    )


# the inputs the asymmetry names (condition 3): the households and the facilities
ASYMMETRY: tuple[tuple[str, str], ...] = (
    ("census", "census households by district"),
    ("health", "the official health facility list"),
    ("schools", "the official school list"),
)


def asymmetry(cols: Sequence[Mapping[str, Any]]) -> str | None:
    """The countries' asymmetry in words: which countries have census households by district and the
    official facility lists, and which have neither, as their coverage lines say. None for one
    country, or where every country has the same of them. A country read twice (two of its batches)
    counts once."""
    have: dict[str, tuple[str, ...]] = {}
    for c in cols:
        iso3 = c.get("iso3")
        if not iso3 or iso3 in have:
            continue
        flags = {i["key"]: bool(i["has"]) for i in (c.get("coverage") or {}).get("inputs") or []}
        have[iso3] = tuple(k for k, _ in ASYMMETRY if flags.get(k))
    if len(have) < 2 or len(set(have.values())) < 2:
        return None
    groups: dict[tuple[str, ...], list[str]] = {}
    # those with every input first, those with some next, those with none last
    for iso3, keys in sorted(have.items(), key=lambda kv: -len(kv[1])):
        groups.setdefault(keys, []).append(NAMES.get(iso3, iso3))
    labels = dict(ASYMMETRY)
    full = len(ASYMMETRY)
    parts = []
    for keys, names in groups.items():
        who, verb = _joined(names), "has" if len(names) == 1 else "have"
        if len(keys) == full:
            parts.append(
                f"{who} {verb} census households by district and the official facility lists"
            )
        elif not keys:
            what = (
                "neither"
                if full in {len(k) for k in groups}
                else "none of " + _joined([label for _, label in ASYMMETRY])
            )
            parts.append(f"{who} {verb} {what}")
        else:
            lacks = [labels[k] for k, _ in ASYMMETRY if k not in keys]
            parts.append(
                f"{who} {verb} {_joined([labels[k] for k in keys])} but not {_joined(lacks)}"
            )
    return "; ".join(parts) + ", as their coverage lines say"


# ---------------------------------------------------------------------- flips and ranks


def ranks(values: Sequence[float]) -> list[float]:
    """Ranks from 1, ties given the mean of the ranks they span."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        mean = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = mean
        i = j + 1
    return out


def spearman(a: Sequence[float], b: Sequence[float]) -> float | None:
    """Spearman's rank correlation, the Pearson correlation of the tie-averaged ranks;
    None under two sites or when either ordering is all ties."""
    if len(a) != len(b) or len(a) < 2:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    if va == 0 or vb == 0:
        return None
    return cov / math.sqrt(va * vb)


def flips(
    rows: Sequence[Mapping[str, Any]],
    threshold: float | None,
    pair: tuple[str, str] = PAIR,
) -> dict[str, Any]:
    """Between two scenarios over the same sites: how many clear under
    each, how many flip each way, and the rank correlation of their orderings by the key.
    The sites are the finished ones with the key under both."""
    a, b = pair
    both = [
        (r, va, vb)
        for r in _done(rows)
        if (va := _key(r, a)) is not None and (vb := _key(r, b)) is not None
    ]
    out: dict[str, Any] = {
        "pair": list(pair),
        "sites": len(both),
        "rank_correlation": spearman([x for _, x, _ in both], [y for _, _, y in both]),
        "rank_correlation_method": "Spearman, ties at their mean rank",
    }
    if threshold is None:
        return {
            **out,
            "clear": None,
            "lost": None,
            "gained": None,
            "lost_sites": [],
            "gained_sites": [],
        }
    ca = [bool(cb.clears(x, threshold)) for _, x, _ in both]
    cbb = [bool(cb.clears(y, threshold)) for _, _, y in both]
    lost = [r for (r, _, _), p, q in zip(both, ca, cbb, strict=True) if p and not q]
    gained = [r for (r, _, _), p, q in zip(both, ca, cbb, strict=True) if q and not p]
    return {
        **out,
        "clear": {a: sum(ca), b: sum(cbb)},
        "lost": len(lost),  # clears under the first, not the second
        "gained": len(gained),  # clears under the second, not the first
        "lost_sites": [_site(r) for r in lost],
        "gained_sites": [_site(r) for r in gained],
    }


def _site(r: Mapping[str, Any]) -> dict[str, Any]:
    return {"n": r.get("n"), "name": r.get("name"), "run_id": r.get("run_id")}


# ---------------------------------------------------------------------------- curves


def whole(v: float) -> int:
    """A count as a whole number, half up, as the page shows it (programme.ts `whole`)."""
    return math.floor(v + 0.5)


def curve(
    rows: Sequence[Mapping[str, Any]],
    lens: str = LENS,
    iso3: str | None = None,
    batch_id: str | None = None,
) -> list[dict[str, Any]]:
    """A batch's supply curve on a lens, as programme.ts's `curve` builds it."""
    sites = []
    for r in _done(rows):
        subsidy = _key(r, lens)
        stored = pf._num(r.get(f"{CONNECTIONS}@{lens}"))
        if subsidy is None or stored is None:
            continue
        sites.append((subsidy, int(r.get("n") or 0), r, stored))
    sites.sort(key=lambda s: (s[0], s[1]))
    return _steps(
        [
            (iso3, batch_id, r, subsidy, stored, _basis(r.get(f"{BASIS}@{lens}")))
            for subsidy, _, r, stored in sites
        ]
    )


def _basis(x: Any) -> str | None:
    return x if isinstance(x, str) and x else None


def _text(x: Any) -> str | None:
    return x if isinstance(x, str) and x else None


def _steps(
    sites: Sequence[tuple[str | None, str | None, Mapping[str, Any], float, float, str | None]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    to = 0
    cum = 0.0
    cum_paid = 0.0
    first: dict[str, int] = {}  # a site id's first rank on this curve, from 1
    for iso3, batch_id, r, subsidy, stored, basis in sites:
        need = subsidy * stored
        # A site is paid its need where positive, nothing where negative, and its negative need is
        # its surplus, reported and never used to fund another site
        paid = max(need, 0.0)
        surplus = max(-need, 0.0)
        connections = whole(stored)
        site_id = r.get("site_id") if isinstance(r.get("site_id"), str) else None
        repeat_of = first.get(site_id) if site_id is not None else None
        if site_id is not None and repeat_of is None:
            first[site_id] = len(out) + 1
        step: dict[str, Any] = {
            "iso3": iso3,
            "batch_id": batch_id,
            "n": r.get("n"),
            "name": r.get("name") or f"site {r.get('n')}",
            "run_id": r.get("run_id") if isinstance(r.get("run_id"), str) else None,
            # the area's identity (block 0's site id), and the rank of the step that first
            # put the same area on this curve, None for a first observation
            "site_id": site_id,
            "repeat_of": repeat_of,
            "subsidy": subsidy,
            "connections": connections,
            "stored": stored,
            # the signed need, for the record; what the site is paid and its surplus
            "need": need,
            "paid": paid,
            "surplus": surplus,
            "from": to,
            "to": to + connections,
            "cum_need": cum + need,
            "cum_paid": cum_paid + paid,
            # the rule the site's affordable tariff came from (condition 4), None for a table
            # built before the column: a take-up step stays on the curve, flagged
            "basis": basis,
            # the run's commit and its steps' versions, as the batch table's row has them, None for
            # a table built before the columns
            "code_sha": _text(r.get("code_sha")),
            "step_versions": _text(r.get("step_versions")),
        }
        to += connections
        cum += need
        cum_paid += paid
        out.append(step)
    return out


def pooled(curves: Sequence[Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The countries' curves as one: every site in one order, cheapest per connection
    first, a tie broken by country, batch and site number, so the order never depends on
    which batch was read first."""
    sites = sorted(
        (s for steps in curves for s in steps),
        key=lambda s: (
            float(s["subsidy"]),
            str(s.get("iso3") or ""),
            str(s.get("batch_id") or ""),
            int(s.get("n") or 0),
        ),
    )
    return _steps(
        [
            (s.get("iso3"), s.get("batch_id"), s, s["subsidy"], s["stored"], _basis(s.get("basis")))
            for s in sites
        ]
    )


def at_level(steps: Sequence[Mapping[str, Any]], level: float) -> dict[str, Any]:
    """Every site of a curve at or below a subsidy per connection, where the curve stands
    at that height: how many, their connections, what they are paid, their surplus, and
    their signed need for the record."""
    inside = [s for s in steps if s["subsidy"] <= level]
    return {
        "sites": len(inside),
        "connections": sum(int(s["connections"]) for s in inside),
        "paid_usd": sum(float(s["paid"]) for s in inside),
        "surplus_usd": sum(float(s["surplus"]) for s in inside),
        "need_signed_usd": sum(float(s["need"]) for s in inside),
    }


# ---------------------------------------------------------------------------- the view


def iso3_of(table: Mapping[str, Any]) -> str | None:
    """A batch's country: the table's, else its plan's, else its rows' first."""
    plan = table.get("plan") or {}
    rows = table.get("rows") or []
    return (
        table.get("iso3")
        or plan.get("iso3")
        or next((r.get("iso3") for r in rows if r.get("iso3")), None)
    )


def country(
    table: Mapping[str, Any],
    has: Mapping[str, bool],
    lens: str = LENS,
    user_threshold: float | None = None,
) -> dict[str, Any]:
    """One country's column, from its batch table."""
    rows = list(table.get("rows") or [])
    iso3 = iso3_of(table)
    th = threshold_of(iso3, user_threshold)
    return {
        "iso3": iso3,
        "name": NAMES.get(iso3 or "", iso3),
        "batch_id": table.get("batch_id"),
        "sites": len(rows),
        "done": sum(1 for r in rows if r.get("status") == "done"),
        "failed": sum(1 for r in rows if r.get("status") == "failed"),
        "deliberate_failures": sum(1 for r in rows if r.get("deliberate_failure")),
        "threshold": th,
        "lenses": {k: lens_figures(rows, k, th["value"]) for k in pf.LENSES},
        "flips": flips(rows, th["value"]),
        "coverage": coverage(iso3, has),
        "size_basis": size_basis(iso3, has),
        "curve": curve(rows, lens, iso3, table.get("batch_id")),
    }


def across(
    tables: Sequence[Mapping[str, Any]],
    has_of: Callable[[str | None], Mapping[str, bool]],
    lens: str = LENS,
    user_threshold: float | None = None,
) -> dict[str, Any]:
    """The countries side by side and the pooled curve on one lens."""
    if lens not in pf.LENSES:
        raise ValueError(f"no lens {lens!r}")
    cols = [country(t, has_of(iso3_of(t)), lens, user_threshold) for t in tables]
    # a country read twice (two of its batches) keeps both, each step under its batch
    pool = pooled([c["curve"] for c in cols])
    return {
        "version": VERSION,
        "lens": lens,
        "key": f"{KEY}@{lens}",
        "key_label": "grant per connection at the site's affordable tariff, present value (a "
        "site computed before the grant headline: the present value of the tariff shortfall on "
        "billed sales)",
        "pair": list(PAIR),
        "countries": cols,
        "pooled": {
            "label": POOLED,
            "curve": pool,
            **needs(pool),
        },
        "need_rule": NEED_RULE,
        # the census and facility-list asymmetry in words (condition 3), None where no
        # country differs
        "asymmetry": asymmetry(cols),
        "references": pf.references(),
        "scenarios_note": (
            "the flips are between the two lenses every batch carries; the rate scenarios are "
            "not in the batch yet"
        ),
    }


SCHEDULE_COLUMNS = (
    "rank",
    "iso3",
    "country",
    "batch_id",
    "n",
    "name",
    "run_id",
    "site_id",
    "repeat_of_rank",
    "connections",
    # what is granted per connection, nothing at a negative need, and the signed need per connection
    # beside it
    "grant_usd_per_connection",
    "need_signed_usd_per_connection",
    "paid_usd",
    "surplus_usd",
    "cumulative_connections",
    "cumulative_paid_usd",
    "affordable_basis",
    # the run's commit and the versions of the steps its row's figures come from
    "code_sha",
    "step_versions",
)


def schedule_csv(view: Mapping[str, Any]) -> str:
    """The programme's schedule: the pooled curve as rows, on its lens, each site's grant per
    connection what it is granted (its own need per connection, the Programme tab's default rule,
    and nothing at a negative need), its signed need per connection beside it, what it is paid and
    its surplus, its cumulative cost the paid amounts' at that site, and the rule its affordable
    tariff came from. The header carries the page's warnings first, then what the rows count
    (`observed`), each country's coverage line and household-size basis, the countries' asymmetry
    where there is one, and what the basis column holds."""
    buf = io.StringIO()
    buf.write(f"# {PIPELINE_CHECK}\n")
    buf.write(f"# Licence: {RWI_LICENCE_WHERE}\n")
    buf.write(f"# lens: {view['lens']}; key: {view['key_label']}\n")
    buf.write(f"# {view['pooled']['label']}\n")
    buf.write(f"# {observed(view['pooled'])}\n")
    buf.write(f"# {paid_words(view['pooled'])}\n")
    for c in view["countries"]:
        buf.write(f"# {c['iso3']} {c['batch_id']}: {c['coverage']['line']}\n")
        if c.get("size_basis"):
            buf.write(f"# {c['iso3']} {c['batch_id']}: {size_words(c['size_basis'])}\n")
    if view.get("asymmetry"):
        buf.write(f"# {view['asymmetry']}\n")
    buf.write(f"# {TAKE_UP_WORDS}\n")
    buf.write(f"# {VERSIONS_WORDS}\n")
    w = csv.writer(buf)
    w.writerow(SCHEDULE_COLUMNS)
    for i, s in enumerate(view["pooled"]["curve"], start=1):
        w.writerow(
            [
                i,
                s["iso3"],
                NAMES.get(s["iso3"], s["iso3"]),
                s["batch_id"] or "",
                s["n"],
                s["name"],
                s["run_id"] or "",
                s.get("site_id") or "",
                s.get("repeat_of") or "",
                s["connections"],
                round(max(float(s["subsidy"]), 0.0), 2),
                round(float(s["subsidy"]), 2),
                round(float(s["paid"]), 2),
                round(float(s["surplus"]), 2),
                s["to"],
                round(float(s["cum_paid"]), 2),
                s.get("basis") or "",
                s.get("code_sha") or "",
                s.get("step_versions") or "",
            ]
        )
    return buf.getvalue()


def paid_words(totals: Mapping[str, Any]) -> str:
    """What the schedule's paid and surplus columns hold, with the totals (NEED_RULE)."""
    n = int(totals["surplus_sites"])
    sites = "1 site sits" if n == 1 else f"{n} sites sit"
    return (
        "each site is paid its need, its grant per connection times its connections, where "
        "positive, and nothing where negative; a negative need is the site's surplus, "
        "reported and never used to fund another site. "
        f"Paid USD {float(totals['paid_usd']):,.2f}; {sites} at a negative need, "
        f"surplus USD {float(totals['surplus_usd']):,.2f}; the signed sum, for the record, "
        f"USD {float(totals['need_signed_usd']):,.2f}"
    )


def observed(totals: Mapping[str, Any]) -> str:
    """What a curve's totals count, in words: each site once, or its observations with the
    repeats and the sites without an id (the page's `observedText`, across.ts)."""
    n, rep, unk = totals["observations"], totals["repeats"], totals["unidentified"]
    if not n:
        return "no sites on this curve"
    if not rep and not unk:
        return f"{n} {'site' if n == 1 else 'sites'}, each once by its area's identity"
    tail = []
    if rep:
        tail.append(
            f"{rep} {'repeats' if rep == 1 else 'repeat'} a site already on the curve "
            "(the same area read again)"
        )
    if unk:
        tail.append(
            f"{unk} {'carries' if unk == 1 else 'carry'} no site identity, so a repeat among "
            "them can't be ruled out"
        )
    return (
        f"{n} site {'observation' if n == 1 else 'observations'}: "
        + ", and ".join(tail)
        + ". The totals count scenario observations, not unique settlements or customers"
    )


def country_batches(batches: Sequence[Mapping[str, Any]]) -> list[str]:
    """The default set: each country's newest batch the batch script drew
    (`b_<time>_<iso3>`), so a sweep or a hand-named batch is never taken for a country's."""
    newest: dict[str, tuple[str, str]] = {}
    for b in batches:
        iso3 = b.get("iso3")
        bid = str(b.get("batch_id") or "")
        if not iso3 or not bid.endswith(f"_{str(iso3).lower()}"):
            continue
        at = str(b.get("created_at") or "")
        if iso3 not in newest or at > newest[iso3][0]:
            newest[iso3] = (at, bid)
    order = list(NAMES)
    return [
        newest[k][1]
        for k in sorted(newest, key=lambda k: (order.index(k) if k in order else len(order), k))
    ]
