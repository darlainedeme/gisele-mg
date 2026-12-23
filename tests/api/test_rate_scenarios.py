"""The optional finance leaf needs no upstream result while off."""

from types import SimpleNamespace

from gisele.api.rate_scenarios import block9_rates
from gisele.api.runner import BlockOutput, RunParams, _Raw
from gisele.core import graph
from gisele.core.block9.model import BusinessInputs
from gisele.core.block9.rate_scenarios import (
    BASIS_FILE,
    OFFER_FILE,
    financial_basis,
    rate_scenarios,
)
from tests.core.test_block9 import TARIFF, _costs, _demand

# the table is on by default; this one has the user's own country rate filled too
ON = RunParams(assumptions={"ws10.country_rate_real": 0.13})


def _basis(tariff: float) -> bytes:
    return financial_basis(
        BusinessInputs(
            site_id="fixed-design", demand=_demand(), costs=_costs(), offer_tariff_usd_kwh=tariff
        )
    )


def _state(files: dict[str, bytes], params: RunParams = ON) -> SimpleNamespace:
    return SimpleNamespace(
        params=params, results={"affordability": BlockOutput(output=_Raw({}), files=files)}
    )


def test_off_reads_no_design_and_only_block9_finance_is_rekeyed() -> None:
    off = RunParams(assumptions={"ws10.rate_scenarios_enabled": False})
    state = SimpleNamespace(params=off, results={})
    assert block9_rates(state).output.model_dump() == {"status": "off"}
    for key in ("ws10.rate_scenarios_enabled", "ws10.country_rate_real"):
        assert graph.readers(key) == ["block9_rates"]
        assert graph.reruns(key) == ["block9_rates"]


def test_by_default_the_table_is_on_with_the_four_rates_on_both_designs() -> None:
    affordable, offer = _basis(TARIFF.household), _basis(0.8 * TARIFF.household)
    files = {BASIS_FILE: affordable, OFFER_FILE: offer}
    out = block9_rates(_state(files, RunParams())).output.model_dump()
    assert out["status"] == "computed"
    assert out == rate_scenarios(affordable, offer)
    ids = ["planner", "flat", "investor", "stress"]
    assert [r["id"] for r in out["rows"]] == [r["id"] for r in out["offer"]["rows"]] == ids


def test_no_design_at_all_is_unavailable_without_sizing() -> None:
    assert block9_rates(_state({})).output.model_dump() == {
        "status": "unavailable",
        "message": "No affordable-tariff or offer design.",
    }


def test_both_designs_are_rescored_from_their_sidecars() -> None:
    affordable, offer = _basis(TARIFF.household), _basis(0.8 * TARIFF.household)
    out = block9_rates(_state({BASIS_FILE: affordable, OFFER_FILE: offer})).output.model_dump()
    assert out["rows"][:-1] == rate_scenarios(affordable, offer)["rows"]
    assert [r["id"] for r in out["rows"]][-1] == "country"
    assert len(out["rows"]) == len(out["offer"]["rows"]) == 5


def test_the_offer_alone_still_gives_its_rows() -> None:
    offer = _basis(TARIFF.household)
    out = block9_rates(_state({OFFER_FILE: offer})).output.model_dump()
    assert out["status"] == "computed"
    assert out["rows"] == [] and len(out["offer"]["rows"]) == 5


def test_a_stored_affordable_sidecar_without_an_offer_one_keeps_its_rows() -> None:
    # runs stored before block9_rates/2 kept only the affordable design's sidecar
    affordable = _basis(TARIFF.household)
    out = block9_rates(_state({BASIS_FILE: affordable})).output.model_dump()
    assert len(out["rows"]) == 5 and out["offer"] is None
