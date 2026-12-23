"""The recorded example village (`packages/web/example`), read by address: what the app's server
answered for one finished study of an invented place, each answer beside its address."""

from __future__ import annotations

import functools
import gzip
import json
from pathlib import Path
from typing import Any

import shapely.geometry

ROOT = Path(__file__).resolve().parents[2] / "packages" / "web" / "example"
IDS: dict[str, str] = json.loads((ROOT / "ids.json").read_text(encoding="utf-8"))
RUN, SITE = IDS["run"], IDS["site"]


@functools.cache
def addresses() -> dict[str, Path]:
    """Each recorded address and the file that holds its answer."""
    out = {}
    for meta in ROOT.glob("*.json"):
        if meta.name == "ids.json":
            continue
        body = meta.with_suffix(".gz")
        if body.exists():
            out[str(json.loads(meta.read_text(encoding="utf-8"))["url"])] = body
    return out


def raw(address: str) -> bytes:
    """An answer's bytes. `address` is the whole one, or what follows the study's run."""
    full = address if address.startswith("/api/") else f"/api/runs/{RUN}/{address}"
    return gzip.decompress(addresses()[full].read_bytes())


def read(address: str) -> Any:
    """A JSON answer. Read again at each call, so a test may change what it gets."""
    return json.loads(raw(address))


def steps() -> dict[str, Any]:
    """Each step's stored output, by the step's name."""
    head = f"/api/runs/{RUN}/blocks/"
    names = [a.removeprefix(head) for a in addresses() if a.startswith(head)]
    return {n: read(f"blocks/{n}") for n in sorted(names) if "/" not in n and "?" not in n}


def buildings() -> list[dict[str, Any]]:
    """The village's buildings: each one's properties and its footprint's centre."""
    out = []
    for ft in read("layers/block2/buildings")["features"]:
        c = shapely.geometry.shape(ft["geometry"]).centroid
        out.append({**ft["properties"], "id": str(ft["properties"]["id"]), "lon": c.x, "lat": c.y})
    return out
