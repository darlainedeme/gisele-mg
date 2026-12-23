"""The plot-PV loop, the orchestrator's half: once block 6 has sized the PV on both lenses, a field
and power house the chosen plot does not hold start the run again with that PV as block 5's plot
hint; a run that fits, a run with the switch off, a power house the user placed and the loop's own
pass never do."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest
import shapely

from gisele.api import graph_inputs, runner
from gisele.api.pipeline import make_site, new_pool
from gisele.api.runner import BlockOutput, Orchestrator, RunParams, RunState, _Raw
from gisele.api.sitedata import WIDE_LAYERS
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.features import Feature
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic

BOX = shapely.box(
    synthetic.LON0 - 0.012, synthetic.LAT0 - 0.012, synthetic.LON0 + 0.012, synthetic.LAT0 + 0.012
)

ON = {"block5.plot_fit_loop": True}
# on by default: off is the user's edit
OFF = {"block5.plot_fit_loop": False}
P5 = {
    "m2_per_kwp": {"value": 8.0},
    "spacing_factor": {"value": 1.5},
    "powerhouse_m2": {"value": 60.0},
}
# Newgate (plot note s3, gap B): a 984 m2 plot, 86.4 kWp planner and 76.1 investor
PLOT = {"rank": 1, "area_m2": 984.0}


class _Stub:
    _plot_fit = Orchestrator._plot_fit
    _batch_move = Orchestrator._batch_move
    _batch_loop_on_mgpy = Orchestrator._batch_loop_on_mgpy
    _batch_of = Orchestrator._batch_of

    def __init__(self) -> None:
        self.started: list[RunParams] = []
        self.moved: list[tuple[str, str]] = []
        self.registry = SimpleNamespace(
            set_moved_to=lambda a, b: self.moved.append((a, b)),
            get_run=lambda run_id: {"run_id": run_id, "batch_id": None},
        )
        self._move_lock = threading.Lock()

    def start_run(
        self, site_id: str, aoi: Any, card: Any, params: RunParams, batch_id: str | None = None
    ) -> tuple[str, bool]:
        self.started.append(params)
        return "r_fit", False


def _run(
    planner: float | None, investor: float | None, plot: dict | None = PLOT, **params: Any
) -> RunState:
    results = {
        "block5": BlockOutput(output=_Raw({"parameters": P5, "chosen": plot})),
        "block5_pick": BlockOutput(output=_Raw({"chosen": plot})),
    }
    for lens, kwp in (("planner", planner), ("investor", investor)):
        results[f"block6@{lens}"] = BlockOutput(output=_Raw({"sizes": {"pv_kwp": {"value": kwp}}}))
    return RunState(
        "r_first",
        "aoi",  # type: ignore[arg-type]
        SimpleNamespace(site_id="s_1"),  # type: ignore[arg-type]
        RunParams(**params),
        None,  # type: ignore[arg-type]
        "",
        results=results,
    )


def _land(stub: _Stub, state: RunState) -> None:
    for lens in ("planner", "investor"):
        Orchestrator._after(stub, state.branch(lens), "block6")  # type: ignore[arg-type]


def test_a_field_the_plot_does_not_hold_starts_the_loops_pass() -> None:
    stub, state = _Stub(), _run(86.4, 76.1, assumptions=ON)
    investor = state.results.pop("block6@investor")
    Orchestrator._after(stub, state.branch("planner"), "block6")  # type: ignore[arg-type]
    assert stub.started == []  # the investor lens is still to land
    state.results["block6@investor"] = investor
    Orchestrator._after(stub, state.branch("investor"), "block6")  # type: ignore[arg-type]
    assert len(stub.started) == 1
    params = stub.started[0]
    fit = params.plot_fit
    assert fit is not None
    assert (fit["from_run_id"], fit["kwp_hint"], fit["lens"]) == ("r_first", 86.4, "planner")
    assert fit["need_m2"] == 1096.8 and fit["plot_m2"] == 984.0 and fit["plot_rank"] == 1
    assert fit["kwp_by_lens"] == {"planner": 86.4, "investor": 76.1}
    assert params.assumptions == ON and params.plot_rank is None
    assert stub.moved == [("r_first", "r_fit")]
    assert state.plot_fit == {"run_id": "r_fit", **fit}
    # once a run, however often block 6 lands
    _land(stub, state)
    assert len(stub.started) == 1


def test_no_plot_at_all_starts_it_too() -> None:
    stub, state = _Stub(), _run(4.6, 2.9, plot=None, assumptions=ON)
    _land(stub, state)
    assert len(stub.started) == 1 and stub.started[0].plot_fit["plot_m2"] is None  # type: ignore[index]


def test_a_field_that_fits_the_switch_off_and_the_loops_pass_keep_the_run() -> None:
    for state in (
        _run(76.1, 70.0, assumptions=ON),  # 973 m2 in 984
        _run(86.4, 76.1, assumptions=OFF),  # the switch off
        _run(None, None, assumptions=ON),  # block 6 sized no PV
        _run(86.4, 76.1, assumptions=ON, plot_fit={"kwp_hint": 80.0, "from_run_id": "r_0"}),
    ):
        stub = _Stub()
        _land(stub, state)
        assert stub.started == [] and stub.moved == [] and state.plot_fit is None


def test_a_power_house_the_user_placed_is_never_replaced() -> None:
    area = Feature(
        id="pv",
        kind="pv_area",
        geometry={"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [0, 0]]]},
    )
    for state in (
        _run(86.4, 76.1, assumptions=ON, root_point=(32.5, -25.9)),
        _run(86.4, 76.1, assumptions=ON, plot_rank=2),
        _run(86.4, 76.1, assumptions=ON, features=(area,)),
    ):
        stub = _Stub()
        _land(stub, state)
        assert stub.started == []


def test_the_loops_pass_drops_a_batch_move_and_the_move_then_stands_down() -> None:
    move = {"to_plot_rank": 3, "from_plot_rank": 1}
    stub = _Stub()
    state = _run(86.4, 76.1, assumptions=ON, batch=True, plot_rank=3, power_house_move=move)
    _land(stub, state)
    params = stub.started[0]
    assert params.plot_rank is None and params.power_house_move is None
    assert params.power_house_tried == () and params.batch
    assert params.plot_fit["move_dropped"] == move  # type: ignore[index]
    # a plot search landing after the loop started the run again starts nothing more
    Orchestrator._after(stub, state, "block7_plots")  # type: ignore[arg-type]
    assert len(stub.started) == 1


def test_a_run_without_the_loop_keeps_its_parameters_and_block_5s_key() -> None:
    assert "plot_fit" not in RunParams().model_dump(mode="json")
    rec = {"kwp_hint": 86.4, "lens": "planner", "from_run_id": "r_first"}
    assert RunParams(plot_fit=rec).model_dump(mode="json")["plot_fit"] == rec
    inputs = ("edits.block5", "run.anchor_points", "features.block5", "run.plot_fit")
    off = graph_inputs.key_inputs(SimpleNamespace(params=RunParams()), inputs)
    assert "run.plot_fit" not in off
    on = graph_inputs.key_inputs(SimpleNamespace(params=RunParams(plot_fit=rec)), inputs)
    assert on["run.plot_fit"] == rec


# ---------------------------------------------------------------- the pass on the site


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("synthetic_plot_fit"))
    made = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="fit"))
    assert made.ok and made.aoi and made.card
    return SimpleNamespace(ctx=ctx, aoi=made.aoi, card=made.card)


def _block5_of(site: Any, params: RunParams) -> tuple[RunState, Any]:
    host = SimpleNamespace(ctx=site.ctx, data_pool=new_pool())
    state = Orchestrator._state(host, "r_x", site.aoi, site.card, params, "")  # type: ignore[arg-type]
    state.results["block2"] = runner._block2(state)
    return state, runner._block5(state).output


def test_the_loops_pass_sizes_block_5_for_the_hint_on_the_wider_layers(site: Any) -> None:
    off_state, off = _block5_of(site, RunParams())
    assert off.fit is None
    assert not set(WIDE_LAYERS) & set(off_state.data._futures)  # never fetched
    rec = {"kwp_hint": 150.0, "lens": "investor", "from_run_id": "r_first"}
    state, out = _block5_of(site, RunParams(assumptions=ON, plot_fit=rec))
    assert state.data.wide and state.data.plot_reach_m == 1000.0
    assert set(WIDE_LAYERS) <= set(state.data._futures)
    assert out.fit is not None and out.fit.kwp_hint == 150.0
    assert (out.fit.lens, out.fit.from_run_id) == ("investor", "r_first")
    assert out.fit.need_m2 == 150.0 * 8.0 * 1.5 + 60.0
    assert out.chosen is not None and out.fit.step in ("fits", "largest")
    if out.fit.step == "fits":
        assert out.chosen.area_m2 >= out.fit.need_m2
