"""Block 7 moves the power house: the plots it weighs, the rerun with the recommended plot pinned,
which a batch run starts by itself and the user from pages 5 and 8, and the registry's record of
where a run continues."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from gisele.api import registry as reg_mod
from gisele.api.network_run import other_plots, root_point
from gisele.api.registry import Registry
from gisele.api.runner import (
    BlockOutput,
    Orchestrator,
    RunParams,
    RunState,
    _Raw,
    moved_source,
)
from gisele.core import graph
from gisele.data.storage import NotFound

HERE = (32.50, -25.90)


def _plot(rank: int, lon: float, lat: float, load_km: float, overlaps: list[str]) -> dict:
    return {
        "rank": rank,
        "lon": lon,
        "lat": lat,
        "score": 1.0 - rank / 10,
        "components": {"load_km": load_km},
        "land_status": {"overlaps": overlaps},
    }


B5 = {
    "candidates": [
        _plot(1, *HERE, 0.40, []),
        _plot(2, 32.501, -25.901, 0.20, ["protected area"]),
        _plot(3, 32.502, -25.902, 0.15, []),
        _plot(4, 32.503, -25.903, 0.30, []),
    ],
    "chosen": {"rank": 1},
    "root": {"lon": HERE[0], "lat": HERE[1], "source": "proposed plot, rank 1"},
}


def _state(**params: Any) -> Any:
    return SimpleNamespace(params=RunParams(**params))


def test_the_plots_block_7_weighs_pass_their_land_checks() -> None:
    plots, why = other_plots(_state(), B5, *HERE)
    assert why == ""
    # not the power house's own plot, not the plot on a protected area
    assert [p["rank"] for p in plots] == [3, 4]
    assert [p["to_load_centre_m"] for p in plots] == [150.0, 300.0]
    none, why = other_plots(
        _state(),
        {**B5, "candidates": [B5["candidates"][0], B5["candidates"][1]]},
        *HERE,
    )
    assert none == [] and why == "no other plot of block 5 passes its land checks"


def test_a_placed_or_moved_power_house_is_not_moved_again() -> None:
    plots, why = other_plots(_state(root_point=(32.51, -25.91)), B5, *HERE)
    assert plots == [] and why == "the user placed the power house"
    plots, why = other_plots(_state(plot_rank=4), B5, *HERE)
    assert plots == [] and why == "the user placed the power house"
    moved = _state(plot_rank=3, power_house_move={"to_plot_rank": 3})
    plots, why = other_plots(moved, B5, *HERE)
    assert plots == [] and why == "block 7 moved the power house to this plot"


def test_the_network_starts_where_block_5s_pick_puts_the_power_house() -> None:
    root = {"lon": 32.502, "lat": -25.902, "source": "plot 3, recommended by block 7"}
    state = SimpleNamespace(results={"block5_pick": BlockOutput(output=_Raw({"root": root}))})
    assert root_point(state) == (32.502, -25.902, "plot 3, recommended by block 7")


MOVE = {
    "to_plot_rank": 3,
    "from_plot_rank": 1,
    "to_lifetime_usd": 61234.4,
    "from_lifetime_usd": 70500.0,
}


def test_the_moved_source_names_both_plots_and_their_costs() -> None:
    assert moved_source(None) is None
    assert moved_source(MOVE) == (
        "plot 3, recommended by block 7: an LV network from it costs USD 61,234 over its "
        "life against USD 70,500 from plot 1"
    )


class _Stub:
    """The orchestrator's two collaborators `_after` calls: `start_run` and the
    registry's `set_moved_to`; the batch steps `_after` dispatches to are the
    orchestrator's own."""

    _batch_move = Orchestrator._batch_move
    _batch_loop_on_mgpy = Orchestrator._batch_loop_on_mgpy
    _batch_of = Orchestrator._batch_of
    _plot_fit = Orchestrator._plot_fit  # the plot-PV loop's pass, off by default

    def __init__(self, batch_id: str | None = None) -> None:
        self.started: list[tuple[Any, ...]] = []
        self.batches: list[str | None] = []
        self.moved: list[tuple[str, str]] = []
        self.registry = SimpleNamespace(
            set_moved_to=lambda a, b: self.moved.append((a, b)),
            get_run=lambda run_id: {"run_id": run_id, "batch_id": batch_id},
        )
        self._move_lock = threading.Lock()

    def start_run(
        self, site_id: str, aoi: Any, card: Any, params: RunParams, batch_id: str | None = None
    ) -> tuple[str, bool]:
        self.started.append((site_id, aoi, card, params))
        self.batches.append(batch_id)
        return "r_moved", False


def _run(power_house: dict[str, Any], plots: dict[str, Any] | None = None, **params: Any) -> Any:
    # the move alone: the plot-PV loop, on by default since block5/11, is tested in
    # test_plot_fit_loop.py, so these runs switch it off
    params = {"assumptions": {"block5.plot_fit_loop": False}, **params}
    return SimpleNamespace(
        run_id="r_first",
        card=SimpleNamespace(site_id="s_1"),
        aoi="aoi",
        params=RunParams(**params),
        moved_to=None,
        plot_fit=None,
        results={
            "block7": BlockOutput(output=_Raw({"power_house": power_house})),
            "block7_plots": BlockOutput(output=_Raw(plots or {})),
            "block5": BlockOutput(output=_Raw(B5)),
            "block5_pick": BlockOutput(output=_Raw({"chosen": {"rank": 1}, "root": B5["root"]})),
        },
    )


# block 7's power-house record, and its plot search recommending plot 3
PH = {"rule": "the LV reach", "reach_m": 1000.0, "farthest_m": 1283.5, "kept_lifetime_usd": 70500.0}
PLOTS = {
    "status": "considered",
    "move": "a batch run has no user to apply it",
    "recommended_plot": {
        "rank": 3,
        "lifetime_usd": 61234.4,
        "saves_usd": 9265.6,
        "saves_share": 0.13143,
        "min_saving": 0.02,
        "farthest_m": 900.0,
    },
}


def test_a_batch_run_moves_to_the_recommended_plot_by_itself() -> None:
    """In batch mode there is no user to click: when the plot search recommends a plot, the
    orchestrator starts the run again with it pinned."""
    stub, state = _Stub(), _run(PH, PLOTS, batch=True)
    for other in ("block6", "block7", "affordability"):
        Orchestrator._after(stub, state, other)  # type: ignore[arg-type]
    assert stub.started == []  # only the plot search moves the power house
    Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1
    site_id, aoi, _card, params = stub.started[0]
    assert (site_id, aoi) == ("s_1", "aoi")
    assert params.plot_rank == 3 and params.root_point is None and params.batch
    move = params.power_house_move
    assert move["from_run"] == "r_first"
    assert (move["from_plot_rank"], move["to_plot_rank"]) == (1, 3)
    assert (move["from_lifetime_usd"], move["to_lifetime_usd"]) == (70500.0, 61234.4)
    assert (move["power_house_farthest_m"], move["plot_farthest_m"]) == (1283.5, 900.0)
    assert move["tried_plots"] == [1, 3]
    assert (move["saves_share"], move["min_saving"]) == (0.13143, 0.02)
    assert move["rule"] == PLOTS["move"]
    assert stub.moved == [("r_first", "r_moved")]
    assert state.moved_to == {"run_id": "r_moved", **move}
    # once only, however often the plot search lands (a cached step and a computed one)
    Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1


def test_a_batch_runs_continuation_stays_in_its_batch() -> None:
    """The run a batch run continues in carries the batch's id (off Home, deleted with its
    batch)."""
    stub, state = _Stub("b_20261005_moz"), _run(PH, PLOTS, batch=True)
    Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
    assert stub.batches == ["b_20261005_moz"]


def test_an_interactive_run_never_moves_by_itself() -> None:
    """Outside batch mode the recommendation waits for the user's click on pages 5 and 8: the run
    finishes on its own plot."""
    stub, state = _Stub(), _run(PH, PLOTS)
    Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
    assert stub.started == [] and stub.moved == [] and state.moved_to is None


def test_a_pinned_power_house_or_no_recommendation_keeps_the_run() -> None:
    to_1 = {**PLOTS, "recommended_plot": {**PLOTS["recommended_plot"], "rank": 1}}
    for state in (
        _run(PH, PLOTS, batch=True, plot_rank=2),
        _run(PH, PLOTS, batch=True, root_point=(32.51, -25.91)),
        _run(PH, {**PLOTS, "recommended_plot": None}, batch=True),
        _run(PH, {"status": "not needed"}, batch=True),
        _run({}, None, batch=True),
        # at most one move a run: the run a move started never moves again
        _run(PH, PLOTS, batch=True, plot_rank=4, power_house_move={**MOVE, "to_plot_rank": 4}),
        # never back to a plot already tried: the power house's own, or an earlier move's
        _run(PH, to_1, batch=True),
        _run(PH, PLOTS, batch=True, power_house_tried=(1, 3)),
    ):
        stub = _Stub()
        Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
        assert stub.started == [] and stub.moved == [] and state.moved_to is None


def test_the_users_move_is_the_same_pinned_rerun() -> None:
    """The button on pages 5 and 8 asks for the run's move: the run's own parameters with the
    recommended plot pinned and the move's record, as batch mode starts it; none when the run has no
    move to make."""
    import json

    outputs = {
        "block7": {"power_house": PH},
        "block7_plots": {**PLOTS, "move": "the user applies the move from pages 5 and 8"},
        "block5_pick": {"chosen": {"rank": 1}, "root": B5["root"]},
    }
    # a run saved before the lens branches: its steps under their plain names started from the
    # full recompute (`fresh`), the move is a user's run
    run = {"run_id": "r_first", "site_id": "s_1", "params": {"lens": "public", "fresh": True}}

    def read(run_id: str, block: str, name: str) -> bytes:
        if block not in outputs:
            raise NotFound(block)
        return json.dumps(outputs[block]).encode()

    stub = SimpleNamespace(registry=SimpleNamespace(get_run=lambda rid: run), read=read)
    params = Orchestrator.move_params(stub, "r_first")  # type: ignore[arg-type]
    assert params is not None and params.plot_rank == 3
    assert params.fresh is False
    assert "lens" not in params.model_dump()  # a view, not an input
    assert params.power_house_move is not None
    assert params.power_house_move["from_run"] == "r_first"
    assert params.power_house_move["rule"].startswith("the user applies the move")
    assert not params.batch
    outputs["block7_plots"] = {"status": "not needed"}
    assert Orchestrator.move_params(stub, "r_first") is None  # type: ignore[arg-type]


def _site_and_run(reg: Registry, run_id: str) -> None:
    reg.upsert_site(
        "s_1", "h", "village", "draw", "MOZ", None, 0.0, 1.0, {"type": "Point"}, {"name": "v"}
    )
    reg.create_run(run_id, "s_1", "k", "local", "c", "g", 42, {}, "file:///runs")


def test_the_registry_records_where_a_run_continues(tmp_path: Path) -> None:
    reg = Registry.local(tmp_path / "registry.sqlite")
    _site_and_run(reg, "r_first")
    run = reg.get_run("r_first")
    assert run is not None and run["moved_to"] is None
    reg.set_moved_to("r_first", "r_moved")
    run = reg.get_run("r_first")
    assert run is not None and run["moved_to"] == "r_moved"


def test_a_registry_from_before_the_move_gains_the_column(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite"
    old = reg_mod.SQLITE_SCHEMA.replace(", moved_to text", "")
    assert old != reg_mod.SQLITE_SCHEMA
    with sqlite3.connect(path) as db:
        db.executescript(old)
    reg = Registry.local(path)
    _site_and_run(reg, "r_old")
    reg.set_moved_to("r_old", "r_new")
    run = reg.get_run("r_old")
    assert run is not None and run["moved_to"] == "r_new"
    # opening it again leaves it as it is
    again = Registry.local(path).get_run("r_old")
    assert again is not None and again["moved_to"] == "r_new"


def test_the_move_holds_only_on_its_plot() -> None:
    """A new run keeps the params it came from: the move stays with the moved plot (an
    edit elsewhere), and a plot the user picks, a point they drag or a reset drops it."""
    move = {**MOVE, "from_run": "r_first"}
    moved = RunParams(plot_rank=3, power_house_move=move)
    assert moved.power_house_move == move
    edited = RunParams(**{**moved.model_dump(), "assumptions": {"block6.pv_cost": 1.0}})
    assert edited.power_house_move == move
    for changes in (
        {"plot_rank": 2},
        {"plot_rank": None, "root_point": (32.51, -25.91)},
    ):
        again = RunParams(**{**moved.model_dump(), **changes})
        assert again.power_house_move is None and again.power_house_tried == ()
    # a reset to block 5's own plot keeps the move's plots as tried, so block 7 does not
    # move the power house straight back
    reset = RunParams(**{**moved.model_dump(), "plot_rank": None, "root_point": None})
    assert reset.power_house_move is None and reset.power_house_tried == (1, 3)
    longer = {**move, "tried_plots": [1, 2, 3]}
    tried = RunParams(**{**moved.model_dump(), "power_house_move": longer})
    reset = RunParams(**{**tried.model_dump(), "plot_rank": None})
    assert reset.power_house_tried == (1, 2, 3)


def test_the_plots_already_tried_are_not_weighed_again() -> None:
    plots, why = other_plots(_state(power_house_tried=(1, 3)), B5, *HERE)
    assert why == "" and [p["rank"] for p in plots] == [4]
    plots, why = other_plots(_state(power_house_tried=(1, 3, 4)), B5, *HERE)
    assert plots == []
    assert why == "block 7 does not move the power house back to a plot it already tried"


def _branched(planner: dict[str, Any] | None, investor: dict[str, Any] | None) -> RunState:
    """A batch run with both lenses: block 7 and its plot search once per lens, `<step>@<lens>`,
    block 5's pick once; a lens whose plots are None is still to land."""
    state = RunState(
        run_id="r_first",
        aoi="aoi",  # type: ignore[arg-type]
        card=SimpleNamespace(site_id="s_1"),  # type: ignore[arg-type]
        params=RunParams(batch=True),
        data=None,  # type: ignore[arg-type]
        catalogue_digest="",
    )
    state.results["block5_pick"] = BlockOutput(
        output=_Raw({"chosen": {"rank": 1}, "root": B5["root"]})
    )
    for lens, plots in (("planner", planner), ("investor", investor)):
        if plots is None:
            continue
        branch = state.branch(lens)
        branch.results["block7"] = BlockOutput(output=_Raw({"power_house": PH}))
        branch.results["block7_plots"] = BlockOutput(output=_Raw(plots))
    return state


def test_a_batch_move_waits_for_both_lenses_and_the_planner_leads() -> None:
    """The power house is the run's, shared by both lenses: the move waits until the plot search has
    landed on both, then takes the planner's recommendation."""
    to_4 = {**PLOTS, "recommended_plot": {**PLOTS["recommended_plot"], "rank": 4}}
    stub, state = _Stub(), _branched(PLOTS, None)
    Orchestrator._after(stub, state.branch("planner"), "block7_plots")  # type: ignore[arg-type]
    assert stub.started == []  # the investor's plot search is still to land
    state.branch("investor").results["block7"] = BlockOutput(output=_Raw({"power_house": PH}))
    state.branch("investor").results["block7_plots"] = BlockOutput(output=_Raw(to_4))
    Orchestrator._after(stub, state.branch("investor"), "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1
    params = stub.started[0][3]
    assert params.plot_rank == 3 and params.power_house_move["lens"] == "planner"
    assert state.moved_to is not None and state.moved_to["run_id"] == "r_moved"
    assert stub.moved == [("r_first", "r_moved")]
    # both branches landing again (a cached step) moves nothing more
    Orchestrator._after(stub, state.branch("planner"), "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1


def test_a_batch_move_takes_the_investors_when_the_planner_has_none() -> None:
    none = {**PLOTS, "recommended_plot": None}
    stub, state = _Stub(), _branched(none, PLOTS)
    Orchestrator._after(stub, state.branch("investor"), "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1
    assert stub.started[0][3].power_house_move["lens"] == "investor"


def test_a_failed_lens_does_not_hold_the_move() -> None:
    """A plot search that failed on one lens has landed too: the other lens's move goes."""
    stub, state = _Stub(), _branched(PLOTS, None)
    state.failures[graph.branch_name("block7_plots", "investor")] = "block7 did not finish"
    Orchestrator._after(stub, state.branch("planner"), "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1


def test_the_users_move_reads_the_lens_the_page_shows() -> None:
    """Pages 5 and 8 apply the move under the lens they show: the investor's
    recommendation on the investor's page, the planner's by default."""
    import json

    to_4 = {**PLOTS, "recommended_plot": {**PLOTS["recommended_plot"], "rank": 4}}
    outputs = {
        "block7@planner": {"power_house": PH},
        "block7_plots@planner": PLOTS,
        "block7@investor": {"power_house": PH},
        "block7_plots@investor": to_4,
        "block5_pick": {"chosen": {"rank": 1}, "root": B5["root"]},
    }
    run = {"run_id": "r_first", "site_id": "s_1", "params": {}}

    def read(run_id: str, block: str, name: str) -> bytes:
        if block not in outputs:
            raise NotFound(block)
        return json.dumps(outputs[block]).encode()

    stub = SimpleNamespace(registry=SimpleNamespace(get_run=lambda rid: run), read=read)
    planner = Orchestrator.move_params(stub, "r_first")  # type: ignore[arg-type]
    investor = Orchestrator.move_params(stub, "r_first", "investor")  # type: ignore[arg-type]
    assert planner is not None and planner.plot_rank == 3
    assert investor is not None and investor.plot_rank == 4


def test_a_restarted_call_never_moves_a_run_that_already_continues() -> None:
    """The registry says the run continues already."""
    stub, state = _Stub(), _run(PH, PLOTS, batch=True)
    stub.registry.get_run = lambda run_id: {"run_id": run_id, "moved_to": "r_moved_before"}
    Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
    assert stub.started == [] and stub.moved == [] and state.moved_to is None
