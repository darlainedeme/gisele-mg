"""The site store's columns, written by the one function that saves a site
(`pipeline.store_site`). Home draws each saved study at its centre."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import shapely.geometry

from gisele.api.pipeline import store_site

ROOT = Path(__file__).resolve().parents[2]


class _Registry:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def set_site_store(self, *args: Any) -> None:
        self.calls.append(args)


def test_store_site_writes_the_centre_the_divisions_and_the_hash() -> None:
    poly = shapely.geometry.box(36.60, -15.83, 36.61, -15.82)
    card = SimpleNamespace(
        site_id="s_test",
        province=SimpleNamespace(value="Zambezia"),
        district=SimpleNamespace(value=""),
        centroid={"lon": 36.605, "lat": -15.825},
    )
    aoi = SimpleNamespace(shape=lambda: poly)
    reg = _Registry()
    store_site(reg, card, aoi)
    (site_id, digest, admin, centre) = reg.calls[0]
    assert site_id == "s_test"
    assert isinstance(digest, str) and len(digest) == 64
    assert admin == ("Zambezia", None, None)  # an empty division is stored as none
    assert centre == (36.605, -15.825)


def test_a_concave_outline_puts_its_pin_on_its_surface() -> None:
    """The pin sits inside its own shape: a U-shaped outline's centroid falls in the gap, so its pin
    is a point on its surface; a convex one keeps block 0's centroid, and the card is left as it
    is."""
    u = shapely.geometry.Polygon(
        [
            (35.15, -22.885),
            (35.174, -22.885),
            (35.174, -22.861),
            (35.168, -22.861),
            (35.168, -22.879),
            (35.156, -22.879),
            (35.156, -22.861),
            (35.15, -22.861),
        ]
    )
    c = u.centroid
    assert not u.covers(c)
    card = SimpleNamespace(
        site_id="s_u",
        province=SimpleNamespace(value=None),
        district=SimpleNamespace(value=None),
        centroid={"lon": c.x, "lat": c.y},
    )
    reg = _Registry()
    store_site(reg, card, SimpleNamespace(shape=lambda: u))
    lon, lat = reg.calls[0][3]
    assert u.covers(shapely.geometry.Point(lon, lat))
    assert (lon, lat) == (u.representative_point().x, u.representative_point().y)
    assert card.centroid == {"lon": c.x, "lat": c.y}


def test_the_api_writes_the_site_store_through_the_same_function() -> None:
    src = (ROOT / "packages" / "api" / "src" / "gisele" / "api" / "app.py").read_text()
    assert "store_site(registry, card, aoi)" in src
    assert "set_site_store(" not in src  # one place writes the columns
