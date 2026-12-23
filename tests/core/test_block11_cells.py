"""Block 11's field cells: the field plan's points files give 100 m cells on the report's lattice,
never a home; each cell carries how many homes to visit and the rule for choosing them; the cells'
counts sum to the sample; and a field return keyed by cell reaches the same homes as the sample."""

from __future__ import annotations

import io
import math
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from gisele.core.block11 import cells as fc
from gisele.core.block11 import plan as fp
from gisele.core.block11 import returns as rt
from gisele.core.lattice import CELL_M, cell_grid
from tests.core.test_block11 import inputs
from tests.fixtures import example

GPX = {"g": "http://www.topografix.com/GPX/1/1"}


def _village() -> list[dict[str, Any]]:
    """Two hamlets of homes 8 m apart, a shop and a school, and a served home with no
    household: every home a candidate for the sample."""
    homes = [
        {
            "id": f"h{i:02d}",
            "class": "residential",
            "subtype": "house" if i % 3 else "hut",
            "lon": 34.0 + (i % 6) * 8e-5,
            "lat": -24.0 + (i // 6) * 8e-5 + (0.004 if i >= 18 else 0.0),
            "households": 1,
            "served": False,
        }
        for i in range(36)
    ]
    homes[5]["served"] = True
    homes[7]["households"] = 0
    others = [
        {"id": "shop", "class": "commercial", "subtype": "shop", "lon": 34.0021, "lat": -24.0},
        {"id": "school", "class": "public", "subtype": "school", "lon": 34.003, "lat": -24.001},
    ]
    return homes + others


def _metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    k = 111_320.0 * math.cos(math.radians(b[1]))
    return math.hypot((a[0] - b[0]) * k, (a[1] - b[1]) * 110_574.0)


def _coords(geom: dict[str, Any]) -> list[tuple[float, float]]:
    if geom["type"] == "Point":
        return [tuple(geom["coordinates"])]  # type: ignore[list-item]
    return [tuple(c) for ring in geom["coordinates"] for c in ring]  # type: ignore[misc]


def _plan(**kw: Any) -> tuple[fp.FieldPlan, list[dict[str, Any]]]:
    village = _village()
    unreachable = [{"id": "h30", "lon": village[30]["lon"], "lat": village[30]["lat"]}]
    business_at_home = {
        "id": "h12",
        "type": "Tailor",
        "type_id": "tailor",
        "lon": village[12]["lon"] + 1e-5,  # 1 m from the home's centre
        "lat": village[12]["lat"],
    }
    plan = fp.build_plan(
        inputs(
            buildings=village,
            unreachable=unreachable,
            businesses=[business_at_home, {**inputs().businesses[1], "lon": 34.0021}],
            backbone=[[(34.0, -24.0), (34.0021, -24.0), (34.003, -24.001)]],
            **kw,
        )
    )
    return plan, village


def test_no_point_in_either_file_lies_within_3_m_of_a_home() -> None:
    plan, village = _plan()
    homes = [(b["lon"], b["lat"]) for b in village if b["class"] == "residential"]
    gj = fp.geojson(plan.points, plan.home_cells)
    every = [xy for f in gj["features"] for xy in _coords(f["geometry"])]
    doc = ET.parse(io.StringIO(fp.gpx(plan.points, "t")))
    every += [
        (float(w.get("lon") or 0), float(w.get("lat") or 0))
        for w in doc.getroot().findall("g:wpt", GPX)
    ]
    assert every
    nearest = min(_metres(xy, h) for xy in every for h in homes)
    assert nearest > fc.NEAR_M, nearest
    # the homes, the home business, the unreachable home and the line end at a home are all in
    # cells; the shop and the school keep their points (facilities by building)
    kinds = {p.kind for p in plan.points}
    assert "cell" in kinds and "building" in kinds
    assert {p.id for p in plan.points if p.kind == "building"} == {
        "building-shop",
        "building-school",
    }
    assert not any(p.kind == "unreachable" for p in plan.points)
    labels = " ".join(p.label for p in plan.points if p.kind == "cell")
    assert "1 business run from a home" in labels and "1 unreachable home" in labels
    assert "route point at a home" in labels


def test_the_cells_are_the_reports_100_m_squares() -> None:
    plan, village = _plan()
    homes = [(b["lon"], b["lat"]) for b in village if b["class"] == "residential"]
    grid = cell_grid(homes)
    assert grid is not None
    (x0, y0, dx, dy), members = grid
    want = {
        fc.cell_id(i, j): [
            round(x0 + i * dx, 7),
            round(y0 + j * dy, 7),
            round(x0 + (i + 1) * dx, 7),
            round(y0 + (j + 1) * dy, 7),
        ]
        for i, j in members
    }
    assert {c["id"]: c["bounds"] for c in plan.home_cells} == want
    assert sum(c["homes"] for c in plan.home_cells) == len(homes)
    for p in plan.points:
        if p.kind == "cell":
            assert p.bounds == want[p.id]
            w, s, e, n = p.bounds
            assert _metres((w, s), (e, s)) == pytest_approx(CELL_M)
            assert (p.lon, p.lat) == (round((w + e) / 2, 7), round((s + n) / 2, 7))


def pytest_approx(v: float) -> Any:

    return pytest.approx(v, rel=1e-4)


def test_the_cells_counts_sum_to_the_sample_size() -> None:
    plan, village = _plan()
    per = 5
    sampled = [b["id"] for _, b in fp.building_sample(village, per) if b["class"] == "residential"]
    assert len(sampled) == 10  # two residential subtypes, five each
    cells = [p for p in plan.points if p.kind == "cell"]
    assert sum(p.homes or 0 for p in cells) == plan.home_sample == len(sampled)
    for p in cells:
        if p.homes:
            assert p.rule and p.homes_in_cell and p.homes <= p.homes_in_cell
            assert p.rule in p.question


def test_a_return_keyed_by_cell_reaches_the_same_homes_as_the_sample() -> None:
    plan, village = _plan()
    sampled = {b["id"] for _, b in fp.building_sample(village, 5) if b["class"] == "residential"}
    # one answer per home the plan asks for in each cell, as a team would bring back
    lines = ["cell_id,would_connect"] + [
        f"{p.id},yes" for p in plan.points if p.kind == "cell" for _ in range(p.homes or 0)
    ]
    v = rt.validate(
        "household_survey", "\n".join(lines) + "\n", {"cell_id": [c["id"] for c in plan.home_cells]}
    )
    assert v.ok, v.problems[:3]
    cells = fp.field_cells(village).homes_by_cell()
    answers, left_out = rt.household_answers(v.records, cells)
    assert set(answers) == sampled and left_out == 0
    # the same draw on the return path as in the plan, whatever the user set
    edits = {"block11.building_sample": 2}
    plan2, _ = _plan(assumptions=edits)
    assert plan2.home_sample == 4
    cells2 = fp.field_cells(village, edits).homes_by_cell()
    two = rt.validate(
        "household_survey",
        "cell_id,would_connect\n"
        + "".join(
            f"{p.id},no\n" for p in plan2.points if p.kind == "cell" for _ in range(p.homes or 0)
        ),
    )
    reached, _ = rt.household_answers(two.records, cells2)
    assert set(reached) == {
        b["id"] for _, b in fp.building_sample(village, 2) if b["class"] == "residential"
    }


def test_a_cells_homes_take_answers_in_a_fixed_order() -> None:
    """The sampled homes first in the plan's order, then the homes block 3 can connect,
    then the served home and the one without a household, each by id."""
    village = _village()
    cells = fc.HomeCells(village, sampled=["h04", "h01", "h05"])
    first = cells.cells[cells.of["h00"]]
    assert first.homes[:3] == ("h04", "h01", "h05")
    rest = list(first.homes[3:])
    assert rest == sorted(b for b in rest if b != "h07") + (["h07"] if "h07" in rest else [])
    assert cells.home_at(34.0, -24.0) == "h00"
    assert cells.home_at(34.0 + 5e-5, -24.0) is None  # 5 m away


def test_the_rule_for_choosing_homes_on_the_ground() -> None:
    assert fc.rule(0, 9) == ""
    assert fc.rule(3, 3) == "Visit every home in the cell (3)."
    assert fc.rule(1, 9) == (
        "Visit 1 of the cell's 9 homes: the 5th home met from the cell's road side."
    )
    assert fc.rule(2, 9) == (
        "Visit 2 of the cell's 9 homes: from the cell's road side, the 2nd home met, then "
        "every 4th after it."
    )
    assert [fc.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 111)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "111th"
    ]  # fmt: skip


def test_the_household_form_asks_for_the_cell_never_the_building() -> None:
    from gisele.core.block11 import forms as fm

    rows = fm.household({}, [1], "en")["survey"]
    names = [r.get("name") for r in rows]
    assert "cell_id" in names and "building_id" not in names
    # and no home's position: the household form asks for no GPS point
    assert not [r for r in rows if r.get("type") == "geopoint"]
    assert next(r for r in rows if r.get("name") == "cell_id").get("required") == "yes"


# ------------------------------------------------------------------ the recorded example


def _recorded() -> tuple[list[fp.Point], list[dict[str, Any]]]:
    """The recorded example's field plan points and its buildings."""
    plan = example.read("fieldplan?days=5&team=4&meeting=true&lens=planner")
    keys = ("id", "kind", "lon", "lat", "label", "question")
    return [fp.Point(**{k: p[k] for k in keys}) for p in plan["points"]], example.buildings()


def _on_the_lattice(xy: tuple[float, float], south: float) -> bool:
    """Whether a coordinate is a node of the fixed lattice (a whole number of cells from the
    equator and the prime meridian), or a cell's centre: it then says nothing of a home."""
    from gisele.core.lattice import lattice_line

    dy = CELL_M / 110_574.0
    dx = CELL_M / (111_320.0 * math.cos(math.radians(lattice_line(south, dy))))

    def on(v: float, step: float) -> bool:
        k = v / step * 2  # nodes and centres both; 7 decimals round to a 0.1 m tolerance
        return abs(k - round(k)) < 1e-3

    return on(xy[0], dx) and on(xy[1], dy)


def test_the_recorded_plan_leaves_no_home_as_a_point() -> None:
    """Through the cells, none does; the cells' homes are the sample's; and a coordinate nearer a
    home than 3 m is a lattice node, laid from the equator and the prime meridian, never a
    home's."""
    pts, buildings = _recorded()
    homes = [(b["lon"], b["lat"]) for b in buildings if b.get("class") == "residential"]
    assert len(homes) == 263

    def near(xy: tuple[float, float]) -> bool:
        return any(_metres(xy, h) <= fc.NEAR_M for h in homes)

    before = [p for p in pts if near((p.lon, p.lat))]
    assert len(before) == 29
    res = {b["id"] for b in buildings if b.get("class") == "residential"}
    sampled = [p.id.removeprefix("building-") for p in pts if p.kind == "building"]
    cells = fc.HomeCells(buildings, [s for s in sampled if s in res])
    after, home_sample = fp.to_cells(pts, cells)
    assert home_sample == sum(1 for s in sampled if s in res) == 10
    assert sum(p.homes or 0 for p in after if p.kind == "cell") == home_sample
    home_cells = [
        {"id": cid, "bounds": list(c.bounds), "homes": len(c.homes)}
        for cid, c in cells.cells.items()
    ]
    south = min(y for _, y in homes)
    for f in fp.geojson(after, home_cells)["features"]:
        for xy in _coords(f["geometry"]):
            assert not near(xy) or _on_the_lattice(xy, south), (f["properties"]["id"], xy)
        if f["geometry"]["type"] == "Point":
            assert not near(_coords(f["geometry"])[0]), f["properties"]["id"]
    doc = ET.parse(io.StringIO(fp.gpx(after, "Example village")))
    for w in doc.getroot().findall("g:wpt", GPX):
        xy = (float(w.get("lon") or 0), float(w.get("lat") or 0))
        assert not near(xy) or _on_the_lattice(xy, south), xy
    # every waypoint that is not a cell is more than 3 m from every home
    assert not [p for p in after if p.kind != "cell" and near((p.lon, p.lat))]
