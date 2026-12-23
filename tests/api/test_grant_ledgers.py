"""Grant ledgers through the API on tests/fixtures/golden.py's synthetic site."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.core.test_grant_ledgers import terms
from tests.fixtures.golden import LENSES, block, client_on, new_site, run


def test_default_bytes_and_dated_scenario_on_the_synthetic_site(tmp_path: Path) -> None:
    client = client_on(tmp_path / "data", tmp_path / "home")
    site = new_site(client)
    params = {"mode": "fixed_offer", "supply_engine": "preview_only"}
    baseline = run(client, site, params)
    off = run(client, site, {**params, "assumptions": terms(instrument_scenario="none")})
    orch = client.app.state.services()[0]
    for lens in LENSES:
        name = f"block9@{lens}"
        assert block(client, baseline, name) == block(client, off, name)
        assert orch.read(baseline, name, "annual.parquet") == orch.read(off, name, "annual.parquet")
    selected = run(
        client,
        site,
        {
            **params,
            "assumptions": terms(
                loan_amount=10000, bridge_rate=0.1, loan_draw_year=0, loan_tenor_years=5
            ),
        },
    )
    for lens in LENSES:
        name = f"block9@{lens}"
        out = block(client, selected, name)
        assert out["status"] == "computed"
        scenario = out["toggles"]["instrument_scenario"]
        assert scenario["grant_receipt_by_year"] == [0, 40000, 10000] + [0] * 18
        table = client.get(f"/api/runs/{selected}/blocks/{name}/table/annual").json()["data"]
        assert table["grants_real_usd"][1:3] == [40000, 10000]
        assert table["instrument_loan_principal_real_usd"][1] == 10000
        assert table["instrument_loan_balance_real_usd"][1] == 0
        old = client.get(f"/api/runs/{baseline}/blocks/{name}/table/annual").json()["data"]
        assert table["capex_real_usd"] == old["capex_real_usd"]
        assert table["debt_draw_real_usd"] == old["debt_draw_real_usd"]
    rows = client.get(f"/api/runs/{selected}/assumptions").json()["rows"]
    user = next(row for row in rows if row["key"] == "ws07.grant_rate")
    assert user["tag"] == "user"
    missing = run(client, site, {**params, "assumptions": terms(grant_rate=None)})
    out = block(client, missing, "block9@investor")
    assert out["status"] == "not_computed"
    assert "ws07.grant_rate" in out["message"]


@pytest.mark.parametrize(
    "edits", [{}, {"ws07.grant_rate": None}, terms(instrument_scenario="none"), terms()]
)
def test_blank_user_contract_fields_preserve_csv_run_parameters(edits: dict[str, Any]) -> None:
    from gisele.api.assumptions import _row, apply_full, full_csv, param_tables
    from gisele.api.runner import RunParams

    base = RunParams(assumptions=edits)
    defaults, used = param_tables(edits, "private_local")["ws07"]
    rows = [
        _row(
            "ws07",
            key,
            used[key].value,
            default.value,
            default.unit,
            used[key].tag.value,
            "synthetic contract",
            used[key].basis,
            f"ws07.{key}" in edits,
            choices=default.choices,
        )
        for key, default in defaults.items()
    ]
    back, changed, errors = apply_full(full_csv(rows), base, rows)
    assert errors == []
    assert changed == []
    assert back.model_dump(mode="json") == base.model_dump(mode="json")
