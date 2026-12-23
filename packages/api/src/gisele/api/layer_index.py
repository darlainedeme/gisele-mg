"""A run's vector layers, using the names and versions in its stored step indexes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from gisele.api import step_versions as sv
from gisele.core import graph

# Map layers with area, public infrastructure or network backbone geometry. The release
# view does not advertise layers with individual building, meter, load or drop positions.
RELEASE_LAYERS = {
    "block1": {"grid", "protected"},
    "block2": {"existing_lines", "roads", "sections", "water_points"},
    "block5": {"plots", "points"},
    "block5_pick": {"points"},
    "block7": {"backbone", "power_house"},
    "block7_chosen": {"backbone", "power_house"},
    "affordability": {"pruned"},
    "grid_route": {"routes"},
}


def manifest(
    run_id: str, lens: str, indexes: Mapping[str, sv.Index | None], protected: bool
) -> dict[str, Any]:
    pages = {node.id: node.page for node in graph.nodes(True)}
    prefix = f"/api/runs/{quote(run_id, safe='')}"
    layers = []
    unread = []
    for name, index in indexes.items():
        if index is None:
            unread.append(name)
            continue
        step, _ = graph.split_branch(name)
        page = pages.get(step)
        stored = quote(name, safe="@")
        allowed = RELEASE_LAYERS.get(step)
        for layer in index.get("layers") or []:
            if protected and (allowed is None or layer not in allowed):
                continue
            layers.append(
                {
                    "id": f"{name}/{layer}",
                    "name": layer,
                    "theme": page,
                    "page": graph.PAGES.get(page) if page else None,
                    "format": "GeoJSON",
                    "unit": "WGS84 degrees",
                    "url": f"{prefix}/layers/{stored}/{quote(layer, safe='')}?lens={lens}",
                    "legend": None,
                    "source": {
                        "step": name,
                        "step_version": index.get(sv.STEP),
                        "url": f"{prefix}/blocks/{stored}/index?lens={lens}",
                        "dataset_reference": None,
                    },
                }
            )
    return {"lens": lens, "layers": layers, "unread_indexes": unread}
