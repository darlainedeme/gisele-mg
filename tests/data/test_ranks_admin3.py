"""The admin 3 (section 5): with geoBoundaries mirrored, each Atlas settlement is placed
in its admin 3 unit by its point when the reference table is built, and the site, placed as
its settlement, ranks first in that unit; without them the table and the ranks are as before."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import shapely

from gisele.data import boundaries as gb
from gisele.data import ranks as dr
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore
from tests.data.test_boundaries import _fc, _meta
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("admin3_data"))


def _mirror(ctx: Any) -> None:
    """One province, one district, two posts split at LON0 - 0.03 (the synthetic Atlas's two
    settlements lie either side of it)."""
    box = (LON0 - 0.5, LAT0 - 0.5, LON0 + 0.5, LAT0 + 0.5)
    files = {
        "ADM1": _fc([("P1", "Gaza", shapely.box(*box))]),
        "ADM2": _fc([("D1", "Chibuto", shapely.box(*box))]),
        "ADM3": _fc(
            [
                ("S-W", "Post West", shapely.box(box[0], box[1], LON0 - 0.03, box[3])),
                ("S-E", "Post East", shapely.box(LON0 - 0.03, box[1], box[2], box[3])),
            ]
        ),
    }

    def get_json(url: str) -> Any:
        return _meta(url.rstrip("/").rsplit("/", 1)[-1])

    def get_bytes(url: str) -> bytes:
        return files[url.rsplit("-", 1)[-1].removesuffix(".geojson")]

    gb.run(ctx.public, "MOZ", get_json, get_bytes)


def test_without_boundaries_no_admin3(ctx: Any, tmp_path: Path) -> None:
    table, version = dr.build(ctx, LocalStore(tmp_path), "MOZ")
    assert "admin3_id" not in table.column_names and version.endswith(";admin=none")


def test_each_settlement_in_its_admin3_and_the_site_ranked_there(ctx: Any, tmp_path: Path) -> None:
    _mirror(ctx)
    table, version = dr.build(ctx, LocalStore(tmp_path), "MOZ")
    assert version.endswith(";admin=gbopen-9469f09")
    by = dict(
        zip(table.column("geohash").to_pylist(), table.column("admin3").to_pylist(), strict=True)
    )
    assert set(by.values()) == {"Post West", "Post East"}
    held = {"dre_id": "kgbsufj9cb", "name": "Test 1", "admin1": None, "admin2": None}
    got = dr.site_ranks(table, version, held, "2025-06-10")
    first = got["indicators"]["population"]["levels"][0]
    assert first["level"] == "admin3" and first["name"] == by["kgbsufj9cb"] and first["n"] == 1
    assert held["admin3"] == by["kgbsufj9cb"] and held["admin3_id"] in {"S-W", "S-E"}


def test_a_site_holding_two_settlements_is_ranked_as_the_more_populous(ctx: Any) -> None:
    both = shapely.box(LON0 - 0.2, LAT0 - 0.2, LON0 + 0.2, LAT0 + 0.2)
    held = dr.holdings(ctx, "MOZ", both)
    assert len(held) == 2
    people = {str(h["fs"].column("geohash")[h["i"]]): h["people"] for h in held}
    got = dr.held_settlement(ctx, "MOZ", both)
    assert got is not None and got["holds"] == 2
    assert got["dre_id"] == max(people, key=lambda g: people[g])
    assert got["rule"] == "the most populous Atlas settlement at least half inside the site"
    # an Atlas entry stays the settlement it was made from, and still says how many it holds
    other = min(people, key=lambda g: people[g])
    entry = dr.held_settlement(ctx, "MOZ", both, dre_id=other)
    assert entry is not None and entry["dre_id"] == other and entry["holds"] == 2
    # a site that holds none, and was not made from one, has none
    far = shapely.box(LON0 + 1.0, LAT0 + 1.0, LON0 + 1.01, LAT0 + 1.01)
    assert dr.held_settlement(ctx, "MOZ", far) is None and dr.holdings(ctx, "MOZ", far) == []
