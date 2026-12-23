"""Map layers as GeoJSON FeatureCollections, encoded once, fast.

On a town of 6,800 buildings that took 0.38 s to build and 0.39 s to encode. Here the geometries go
through GEOS in one vectorised call and the properties are encoded column by column:

- coordinates are rounded to 7 decimal places of a degree (about 1 cm, the
  same precision as nine significant digits for a longitude of 10 to 99) with
  numpy, whose rounding is exact IEEE arithmetic and so identical on every CPU,
  and written by GEOS's GeoJSON writer (shortest round-trip form);
- properties keep the canonical rules of `gisele.core.canonical`: floats to nine
  significant digits, NaN and infinities as null, keys sorted.

The result is a `Layer`, the canonical bytes plus a lazily parsed view, so the
orchestrator stores the bytes as they are and a test can still read
`layer["features"]`.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import shapely

from gisele.core.canonical import SIGNIFICANT_DIGITS

COORD_DECIMALS = 7
# the characters json.dumps(..., ensure_ascii=False) escapes in a string
_NEEDS_ESCAPE = re.compile(r'[\x00-\x1f"\\]')


class Layer:
    """A GeoJSON FeatureCollection already in its canonical bytes."""

    __slots__ = ("_dict", "data")

    def __init__(self, data: bytes) -> None:
        self.data = data
        self._dict: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        if self._dict is None:
            self._dict = json.loads(self.data)
        return self._dict

    def __getitem__(self, key: str) -> Any:
        return self.as_dict()[key]

    def __len__(self) -> int:
        return len(self.as_dict()["features"])

    def __repr__(self) -> str:
        return f"Layer({len(self.data)} bytes)"


def _round_xy(xy: np.ndarray) -> np.ndarray:
    out: np.ndarray = np.round(xy, COORD_DECIMALS)
    return out + 0.0  # no negative zeros


def geometry_json(geoms: Sequence[Any] | np.ndarray) -> list[str]:
    """Each geometry as GeoJSON text with rounded coordinates ("null" for None)."""
    arr = np.asarray(geoms, dtype=object)
    if arr.size == 0:
        return []
    present = np.array([g is not None for g in arr], dtype=bool)
    out = ["null"] * len(arr)
    if present.any():
        rounded = shapely.transform(arr[present], _round_xy)
        texts = shapely.to_geojson(rounded)
        for i, t in zip(np.flatnonzero(present), texts, strict=True):
            out[i] = "null" if t is None else str(t)
    return out


def _float_text(x: float) -> str:
    if x != x or x in (math.inf, -math.inf):
        return "null"
    if x == 0:
        return "0.0"
    return repr(float(f"{x:.{SIGNIFICANT_DIGITS}g}"))


def _str_text(v: str) -> str:
    if _NEEDS_ESCAPE.search(v) is None:
        return f'"{v}"'
    return json.dumps(v, ensure_ascii=False)


def _value_text(v: Any) -> str:
    """One property value as canonical JSON text."""
    if v is None:
        return "null"
    t = type(v)
    if t is str:
        return _str_text(v)
    if t is bool or isinstance(v, np.bool_):
        return "true" if v else "false"
    if t is int or isinstance(v, np.integer):
        return str(int(v))
    if t is float or isinstance(v, np.floating):
        return _float_text(float(v))
    from gisele.core.canonical import normalise

    return json.dumps(
        normalise(v), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _column_text(values: Sequence[Any] | np.ndarray) -> list[str]:
    if isinstance(values, np.ndarray):
        kind = values.dtype.kind
        if kind == "f":
            return [_float_text(x) for x in values.tolist()]
        if kind in "iu":
            return [str(x) for x in values.tolist()]
        if kind == "b":
            return ["true" if x else "false" for x in values.tolist()]
        values = values.tolist()
    return [_value_text(v) for v in values]


def feature_collection(
    geoms: Sequence[Any] | np.ndarray, properties: Mapping[str, Sequence[Any] | np.ndarray]
) -> Layer:
    """A FeatureCollection from a geometry array and equally long property columns."""
    n = len(geoms)
    for name, col in properties.items():
        if len(col) != n:
            raise ValueError(f"property {name} has {len(col)} values for {n} geometries")
    keys = sorted(properties)
    columns = []
    for k in keys:
        prefix = _str_text(k) + ":"
        columns.append([prefix + t for t in _column_text(properties[k])])
    props = ["{" + ",".join(row) + "}" for row in zip(*columns, strict=True)] if keys else []
    if not keys:
        props = ["{}"] * n
    geom_text = geometry_json(geoms)
    features = ",".join(
        f'{{"geometry":{g},"properties":{p},"type":"Feature"}}'
        for g, p in zip(geom_text, props, strict=True)
    )
    body = f'{{"features":[{features}],"type":"FeatureCollection"}}'
    return Layer(body.encode("utf-8"))


EMPTY = feature_collection([], {})


def layer_bytes(layer: Layer | Mapping[str, Any]) -> bytes:
    """Canonical bytes of a layer, whether pre-encoded or a plain GeoJSON dict."""
    if isinstance(layer, Layer):
        return layer.data
    from gisele.core.canonical import canonical_json

    return canonical_json(layer)


__all__ = ["EMPTY", "Layer", "feature_collection", "geometry_json", "layer_bytes"]
