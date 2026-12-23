"""1. Block 6's ageing ledger lists no battery replacement at the end of the project's last year,
where
   block 8 buys none, on both engines.
2. Blocks 6 and 7 report their network losses on the same year, the year the plant is sized for
   where it is set before the load (`ageing.plant_year`: year 20 with ageing on): block 7 reads
   that year's load against its design year's peak, as block 6 reads its losses.
"""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import ageing, mgpy_ageing
from gisele.core.block7 import network as nw

OFF = {"ws05.asset_ageing_enabled": False}
MID = {"ws05.asset_ageing_design": "mid_life"}


def test_no_battery_replacement_at_the_end_of_the_project_s_last_year() -> None:
    # calendar ageing alone: the cohort of year 1 reaches 0.80 at the end of years 10 and 20
    before = ageing.battery_cohorts({1: 100.0}, [1.0] * 20)
    assert [r["year"] for r in before["replacements"]] == [10, 20]
    after = ageing.battery_cohorts({1: 100.0}, [1.0] * 20, horizon=20)
    assert [r["year"] for r in after["replacements"]] == [10]
    last = after["annual"][-1]["cohorts"][0]
    assert last["soh"] == pytest.approx(ageing.REPLACE_SOH) and last["replace"] is False
    # every year before the last reads the same health either way
    for a, b in zip(before["annual"], after["annual"], strict=True):
        assert a["usable_kwh"] == pytest.approx(b["usable_kwh"])
    # a replacement before the last year stays, and block 8's rule is the same: 0 < year < horizon
    assert all(0 < r["year"] < 20 for r in after["replacements"])


def test_microgridspy_s_ledger_takes_its_last_modelled_year_as_the_horizon() -> None:
    years = 20
    main = {
        "years_steps": [(y, 1) for y in range(1, years + 1)],
        "battery_wh": {1: 100_000.0},
        "pv_units": {1: 10.0},
        "series": {"discharge": [[1_000.0]] * years},
    }
    out = mgpy_ageing.ledger(main, 1.0, ageing.CALENDAR_YEARS, ageing.CYCLE_LIFE)
    assert [r["year"] for r in out["replacements"]] == [10]
    assert not any(c["replace"] for c in out["annual"][-1]["cohorts"])


@pytest.mark.parametrize(
    ("years", "ws05", "named", "expected"),
    [
        (range(1, 21), {}, "auto", 20),  # the release: ageing on, its year-20 basis
        (range(1, 16), {}, "auto", 15),  # a shorter project: its last year
        (range(1, 21), {}, 7, 20),  # ageing's year 20 overrides a named design year
        (range(1, 21), OFF, "auto", None),  # the year of largest demand, block 7's own
        (range(1, 21), OFF, 7, 7),
        (range(1, 21), MID, "auto", None),
        (range(1, 21), MID, 7, 7),
        (range(1, 21), OFF, 30, None),  # a named year outside the run is not taken
    ],
)
def test_the_plant_s_year(years: range, ws05: dict, named: object, expected: int | None) -> None:
    assert ageing.plant_year(list(years), ws05, named) == expected


def _hourly(peak: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return peak * (0.2 + 0.8 * rng.random(8760))


def test_block_7_reports_the_plant_s_year_as_block_6_reads_it() -> None:
    lk = {"peak": 2.0, "half": 0.6, "fifth": 0.1}
    design = _hourly(50.0, 1)  # block 7's design year, the peak
    year20 = _hourly(44.0, 2)  # the plant's year, lower under growth that falls
    ref = float(np.max(design))
    # block 6's year-20 losses (`runner.network_losses` without a flow reference)
    block6 = float(nw.load_losses_kw(lk, year20, ref).sum())
    out = nw._losses(lk, year20, None, ref, 20)
    assert out["annual_kwh"].value == pytest.approx(block6, abs=1e-3)
    assert "year 20" in str(out["annual_kwh"].note)
    assert out["share"].value == pytest.approx(block6 / float(year20.sum()), abs=1e-6)
    # with the flows' own load as the reference, the same
    flow = 47.0
    with_flow = nw._losses(lk, year20, flow, ref, 20)
    assert with_flow["annual_kwh"].value == pytest.approx(
        float(nw.load_losses_kw(lk, year20, flow).sum()), abs=1e-3
    )
    # without the plant's year, as before: the design year's own load and note
    own = nw._losses(lk, design, None)
    assert own["annual_kwh"].value == pytest.approx(
        float(nw.load_losses_kw(lk, design, ref).sum()), abs=1e-3
    )
    assert own["annual_kwh"].note == "three power flows on the load's own year"
