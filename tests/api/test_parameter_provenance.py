from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app


def test_parameter_paths_join_to_registered_keys_without_guessing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    monkeypatch.setattr(registry, "get_run", lambda _: {"iso3": "MOZ"})
    threshold = {"value": 0.5, "tag": "default", "unit": "share", "sources": []}
    body = json.dumps(
        {
            "parameters": {"hrea_threshold": threshold, "unregistered": threshold},
            "summary": {"hrea_threshold": threshold},
        }
    ).encode()

    def read(run_id: str, *path: str) -> bytes:
        assert run_id == "run-test" and path == ("block2", "output.json")
        return body

    monkeypatch.setattr(orch, "read", read)
    response = client.get("/api/runs/run-test/blocks/block2/parameter-provenance")
    assert response.status_code == 200
    rows = {tuple(row["path"]): row for row in response.json()["fields"]}
    hrea = rows["parameters", "hrea_threshold"]
    assert hrea["key"] == "block1.hrea_threshold" and hrea["unit"] == "share"
    assert hrea["source_status"] == "model choice" and hrea["reference"] is not None
    for path in (("summary", "hrea_threshold"), ("parameters", "unregistered")):
        assert rows[path]["key"] is None and rows[path]["source"] is None
        assert rows[path]["source_status"] == "not yet sourced"
    assert b"parameter-provenance" not in read("run-test", "block2", "output.json")


def test_cost_line_joins_only_when_its_catalogue_source_is_recorded() -> None:
    from gisele.api.parameter_provenance import fields

    output = {
        "catalogue": [{"id": "inverter"}],
        "capex_lines": [
            {
                "line": "inverter",
                "unit_cost": {
                    "value": 12,
                    "tag": "user",
                    "sources": ["cost-catalogue"],
                    "unit": "USD/kW",
                },
            },
            {
                "line": "inverter",
                "unit_cost": {"value": 12, "tag": "user", "sources": ["block3"], "unit": "USD/kW"},
            },
        ],
    }
    bound = fields("block8", output)
    assert len(bound) == 1 and bound[0]["key"] == "catalogue.inverter"
    assert bound[0]["path"] == ["capex_lines", "0", "unit_cost"]
    assert bound[0]["source"] is None and bound[0]["sources"] == ["cost-catalogue"]


def test_the_default_audit_binds_verified_citations_by_country_and_value() -> None:
    from gisele.api.parameter_provenance import assumption_evidence, fields

    value = {"value": 400, "unit": "V", "tag": "default"}
    block = {"parameters": {"wind_tie_lv_v": value}}
    record = fields("block6", block, "MOZ")[0]
    assert record["source"]["year"] == 2022 and record["reference"]["label"].endswith("p135")
    assert fields("block6", block, "KEN")[0]["source"] is None
    value["value"] = 230
    assert fields("block6", block, "MOZ")[0]["source_status"] == "not yet sourced"

    row = {"key": "country.diesel_usd_l", "unit": "USD/l", "tag": "default", "value": 1.82}
    cited = assumption_evidence(row, "MOZ")
    assert "ARENE" in cited["source_evidence"]["name"] and cited["source_status"] == "sourced"
    unverified = assumption_evidence({**row, "value": 1.8}, "MOZ")
    assert unverified["source_status"] == "not yet sourced"
    assert unverified["source_evidence"] is None
    # the row's own source is never overwritten: the drawer shows nothing new
    assert "source" not in row and "source" not in cited
    assert assumption_evidence({**row, "source": "default"}, "MOZ")["source"] == "default"
    assert assumption_evidence({**row, "tag": "user"}, "MOZ") == {**row, "tag": "user"}


def test_the_api_and_the_page_read_the_same_audit() -> None:
    """The API packages the audit table the Assumptions drawer reads, byte for byte, so the two can
    never say different things about a key."""
    root = Path(__file__).resolve().parents[2]
    api = root / "packages/api/src/gisele/api/default_source_audit.csv"
    web = root / "packages/web/src/content/sourceAudit.csv"
    assert api.read_bytes() == web.read_bytes()


def test_default_values_without_register_keys_can_carry_recorded_public_sources() -> None:
    from gisele.api.parameter_provenance import fields

    v = {"value": 2, "tag": "default", "sources": ["overture-buildings@2026-09-23"]}
    record = fields("some_older_step", {"table": [{"estimate": v}]})[0]
    assert record["key"] is None and record["source"]["year"] == 2026
    assert record["reference"]["url"].startswith("https://docs.overturemaps.org/")
    # An audited unverified key stays unverified even when a default has a source ID.
    reviewed = fields("block3", {"parameters": {"conn_price_mid": v}}, "MOZ")[0]
    assert reviewed["source"] is None and reviewed["source_status"] == "not yet sourced"


def test_the_resource_keys_cited_on_23_nov_bind_at_their_value_and_model_choices_say_so() -> None:
    """12 resource keys cite a source outside Mozambique as a proxy, at the value it holds; 11
    resource and grid keys are model choices; the rest stay not yet sourced."""
    from gisele.api.parameter_provenance import fields

    def one(name: str, v: object) -> dict[str, object]:
        return fields("block5", {"parameters": {name: {"value": v, "tag": "default"}}}, "MOZ")[0]

    cut_in = one("wind_cut_in_ms", 3.0)
    assert cut_in["source_status"] == "proxy"
    assert "2019 Cost of Wind Energy Review" in str(cut_in["source"]["name"])  # type: ignore[index]
    # the year is the report's, Dec 2020, not the year in its title
    assert cut_in["source"]["year"] == 2020  # type: ignore[index]
    residue = one("residue_recoverable_share", 0.25)
    assert residue["source_status"] == "proxy" and residue["source"]["year"] == 2014  # type: ignore[index]
    # another value is not what the source holds
    assert one("wind_cut_in_ms", 3.5)["source_status"] == "not yet sourced"
    assert one("hydro_share_looser", 0.33)["source_status"] == "proxy"
    assert one("m2_per_kwp", 8.0)["source_status"] == "proxy"
    # a model choice: the hydro scheme's head, 0 for none entered
    assert one("hydro_head_m", 0.0)["source_status"] == "model choice"
    # no source holds these figures yet
    for name, v in (
        ("road_clearance_m", 10.0),
        ("biogas_kwh_per_m3", 1.8),
        ("dwelling_setback_m", 50.0),
    ):
        assert one(name, v)["source_status"] == "not yet sourced", name


def test_each_cited_wind_row_states_its_figure() -> None:
    from gisele.api.parameter_provenance import fields

    def one(name: str, v: object) -> dict[str, object]:
        return fields("block5", {"parameters": {name: {"value": v, "tag": "default"}}}, "MOZ")[0]

    cut_in = one("wind_cut_in_ms", 3.0)
    assert "p. 38: 3 m/s, " in str(cut_in["source"]["name"])  # type: ignore[index]
    assert cut_in["source"]["year"] == 2020  # type: ignore[index]
    cut_out = one("wind_cut_out_ms", 25.0)
    assert cut_out["source_status"] == "proxy"
    assert "p. 1: 25 m/s, the Kodair KW20's cut-out" in str(cut_out["source"]["name"])  # type: ignore[index]
    assert cut_out["source"]["year"] == 2025  # type: ignore[index]


def test_the_finance_share_cites_each_checked_proxy_at_its_reviewed_value_only() -> None:
    """The finance share of the 255 values: four proxies whose locators were checked in the sources,
    the words for 1.3x, nine model choices, and the ratings whose source does not hold the figure
    left unsourced. No number moves: a citation shows only at the value reviewed."""
    from gisele.api.parameter_provenance import REVIEW_FINANCE, assumption_evidence

    def at(key: str, value: float) -> dict:
        return assumption_evidence({"key": key, "value": value, "tag": "default"}, "MOZ")

    cov = at("block9.dscr_covenant", 1.3)
    assert cov["source_status"] == "proxy" and cov["reference"]["url"] == REVIEW_FINANCE
    assert (
        "the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public "
        in (cov["source_evidence"]["name"])
    )
    assert at("block9.dscr_covenant", 1.5)["source_status"] == "not yet sourced"
    package = at("block9.affordability_package_kwh_year", 365.0)
    assert package["source_status"] == "proxy" and package["source_evidence"]["year"] == 2015
    assert at("finance.debt_share", 0.6)["source_evidence"]["year"] == 2022
    assert at("finance.social_rate_real", 0.06)["source_evidence"]["year"] == 2025
    # CBN's moratorium, once its host opened: at 2 years only
    grace = at("block9.debt_grace_years", 2)
    assert grace["source_status"] == "proxy" and grace["source_evidence"]["year"] == 2020
    assert at("block9.debt_grace_years", 3)["source_status"] == "not yet sourced"
    # CrossBoundary 2020's sample portfolio, p. 40, Exhibit 21: at 10 years only
    tenor = at("block9.debt_tenor_years", 10)
    assert tenor["source_status"] == "proxy" and tenor["source_evidence"]["year"] == 2020
    assert at("block9.debt_tenor_years", 7)["source_status"] == "not yet sourced"
    for key, value in (
        ("finance.cost_of_debt_real", 0.08),
        ("finance.cost_of_equity_real", 0.22),
        ("block9.utility_rate_real", 0.08),
        ("block9.dsra_months", 6.0),
        ("block9.capitalised_interest_years", 2),
    ):
        assert at(key, value)["source_status"] == "not yet sourced", key
    assert at("block9.arrival_year", 10)["source_status"] == "model choice"


def test_demand_and_network_keys() -> None:
    """AMDA's three regional benchmarks cite their page as a proxy, at the value each holds;
    five demand and network keys are model choices; a key whose source this environment could
    not open stays not yet sourced."""
    from gisele.api.parameter_provenance import fields

    def one(step: str, name: str, v: object) -> dict[str, object]:
        return fields(step, {"parameters": {name: {"value": v, "tag": "default"}}}, "MOZ")[0]

    residential = one("block3", "residential_kwh_month", {"ESA": 6.0, "WCA": 8.1})
    assert residential["source_status"] == "proxy"
    assert "Table 7, p. 51" in str(residential["source"]["name"])  # type: ignore[index]
    assert residential["source"]["year"] == 2024  # type: ignore[index]
    assert (
        one("block4", "amda_commercial_kwh_month", {"ESA": 13.1, "WCA": 39.8})["source_status"]
        == "proxy"
    )
    assert one("block8", "typical_connections", 209.0)["source_status"] == "proxy"
    # another value is not what the source holds
    assert one("block3", "residential_kwh_month", {"ESA": 6.5, "WCA": 8.1})["source_status"] == (
        "not yet sourced"
    )
    assert one("block8", "typical_connections", 300.0)["source_status"] == "not yet sourced"
    for step, name, v in (
        ("block3", "instalment_wtp_multiplier", 1.5),
        ("block3", "landlord_factor", 0.7),
        ("block3", "conn_top", 0.95),
        ("block3", "plateau", 0.8),
        ("block7", "v_min_pu", 0.94),
    ):
        assert one(step, name, v)["source_status"] == "model choice", name
    # the network keys whose sources opened once their hosts were allowed
    assert one("block7", "motor_start_multiplier", 6.0)["source_status"] == "proxy"
    assert one("block7", "soft_starter_multiplier", 3.0)["source_status"] == "proxy"
    drop = one("block7", "drop_target_m", 40.0)
    assert drop["source_status"] == "proxy" and drop["source"]["year"] == 2021  # type: ignore[index]
    for name, v in (("lv_kv", 0.4), ("lv_voltage_tolerance", 0.1), ("mv_kv", 33.0)):
        assert one("block7", name, v)["source_status"] == "sourced", name
        # a Mozambique rule holds only in a Mozambique study
        kenya = fields("block7", {"parameters": {name: {"value": v, "tag": "default"}}}, "KEN")[0]
        assert kenya["source_status"] == "not yet sourced", name
    for step, name, v in (
        ("block6", "battery_eta_charge", 0.95),
        ("block7", "motor_dip_limit", 0.1),
    ):
        assert one(step, name, v)["source_status"] == "not yet sourced", name
