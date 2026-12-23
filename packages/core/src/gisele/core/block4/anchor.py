"""The anchor customer and pinned loads a user places."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Anchor(BaseModel):
    """A pinned large load: a name, rated kW, operating hours and a contract flag.

    With a building id it sits on that building; without one it is a point
    (block 4 test 8). Anchors enter block 5 (siting factor), block 7 (a load
    point, three-phase above the threshold) and block 9 (a separate revenue line).
    """

    model_config = ConfigDict(frozen=True)

    name: str
    kw: float = Field(gt=0)
    hours_per_day: float = Field(default=8.0, gt=0, le=24)
    start_hour: int = Field(default=8, ge=0, le=23)
    contract: bool = True
    building_id: str | None = None
    lon: float | None = None
    lat: float | None = None
    type_id: str = "anchor"
