"""Parameters with their tag and basis.

Every default a block uses is a `Param`: a value, a unit, a tag (default for
assumption-table values, proxy for values derived from a public dataset) and a
short basis a reader can check. Blocks report the parameters they used, so the
UI and the report can show where each number came from.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict

from gisele.core.types import Tag, Value


class Param(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: Any
    unit: str | None = None
    tag: Tag = Tag.DEFAULT
    basis: str
    sources: tuple[str, ...] = ()  # the published sources a sourced default comes from
    # a choice among named values, (value, label) pairs; empty for a free value
    choices: tuple[tuple[str, str], ...] = ()

    def as_value(self) -> Value:
        v = self.value
        if isinstance(v, list | tuple | dict):
            v = str(v)
        return Value(value=v, unit=self.unit, tag=self.tag, sources=self.sources, note=self.basis)


def param(
    value: Any,
    unit: str | None,
    basis: str,
    tag: Tag = Tag.DEFAULT,
    sources: tuple[str, ...] = (),
    choices: tuple[tuple[str, str], ...] = (),
) -> Param:
    return Param(value=value, unit=unit, tag=tag, basis=basis, sources=sources, choices=choices)


def resolve(
    params: Mapping[str, Param], overrides: Mapping[str, Any] | None, prefix: str
) -> dict[str, Param]:
    """The block's parameters with the user's edits applied.

    `overrides` holds `"<prefix>.<name>": value` for any parameter a user changed. A bare value is a
    what-if and is tagged user (U). A dict `{"value": v, "measured": true, "note": "..."}` is a
    quote or survey figure the user vouches for, tagged measured (M). Either way the basis keeps the
    default beside the edit. Unknown names are ignored rather than trusted.
    """
    out = dict(params)
    if not overrides:
        return out
    for key, raw in overrides.items():
        block, _, name = key.partition(".")
        if block != prefix or name not in out:
            continue
        old = out[name]
        value, measured, note = raw, False, None
        if isinstance(raw, Mapping) and "value" in raw:
            value = raw["value"]
            measured = bool(raw.get("measured", False))
            note = raw.get("note")
        what = "a quote or survey figure" if measured else "a what-if"
        basis = f"entered by the user as {what}" + (f" ({note})" if note else "")
        out[name] = Param(
            value=value,
            unit=old.unit,
            tag=Tag.MEASURED if measured else Tag.USER,
            basis=f"{basis}; default {old.value!r}: {old.basis}",
            choices=old.choices,
        )
    return out


def with_defaults(
    params: Mapping[str, Param], defaults: Mapping[str, tuple[Any, str]] | None
) -> dict[str, Param]:
    """The parameters with defaults the run hands the block: each keeps its unit and its default
    tag, with the basis the run gives, and a user's edit still overrides it (`resolve`)."""
    out = dict(params)
    for name, (value, basis) in (defaults or {}).items():
        if name in out:
            old = out[name]
            out[name] = Param(
                value=value,
                unit=old.unit,
                tag=old.tag,
                basis=basis,
                sources=old.sources,
                choices=old.choices,
            )
    return out


def values(params: Mapping[str, Param]) -> dict[str, Any]:
    return {k: p.value for k, p in params.items()}
