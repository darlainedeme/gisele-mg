"""When the grid lines near a site were mapped: the OpenStreetMap power ways at a
point and the date each was created (its first version) and last edited, from the
OSM API (keyless, light use: one map call and one history call per way).

Block 1's as-of grid distance keeps only the mapped lines whose way existed by the end of the as-of
year. A way's creation date is when it was mapped, not when the line was built, so a line mapped
late reads as absent before it was mapped; the note says so. Cached per point (0.001 degree) in the
run cache; the ledger records the retrieval.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import httpx

from gisele.core.types import Artefact, Status
from gisele.data.cache import cache_key
from gisele.data.resource import _prov
from gisele.data.sources import OSM_API_URL

USER_AGENT = "GISEle-L (Politecnico di Milano; pre-feasibility of mini-grids)"
POWER = ("line", "minor_line", "cable", "substation")


def _get(url: str) -> bytes:
    r = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=30.0)
    r.raise_for_status()
    return r.content


class OsmWayDates:
    id = "osm-way-history"
    # 2: substations too (ways and nodes), each element with its type, so a caller can
    # date a connection point by the elements of its own kind
    code_version = "osm-dates/2"
    needs_key = False

    def __init__(self) -> None:
        self.get = _get

    def at(self, ctx: Any, lon: float, lat: float, pad: float = 0.0015) -> Artefact[dict[str, Any]]:
        """The power ways and substations within about 150 m of the point, with their
        dates."""
        key = cache_key("osm-way-dates", "api-0.6", f"pt:{lat:.3f},{lon:.3f}", self.code_version)
        cache = getattr(ctx, "point_cache", None)
        if cache is not None:
            hit = cache.get(key)
            if hit is not None:
                ctx.ledger.record_artefact(hit)
                return hit  # type: ignore[no-any-return]
        bbox = f"{lon - pad:.6f},{lat - pad:.6f},{lon + pad:.6f},{lat + pad:.6f}"
        try:
            root = ET.fromstring(self.get(f"{OSM_API_URL}/map?bbox={bbox}"))
            ways: list[dict[str, Any]] = []
            for kind in ("way", "node"):
                for w in root.findall(kind):
                    tags = {t.get("k"): t.get("v") for t in w.findall("tag")}
                    power = tags.get("power")
                    if power not in POWER or (kind == "node" and power != "substation"):
                        continue
                    wid = int(w.get("id") or 0)
                    hist = ET.fromstring(self.get(f"{OSM_API_URL}/{kind}/{wid}/history"))
                    versions = hist.findall(kind)
                    ways.append(
                        {
                            "type": kind,
                            "way": wid,
                            "power": power,
                            "voltage": tags.get("voltage"),
                            "name": tags.get("name"),
                            "created": versions[0].get("timestamp") if versions else None,
                            "last_edit": w.get("timestamp"),
                            "version": int(w.get("version") or 0),
                        }
                    )
        except Exception as exc:
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"the OSM API did not answer ({type(exc).__name__})",
            )
        created = sorted(str(w["created"]) for w in ways if w.get("created"))
        payload = {
            "ways": sorted(ways, key=lambda w: (str(w["type"]), int(w["way"]))),
            "earliest": created[0] if created else None,
        }
        prov = _prov(
            self.id,
            "api-0.6",
            f"{OSM_API_URL}/map?bbox={bbox}",
            "power ways and substations at the point and their first and latest versions",
        )
        artefact = Artefact(payload=payload, provenance=(prov,))
        if cache is not None:
            cache.put(key, artefact)
        ctx.ledger.record_artefact(artefact)
        return artefact


OSM_WAY_DATES = OsmWayDates()
