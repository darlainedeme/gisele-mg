"""Local or imported, a per-line flip and a local-content slider.

`catalogue.<id>.bought` flips a line imported or local; `block8.local_content_share` buys
that share of each imported hardware line locally, paying VAT and no duty. Both are edits:
unset, every line is as the catalogue says and block 8 is the default's bytes. The fixture's
imported hardware is USD 22,850 at 5% duty (USD 1,142.50) and 10% VAT."""

from __future__ import annotations

import dataclasses
import json

import pytest

from gisele.core.block8.costing import SOLAR_LINES, CostResult, Taxes, run_costs
from gisele.core.costs import apply_edits
from tests.core.test_block8 import CATALOGUE, NO_AGEING, _inputs, _line, _v


def _dump(r: CostResult) -> str:
    return json.dumps(r.model_dump(mode="json"), sort_keys=True)


def _flip(**flags: str) -> CostResult:
    cat = apply_edits(CATALOGUE, {f"catalogue.{k}.bought": v for k, v in flags.items()})
    return run_costs(_inputs(asset_ageing=NO_AGEING, catalogue=cat))


def _slider(share: float | None, **kw: object) -> CostResult:
    a = {} if share is None else {"block8.local_content_share": share}
    return run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=a, **kw))


def test_neither_edit_is_mains_bytes_and_stays_out() -> None:
    plain = run_costs(_inputs(asset_ageing=NO_AGEING))
    assert _line(plain, "import_duty") == 1142.5
    out = plain.model_dump(mode="json")
    assert "block8.local_content_share" not in json.dumps(out["parameters"])
    assert "local_content_share" not in out["parameters"]
    assert all("bought_tag" not in x for x in out["capex_lines"])


def test_flipping_an_imported_line_local_removes_its_duty_and_keeps_its_vat() -> None:
    plain = run_costs(_inputs(asset_ageing=NO_AGEING))
    local = _flip(pv_module="local")
    assert _line(plain, "import_duty") - _line(local, "import_duty") == pytest.approx(100.0)
    # its VAT stays: only the VAT on the duty goes
    assert _line(plain, "vat") - _line(local, "vat") == pytest.approx(10.0, abs=0.011)
    row = next(x for x in local.capex_lines if x.line == "pv_module")
    assert row.bought == "local" and row.bought_tag == "user"
    # flipping it back to the catalogue's own flag is no edit: the default's bytes
    assert _dump(_flip(pv_module="imported")) == _dump(plain)


def test_a_line_flipped_imported_pays_duty_on_its_hardware_part() -> None:
    plain = run_costs(_inputs(asset_ageing=NO_AGEING))
    imp = _flip(pole_wood_9m="imported")  # USD 2,500 of wooden poles, local in the catalogue
    assert _line(imp, "import_duty") - _line(plain, "import_duty") == pytest.approx(125.0)
    assert _line(imp, "vat") - _line(plain, "vat") == pytest.approx(12.5, abs=0.011)


def test_the_slider_at_0_is_main_at_1_no_duty_and_halfway_half() -> None:
    plain = run_costs(_inputs(asset_ageing=NO_AGEING))
    assert _dump(_slider(0.0)) == _dump(plain)
    assert _line(_slider(1.0), "import_duty") == 0.0
    half = _slider(0.5)
    assert _line(half, "import_duty") == pytest.approx(571.25, abs=0.011)
    assert _line(plain, "vat") - _line(half, "vat") == pytest.approx(57.125, abs=0.011)
    assert half.parameters["local_content_share"].value == 0.5
    # the lines themselves don't move
    for x in plain.capex_lines:
        if x.group not in ("taxes", "soft"):
            assert _line(half, x.line) == x.amount_usd.value


def test_the_solar_exemption_holds_whatever_the_flip_or_the_slider() -> None:
    ex = Taxes(vat=_v(0.10), duty=_v(0.05), solar_exemption=_v(True))
    cat = apply_edits(CATALOGUE, {"catalogue.pv_module.bought": "local"})
    a = run_costs(_inputs(asset_ageing=NO_AGEING, taxes=ex))
    b = run_costs(_inputs(asset_ageing=NO_AGEING, taxes=ex, catalogue=cat))
    # the modules were untaxed already: flipping them changes nothing
    for line in ("import_duty", "vat"):
        assert _line(a, line) == pytest.approx(_line(b, line), abs=0.011)
    solar = sum(_line(a, x) for x in SOLAR_LINES if any(c.line == x for c in a.capex_lines))
    imported_hw = 22850.0 - solar  # the solar lines pay no duty
    s = run_costs(
        _inputs(asset_ageing=NO_AGEING, taxes=ex, assumptions={"block8.local_content_share": 0.5})
    )
    assert _line(s, "import_duty") == pytest.approx(0.05 * imported_hw * 0.5, abs=0.011)


def test_the_public_project_switch_still_removes_everything() -> None:
    a = {"block8.tax_exempt": True, "block8.local_content_share": 0.3}
    r = run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=a))
    assert _line(r, "import_duty") == 0.0 and _line(r, "vat") == 0.0


def test_replacements_follow_the_slider() -> None:
    plain = run_costs(_inputs(asset_ageing=NO_AGEING))
    full = _slider(1.0)
    assert sum(x.amount_usd for x in full.replacements) < sum(
        x.amount_usd for x in plain.replacements
    )


def test_the_drawer_lists_the_slider_and_a_set_reads_back() -> None:
    from gisele.api import assumptions as asm

    rows = {
        f"{p}.{n}": d for p, (dflt, _) in asm.param_tables({}, "private_local").items()
        for n, d in dflt.items()
    }  # fmt: skip
    assert rows["block8.local_content_share"].value is None
    text = "key,value\nblock8.local_content_share,0.4\ncatalogue.pv_module.bought,local\n"
    back = asm.import_set(text)
    assert back["errors"] == []
    assert back["assumptions"] == {
        "block8.local_content_share": 0.4,
        "catalogue.pv_module.bought": "local",
    }


def test_an_unknown_flag_is_ignored() -> None:
    plain = run_costs(_inputs(asset_ageing=NO_AGEING))
    assert _dump(_flip(pv_module="smuggled")) == _dump(plain)
    assert dataclasses.replace(CATALOGUE["pv_module"]).bought == "imported"
