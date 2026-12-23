"""Morris screening: the design is reproducible from its seed and moves one factor at a time on the
level grid, and the screen recovers known effects."""

from __future__ import annotations

from itertools import pairwise

import pytest

from gisele.core import sweep as sw

F = [
    sw.Factor("a", (sw.Member("block3.a", 0.0, 10.0),)),
    sw.Factor("b", (sw.Member("block9.b", 1.0, 3.0),)),
    sw.Factor(
        "lv",
        (sw.Member("catalogue.lv_1", 100.0, 200.0), sw.Member("catalogue.lv_2", 5.0, 15.0)),
    ),
    sw.Factor("idle", (sw.Member("block8.idle", -1.0, 1.0),)),
]


def _y(points: list[sw.Point], fn: object) -> dict[tuple[int, int], float | None]:
    return {(p.trajectory, p.step): fn(sw.values(F, p)) for p in points}  # type: ignore[operator]


def test_the_design_is_reproducible_from_its_seed() -> None:
    one = sw.trajectories(F, 6, 4, 20261028)
    two = sw.trajectories(F, 6, 4, 20261028)
    assert one == two
    assert one != sw.trajectories(F, 6, 4, 20261029)
    assert len(one) == sw.runs_per_site(len(F), 6) == 30


def test_each_step_moves_one_factor_by_delta_on_the_level_grid() -> None:
    pts = sw.trajectories(F, 10, 4, 7)
    d = sw.delta(4)
    assert d == pytest.approx(2 / 3)
    grid = {0.0, 1 / 3, 2 / 3, 1.0}
    for t in range(10):
        traj = [p for p in pts if p.trajectory == t]
        assert [p.step for p in traj] == list(range(len(F) + 1))
        assert traj[0].moved is None and traj[0].sign == 0
        assert sorted(p.moved for p in traj[1:]) == sorted(f.name for f in F)  # type: ignore[type-var]
        for before, after in pairwise(traj):
            moved = [n for n in before.unit if before.unit[n] != after.unit[n]]
            assert moved == [after.moved]
            step = after.unit[after.moved] - before.unit[after.moved]  # type: ignore[index]
            assert step == pytest.approx(after.sign * d)
        for p in traj:
            assert all(any(abs(u - g) < 1e-9 for g in grid) for u in p.unit.values())
            for f in F:
                for m, v in f.values(p.unit[f.name]).items():
                    member = next(x for x in f.members if x.key == m)
                    assert member.low - 1e-9 <= v <= member.high + 1e-9


def test_a_linear_output_gives_each_factor_its_coefficient_times_its_range() -> None:
    def y(v: dict[str, float]) -> float:
        return (
            3.0 * v["block3.a"]
            - 20.0 * v["block9.b"]
            + 0.5 * v["catalogue.lv_1"]
            + 2.0 * v["catalogue.lv_2"]
        )

    pts = sw.trajectories(F, 8, 4, 11)
    got = {s.factor: s for s in sw.screen(sw.effects(pts, _y(pts, y), 4), boot=200, seed=1)}
    assert got["a"].mu_star == pytest.approx(30.0)
    assert got["b"].mu == pytest.approx(-40.0) and got["b"].mu_star == pytest.approx(40.0)
    # a group moves its inputs together: 0.5 x 100 + 2 x 10
    assert got["lv"].mu_star == pytest.approx(70.0)
    assert got["idle"].mu_star == pytest.approx(0.0)
    for s in got.values():
        assert s.n == 8 and s.sigma == pytest.approx(0.0, abs=1e-9)
    # ranked by mu*
    assert [s.factor for s in sw.screen(sw.effects(pts, _y(pts, y), 4))] == [
        "lv",
        "b",
        "a",
        "idle",
    ]


def test_an_interaction_shows_as_sigma() -> None:
    pts = sw.trajectories(F, 12, 4, 3)
    got = {
        s.factor: s
        for s in sw.screen(sw.effects(pts, _y(pts, lambda v: v["block3.a"] * v["block9.b"]), 4))
    }
    assert got["a"].sigma > 0 and got["b"].sigma > 0  # type: ignore[operator]
    assert got["idle"].mu_star == 0.0 and got["lv"].mu_star == 0.0


def test_a_change_under_the_floor_reads_as_zero() -> None:
    pts = sw.trajectories(F, 4, 4, 5)
    y = _y(pts, lambda v: 0.003 * v["block3.a"] + 100.0 * v["block9.b"])
    e = sw.effects(pts, y, 4, floor=0.05)
    assert all(x == 0.0 for x in e["a"]) and all(abs(x) == pytest.approx(200.0) for x in e["b"])


def test_a_failed_run_leaves_out_its_steps_and_the_counts_say_so() -> None:
    pts = sw.trajectories(F, 3, 4, 9)
    y = _y(pts, lambda v: v["block3.a"])
    y[(1, 2)] = None
    e = sw.effects(pts, y, 4)
    assert sum(len(v) for v in e.values()) == 3 * len(F) - 2
    stats = {s.factor: s for s in sw.screen(e)}
    assert sum(s.n for s in stats.values()) == 3 * len(F) - 2


def test_the_bootstrap_interval_holds_mu_star_and_repeats_under_its_seed() -> None:
    pts = sw.trajectories(F, 10, 4, 21)
    e = sw.effects(pts, _y(pts, lambda v: v["block3.a"] ** 2), 4)
    one = {s.factor: s for s in sw.screen(e, boot=500, seed=4)}["a"]
    two = {s.factor: s for s in sw.screen(e, boot=500, seed=4)}["a"]
    assert one == two
    assert one.mu_star_lo <= one.mu_star <= one.mu_star_hi  # type: ignore[operator]
    assert one.mu_star_lo < one.mu_star_hi  # type: ignore[operator]


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [sw.Factor("a", (sw.Member("x", 1.0, 1.0),))],
        [sw.Factor("a", (sw.Member("x", 0.0, 1.0),)), sw.Factor("a", (sw.Member("y", 0, 1),))],
        [sw.Factor("a", (sw.Member("x", 0.0, 1.0),)), sw.Factor("b", (sw.Member("x", 0, 1),))],
        [sw.Factor("a", ())],
    ],
)
def test_a_design_that_cannot_run_is_refused(bad: list[sw.Factor]) -> None:
    with pytest.raises(ValueError, match=r"factor|range|input|repeat"):
        sw.trajectories(bad, 2, 4, 1)


def test_levels_must_be_even() -> None:
    with pytest.raises(ValueError, match="even number of levels"):
        sw.delta(3)
