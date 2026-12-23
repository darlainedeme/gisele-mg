"""The per-run provenance ledger: every dataset version a run read.

It fills the run manifest, the `run_datasets` rows of the registry, the data panel of the UI and,
later, the report's annex.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from typing import Any

from gisele.core.types import Artefact, Provenance


class Ledger:
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], Provenance] = {}
        self._lock = threading.Lock()

    def record(self, provenance: Provenance | Iterable[Provenance]) -> None:
        items = [provenance] if isinstance(provenance, Provenance) else list(provenance)
        with self._lock:
            for p in items:
                self._rows.setdefault(p.key(), p)

    def record_artefact(self, artefact: Artefact[Any]) -> Artefact[Any]:
        self.record(artefact.provenance)
        return artefact

    def rows(self) -> list[Provenance]:
        with self._lock:
            return [self._rows[k] for k in sorted(self._rows)]

    def to_json(self) -> list[dict[str, Any]]:
        return [p.model_dump(mode="json") for p in self.rows()]

    def used(self) -> set[tuple[str, str]]:
        with self._lock:
            return set(self._rows)
