"""Choose the single Supply result a run can serve under a lens."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Literal, TypedDict

from gisele.api.engine import FileReader, costed_ready
from gisele.api.mgpy_run import VERDICT_FILES
from gisele.core.graph import branch_name, split_branch

DETAIL_FILE = VERDICT_FILES["block6"]
DONE = ("done", "cached")
SupplyState = Literal["pending", "running", "ready", "failed", "unavailable"]
# the two sizings a reader is told apart: block 6's LP, the preview, and MicroGridsPy, the detailed
# sizing, whether after the verdict or as the engine of a loop re-run on it
SupplyEngine = Literal["preview", "detailed"]
TABLES_PREVIEW = (
    "the hourly table and the download are block 6's preview sizing: the detailed sizing "
    "stores neither"
)


class SupplySelection(TypedDict):
    source: str | None
    engine: SupplyEngine
    state: SupplyState


def _read_json(read: FileReader, step: str, filename: str = "output.json") -> dict[str, Any]:
    try:
        value = json.loads(read(step, filename) or b"{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def select(
    read: FileReader,
    rows: Mapping[str, str],
    lens: str | None,
    engine: str | None,
    run_status: str,
) -> SupplySelection:
    """Use the full preview once it lands, then replace it with the detailed result.

    The worker writes files before committing the step row. Publish the detailed
    figures after both are ready for this exact lens. A diagnostic or an unavailable
    verdict keeps the preview in the same slot.
    """
    preview, full, detailed = (
        branch_name(step, lens) if lens is not None else step
        for step in ("block6_preview", "block6", "block6_mgpy")
    )
    source = next((step for step in (full, preview) if rows.get(step) in DONE), None)
    fallback: SupplySelection = {"source": source, "engine": "preview", "state": "unavailable"}

    if engine == "preview_only":
        return fallback
    if engine == "mgpy":
        # The loop can use the LP even when MicroGridsPy was requested, for example
        # when the input options require an unsupported source on that engine.
        status = rows.get(full)
        if status in DONE:
            output = _read_json(read, full)
            if output.get("status") == "computed" and str(output.get("engine")).startswith(
                "MicroGridsPy"
            ):
                return {"source": full, "engine": "detailed", "state": "ready"}
    else:
        status = rows.get(detailed)
        if status in DONE:
            mg = _read_json(read, detailed)
            verdict = mg.get("verdict")
            if mg.get("status") == "failed" or (
                isinstance(verdict, dict) and verdict.get("status") == "failed"
            ):
                return {**fallback, "state": "failed"}
            if (
                costed_ready(mg)
                and _read_json(read, detailed, DETAIL_FILE).get("status") == "computed"
            ):
                return {"source": detailed, "engine": "detailed", "state": "ready"}

    if status == "failed":
        return {**fallback, "state": "failed"}
    if run_status == "running":
        if status == "running":
            return {**fallback, "state": "running"}
        if status in ("pending", "waiting"):
            return {**fallback, "state": "pending"}
    return fallback


def served(chosen: SupplySelection, file: str, branched: bool, lens: str) -> dict[str, Any]:
    """The `supply` member of the selected figures' answer: their engine, the stored file read, the
    state, and the step whose tables (`dispatch_8760`) and download go with them. MicroGridsPy's
    step stores no hourly table and no download, so beside the detailed figures they are block 6's
    under the same lens, labelled the preview's."""
    source = str(chosen["source"])
    step = split_branch(source)[0]
    tables: dict[str, str | None]
    if step == "block6_mgpy":
        tables = {
            "step": branch_name("block6", lens) if branched else "block6",
            "engine": "preview",
            "note": TABLES_PREVIEW,
        }
    else:
        tables = {"step": source, "engine": chosen["engine"], "note": None}
    return {
        "engine": chosen["engine"],
        "source": source,
        "file": file,
        "state": chosen["state"],
        "tables": tables,
    }
