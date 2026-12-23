"""A lone 8 to 15 m2 building the homesteads count as a home is a house: which buildings the rule
takes, and blocks 2 and 3 on the synthetic site with the switch on and off."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.api.pipeline import official_lists
from gisele.core.block2 import lone_small_homes as lone
from gisele.core.block2.household_rule import SMALL_RULE
from gisele.core.block2.twin import Override, Twin, TwinInputs, build_twin
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.types import FeatureSet
from gisele.data.adapters import MEMO, DataContext
from tests.api.test_household_size import _data
from tests.core.test_block3 import OFFER
from tests.fixtures import synthetic

KEY = f"block2.{lone.KEY}"
OFF = {KEY: False}


def test_only_a_small_head_that_holds_a_household_is_taken() -> None:
    rows: list[tuple[str, str, str, int, bool]] = [
        ("head", "ancillary", SMALL_RULE, 1, True),
        ("head", "ancillary", SMALL_RULE, 2, True),  # with a household the census fill added
        ("head", "ancillary", SMALL_RULE, 0, False),  # dropped by the calibration
        ("outbuilding", "ancillary", SMALL_RULE, 0, False),
        ("head", "residential", "size:small", 1, False),
        ("head", "ancillary", "tag:building", 1, False),  # a tagged outbuilding
        ("head", "ancillary", "manual", 1, False),  # the user's edit
        ("head", "public", "official:ingd", 0, False),
        ("head", "ancillary", "institution:school:member", 0, False),
    ]
    role, klass, rule, hh, want = (np.array(c, dtype=object) for c in zip(*rows, strict=True))
    assert lone.homes(role, klass, rule, hh.astype(np.int64)).tolist() == want.tolist()


def test_the_switch_is_on_by_default_and_an_edit_turns_it_off() -> None:
    assert lone.PARAMS[lone.KEY].value is True
    assert lone.on({}) is True and lone.on(None) is True and lone.on(OFF) is False


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("lone_small_homes"))
    return _data(ctx)


def twin_of(data: Any, small: int, edits: dict[str, Any], **kw: Any) -> tuple[Twin, list[str]]:
    """The synthetic site with each house its own homestead, `small` of them lone small ones."""
    buildings, _cells, _path = data.get("attributes")
    b = buildings.payload
    cols: dict[str, Any] = dict(b.columns)
    n = len(b)
    res = (np.asarray(cols["class"]) == "residential") & (np.asarray(cols["households"]) > 0)
    pick = np.flatnonzero(res)[:small]
    for name, value in (("class", "ancillary"), ("subtype", "tiny"), ("class_rule", SMALL_RULE)):
        cols[name] = np.asarray(cols[name]).astype(object).copy()
        cols[name][pick] = value
    cols["area_m2"] = np.asarray(cols["area_m2"]).astype(float).copy()
    cols["area_m2"][pick] = 12.5
    cols["households"] = np.where(np.isin(np.arange(n), pick), 0, np.asarray(cols["households"]))
    one = np.where(res, 1, 0).astype(np.int64)
    cols["homestead_found"] = np.ones(n, dtype=bool)
    cols["homestead"] = np.array([f"h{i:016x}" if r else "" for i, r in enumerate(res)], object)
    cols["homestead_role"] = np.where(res, "head", "other").astype(object)
    cols["homestead_households"] = one
    cols["homestead_dropped"] = np.zeros(n, dtype=bool)
    cols["homestead_buildings"] = one
    cols["homestead_area_m2"] = np.where(res, cols["area_m2"], 0.0)
    cols["homestead_d_m"] = np.where(res, 6.5, 0.0)
    row, _ = data.get("country")
    twin = build_twin(
        TwinInputs(
            aoi=data.aoi,
            card=data.card,
            buildings=replace(buildings, payload=FeatureSet(geometry=b.geometry, columns=cols)),
            roads=data.get("roads"),
            infrastructure=data.get("infrastructure"),
            places=data.get("places"),
            water=data.get("water"),
            grid=data.get("grid"),
            persons_per_household=float(row["persons_per_household"]),
            official=official_lists(data),
            assumptions=edits,
            **kw,
        )
    )
    return twin, [str(b.column("id")[i]) for i in pick]


def demand_of(twin: Twin) -> Any:
    return run_demand(DemandInputs(site_id="s", aoi_hash="h", buildings=twin.table, offer=OFFER))


def text(x: Any) -> str:
    """The whole output as text, its layers by their own bytes and its table column by column."""

    def plain(o: Any) -> Any:
        if hasattr(o, "data") and isinstance(o.data, bytes):
            return o.data.decode()
        if isinstance(o, FeatureSet):
            return {k: np.asarray(v).astype(str).tolist() for k, v in sorted(o.columns.items())}
        return repr(o)

    return json.dumps(x.model_dump(), sort_keys=True, default=plain)


def test_a_site_with_none_keeps_every_byte(data: Any) -> None:
    on, _ = twin_of(data, 0, {})
    off, _ = twin_of(data, 0, OFF)
    assert lone.KEY not in on.parameters and lone.KEY not in off.parameters
    assert text(on) == text(off)
    assert text(demand_of(on)) == text(demand_of(off))


def test_such_a_home_gets_demand_like_any_other(data: Any) -> None:
    off, ids = twin_of(data, 5, OFF)
    on, _ = twin_of(data, 5, {})
    # the count was right already: it is the class that moves
    counted = int(on.summary.households.value)  # type: ignore[arg-type]
    assert counted == int(off.summary.households.value)  # type: ignore[arg-type]
    assert off.audit[SMALL_RULE] - on.audit.get(SMALL_RULE, 0) == 5 == on.audit[lone.RULE]
    assert lone.KEY in on.parameters and lone.KEY not in off.parameters
    table = on.table
    assert table is not None
    at = np.isin(table.column("id").astype(str), ids)
    assert set(table.column("class")[at]) == {"residential"}
    assert set(table.column("subtype")[at]) == {"house"}
    assert table.column("households_fixed")[at].all() and table.column("meter")[at].all()
    # block 3 left five counted homes out, and now takes every one
    had, has = demand_of(off), demand_of(on)
    homes = [float(r.bundles["central"].households_residential.value) for r in (had, has)]
    assert homes == [counted - 5, counted]


def test_the_users_edit_of_a_building_wins(data: Any) -> None:
    _, ids = twin_of(data, 2, {})
    twin, _ = twin_of(
        data, 2, {}, overrides={ids[0]: Override(klass="ancillary"), ids[1]: Override(households=0)}
    )
    assert twin.table is not None
    at = np.isin(twin.table.column("id").astype(str), ids)
    assert set(twin.table.column("class")[at]) == {"ancillary"}
    assert lone.KEY not in twin.parameters
