"""1. Blocks 6 and 7 report their network losses on the same year, year 20, the year the plant is
   sized for, to 0.01%: block 6 reads block 7's loss levels unrounded; block 9 prices the same
   kWh.
2. Block 6's ageing ledger lists only the battery replacements block 8 buys: none at the end of the
   project's last year.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import network_run as nr
from gisele.api.app import create_app
from gisele.core import graph
from gisele.data.adapters import MEMO
from tests.api.test_api_runs import SITE, _post, _wait
from tests.fixtures import synthetic


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("losses_year_data"))
    return TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("losses_year_home"))
    )


def test_the_kept_design_s_key_follows_the_plant_s_year(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block 7's kept design reports its losses on the plant's year, so its key carries the year:
    a change of the ageing switches or of block 6's design year re-runs it."""
    from types import SimpleNamespace

    from gisele.api.runner import RunParams
    from gisele.core.block7.network import Lifetime

    class _Kept:
        def design(self, table: Any) -> dict[str, Any]:
            return {"kind": "mv_lv"}

    monkeypatch.setattr(nr, "candidates", lambda state: {})
    monkeypatch.setattr(nr, "life_for", lambda state: Lifetime(1.0, 1.0, {}, 40.0))
    monkeypatch.setattr(nr, "choose", lambda table, life: _Kept())
    state = SimpleNamespace(params=RunParams())
    monkeypatch.setattr(nr, "losses_year", lambda s: 20)
    assert nr.chosen_design(state) == {"kind": "mv_lv", "losses_year": 20}
    monkeypatch.setattr(nr, "losses_year", lambda s: None)
    assert nr.chosen_design(state) == {"kind": "mv_lv"}
    keys = ("ws05.asset_ageing_enabled", "ws05.asset_ageing_design", "block6.design_year")
    for key in keys:
        assert "block7_chosen" in graph.reruns(key, "preview"), key


def _get(client: TestClient, run_id: str, block: str, lens: str) -> Any:
    return client.get(f"/api/runs/{run_id}/blocks/{block}?lens={lens}").json()


def test_blocks_6_and_7_report_year_20_s_losses_and_the_ledger_matches_block_8(
    client: TestClient,
) -> None:
    site_id = _post(client, SITE, name="village", auto_run=False)["site"]["site_id"]
    run_id = client.post("/api/runs", json={"site_id": site_id, "params": {}}).json()["run_id"]
    assert _wait(client, run_id)["run"]["status"] == "done"
    checked = 0
    for lens in graph.LENSES:
        b6, b7, b8, b9 = (
            _get(client, run_id, b, lens) for b in ("block6", "block7", "block8", "block9")
        )
        assert b6["design_year"] == 20
        # the ledger lists what block 8 buys: nothing at the end of the last year
        ledger = b6["fuel"]["asset_ageing"]
        horizon = len(ledger["annual"])
        listed = [int(r["year"]) for r in ledger["replacements"]]
        bought = [int(r["year"]) for r in b8["replacements"] if r["component"] == "battery"]
        assert all(0 < y < horizon for y in listed), listed
        assert listed == bought, lens
        if b7["status"] != "computed":
            continue
        # the case the fix is for: block 7 designs on its own year, before year 20
        assert int(b7["connected_set"]["design_year"]) < 20
        lost7 = b7["losses"]["annual_kwh"]
        assert "year 20" in lost7["note"]
        lost6 = b6["network_losses"]["annual_kwh"]["value"]
        assert lost6 == pytest.approx(lost7["value"], rel=1e-4), lens
        assert b9["technical_losses"]["annual_kwh"] == pytest.approx(lost6, abs=0.1)
        checked += 1
    assert checked, "block 7 designed no network on the synthetic site"
