"""The Bankability route (`gisele.api.bankability`): read only on a stored
run, the affordable column first, the grant rebuilt from the stored design and checked against the
stored headline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gisele.api import bankability as bank
from gisele.core.block9.model import BusinessInputs, offer_grant
from gisele.core.block9.rate_scenarios import BASIS_FILE, financial_basis
from gisele.data import layout
from tests.core.test_block9 import TARIFF, _costs, _demand
from tests.fixtures import golden


def _inputs(tariff: float, assumptions: dict[str, Any] | None = None) -> BusinessInputs:
    return BusinessInputs(
        site_id="fixed-design",
        demand=_demand(),
        costs=_costs(),
        offer_tariff_usd_kwh=tariff,
        assumptions=assumptions,
    )


def _stored(
    tariff: float,
    status: str = "never_meet",
    grant: bool = True,
    assumptions: dict[str, Any] | None = None,
) -> dict[str, bytes]:
    """The affordability step's files as a run stores them: its output with the affordable point and
    the design behind it."""
    inp = _inputs(tariff, assumptions)
    g = offer_grant(inp)
    assert g is not None
    point: dict[str, Any] = {"tariff_usd_kwh": tariff}
    if grant:
        point["grant_per_connection_usd"] = g["per_connection_usd"]
    out = {"status": status, "at_affordable": point, "fixed_point": {"tariff_usd_kwh": 0.9}}
    return {"output.json": json.dumps(out).encode(), BASIS_FILE: financial_basis(inp)}


def reader(files: dict[tuple[str, str], dict[str, bytes]]) -> bank.Reader:
    def read(step: str, lens: str, name: str) -> bytes | None:
        return files.get((step, lens), {}).get(name)

    return read


T = TARIFF.household * 1.5


def test_the_affordable_column_leads_and_the_grant_is_rebuilt_exactly() -> None:
    files = {
        ("affordability", "investor"): _stored(T),
        ("affordability", "planner"): _stored(T),
    }
    out = bank.answer(reader(files), "MOZ", {"country": "Mozambique"})
    assert out["status"] == "computed" and out["lens"] == "investor"
    assert out["check"]["matches"] is True
    assert out["check"]["rebuilt_grant_per_connection_usd"] == pytest.approx(
        out["headline"]["grant_per_connection_usd"], abs=0.011
    )
    col = out["columns"]["affordable"]
    assert col["status"] == "computed" and col["tariff_usd_kwh"] == pytest.approx(T)
    assert col["b_support"]["at_wacc"]["grant_per_connection_usd"] == pytest.approx(
        out["headline"]["grant_per_connection_usd"], abs=0.011
    )
    assert out["headline"]["planner_grant_per_connection_usd"] is not None
    assert out["columns"]["cost_covering"]["status"] == "never_meet"
    assert [r["topic"] for r in out["country"]["rules"]] == [
        "Tariff",
        "Tariff review",
        "Grid arrival",
        "Grant drawdown",
    ]
    assert "stresses rescale" in " ".join(out["notes"]).lower()


def test_the_cost_covering_column_reads_its_stored_design_or_says_why_it_is_empty() -> None:
    meet = _stored(T, status="fixed_point")
    files = {("affordability", "investor"): meet}
    out = bank.answer(reader(files), "MOZ", {})
    assert out["columns"]["cost_covering"] == {
        "status": "not_stored",
        "tariff_usd_kwh": 0.9,
        "message": "Price and uptake meet here, but this run did not store the design there. "
        "Run the study again to fill this column.",
    }
    meet[bank.COST_COVERING_FILE] = financial_basis(_inputs(0.9))
    col = bank.answer(reader(files), "MOZ", {})["columns"]["cost_covering"]
    assert col["status"] == "computed" and col["tariff_usd_kwh"] == pytest.approx(0.9)


def test_the_route_reads_the_cost_covering_design_under_the_steps_own_name() -> None:
    """The file the affordability step writes where price and uptake meet is the one the route
    reads: one name, the step's."""
    from gisele.api import affordability as aff

    assert bank.COST_COVERING_FILE is aff.COST_COVERING_FILE == "cost_covering_finance.json"


def test_a_run_without_the_design_is_unavailable_and_says_so() -> None:
    files = {("affordability", "investor"): {"output.json": b'{"status": "fixed_point"}'}}
    out = bank.answer(reader(files), "MOZ", {})
    assert out["status"] == "unavailable" and "Run the study again" in out["message"]
    assert "columns" not in out and out["benchmarks"]


def test_a_point_stored_before_has_no_grant_to_check() -> None:
    files = {("affordability", "investor"): _stored(T, grant=False)}
    check = bank.answer(reader(files), "MOZ", {})["check"]
    assert check["stored_before_grant"] is True and check["matches"] is False


def test_the_editable_terms_are_a_what_if_and_change_the_loan_only() -> None:
    files = {("affordability", "investor"): _stored(T)}
    base = bank.answer(reader(files), "MOZ", {})
    edited = bank.answer(reader(files), "MOZ", {}, {"dscr": "1.3", "tenor_years": "7"})
    assert edited["assumptions"]["dscr_sizing"]["tag"] == "user"
    assert edited["assumptions"]["tenor_years"]["value"] == 7
    a, b = base["columns"]["affordable"], edited["columns"]["affordable"]
    assert (
        a["a_returns"] == b["a_returns"] and a["b_support"]["at_wacc"] == b["b_support"]["at_wacc"]
    )
    assert b["d_debt"]["terms"]["dscr"] == 1.3 and b["d_debt"]["terms"]["tenor_years"] == 7
    with pytest.raises(ValueError, match="hard or local"):
        bank.overrides_of({"currency": "euro"})


def test_a_local_loan_where_the_country_has_no_lending_rate_is_refused() -> None:
    files = {("affordability", "investor"): _stored(T)}
    out = bank.answer(reader(files), "MOZ", {}, {"currency": "local"})
    assert out["status"] == "refused" and "local lending rate" in out["message"]
    ok = bank.answer(
        reader(files), "MOZ", {"local_lending_rate_real": "0.15"}, {"currency": "local"}
    )
    assert ok["columns"]["affordable"]["d_debt"]["terms"]["rate_real"] == 0.15


@pytest.mark.parametrize(
    "query",
    [
        {"dscr": "0.5"},
        {"dscr": "nan"},
        {"tenor_years": "-2"},
        {"tenor_years": "7.5"},
        {"rate_real": "inf"},
        {"gearing_cap": "5"},
        {"gearing_cap": "x"},
    ],
)
def test_the_overrides_refuse_a_term_out_of_bounds(query: dict[str, str]) -> None:
    """The same bounds inside the module, so a kept answer's caller is covered too."""
    with pytest.raises(ValueError, match="must be"):
        bank.overrides_of(query)


def test_a_run_carrying_its_own_support_keeps_the_headline_and_names_the_support() -> None:
    """The community operating model carries block 9's 50% capital grant. The self-check and B's
    headline are both the grant on the case as stored, so they agree; the whole support from none is
    beside it, larger, and the run's own grant is named."""
    stored = _stored(T, assumptions={"block9.operating_model": "community"})
    out = bank.answer(reader({("affordability", "investor"): stored}), "MOZ", {})
    assert out["check"]["matches"] is True
    b = out["columns"]["affordable"]["b_support"]
    assert b["at_wacc"]["grant_per_connection_usd"] == pytest.approx(
        out["headline"]["grant_per_connection_usd"], abs=0.011
    )
    assert b["run_support"]["carried"] is True
    assert (
        b["before_support_at_wacc"]["grant_per_connection_usd"]
        > b["at_wacc"]["grant_per_connection_usd"]
    )


def test_other_countries_read_the_country_tables_rules() -> None:
    row = {
        "framework": "Regulations 2026",
        "tariff_basis": "Cost-reflective",
        "grid_arrival_rule": "",
    }
    panel = bank.country_panel("NGA", row)
    assert [r["topic"] for r in panel["rules"]] == ["Framework", "Tariff"]
    assert all(r["source"] == "country table" for r in panel["rules"])


def test_block8s_groups_become_shares_of_the_build() -> None:
    b8 = {
        "capex": {
            "by_group": {
                "network": {"value": 300.0, "note": "Distribution network"},
                "site": {"value": 100.0, "note": "Power house and site"},
            }
        }
    }
    assert bank.capex_groups(b8) == {"Distribution network": 300.0, "Power house and site": 100.0}
    assert bank.capex_groups(None) == {}


def test_the_route_reads_a_stored_run_and_writes_nothing(tmp_path: Path) -> None:
    client = golden.client_on(tmp_path / "data", tmp_path / "home")
    site = golden.new_site(client)
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    run = "r_bank"
    registry.create_run(run, site, "key", "test", "v", "unknown", 0, {}, "")
    registry.set_run_status(run, "done")
    for lens in ("investor", "planner"):
        for name, data in _stored(T).items():
            orch.runs.put_bytes(layout.run_file(run, f"affordability@{lens}", name), data)
    before = sorted(orch.runs.list(layout.run_file(run, "")))
    r = client.get(f"/api/runs/{run}/bankability", params={"dscr": 1.5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "computed" and body["check"]["matches"] is True
    assert body["columns"]["affordable"]["d_debt"]["terms"]["dscr"] == 1.5
    after = sorted(orch.runs.list(layout.run_file(run, "")))
    assert before == after
    assert client.get("/api/runs/r_missing/bankability").status_code == 404
    # every term bounded and finite: a clear 422, never a
    # 200 with null loan figures
    for bad in (
        {"currency": "euro"},
        {"dscr": 0.5},
        {"dscr": "nan"},
        {"tenor_years": -2},
        {"tenor_years": 41},
        {"rate_real": "inf"},
        {"rate_real": -1},
        {"gearing_cap": 5},
        {"gearing_cap": "nan"},
    ):
        r = client.get(f"/api/runs/{run}/bankability", params=bad)
        assert r.status_code == 422, (bad, r.status_code)
    edge = client.get(f"/api/runs/{run}/bankability", params={"dscr": 1.0, "gearing_cap": 1.0})
    assert edge.status_code == 200


def test_the_default_answer_is_kept_and_a_what_if_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a hosted image (a deploy's commit set), the default answer of a
    done run is kept under `answer-cache/`; a what-if is answered and never kept; a stored
    file the store failed to give is a hole, so that answer is not kept either."""
    from gisele.api import report_cache as rc
    from gisele.data.storage import StoreError

    monkeypatch.setenv("GISELE_GIT_SHA", "b" * 40)
    client = golden.client_on(tmp_path / "data", tmp_path / "home")
    site = golden.new_site(client)
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    run = "r_bank"
    registry.create_run(run, site, "key", "test", "v", "unknown", 0, {}, "")
    registry.set_run_status(run, "done")
    for lens in ("investor", "planner"):
        for name, data in _stored(T).items():
            orch.runs.put_bytes(layout.run_file(run, f"affordability@{lens}", name), data)

    def kept() -> list[str]:
        return sorted(orch.runs.list(f"{rc.ANSWERS_PREFIX}/{run}/"))

    real_read = orch.read
    failed: list[str] = []

    def flaky(rid: str, step: str, *parts: str) -> bytes:
        if not failed and step == "affordability@planner":
            failed.append(step)
            raise StoreError("a read that timed out once")
        return bytes(real_read(rid, step, *parts))

    monkeypatch.setattr(orch, "read", flaky)
    url = f"/api/runs/{run}/bankability"
    blank = {"dscr": ""}  # a blank term is the route's 422, with or without a kept copy
    assert client.get(url, params=blank).status_code == 422
    first = client.get(url)
    assert first.status_code == 200 and failed == ["affordability@planner"]
    assert kept() == []  # the planner's figure was lost to the store: sent, not kept
    whole = client.get(url)
    assert whole.status_code == 200 and len(kept()) == 1
    assert client.get(url, params={"x": 1}).content == whole.content  # one copy
    assert client.get(url, params=blank).status_code == 422
    what_if = client.get(url, params={"dscr": 1.5})
    assert what_if.status_code == 200 and len(kept()) == 1
    assert what_if.json()["columns"]["affordable"]["d_debt"]["terms"]["dscr"] == 1.5


def _lens_files(lens: str, **kw: Any) -> dict[str, bytes]:
    """A lens's affordability files as a run stores them, on block 9's own test inputs: the
    affordable point with the grant and the cost-reflective tariff, and the design."""
    from gisele.core.block9.model import run_business
    from tests.core.test_block9 import _inputs as b9_inputs

    inp = b9_inputs(lens=lens, **kw)
    out = run_business(inp)  # type: ignore[arg-type]
    b9 = out if isinstance(out, dict) else out.model_dump()
    g = offer_grant(inp)  # type: ignore[arg-type]
    assert g is not None
    point = {
        "tariff_usd_kwh": inp.offer_tariff_usd_kwh,  # type: ignore[attr-defined]
        "grant_per_connection_usd": g["per_connection_usd"],
        "cost_reflective_usd_kwh": round(b9["tariffs"]["cost_reflective"]["tariff_usd_kwh"], 5),
    }
    output = {"status": "never_meet", "at_affordable": point}
    return {"output.json": json.dumps(output).encode(), BASIS_FILE: financial_basis(inp)}  # type: ignore[arg-type]


def test_the_lens_gap_reads_both_lenses_stored_designs_and_gives_back_their_figures() -> None:
    public = {"assumptions": {"block9.operating_model": "public"}, "block8_model": "private_local"}
    files = {
        ("affordability", "investor"): _lens_files("investor"),
        ("affordability", "planner"): _lens_files("planner", **public),
    }
    bank._lens_gap.cache_clear()
    out = bank.answer(reader(files), "MOZ", {})
    lg = out["lens_gap"]
    assert lg["status"] == "computed"
    for name in ("grant_per_connection_usd", "cost_covering_usd_kwh"):
        assert lg[name]["ends_match"] is True and lg[name]["explained"] is True, name
    stored = json.loads(files[("affordability", "planner")]["output.json"])["at_affordable"]
    assert lg["grant_per_connection_usd"]["planner"] == stored["grant_per_connection_usd"]
    assert lg["cost_covering_usd_kwh"]["planner"] == stored["cost_reflective_usd_kwh"]
    lg["grant_per_connection_usd"]["parts"].clear()  # a caller's change never reaches the kept one
    again = bank.answer(reader(files), "MOZ", {}, {"dscr": "1.5"})["lens_gap"]
    assert bank._lens_gap.cache_info().hits == 1
    assert len(again["grant_per_connection_usd"]["parts"]) == 5


def test_a_run_without_the_planner_design_has_no_lens_gap() -> None:
    files = {("affordability", "investor"): _stored(T)}
    lg = bank.answer(reader(files), "MOZ", {})["lens_gap"]
    assert lg["status"] == "unavailable" and "planner design" in lg["message"]
