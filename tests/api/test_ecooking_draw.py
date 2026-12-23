"""Neither moves a load, a size or a cost; off, neither appears."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.runner import BlockOutput, _Raw, ecooking_inputs
from gisele.core.canonical import canonical_json
from gisele.data.adapters import MEMO
from tests.core.test_block3_cooking import ON as CORE_ON
from tests.core.test_block3_cooking import _run as _demand
from tests.fixtures import synthetic
from tests.fixtures.golden import LENSES, new_site
from tests.fixtures.golden import block as _block
from tests.fixtures.golden import run as _run

# the module's fixture makes two full runs, and pytest-timeout counts it against the first test's
# 600 s: 147 s locally, 3 to 5 min on CI, and past 600 s on a slow runner, so the file has the room
# test_assumptions.py gives its own heavy fixture
pytestmark = pytest.mark.timeout(1200)

COOK = {"block3.ecooking": True, "block3.ecooking_takeup_preset": "appliance_finance"}
BOTH = {**COOK, "block3.ecooking_power_allowance": True, "block6.ecooking_draw_check": True}


@pytest.fixture(scope="module")
def client() -> TestClient:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="ecooking_draw_"))
    ctx = synthetic.build(tmp / "data")
    return TestClient(create_app(profile="test", ctx=ctx, home=tmp / "home"))


@pytest.fixture(scope="module")
def runs(client: TestClient) -> tuple[str, str]:
    site = new_site(client)
    return _run(client, site, {"assumptions": COOK}), _run(client, site, {"assumptions": BOTH})


def test_the_allowance_changes_the_words_not_the_demand(
    client: TestClient, runs: tuple[str, str]
) -> None:
    cook, both = runs
    a, b = _block(client, cook, "block3"), _block(client, both, "block3")
    assert a["ecooking"]["status"] == "computed"
    assert a["ecooking"]["device"]["capability"].startswith("not assessed")
    assert "allowance" not in a["ecooking"]
    assert b["ecooking"]["device"]["capability"].startswith("assessed: by allowance")
    assert b["ecooking"]["allowance"]["status"] == "granted"
    assert a["bundles"] == b["bundles"]


def test_each_lens_reports_the_draw_beside_the_same_plant(
    client: TestClient, runs: tuple[str, str]
) -> None:
    cook, both = runs
    part = _block(client, both, "block3")["bundles"]["central"]["ecooking"]["participants"]
    for lens in LENSES:
        # the share of households the lens's connection cost cap keeps, 1 where it is off
        cap = _block(client, both, f"block7_connect@{lens}")
        kept = (
            (cap.get("kept_share") or {}).get("households", 1.0)
            if cap.get("status") == "computed"
            else 1.0
        )
        a = _block(client, cook, f"block6@{lens}")
        b = _block(client, both, f"block6@{lens}")
        assert "ecooking_draw" not in a and "ecooking_draw_check" not in a["parameters"]
        for k in ("sizes", "energy_kwh", "npc", "lcoe_usd_kwh", "power_floor"):
            assert a[k] == b[k], (lens, k)
        rec = b["ecooking_draw"]
        assert rec["status"] in ("within", "above_inverter", "above_firm"), (lens, rec)
        # the P50 participants the cap keeps, each cooker at 1 kW, all at once
        assert rec["participants"]["value"] == pytest.approx(part["value"] * kept, abs=1e-3)
        assert rec["draw_kw"]["value"] == pytest.approx(rec["participants"]["value"], abs=1e-3)
        assert rec["inverter_kw"]["value"] == pytest.approx(
            b["sizes"]["battery_inverter_kw"]["value"], abs=1e-3
        )
        assert (rec["flag"] is None) == (rec["status"] == "within")


def test_block_6_reads_the_same_cooking_from_a_computed_or_a_cached_block_3() -> None:
    def state(output: object) -> SimpleNamespace:
        return SimpleNamespace(
            results={"block3": BlockOutput(output=output)},  # type: ignore[arg-type]
            params=SimpleNamespace(bundles=("central",)),
        )

    computed = _demand(CORE_ON)
    cached = _Raw(json.loads(canonical_json(computed)))
    a, b = ecooking_inputs(state(computed)), ecooking_inputs(state(cached))  # type: ignore[arg-type]
    assert a == b and a is not None
    assert a["status"] == "computed" and a["device_kw"] == 1.0 and a["device_tag"] == "proxy"
    part = json.loads(canonical_json(computed.bundles["central"].ecooking["participants"]))
    assert a["participants"] == part["value"] and a["participants_tag"] == "default"
    # cooking off: nothing to read, from either form
    off = _demand()
    assert ecooking_inputs(state(off)) is None  # type: ignore[arg-type]
    assert ecooking_inputs(state(_Raw(json.loads(canonical_json(off))))) is None  # type: ignore[arg-type]
