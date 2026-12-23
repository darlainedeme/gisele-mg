"""A1's grid sentence: the DRE panel and the risk register name the line layer each grid distance
measures to. Words only: no number moves."""

from __future__ import annotations

from typing import Any

from gisele.api import grid_layers as gl

GRID = ["grid-lines@v1-2026-09-23.0"]


def _ind(note: str, gridfinder_km: float | None = 6.465) -> dict[str, Any]:
    ind: dict[str, Any] = {
        "grid.mapped.edge_km": {"value": 132.617, "note": note, "sources": GRID},
    }
    if gridfinder_km is not None:
        ind["grid.mv_model.edge_km"] = {"value": gridfinder_km, "sources": GRID}
    return ind


EASTFIELD = (
    "the grid connection point: the nearest MV line (up to 33 kV) or substation mapped in "
    "OpenStreetMap (mapped lines by default, gridfinder's prediction a sensitivity, an HV line "
    "alone no connection point; 66 kV is sub-transmission); OSM-mapped 110 kV substation "
    "'Eastfield' (osm:00000000-0000-0000-0000-000000000000) at 1.00000, 2.00000"
)


def test_the_connection_point_is_named_from_block_1s_note() -> None:
    assert gl.connection_point(_ind(EASTFIELD)) == "the 110 kV substation Eastfield"
    line = "x; OSM-mapped MV 33 kV line 'Feeder 4' (osm:1), nearest point 1.00000, 2.00000"
    assert gl.connection_point(_ind(line)) == "the 33 kV line Feeder 4"
    unnamed = "x; OSM-mapped MV line (osm:2), nearest point 1.00000, 2.00000"
    assert gl.connection_point(_ind(unnamed)) == "the MV line"
    assert gl.connection_point(_ind("no connection point")) is None
    layer = gl.mapped_layer(_ind(EASTFIELD))
    assert layer == "OpenStreetMap's power layer (grid-lines v1-2026-09-23.0)"


def test_the_dre_line_names_both_layers() -> None:
    """The page names the layer and point the run measures to."""
    words = gl.dre_why(_ind(EASTFIELD))
    assert "OpenStreetMap's power layer (grid-lines v1-2026-09-23.0), the 110 kV substation " \
        "Eastfield, the figure the grid comparison prices" in words  # fmt: skip
    assert words.endswith("which holds lines OpenStreetMap lacks")
    assert "\N{EM DASH}" not in words
