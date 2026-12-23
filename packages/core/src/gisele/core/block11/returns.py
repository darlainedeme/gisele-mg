"""Block 11's return path: one schema per form, and a validator.

Every form has a schema that maps onto an override slot. The household survey goes into
block 3's surveyed households, the business survey into block 4's business list, the
prices into block 8's quotes, the GPS points into block 7's surveyed network and block 2's
overrides, the key-informant answers into blocks 1, 9 and 10. A file comes back as CSV,
the columns named as in the forms; a KoboToolbox or ODK export's group paths
("wtp/would_connect") are read by their last segment, and ";" separated files are read too.

The validator only reads text. Storing the file is the API's (a `ugc.uploads` row), and applying it
is the run's (a new run with the values in the override slots).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

# 2: the household survey links by cell, not by building
SCHEMA_VERSION = "2"

ColType = Literal["str", "int", "float", "yesno", "choice"]


@dataclass(frozen=True)
class Column:
    name: str
    type: ColType = "str"
    required: bool = False
    choices: tuple[str, ...] = ()
    min: float | None = None
    max: float | None = None
    note: str = ""


@dataclass(frozen=True)
class Schema:
    kind: str
    title: str
    form: str
    slot: str  # the override slot it fills
    columns: tuple[Column, ...]
    applies: bool  # whether a re-run reads it yet
    note: str = ""
    aliases: Mapping[str, str] = field(default_factory=dict)
    # columns an earlier schema version had, read from a stored return as text, never offered in a
    # template or the form
    legacy: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "title": self.title,
            "form": self.form,
            "slot": self.slot,
            "applies": self.applies,
            "note": self.note,
            "schema_version": SCHEMA_VERSION,
            "columns": [
                {
                    "name": c.name,
                    "type": c.type,
                    "required": c.required,
                    "choices": list(c.choices),
                    "min": c.min,
                    "max": c.max,
                    "note": c.note,
                }
                for c in self.columns
            ],
        }


SCHEMAS: dict[str, Schema] = {
    s.kind: s
    for s in (
        Schema(
            kind="household_survey",
            title="Household survey",
            form="household",
            slot="block 3's surveyed households: each answer goes to a home in its 100 m cell, "
            "the cell's sampled homes first; a home connects when its answer said yes and "
            "stays out when it said no; the rest are modelled",
            columns=(
                Column(
                    "cell_id",
                    "str",
                    True,
                    note="the 100 m cell the home is in, as the field map names it (C3-5)",
                ),
                Column("section", "int", False, min=0),
                Column("household_size", "int", False, min=1, max=40),
                Column("head_sex", "choice", False, ("female", "male")),
                Column("would_connect", "yesno", True),
                Column("fee_arm", "int", False, min=0, max=3),
                Column("wtp_connection_usd", "float", False, min=0),
                Column("wtp_month_usd", "float", False, min=0),
                Column("blocks_signed", "int", False, min=0, max=10),
                Column("letter_of_interest", "yesno", False),
            ),
            applies=True,
            legacy=("building_id",),
        ),
        Schema(
            kind="business_survey",
            title="Business survey",
            form="business",
            slot="block 4's surveyed businesses, tagged measured",
            columns=(
                Column("name", "str", True),
                Column("type_id", "str", True, note="one of block 4's type ids"),
                Column("kw", "float", False, min=0),
                Column("kwh_day", "float", False, min=0),
                Column("hours_per_day", "float", False, min=0, max=24),
                Column("building_id", "str", False),
                Column("lon", "float", False, min=-180, max=180),
                Column("lat", "float", False, min=-90, max=90),
                Column("owner_sex", "choice", False, ("female", "male")),
                Column("would_sign", "yesno", False),
            ),
            applies=True,
            aliases={"location_longitude": "lon", "location_latitude": "lat"},
        ),
        Schema(
            kind="price_quotes",
            title="Price sheet",
            form="prices",
            slot="block 8's quotes: catalogue.<line> tagged measured",
            columns=(
                Column("line_id", "str", True, note="a cost catalogue line id"),
                Column("value", "float", True, min=0),
                Column("unit", "str", False),
                Column("currency", "str", True),
                Column("supplier", "str", False),
            ),
            applies=True,
        ),
        Schema(
            kind="gps_points",
            title="GPS points and observations",
            form="gps",
            slot="block 7's surveyed network and block 2's overrides",
            columns=(
                Column("id", "str", True, note="the point's id in the plan"),
                Column("lon", "float", True, min=-180, max=180),
                Column("lat", "float", True, min=-90, max=90),
                Column("observation", "str", False),
                Column("class", "str", False, note="for a building: the class seen"),
                Column("roof", "str", False),
            ),
            applies=False,
            note="stored and validated now",
        ),
        Schema(
            kind="key_informant",
            title="Key-informant answers",
            form="key_informant",
            slot="block 1's grid-arrival inputs, block 9's operating model, block 10's register",
            columns=(
                Column("informant", "str", True),
                Column("question", "str", True),
                Column("answer", "str", True),
            ),
            applies=False,
            note="stored and validated now",
        ),
    )
}


class Problem(BaseModel):
    row: int | None  # 1-based data row, None for the file
    column: str | None
    message: str


class Validation(BaseModel):
    kind: str
    ok: bool
    rows: int
    columns: list[str]
    problems: list[Problem] = Field(default_factory=list)
    records: list[dict[str, Any]] = Field(default_factory=list, exclude=True)
    summary: dict[str, Any] = Field(default_factory=dict)


def _header(name: str, aliases: Mapping[str, str]) -> str:
    base = name.strip().lstrip("﻿")
    low = base.lower()
    if low in aliases:
        return aliases[low]
    last = low.rsplit("/", 1)[-1]
    # a Kobo geopoint export: "_location_longitude"
    last = last.lstrip("_")
    return aliases.get(last, last)


def _cast(col: Column, raw: str) -> tuple[Any, str | None]:
    s = raw.strip()
    if s == "":
        return None, None
    try:
        if col.type == "int":
            f = float(s)
            if f != int(f):
                return None, f"{s!r} is not a whole number"
            v: Any = int(f)
        elif col.type == "float":
            v = float(s.replace(",", ".")) if s.count(",") == 1 and "." not in s else float(s)
        elif col.type == "yesno":
            low = s.lower()
            table = {
                "yes": True,
                "y": True,
                "1": True,
                "true": True,
                "sim": True,
                "no": False,
                "n": False,
                "0": False,
                "false": False,
                "não": False,
                "nao": False,
            }
            if low not in table:
                return None, f"{s!r} is not yes or no"
            v = table[low]
        elif col.type == "choice":
            if s.lower() not in col.choices:
                return None, f"{s!r} is not one of {', '.join(col.choices)}"
            v = s.lower()
        else:
            v = s
    except ValueError:
        return None, f"{s!r} is not a number"
    if isinstance(v, int | float) and not isinstance(v, bool):
        if col.min is not None and v < col.min:
            return None, f"{v} is below {col.min:g}"
        if col.max is not None and v > col.max:
            return None, f"{v} is above {col.max:g}"
    return v, None


def validate(kind: str, text: str, known: Mapping[str, Sequence[str]] | None = None) -> Validation:
    """Check an uploaded CSV against its schema. `known` holds the ids a column must come
    from (building ids, cost lines, block 4 types), when the caller has them."""
    schema = SCHEMAS.get(kind)
    if schema is None:
        return Validation(
            kind=kind,
            ok=False,
            rows=0,
            columns=[],
            problems=[Problem(row=None, column=None, message=f"unknown kind {kind!r}")],
        )
    sample = text[:4096]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    try:
        head = next(reader)
    except StopIteration:
        return Validation(
            kind=kind,
            ok=False,
            rows=0,
            columns=[],
            problems=[Problem(row=None, column=None, message="the file is empty")],
        )
    names = [_header(h, schema.aliases) for h in head]
    cols = {c.name: c for c in schema.columns}
    problems: list[Problem] = []
    for c in schema.columns:
        if c.required and c.name not in names:
            problems.append(
                Problem(row=None, column=c.name, message="a required column is missing")
            )
    records: list[dict[str, Any]] = []
    known = known or {}
    blank = 0
    vcol = names.index("value") if kind == "price_quotes" and "value" in names else None
    for i, raw in enumerate(reader, 1):
        if not any(x.strip() for x in raw):
            continue
        # the price sheet comes with every line listed: a line left blank is not a quote
        if vcol is not None and (vcol >= len(raw) or not raw[vcol].strip()):
            blank += 1
            continue
        rec: dict[str, Any] = {}
        for name, cell in zip(names, raw, strict=False):
            col = cols.get(name)
            if col is None:
                if name in schema.legacy and cell.strip():
                    rec[name] = cell.strip()
                continue
            v, err = _cast(col, cell)
            if err:
                problems.append(Problem(row=i, column=name, message=err))
                continue
            if v is not None and name in known and str(v) not in set(known[name]):
                problems.append(Problem(row=i, column=name, message=f"{v!r} is not in the run"))
                continue
            rec[name] = v
        for c in schema.columns:
            flagged = any(p.row == i and p.column == c.name for p in problems)
            if c.required and rec.get(c.name) is None and c.name in names and not flagged:
                problems.append(Problem(row=i, column=c.name, message="required, empty"))
        records.append(rec)
    if not records and not problems:
        problems.append(Problem(row=None, column=None, message="the file has no data rows"))
    summary: dict[str, Any] = {"rows": len(records)}
    if blank:
        summary["blank_lines"] = blank
    if kind == "household_survey":
        yes = sum(1 for r in records if r.get("would_connect") is True)
        summary.update(
            {
                "would_connect": yes,
                "would_not": sum(1 for r in records if r.get("would_connect") is False),
            }
        )
    return Validation(
        kind=kind,
        ok=not problems,
        rows=len(records),
        columns=names,
        problems=problems[:200],
        records=records,
        summary=summary,
    )


def household_answers(
    records: Sequence[Mapping[str, Any]], cells: Mapping[str, Sequence[str]] | None = None
) -> tuple[dict[str, bool], int]:
    """building id -> would connect: a cell's answers go to its homes in the order `cells` gives
    them (`block11.cells`, the sampled homes first), one home an answer. Returns the answers and how
    many were left out because their cell had no home left."""
    out: dict[str, bool] = {}
    used: dict[str, int] = {}
    left_out = 0
    for r in records:
        if r.get("would_connect") is None:
            continue
        cid = r.get("cell_id")
        if cid:
            homes = list((cells or {}).get(str(cid)) or [])
            k = used.get(str(cid), 0)
            if k >= len(homes):
                left_out += 1
                continue
            out[homes[k]] = bool(r["would_connect"])
            used[str(cid)] = k + 1
        elif r.get("building_id"):
            out[str(r["building_id"])] = bool(r["would_connect"])
    return out, left_out


def template(kind: str) -> str:
    """An empty CSV with the schema's columns, the file a team fills."""
    schema = SCHEMAS[kind]
    return ",".join(c.name for c in schema.columns) + "\n"
