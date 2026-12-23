"""The RAMP archetype library for block 3's hourly shapes.

Reads the pinned release's per-group Parquet files from the public bucket (the mirror in
`mirror/ramp.py`): the five household tiers of one cooling regime and latitude zone, and the
facility and school series. Two reads of about 230 KB each, held in memory for the process. When the
catalogue has no entry for the pinned release, or no bucket is configured, the artefact is
unavailable and block 3 falls back to its placeholder shapes and says so. When the entry is there
and the files cannot be read, the run fails, naming the library.
"""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.core.block3 import profiles as prof
from gisele.core.types import Artefact, Mode, Provenance, Status, Tag
from gisele.data import layout
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import now_iso
from gisele.data.mirror import ramp
from gisele.data.reads import read_or_fail
from gisele.data.resource import utc_offset


class RampAdapter:
    id = ramp.DATASET
    version = ramp.VERSION
    code_version = "ramp/1"
    needs_key = False

    def _read(self, ctx: DataContext, filename: str) -> dict[str, np.ndarray]:
        store = ctx.public
        assert store is not None
        key = layout.table(self.id, self.version, filename)

        def build() -> dict[str, np.ndarray]:
            table = pq.read_table(pa.BufferReader(store.get_bytes(key)))
            return {c: table[c].to_numpy().astype(np.float64) for c in table.column_names}

        out: dict[str, np.ndarray] = MEMO.get((self.id, self.version, filename), build)
        return out

    def fetch(
        self,
        ctx: DataContext,
        lat: float,
        lon: float,
        iso3: str | None,
        cooling: str = "auto",
    ) -> Artefact[prof.Archetypes | None]:
        entry = ctx.catalogue.pinned(self.id, self.version) if ctx.public is not None else None
        if entry is None or ctx.public is None:
            return Artefact(
                payload=None,
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"the RAMP archetype library {self.version} is not in the catalogue",
            )
        zone = prof.latitude_zone(lat)
        regime = prof.cooling_regime(lat, cooling)
        # the library is in the catalogue, so a failed read fails the run, naming RAMP, rather than
        # block 3 drawing on its placeholder shapes
        households = read_or_fail(
            f"the RAMP archetype library {self.version}",
            lambda: self._read(ctx, ramp.household_file(regime, zone)),
        )
        facilities = read_or_fail(
            f"the RAMP archetype library {self.version}",
            lambda: self._read(ctx, ramp.FACILITY_FILE),
        )
        prov = Provenance(
            dataset_id=self.id,
            version=self.version,
            mode=Mode.MIRROR,
            tag=Tag.DEFAULT,
            licence=entry.licence,
            attribution=entry.attribution,
            uri=ctx.public.uri(layout.table(self.id, self.version, "")),
            retrieved_at=now_iso(),
            checksum=entry.checksum,
            note=f"households {regime} {zone}, facilities and school",
        )
        tiers = {c.rsplit("_", 1)[1]: v for c, v in households.items()}
        archetypes = prof.Archetypes(
            zone=zone,
            cooling=regime,
            households=tiers,
            facilities=facilities,
            version=self.version,
            source=f"{self.id}@{self.version}",
            shift_hours=prof.solar_shift_hours(lon, utc_offset(iso3, lon)),
            columns=tuple(households) + tuple(facilities),
        )
        artefact: Artefact[prof.Archetypes | None] = Artefact(
            payload=archetypes, provenance=(prov,)
        )
        ctx.ledger.record_artefact(artefact)
        return artefact


RAMP = RampAdapter()
