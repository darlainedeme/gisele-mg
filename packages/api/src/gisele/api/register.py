"""The placeholder register: every parameter a run can read, with its key, value, unit, tag, basis,
where it is used and its country, as one CSV and a page under Methods. It is the checklist for the
later all-country data session.

It is read, never edited by hand. The rows are the Assumptions drawer's own (`assumptions.
table`) for a run with no edits, once per country of the country table, so a module that
declares a parameter adds its row. A row whose value, tag, source and basis are the same
in every country is listed once, for "all".

Each row carries a status, read from what the tables already say:
- `placeholder`: its basis, source or the catalogue's own status says it is one;
- `missing`: the country table has no value for that country (the run uses a fallback);
- `sourced`: it names a published source, or it is a row of a sourced table;
- `to check`: a default with no source named and not marked a placeholder, which the data
  session should look at too.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping
from typing import Any

# the columns of the CSV, in order
COLUMNS = (
    "key",
    "country",
    "value",
    "unit",
    "tag",
    "status",
    "basis",
    "source",
    "page",
    "used_in",
)
STATUSES = ("placeholder", "missing", "to check", "sourced")
# the run's own settings and the offer's fields are choices of the run, not parameters of
# a method, so the register leaves them out
LEFT_OUT = ("run", "supply")


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(v)
    return str(v)


def status_of(row: Mapping[str, Any]) -> str:
    """A row's status, from what its basis and source say (module docstring). A catalogue
    row's basis ends in "(sourced)" or "(placeholder)" for the mode in use, so the row's
    own words decide, not the catalogue file's status column."""
    key = str(row["key"])
    words = " ".join(_text(row.get(f)) for f in ("note", "source", "reason")).lower()
    if "placeholder" in words:
        return "placeholder"
    if key.startswith("country.") and _text(row.get("value")) in ("", "nan", "None"):
        return "missing"
    source = _text(row.get("source")).strip()
    if row.get("tag") in ("measured", "proxy", "reference"):
        return "sourced"
    if source and source.lower() not in ("default", "the user"):
        return "sourced"
    return "to check"


def _used_in(row: Mapping[str, Any]) -> str:
    feeds = row.get("feeds") or []
    return " ".join(str(f) for f in feeds)


def country_rows(
    iso3s: Iterable[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """The drawer's rows for a run with no edits, in each country of the country table."""
    from gisele.api import assumptions as asm
    from gisele.api.runner import RunParams, default_offer_for
    from gisele.data import adapters

    text = adapters.COST_CATALOGUE.package_text()
    out: dict[str, list[dict[str, Any]]] = {}
    for iso3 in iso3s or sorted(adapters._country_rows()):
        row, prov = adapters.COUNTRY_TABLE.row(None, iso3)
        out[iso3] = asm.table(
            RunParams(), text, row, f"{prov.dataset_id}@{prov.version}", default_offer_for(row)
        )
    return out


def screening_rows() -> list[dict[str, Any]]:
    """The same in every country."""
    from gisele.core import screen as cs

    return [
        {
            "key": f"find_sites.{name}",
            "value": p.value,
            "unit": p.unit,
            "tag": p.tag.value,
            "note": p.basis,
            "source": "; ".join(p.sources) or "default",
            "page": "portfolio",
            "feeds": ["find-sites"],
        }
        for name, p in cs.PARAMS.items()
    ]


# a v2 table row whose quality is ASSUMPTION enters the run tagged default, any other quality
# proxy (`gisele.core.block4.v2.engine`, the activity's own values)
V2_ASSUMPTION = "ASSUMPTION"
V2_PLACEHOLDER = "placeholder: its values are assumptions"


def _v2_tag(quality: str) -> str:
    return "default" if quality.strip() == V2_ASSUMPTION else "proxy"


def _v2_rule(c: Any) -> str:
    """A criterion's scoring rule in a line: its function on its feature at the central
    values, the low and high where they differ, the gate, the weight, and the score and
    gate an unknown feature takes."""

    def span(t: tuple[str, str, str]) -> str:
        lo, mid, hi = (x.strip() for x in t)
        return mid if lo in ("", mid) and hi in ("", mid) else f"{mid} ({lo} to {hi})"

    if c.function == "decay":
        rule = f"decay on {c.feature}, half at {span(c.a)}"
    elif c.function in ("class", "flag"):
        rule = f"{c.function} on {c.feature}: " + (c.classes or "scores 1 when known")
    else:
        rule = f"{c.function} on {c.feature} from {span(c.a)} to {span(c.b)}"
    if c.gate:
        rule += f"; gate {c.gate} {span(c.g)}"
    rule += f"; weight {c.weight:g}; unknown scores {c.unknown_score:g}"
    if c.gate:
        rule += " and " + ("passes" if c.unknown_gate == "pass" else "fails") + " the gate"
    return rule


def productive_v2_rows() -> list[dict[str, Any]]:
    """Productive use v2's suitability weights and criteria: how much each part of the score counts
    for each group of activities, and each activity's criteria with their sources and quality tags,
    from the package copies of the tables. The same in every country."""
    from gisele.api import productive_v2 as pv
    from gisele.core import graph
    from gisele.data import adapters

    feeds = graph.readers("run.productive_v2")
    cat, crit, _ = pv.tables(None)
    out: list[dict[str, Any]] = []
    text, _ = pv._table_text(None, adapters.PRODUCTIVE_V2_WEIGHTS)
    for r in csv.DictReader(io.StringIO(text)):
        quality = str(r.get("quality") or "")
        for part in ("resource", "market", "demand"):
            out.append(
                {
                    "key": f"productive_v2.weights.{r['group']}.{r['set']}.{part}",
                    "value": float(r[f"w_{part}"]),
                    "unit": "share of the score",
                    "tag": _v2_tag(quality),
                    "note": f"the {part} part's weight in the suitability score of a "
                    f"{r['group']} activity, in the {r['set']} set (the three parts add up "
                    f"to 1); quality {quality}",
                    "source": r.get("source") or "default",
                    "reason": V2_PLACEHOLDER if quality.strip() == V2_ASSUMPTION else "",
                    "page": "productive",
                    "feeds": feeds,
                }
            )
    for c in crit.criteria:
        act = cat.activities.get(c.activity_id)
        name = (
            act.name
            if act is not None
            else f"the {c.activity_id.removeprefix('archetype.')} archetype"
            if c.activity_id.startswith("archetype.")
            else c.activity_id
        )
        out.append(
            {
                "key": f"productive_v2.criteria.{c.activity_id}.{c.criterion_id}",
                "value": _v2_rule(c),
                "unit": "score rule",
                "tag": _v2_tag(c.quality),
                "note": f"a {c.component} criterion of {name}; quality {c.quality}",
                "source": c.source or "default",
                "reason": V2_PLACEHOLDER if c.quality.strip() == V2_ASSUMPTION else "",
                "page": "productive",
                "feeds": feeds,
            }
        )
    return out


def rows(iso3s: Iterable[str] | None = None) -> list[dict[str, str]]:
    """The register: one row per parameter, or one per country where the countries differ,
    sorted by key then country ("all" first)."""
    by_country = country_rows(iso3s)
    extra = [*screening_rows(), *productive_v2_rows()]
    seen: dict[str, dict[str, dict[str, Any]]] = {}
    order: list[str] = []
    for iso3, table in by_country.items():
        for r in [*table, *extra]:
            key = str(r["key"])
            if key.partition(".")[0] in LEFT_OUT:
                continue
            if key not in seen:
                seen[key] = {}
                order.append(key)
            seen[key][iso3] = r
    out: list[dict[str, str]] = []
    for key in sorted(order):
        per = seen[key]

        def cells(r: Mapping[str, Any], country: str, key: str = key) -> dict[str, str]:
            return {
                "key": key,
                "country": country,
                "value": _text(r.get("value")),
                "unit": _text(r.get("unit")),
                "tag": _text(r.get("tag")),
                "status": status_of(r),
                "basis": _text(r.get("note")),
                "source": _text(r.get("source")),
                "page": _text(r.get("page")),
                "used_in": _used_in(r),
            }

        filled = {c: cells(r, c) for c, r in per.items()}
        same = {tuple(v for k, v in d.items() if k != "country") for d in filled.values()}
        if len(same) == 1 and len(per) == len(by_country):
            out.append({**next(iter(filled.values())), "country": "all"})
        else:
            out.extend(filled[c] for c in sorted(filled))
    return out


def to_csv(table: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(COLUMNS), lineterminator="\n")
    w.writeheader()
    w.writerows(table)
    return buf.getvalue()


def counts(table: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """Rows by the key's prefix and status."""
    out: dict[str, dict[str, int]] = {}
    for r in table:
        prefix = r["key"].partition(".")[0]
        by = out.setdefault(prefix, dict.fromkeys(STATUSES, 0))
        by[r["status"]] += 1
    return dict(sorted(out.items()))
