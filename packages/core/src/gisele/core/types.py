"""Types shared by the data layer and the blocks.

The data layer produces `Artefact`s. Blocks consume them and return typed
outputs whose numbers are `Value`s, each with a provenance tag. Everything here
is plain data, with no I/O.

A value that the design lists but this milestone does not compute carries status `not_yet_computed`,
and a value that could not be computed for this run (data missing for the area) carries
`unavailable`, both with a note. Nothing is silently missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict
from shapely.geometry.base import BaseGeometry


class Tag(StrEnum):
    MEASURED = "measured"
    PROXY = "proxy"
    DEFAULT = "default"
    USER = "user"  # a what-if the user entered; a quote is measured
    # another country's or programme's figure, shown for comparison only and never applied to a site
    # (the DARES lines on the portfolio table)
    REFERENCE = "reference"


class Status(StrEnum):
    COMPUTED = "computed"
    NOT_YET_COMPUTED = "not_yet_computed"
    UNAVAILABLE = "unavailable"


class Mode(StrEnum):
    API = "api"
    CLOUD = "cloud"
    MIRROR = "mirror"
    PRECOMPUTE = "precompute"
    USER = "user"


class Provenance(BaseModel):
    """Where an artefact came from. One per dataset version an adapter read."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    version: str
    mode: Mode
    tag: Tag
    licence: str
    attribution: str
    uri: str | None = None
    retrieved_at: str | None = None
    checksum: str | None = None
    note: str | None = None

    def key(self) -> tuple[str, str]:
        return (self.dataset_id, self.version)


class Band(BaseModel):
    model_config = ConfigDict(frozen=True)

    p10: float
    p50: float
    p90: float


class Value(BaseModel):
    """A number (or label) with its tag, sources and, for Monte Carlo outputs, its band."""

    model_config = ConfigDict(frozen=True)

    value: float | int | str | bool | None = None
    unit: str | None = None
    tag: Tag | None = None
    status: Status = Status.COMPUTED
    sources: tuple[str, ...] = ()
    band: Band | None = None
    note: str | None = None

    @classmethod
    def not_yet(cls, note: str, unit: str | None = None) -> Value:
        return cls(status=Status.NOT_YET_COMPUTED, note=note, unit=unit)

    @classmethod
    def unavailable(cls, note: str, unit: str | None = None) -> Value:
        return cls(status=Status.UNAVAILABLE, note=note, unit=unit)


class AOI(BaseModel):
    """The study area as block 0 fixes it.

    `geometry` is a GeoJSON Polygon or MultiPolygon in EPSG:4326 with
    coordinates rounded to 1e-5 degrees, `hash` is sha256 of its normalised
    WKB and the buffer. `crs` is the working projected CRS (local UTM).
    """

    model_config = ConfigDict(frozen=True)

    geometry: dict[str, Any]
    buffer_m: float
    crs: str
    iso3: str | None
    admin: dict[str, str] = {}
    hash: str

    def shape(self) -> BaseGeometry:
        return shapely.geometry.shape(self.geometry)

    def bounds(self, pad_deg: float = 0.0) -> tuple[float, float, float, float]:
        xmin, ymin, xmax, ymax = self.shape().bounds
        return (xmin - pad_deg, ymin - pad_deg, xmax + pad_deg, ymax + pad_deg)


@dataclass
class FeatureSet:
    """Columnar features: a shapely geometry array and equally long columns.

    Geometries are in EPSG:4326 unless `crs` says otherwise. This is the payload
    of vector artefacts, so blocks work on numpy and shapely arrays only.
    """

    geometry: np.ndarray
    columns: dict[str, np.ndarray] = field(default_factory=dict)
    crs: str = "EPSG:4326"

    def __post_init__(self) -> None:
        n = len(self.geometry)
        for name, col in self.columns.items():
            if len(col) != n:
                raise ValueError(f"column {name} has {len(col)} rows, geometry has {n}")

    def __len__(self) -> int:
        return len(self.geometry)

    def take(self, index: np.ndarray) -> FeatureSet:
        return FeatureSet(
            geometry=self.geometry[index],
            columns={k: v[index] for k, v in self.columns.items()},
            crs=self.crs,
        )

    def column(self, name: str, default: Any = None) -> np.ndarray:
        if name in self.columns:
            return self.columns[name]
        return np.full(len(self), default, dtype=object)

    @classmethod
    def empty(cls, columns: tuple[str, ...] = ()) -> FeatureSet:
        return cls(
            geometry=np.empty(0, dtype=object),
            columns={c: np.empty(0, dtype=object) for c in columns},
        )


@dataclass
class RasterWindow:
    """A window of a raster: values, the affine transform and the CRS."""

    data: np.ndarray
    transform: tuple[float, float, float, float, float, float]
    crs: str
    nodata: float | None = None

    def pixel_of(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Row and column of points, for a north-up transform (a, b, c, d, e, f)."""
        a, _b, c, _d, e, f = self.transform
        col = np.floor((np.asarray(x) - c) / a).astype(np.int64)
        row = np.floor((np.asarray(y) - f) / e).astype(np.int64)
        return row, col

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Nearest-pixel values at points, NaN outside the window or on nodata."""
        row, col = self.pixel_of(x, y)
        h, w = self.data.shape[-2:]
        ok = (row >= 0) & (row < h) & (col >= 0) & (col < w)
        out = np.full(len(row), np.nan, dtype=np.float64)
        vals = self.data[row[ok], col[ok]].astype(np.float64)
        if self.nodata is not None and not np.isnan(self.nodata):
            vals[vals == self.nodata] = np.nan
        out[ok] = vals
        return out


@dataclass
class Artefact[T]:
    """What an adapter returns and a block receives."""

    payload: T
    provenance: tuple[Provenance, ...]
    status: Status = Status.COMPUTED
    note: str | None = None

    @property
    def available(self) -> bool:
        return self.status == Status.COMPUTED

    @property
    def sources(self) -> tuple[str, ...]:
        return tuple(f"{p.dataset_id}@{p.version}" for p in self.provenance)

    @property
    def tag(self) -> Tag:
        tags = {p.tag for p in self.provenance}
        if Tag.MEASURED in tags and len(tags) == 1:
            return Tag.MEASURED
        return Tag.PROXY if Tag.PROXY in tags or Tag.MEASURED in tags else Tag.DEFAULT
