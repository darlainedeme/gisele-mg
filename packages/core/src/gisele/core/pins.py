"""Facilities the user pins on the site.

A pin states that something exists on the site, with the source the user has for
it, and carries the U tag. It is a public building for block 3 (school, health,
admin, religious: block 3's facility placeholders apply) or a productive load for
block 4 (one of the productive-use types: the type's rated power and daily energy
apply unless the pin gives its own: kwh_day, or kw times hours_per_day). A pin is
taken as given: block 4's price response does not apply to it.
Machinery (a mill, a welder, a carpentry shop) enters the demand only where the
twin finds it or a pin says so.

A pin with a point is a load the network can route to. A pin without one counts in
the demand and the supply; block 7 lists it as not placed. A point read off a map
carries its precision (precision_m, the radius the facility may lie within), which
the outputs repeat. The default run pins nothing.
"""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, Field

PUBLIC_KINDS = ("school", "health", "admin", "religious")


class Pin(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str = Field(min_length=1)  # a public subtype or a productive type id
    source: str = Field(min_length=1)  # where the user has it from
    name: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    size_class: str = "small"  # public buildings: block 3's size multiplier and shape
    kw: float | None = Field(default=None, gt=0)  # productive: rated kW, the type's by default
    hours_per_day: float | None = Field(default=None, gt=0, le=24)  # productive: with kw
    kwh_day: float | None = Field(default=None, ge=0)  # the block's placeholder by default
    building_id: str | None = None
    lon: float | None = None
    lat: float | None = None
    precision_m: float | None = Field(default=None, gt=0)  # a point read off a map: +- metres

    @property
    def public(self) -> bool:
        return self.kind in PUBLIC_KINDS

    @property
    def placed(self) -> bool:
        return self.lon is not None and self.lat is not None


def public_pins(pins: Iterable[Pin]) -> tuple[Pin, ...]:
    return tuple(p for p in pins if p.public)


def productive_pins(pins: Iterable[Pin]) -> tuple[Pin, ...]:
    return tuple(p for p in pins if not p.public)


def units(pins: Iterable[Pin]) -> list[tuple[str, Pin]]:
    """Each pinned facility with its id, the same in blocks 3, 4 and 7: the kind, the
    pin's place among the pins of its group (public or productive) and the facility's
    number within the pin's count."""
    pins = tuple(pins)
    out: list[tuple[str, Pin]] = []
    for group in (public_pins(pins), productive_pins(pins)):
        for k, pin in enumerate(group):
            out.extend((f"pin:{pin.kind}:{k}:{j}", pin) for j in range(pin.count))
    return out
