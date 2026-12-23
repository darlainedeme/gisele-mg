"""A DRE Atlas release's no-data fill is no value in the reference table: Rwanda's
release gives every settlement a PV yield of 255, which must not be ranked as a yield."""

from __future__ import annotations

import dataclasses
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from gisele.core.types import FeatureSet
from gisele.data import ranks as dr
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("fills_data"))


def test_the_reference_table_reads_the_fill_as_no_value(
    ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = dr.adapters.DRE_SETTLEMENTS

    def fetch(c: Any, aoi: Any) -> Any:
        got = real.fetch(c, aoi)
        fs = got.payload
        cols = dict(fs.columns)
        # the first settlement holds the fill, the hamlet a real yield
        cols["pv_value"] = np.array(
            [255.0 if str(g) == "kgbsufj9cb" else 1600.0 for g in fs.column("geohash")]
        )
        return dataclasses.replace(got, payload=FeatureSet(geometry=fs.geometry, columns=cols))

    monkeypatch.setattr(dr.adapters, "DRE_SETTLEMENTS", types.SimpleNamespace(fetch=fetch))
    table, version = dr.build(ctx, LocalStore(tmp_path), "MOZ")
    pv = dict(
        zip(table.column("geohash").to_pylist(), table.column("pv_value").to_pylist(), strict=True)
    )
    assert pv["kgbsufj9cb"] is None or np.isnan(pv["kgbsufj9cb"])
    assert pv["kgbsufjcv8"] == 1600.0
    assert ";fills=pv_value:255;" in version
