"""The RAMP archetype mirror and adapter, offline."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.core.types import Status
from gisele.data import layout
from gisele.data.adapters import MEMO, DataContext
from gisele.data.archetypes import RAMP
from gisele.data.catalogue import Catalogue
from gisele.data.mirror import ramp
from tests.fixtures import synthetic


@pytest.fixture
def ctx(tmp_path: Path) -> DataContext:
    MEMO.clear()
    return synthetic.build(tmp_path)


def test_mirror_writes_one_file_per_regime_and_zone(ctx: DataContext, tmp_path: Path) -> None:
    for c in ramp.COOLING:
        for z in ramp.ZONES:
            key = layout.table(ramp.DATASET, ramp.VERSION, ramp.household_file(c, z))
            table = pq.read_table(tmp_path / key)
            assert table.column_names == ramp.household_columns(c, z)
            assert table.num_rows == 8760
            assert all(t == pa.float32() for t in table.schema.types)
    fac = pq.read_table(tmp_path / layout.table(ramp.DATASET, ramp.VERSION, ramp.FACILITY_FILE))
    assert fac.column_names == list(ramp.FACILITIES)


def test_adapter_picks_zone_regime_and_shift(ctx: DataContext) -> None:
    a = RAMP.fetch(ctx, -23.357, 33.114, "MOZ")
    assert a.status == Status.COMPUTED
    arch = a.payload
    assert arch is not None
    assert (arch.zone, arch.cooling, arch.shift_hours) == ("F4", "OM", 0)
    assert a.provenance[0].dataset_id == "ramp-archetypes"
    assert a.provenance[0].licence == "CC-BY-4.0"
    series = synthetic.ramp_series()["HH_OM_F4_T2"]
    assert np.allclose(arch.households["T2"], series.astype(np.float32), rtol=1e-6)
    # eastern Mozambique: solar noon is 40 minutes before standard noon, one hour earlier
    east = RAMP.fetch(ctx, -12.97, 40.52, "MOZ").payload
    assert east is not None and east.zone == "F3" and east.shift_hours == -1
    shape = east.household_shape("T2")
    base = arch.household_shape("T2")
    assert shape.sum() == pytest.approx(1.0)
    assert not np.allclose(shape, base)  # a different zone file and shifted
    nc = RAMP.fetch(ctx, -23.357, 33.114, "MOZ", cooling="NC").payload
    assert nc is not None and nc.cooling == "NC"


def test_adapter_says_unavailable_without_the_entry(ctx: DataContext) -> None:
    bare = DataContext(public=ctx.public, catalogue=Catalogue([]))
    a = RAMP.fetch(bare, -23.357, 33.114, "MOZ")
    assert a.status == Status.UNAVAILABLE and a.payload is None
    assert "not in the catalogue" in (a.note or "")
