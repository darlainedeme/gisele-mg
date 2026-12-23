"""The countries side by side. Each country's figures are its own batch's, the pooled curve is the
sum of the countries' at every level, the schedule's cumulative cost is the curve's at each site,
and two identical scenarios flip nothing and correlate at one."""

from __future__ import annotations

import copy
import csv
import io
import itertools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import scipy.stats
from fastapi.testclient import TestClient

from gisele.api import across as ax
from gisele.api import portfolio as pf
from gisele.api import rwi_credit
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "across" / "five_samples.json"
PAID = Path(__file__).resolve().parents[1] / "fixtures" / "programme_paid.json"
TABLES: list[dict[str, Any]] = json.loads(FIXTURE.read_text())["tables"]
KEY = pf.COMPARED


def has_none(_iso3: str | None) -> dict[str, bool]:
    return {}


def view(tables: list[dict[str, Any]] | None = None, **kw: Any) -> dict[str, Any]:
    return ax.across(tables if tables is not None else TABLES, has_none, **kw)


def _row(n: int, subsidy: float | None, connections: float | None, **kw: Any) -> dict[str, Any]:
    return {
        "n": n,
        "name": f"site {n}",
        "status": kw.pop("status", "done"),
        "run_id": f"r_{n}",
        **{f"{KEY}@{lens}": kw.pop(lens, subsidy) for lens in pf.LENSES},
        **{f"{ax.CONNECTIONS}@{lens}": connections for lens in pf.LENSES},
        **kw,
    }


# ------------------------------------------------------------------ each country's own


def test_each_countrys_figures_equal_its_own_batchs() -> None:
    v = view()
    assert [c["iso3"] for c in v["countries"]] == ["MOZ", "UGA", "KEN", "RWA", "NGA"]
    for table, col in zip(TABLES, v["countries"], strict=True):
        done = [r for r in table["rows"] if r["status"] == "done"]
        assert col["batch_id"] == table["batch_id"] and col["done"] == len(done)
        threshold = pf.threshold_default(col["iso3"])["value"]
        for lens in pf.LENSES:
            # the row's figure as every reader reads it: the grant, or on a table from before the
            # grant, the shortfall (`pf.row_figure`)
            values = [pf.row_figure(r, lens) for r in done]
            got = col["lenses"][lens]
            for q in (10, 50, 90):
                assert got[f"p{q}"] == pytest.approx(float(np.percentile(values, q)), abs=1e-9)
            if threshold is None:
                assert got["share"] is None and got["clear"] is None
            else:
                clear = sum(1 for x in values if x <= threshold)
                assert (got["clear"], got["judged"]) == (clear, len(values))
                assert got["share"] == pytest.approx(clear / len(values))
        # read alone, a country's column is the same column
        alone = view([table])["countries"][0]
        assert alone == col


def test_the_invented_samples_read_as_pinned() -> None:
    """The fixture's figures, pinned so the module cannot drift."""
    got = {
        c["iso3"]: (
            round(c["lenses"]["planner"]["p50"], 2),
            round(c["lenses"]["investor"]["p50"], 2),
            c["lenses"]["planner"]["share"],
            c["lenses"]["planner"]["connections"],
        )
        for c in view()["countries"]
    }
    assert got == {
        "MOZ": (1829.65, 2444.04, None, 2382),
        "UGA": (370.18, 647.69, 3 / 19, 5403),
        "KEN": (409.33, 640.83, None, 2318),
        "RWA": (562.78, 787.15, None, 3590),
        "NGA": (-226.76, -27.22, 16 / 19, 2956),
    }


def test_a_failed_site_and_a_site_without_a_figure_stay_off_the_figures() -> None:
    rows = [
        _row(1, 100.0, 10.0),
        _row(2, 300.0, 20.0),
        _row(3, None, 30.0),
        _row(4, 50.0, 40.0, status="failed"),
    ]
    col = view([{"batch_id": "b_x_000001_uga", "plan": {"iso3": "UGA"}, "rows": rows}])[
        "countries"
    ][0]
    assert (col["sites"], col["done"], col["failed"]) == (4, 3, 1)
    assert col["lenses"]["planner"]["sites"] == 2
    assert [s["n"] for s in col["curve"]] == [1, 2]


def test_a_users_threshold_applies_to_every_country() -> None:
    v = view(user_threshold=500.0)
    for col in v["countries"]:
        assert col["threshold"]["tag"] == "user" and col["threshold"]["value"] == 500.0
        assert col["lenses"]["planner"]["share"] is not None


# ---------------------------------------------------------------------------- the curve


def test_the_curve_is_the_programme_tabs() -> None:
    """programme.ts's `curve`: cheapest first, a tie by site number, connections whole
    (half up: 184.5 counts 185), each site's need its subsidy times its stored figure."""
    rows = [_row(3, 200.0, 184.5), _row(1, 200.0, 10.0), _row(2, -50.0, 4.4)]
    steps = ax.curve(rows)
    assert [s["n"] for s in steps] == [2, 1, 3]
    assert [s["connections"] for s in steps] == [4, 10, 185]
    assert [(s["from"], s["to"]) for s in steps] == [(0, 4), (4, 14), (14, 199)]
    assert steps[-1]["need"] == pytest.approx(200.0 * 184.5)
    assert steps[-1]["cum_need"] == pytest.approx(-50.0 * 4.4 + 200.0 * 10.0 + 200.0 * 184.5)
    # the site at a negative subsidy is paid nothing, its surplus beside, and the paid
    # amounts' cumulative leaves it out
    assert (steps[0]["paid"], steps[0]["surplus"]) == (0.0, pytest.approx(220.0))
    assert steps[-1]["cum_paid"] == pytest.approx(200.0 * 10.0 + 200.0 * 184.5)


def test_the_pooled_curve_is_the_sum_of_the_countries_at_every_level() -> None:
    v = view()
    pool = v["pooled"]["curve"]
    curves = [c["curve"] for c in v["countries"]]
    assert len(pool) == sum(len(c) for c in curves)
    levels = [*sorted({s["subsidy"] for s in pool}), float("inf")]
    for level in levels:
        got = ax.at_level(pool, level)
        each = [ax.at_level(c, level) for c in curves]
        for k in ("sites", "connections"):
            assert got[k] == sum(e[k] for e in each)
        for k in ("paid_usd", "surplus_usd", "need_signed_usd"):
            assert got[k] == pytest.approx(sum(e[k] for e in each), abs=1e-6)
    assert v["pooled"]["connections"] == sum(
        c["lenses"]["planner"]["connections"] for c in v["countries"]
    )
    # monotonic in both axes where every subsidy is positive
    subsidies = [s["subsidy"] for s in pool]
    assert subsidies == sorted(subsidies)
    assert all(b["to"] >= a["to"] for a, b in itertools.pairwise(pool))


def test_the_pooled_order_does_not_depend_on_the_order_the_batches_are_read() -> None:
    a = view()["pooled"]["curve"]
    b = view(list(reversed(TABLES)))["pooled"]["curve"]
    assert [(s["iso3"], s["n"]) for s in a] == [(s["iso3"], s["n"]) for s in b]


def test_the_investor_lens_draws_its_own_curve() -> None:
    v = view(lens="investor")
    assert v["key"] == f"{KEY}@investor"
    uga = next(c for c in v["countries"] if c["iso3"] == "UGA")
    table = next(t for t in TABLES if t["plan"]["iso3"] == "UGA")
    assert [s["subsidy"] for s in uga["curve"]] == sorted(
        pf.row_figure(r, "investor") for r in table["rows"] if r["status"] == "done"
    )
    with pytest.raises(ValueError, match="no lens"):
        view(lens="lender")


def test_a_site_at_a_negative_need_is_paid_nothing_and_its_surplus_funds_no_other() -> None:
    """A site whose need is negative is paid zero and reported as a surplus, never used to fund
    other sites. The signed sum stays beside, for the record; it is not what is paid."""
    rows = [_row(1, -100.0, 10.0), _row(2, 50.0, 4.0), _row(3, 200.0, 2.0)]
    got = ax.needs(ax.curve(rows))
    assert got["paid_usd"] == pytest.approx(200.0 + 400.0)
    assert got["surplus_usd"] == pytest.approx(1000.0)
    assert got["surplus_sites"] == 1 and got["connections"] == 16
    assert got["need_signed_usd"] == pytest.approx(-1000.0 + 200.0 + 400.0)
    for gone in ("need_usd", "need_positive_usd", "negative_sites"):
        assert gone not in got
    v = view()
    for c in v["countries"]:
        steps = c["curve"]
        lens = c["lenses"]["planner"]
        assert lens["paid_usd"] == pytest.approx(sum(max(s["need"], 0.0) for s in steps))
        assert lens["surplus_usd"] == pytest.approx(sum(max(-s["need"], 0.0) for s in steps))
        assert lens["paid_usd"] - lens["surplus_usd"] == pytest.approx(lens["need_signed_usd"])
    pool = v["pooled"]
    for k in ("paid_usd", "surplus_usd", "surplus_sites"):
        assert pool[k] == pytest.approx(sum(c["lenses"]["planner"][k] for c in v["countries"]))
    assert pool["paid_usd"] >= pool["need_signed_usd"]
    assert v["need_rule"]["tag"] == "default" and v["need_rule"]["rule"].startswith("paid")
    assert v["version"] == 3


def _paid_case() -> dict[str, Any]:
    return json.loads(PAID.read_text())


def test_the_shared_fixture_s_curve_totals_and_levels_are_the_programme_tab_s() -> None:
    """The across view gives the shared fixture's paid figures to the cent: the curve
    step by step, the totals, and where the curve stands at each level. The Programme tab's
    test (packages/web/src/programmePaid.test.ts) reads the same file."""
    case = _paid_case()
    table = {"batch_id": "b_test_paid", "plan": {"iso3": "MOZ"}, "rows": case["rows"]}
    steps = ax.curve(case["rows"], case["lens"])
    names = {
        "need_usd": "need",
        "paid_usd": "paid",
        "surplus_usd": "surplus",
        "cum_need_usd": "cum_need",
        "cum_paid_usd": "cum_paid",
    }
    assert len(steps) == len(case["curve"])
    for got, want in zip(steps, case["curve"], strict=True):
        for k, v in want.items():
            assert got[names.get(k, k)] == pytest.approx(v, abs=1e-9), (want["n"], k)
    t = case["totals"]
    got = ax.needs(steps)
    assert got["connections"] == t["connections"]
    assert got["paid_usd"] == pytest.approx(t["paid_usd"], abs=1e-9)
    assert got["surplus_usd"] == pytest.approx(t["surplus_usd"], abs=1e-9)
    assert got["surplus_sites"] == t["surplus_sites"]
    assert got["need_signed_usd"] == pytest.approx(t["need_signed_before_usd"], abs=1e-9)
    for lv in case["at_level"]:
        at = ax.at_level(steps, lv["level_usd_per_connection"])
        assert at["sites"] == lv["sites"] and at["connections"] == lv["connections"]
        assert at["paid_usd"] == pytest.approx(lv["paid_usd"], abs=1e-9)
        assert at["surplus_usd"] == pytest.approx(lv["surplus_usd"], abs=1e-9)
        assert at["need_signed_usd"] == pytest.approx(lv["need_signed_before_usd"], abs=1e-9)
    # the view and its schedule say the same, the paid amounts' cumulative in the file
    v = view([table])
    assert v["pooled"]["paid_usd"] == pytest.approx(t["paid_usd"])
    text = ax.schedule_csv(v)
    assert "Paid USD 6,500.00; 1 site sits at a negative need, surplus USD 420.00" in text
    rows = list(
        csv.DictReader(io.StringIO("\n".join(ln for ln in text.splitlines() if ln[:1] != "#")))
    )
    assert [float(r["paid_usd"]) for r in rows] == [s["paid_usd"] for s in case["curve"]]
    assert [float(r["surplus_usd"]) for r in rows] == [s["surplus_usd"] for s in case["curve"]]
    assert [float(r["cumulative_paid_usd"]) for r in rows] == [
        s["cum_paid_usd"] for s in case["curve"]
    ]
    # the grant is what is granted, nothing at a negative need; the signed need sits beside it
    assert [float(r["grant_usd_per_connection"]) for r in rows] == [
        max(s["subsidy"], 0.0) for s in case["curve"]
    ]
    assert [float(r["need_signed_usd_per_connection"]) for r in rows] == [
        s["subsidy"] for s in case["curve"]
    ]
    assert min(float(r["need_signed_usd_per_connection"]) for r in rows) < 0


# ------------------------------------------------------------------------- the schedule


def test_the_schedules_cumulative_cost_is_the_curves_at_each_site() -> None:
    v = view()
    text = ax.schedule_csv(v)
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    rows = list(csv.DictReader(io.StringIO("\n".join(lines))))
    pool = v["pooled"]["curve"]
    assert tuple(rows[0]) == ax.SCHEDULE_COLUMNS and len(rows) == len(pool)
    for row, step in zip(rows, pool, strict=True):
        assert (row["iso3"], int(row["n"])) == (step["iso3"], step["n"])
        assert int(row["cumulative_connections"]) == step["to"]
        assert float(row["cumulative_paid_usd"]) == pytest.approx(step["cum_paid"], abs=0.006)
        assert float(row["paid_usd"]) == pytest.approx(step["paid"], abs=0.006)
        assert float(row["surplus_usd"]) == pytest.approx(step["surplus"], abs=0.006)
        assert float(row["grant_usd_per_connection"]) == pytest.approx(
            max(step["subsidy"], 0.0), abs=0.006
        )
        assert float(row["need_signed_usd_per_connection"]) == pytest.approx(
            step["subsidy"], abs=0.006
        )
        assert row["batch_id"] == step["batch_id"]
    assert sum(int(r["connections"]) for r in rows) == v["pooled"]["connections"]
    # the coverage line of each country rides in the header
    assert text.count("lacks") == 5


def test_the_schedule_names_each_sites_commit_and_step_versions() -> None:
    table = json.loads(json.dumps(TABLES[0]))
    done = [r for r in table["rows"] if r.get("status") == "done"]
    for r in done:
        r["code_sha"] = "0123456789abcdef0123456789abcdef01234567"
        r["step_versions"] = f"block1/18 (format block1/17); affordability/21; n {r['n']}"
    v = view([table, TABLES[1]])
    text = ax.schedule_csv(v)
    assert f"# {ax.VERSIONS_WORDS}\n" in text
    rows = list(
        csv.DictReader(io.StringIO("\n".join(ln for ln in text.splitlines() if ln[:1] != "#")))
    )
    assert tuple(rows[0]) == ax.SCHEDULE_COLUMNS
    for r in rows:
        if r["iso3"] == "MOZ":
            assert r["code_sha"] == "0123456789abcdef0123456789abcdef01234567"
            assert (
                r["step_versions"] == f"block1/18 (format block1/17); affordability/21; n {r['n']}"
            )
        else:  # the pinned rows predate the columns
            assert r["code_sha"] == r["step_versions"] == ""
    assert {s["code_sha"] for s in v["pooled"]["curve"] if s["iso3"] != "MOZ"} == {None}


def test_the_schedule_carries_the_pages_warnings_first() -> None:
    head = ax.schedule_csv(view()).splitlines()
    assert head[0] == f"# {ax.PIPELINE_CHECK}"
    assert head[0] == (
        "# 19-site samples per country on partial inputs, not national estimates or a "
        "programme ranking across countries"
    )
    assert head[1] == f"# Licence: {ax.RWI_LICENCE_WHERE}"
    # The credit word for word, its two links on the same line, and none of the older wordings
    assert rwi_credit.CREDIT in head[1]
    assert head[1].endswith(f"{rwi_credit.DATA_URL} {rwi_credit.LICENCE_URL}")
    assert "CIESIN" not in head[1] and "fine for research" not in head[1]


def _ided(table: dict[str, Any], ids: list[str | None]) -> dict[str, Any]:
    rows = [{**r, "site_id": i} for r, i in zip(table["rows"], ids, strict=True)]
    return {**table, "rows": rows}


def test_a_site_in_two_batches_is_a_repeat_never_a_new_settlement() -> None:
    a = {
        "batch_id": "b_test_a_moz",
        "iso3": "MOZ",
        "rows": [_row(1, 100.0, 10.0, site_id="s_one"), _row(2, 300.0, 5.0, site_id="s_two")],
    }
    b = {
        "batch_id": "b_test_b_moz",
        "iso3": "MOZ",
        "rows": [_row(1, 120.0, 10.0, site_id="s_one"), _row(2, 200.0, 20.0, site_id="s_three")],
    }
    v = view([a, b])
    pool = v["pooled"]
    assert [s["site_id"] for s in pool["curve"]] == ["s_one", "s_one", "s_three", "s_two"]
    assert [s["repeat_of"] for s in pool["curve"]] == [None, 1, None, None]
    assert (pool["observations"], pool["repeats"], pool["unidentified"]) == (4, 1, 0)
    assert pool["connections"] == 45  # nothing dropped
    assert ax.observed(pool) == (
        "4 site observations: 1 repeats a site already on the curve (the same area read "
        "again). The totals count scenario observations, not unique settlements or customers"
    )
    for c in v["countries"]:  # each batch alone holds each area once
        f = c["lenses"]["planner"]
        assert (f["observations"], f["repeats"], f["unidentified"]) == (2, 0, 0)
        assert ax.observed(f) == "2 sites, each once by its area's identity"
    text = ax.schedule_csv(v)
    assert f"# {ax.observed(pool)}\n" in text
    rows = list(
        csv.DictReader(io.StringIO("\n".join(ln for ln in text.splitlines() if ln[:1] != "#")))
    )
    assert [r["site_id"] for r in rows] == ["s_one", "s_one", "s_three", "s_two"]
    assert [r["repeat_of_rank"] for r in rows] == ["", "1", "", ""]
    # a batch that lists one area twice labels its own repeat too
    twice = _ided({"batch_id": "b_test_c_moz", "iso3": "MOZ", "rows": a["rows"]}, ["s_x", "s_x"])
    f = view([twice])["countries"][0]["lenses"]["planner"]
    assert (f["observations"], f["repeats"]) == (2, 1)


def test_a_site_without_an_id_is_never_counted_as_unique() -> None:
    v = view()  # the pinned sample's rows predate the site id in the table's rows
    pool = v["pooled"]
    assert pool["unidentified"] == pool["observations"] == len(pool["curve"]) > 0
    assert pool["repeats"] == 0
    assert "carry no site identity, so a repeat among them can't be ruled out" in ax.observed(pool)
    assert ax.observed({"observations": 0, "repeats": 0, "unidentified": 0}) == (
        "no sites on this curve"
    )


# --------------------------------------------------------------------- flips and ranks


def test_identical_scenarios_flip_nothing_and_correlate_at_one() -> None:
    """On every country's sample with a threshold of its own or a user's."""
    for table in TABLES:
        for threshold in (500.0, 175.0):
            f = ax.flips(table["rows"], threshold, ("planner", "planner"))
            assert (f["lost"], f["gained"]) == (0, 0)
            assert f["rank_correlation"] == pytest.approx(1.0)


def test_the_flips_count_each_way_between_the_lenses() -> None:
    rows = [
        _row(1, 0.0, 10.0, planner=100.0, investor=300.0),  # clears, then not: lost
        _row(2, 0.0, 10.0, planner=300.0, investor=100.0),  # not, then clears: gained
        _row(3, 0.0, 10.0, planner=50.0, investor=60.0),  # clears under both
        _row(4, 0.0, 10.0, planner=900.0, investor=800.0),  # under neither
    ]
    f = ax.flips(rows, 200.0)
    assert f["clear"] == {"planner": 2, "investor": 2}
    assert (f["lost"], f["gained"]) == (1, 1)
    assert [s["n"] for s in f["lost_sites"]] == [1] and [s["n"] for s in f["gained_sites"]] == [2]
    assert ax.flips(rows, None)["lost"] is None  # no threshold, no flip count


def test_spearman_is_scipys_with_ties() -> None:
    a = [1.0, 2.0, 2.0, 5.0, 3.0, -1.0, 7.0]
    b = [2.0, 1.0, 3.0, 3.0, 9.0, 0.0, 7.0]
    assert ax.spearman(a, b) == pytest.approx(float(scipy.stats.spearmanr(a, b).statistic))
    for table in TABLES:
        done = [r for r in table["rows"] if r["status"] == "done"]
        p = [pf.row_figure(r, "planner") for r in done]
        i = [pf.row_figure(r, "investor") for r in done]
        got = ax.flips(table["rows"], None)["rank_correlation"]
        assert got == pytest.approx(float(scipy.stats.spearmanr(p, i).statistic))
    assert ax.spearman([1.0], [2.0]) is None and ax.spearman([1.0, 1.0], [1.0, 2.0]) is None


def test_quantile_is_numpys_linear() -> None:
    xs = [5.0, -2.0, 7.5, 1.0, 1.0, 30.0]
    for q in (0.0, 0.1, 0.5, 0.9, 1.0):
        assert ax.quantile(xs, q) == pytest.approx(float(np.quantile(xs, q)))
    assert ax.quantile([], 0.5) is None


# ---------------------------------------------------------------------------- coverage


def test_the_coverage_line_names_each_mozambique_only_input_a_country_lacks() -> None:
    """The wealth inputs read what a run reads: the registered index and the published tiles in the
    catalogue, never the code's list of index files. A mirrored country lacks both until it is
    activated, and has them once its entries are written."""
    from gisele.data import adapters, wealth

    registered: set[tuple[str, str]] = set()

    def entry(dataset_id: str, iso3: str) -> object | None:
        return object() if iso3 == "MOZ" or (dataset_id, iso3) in registered else None

    moz = ax.coverage("MOZ", ax.inputs_of("MOZ", entry))
    assert moz["lacks"] == [] and moz["line"] == "Mozambique: every Mozambique-only input on record"
    for iso3 in ("UGA", "KEN", "RWA", "NGA"):
        assert iso3 in wealth.RWI_FILES  # the file is listed, and that alone is not enough
        cov = ax.coverage(iso3, ax.inputs_of(iso3, entry))
        assert cov["line"] == (
            f"{ax.NAMES[iso3]} lacks census households by district, the registered relative "
            "wealth index, the published wealth tiles, the official health facility list and the "
            "official school list; its sites use the country-neutral defaults with notes"
        )
        # each country's own row of the country table gives the consumption read a size
        assert ax.inputs_of(iso3, entry)["size"] is True
    registered |= {(wealth.RWI_ID, "NGA"), (wealth.TILES_ID, "NGA")}
    assert ax.coverage("NGA", ax.inputs_of("NGA", entry))["lacks"] == [
        "census households by district",
        "the official health facility list",
        "the official school list",
    ]
    registered.discard((wealth.TILES_ID, "NGA"))  # an index without its tiles still lacks them
    assert "the published wealth tiles" in ax.coverage("NGA", ax.inputs_of("NGA", entry))["lacks"]
    # the census is the census by district, not the survey's table
    assert ax.inputs_of("TZA", entry)["census"] is False
    assert ax.inputs_of("MOZ", entry)["census"] is True
    one = ax.coverage("MOZ", {k: k != "schools" for k, _ in ax.INPUTS})
    assert one["line"] == (
        "Mozambique lacks the official school list; its sites use the country-neutral "
        "default with notes"
    )
    assert adapters.HEALTH_FACILITIES.id != adapters.SCHOOLS.id


def test_the_facility_lists_are_read_apart() -> None:
    """Health only, schools only, both and neither."""
    from gisele.data import adapters

    def lists(*present: str):  # type: ignore[no-untyped-def]
        def entry(dataset_id: str, iso3: str) -> object | None:
            return object() if dataset_id in present else None

        return ax.inputs_of("UGA", entry)

    health, schools = adapters.HEALTH_FACILITIES.id, adapters.SCHOOLS.id
    cases = {(health,): (True, False), (schools,): (False, True), (health, schools): (True, True)}
    cases[()] = (False, False)
    for present, want in cases.items():
        got = lists(*present)
        assert (got["health"], got["schools"]) == want, present
    only_health = ax.coverage("UGA", lists(health))["lacks"]
    assert "the official school list" in only_health
    assert "the official health facility list" not in only_health


def test_the_consumption_distribution_and_the_price_tables_are_read_apart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each table is taken away alone for Uganda, which holds both, and its own name appears in the
    line."""
    from gisele.data import adapters

    class Empty:
        def text(self, ctx: object) -> tuple[str, None]:
            return "iso3,value\nZZZ,1\n", None

    def entry(dataset_id: str, iso3: str) -> object | None:
        return None

    both = ax.inputs_of("UGA", entry)
    assert both["consumption"] is True and both["prices"] is True
    for attr, key, label in (
        ("PIP_QUANTILES", "consumption", "the consumption distribution"),
        ("INCOME_PRICES", "prices", "the price tables"),
    ):
        with monkeypatch.context() as m:
            m.setattr(adapters, attr, Empty())
            has = ax.inputs_of("UGA", entry)
            other = "prices" if key == "consumption" else "consumption"
            assert has[key] is False and has[other] is True, attr
            assert label in ax.coverage("UGA", has)["lacks"]


def test_a_non_finite_country_size_is_never_available(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.data import adapters

    def entry(dataset_id: str, iso3: str) -> object | None:
        return None

    real = adapters.COUNTRY_TABLE.row
    for raw, want in (
        ("4.4", True),
        ("nan", False),
        ("inf", False),
        ("0", False),
        ("-1", False),
        ("", False),
        (None, False),
    ):

        def row(
            ctx: object, iso3: str, raw: object = raw
        ) -> tuple[dict[str, object] | None, object]:
            base, prov = real(ctx, iso3)
            out = dict(base or {})
            if raw is None:
                out.pop("persons_per_household", None)
            else:
                out["persons_per_household"] = raw
            return out, prov

        monkeypatch.setattr(adapters.COUNTRY_TABLE, "row", row)
        assert ax.inputs_of("UGA", entry)["size"] is want, raw


def test_the_default_set_is_each_countrys_newest_script_batch() -> None:
    batches: list[dict[str, Any]] = [
        {"batch_id": "b_20261101111232_ken", "iso3": "KEN", "created_at": "2026-11-01T15:52"},
        {"batch_id": "b_20261029195801_sweep", "iso3": "MOZ", "created_at": "2026-10-29T19:58"},
        {"batch_id": "b_20261029192853_moz", "iso3": "MOZ", "created_at": "2026-10-29T19:44"},
        {"batch_id": "b_20261027163336_moz", "iso3": "MOZ", "created_at": "2026-10-27T16:34"},
        {"batch_id": "b_20261031230107_uga", "iso3": "UGA", "created_at": "2026-10-31T23:52"},
        {"batch_id": "b_mixed_000001", "iso3": None, "created_at": "2026-11-02T00:00"},
    ]
    assert ax.country_batches(batches) == [
        "b_20261029192853_moz",
        "b_20261031230107_uga",
        "b_20261101111232_ken",
    ]


# ------------------------------------------- What can be compared


def _moz_entry(dataset_id: str, iso3: str) -> object | None:
    return object() if iso3 == "MOZ" else None


def _has_of(iso3: str | None) -> dict[str, bool]:
    return ax.inputs_of(iso3, _moz_entry) if iso3 else {}


def test_each_countrys_household_size_basis_is_named() -> None:
    """Condition 2: the census households by district where the country has the census
    (Mozambique), else the country table's national figure with its note, a default, flagged
    secondary where the note says it is from a secondary source (Uganda and Rwanda today)."""
    v = ax.across(TABLES, _has_of)
    got = {c["iso3"]: c["size_basis"] for c in v["countries"]}
    assert got["MOZ"] == {
        "basis": "census",
        "value": None,
        "note": ax.CENSUS_NOTE,
        "tag": "measured",
        "secondary": False,
    }
    want = {"UGA": (4.4, True), "KEN": (3.9, False), "RWA": (4.0, True), "NGA": (5.6, False)}
    for iso3, (value, secondary) in want.items():
        b = got[iso3]
        assert (b["basis"], b["value"], b["tag"], b["secondary"]) == (
            "country_table",
            value,
            "default",
            secondary,
        ), iso3
        assert b["note"]  # the table's own note, as it stands
        assert ("secondary source" in b["note"]) is secondary
    assert ax.size_words(got["UGA"]).startswith(
        "household size: 4.4 persons, the country table's national default (D), from a "
        "secondary source; its note: 2024 census 4.4"
    )
    assert ax.size_words(got["KEN"]).startswith(
        "household size: 3.9 persons, the country table's national default (D); its note: "
    )
    assert ax.size_words(got["MOZ"]) == (
        "household size: the census households of each site's district (M)"
    )
    # read alone, the basis is the same; a census on record wins over the table's figure
    assert ax.across([TABLES[1]], _has_of)["countries"][0]["size_basis"] == got["UGA"]
    assert ax.size_basis("UGA", {"census": True})["basis"] == "census"


def test_a_secondary_source_is_read_off_the_note() -> None:
    def row(note: str, value: object = "4.2") -> Callable[[str], dict[str, object]]:
        return lambda iso3: {"persons_per_household": value, "persons_per_household_note": note}

    b = ax.size_basis("ZZZ", {}, row("2030 census 4.2 from a secondary source (a news report)"))
    assert (b["value"], b["secondary"], b["tag"]) == (4.2, True, "default")
    assert ax.size_basis("ZZZ", {}, row("From a Secondary Source, unverified"))["secondary"]
    assert ax.size_basis("ZZZ", {}, row("2030 census 4.2"))["secondary"] is False
    # a figure that is not a finite number above zero is none on record, never secondary
    none = ax.size_basis("ZZZ", {}, row("from a secondary source", "nan"))
    assert (none["basis"], none["value"], none["secondary"]) == (None, None, False)
    assert ax.size_words(none) == "household size: none on record in the country table"
    missing = ax.size_basis("ZZZ", {}, lambda iso3: None)
    assert missing["note"] == "no household size on record in the country table"
    assert ax.size_basis(None, {})["value"] is None


def test_the_asymmetry_is_named_with_mozambique_beside_another_country() -> None:
    """Condition 3: which countries have census households by district and the official
    facility lists, and which have neither, as their coverage lines say."""
    v = ax.across(TABLES, _has_of)
    assert v["asymmetry"] == (
        "Mozambique has census households by district and the official facility lists; "
        "Uganda, Kenya, Rwanda and Nigeria have neither, as their coverage lines say"
    )
    two = ax.across([TABLES[0], TABLES[4]], _has_of)
    assert two["asymmetry"] == (
        "Mozambique has census households by district and the official facility lists; "
        "Nigeria has neither, as their coverage lines say"
    )
    # the order of the batches never changes the sentence's groups
    assert ax.across([TABLES[4], TABLES[0]], _has_of)["asymmetry"] == two["asymmetry"]
    text = ax.schedule_csv(v)
    assert f"\n# {v['asymmetry']}\n" in text


def test_the_asymmetry_is_absent_for_one_country_or_where_none_differs() -> None:
    assert ax.across([TABLES[0]], _has_of)["asymmetry"] is None
    assert ax.across(TABLES[1:], _has_of)["asymmetry"] is None  # the four alike
    twice = {**TABLES[0], "batch_id": "b_20261029192854_moz"}
    assert ax.across([TABLES[0], twice], _has_of)["asymmetry"] is None  # one country twice
    assert view()["asymmetry"] is None  # no flags at all: nobody differs
    assert "# Mozambique has" not in ax.schedule_csv(ax.across([TABLES[0]], _has_of))


def test_a_partial_country_is_named_with_what_it_has() -> None:
    def has_of(iso3: str | None) -> dict[str, bool]:
        if iso3 == "MOZ":
            return {"census": True, "health": True, "schools": True}
        if iso3 == "NGA":
            return {"health": True}
        return {}

    v = ax.across([TABLES[0], TABLES[1], TABLES[4]], has_of)
    assert v["asymmetry"] == (
        "Mozambique has census households by district and the official facility lists; "
        "Nigeria has the official health facility list but not census households by district "
        "and the official school list; Uganda has neither, as their coverage lines say"
    )
    no_full = ax.across([TABLES[1], TABLES[4]], has_of)
    assert no_full["asymmetry"] == (
        "Nigeria has the official health facility list but not census households by district "
        "and the official school list; Uganda has none of census households by district, the "
        "official health facility list and the official school list, as their coverage lines say"
    )


def _basis_table() -> dict[str, Any]:
    rows = [
        _row(1, 100.0, 10.0),
        _row(2, 300.0, 5.0),
        _row(3, 200.0, 20.0, name="Site 3"),
        _row(4, 50.0, 8.0, status="failed"),
    ]
    for r in rows:
        for lens in pf.LENSES:
            r[f"{ax.BASIS}@{lens}"] = "consumption"
    rows[2][f"{ax.BASIS}@planner"] = "take_up"
    rows[3][f"{ax.BASIS}@planner"] = "take_up"  # a failed site is on no curve
    return {"batch_id": "b_20261101111232_ken", "plan": {"iso3": "KEN"}, "rows": rows}


def test_a_take_up_site_is_flagged_and_kept_in_the_figures() -> None:
    """Condition 4: a site whose affordable tariff is the take-up rule's is flagged on its
    step and named in its country's figures, which keep it as computed."""
    table = _basis_table()
    col = view([table])["countries"][0]
    steps = col["curve"]
    assert [(s["n"], s["basis"]) for s in steps] == [
        (1, "consumption"),
        (3, "take_up"),
        (2, "consumption"),
    ]
    f = col["lenses"]["planner"]
    assert (f["take_up"], f["take_up_sites"], f["basis_unrecorded"]) == (
        1,
        ["Site 3"],
        0,
    )
    # nothing dropped: the take-up site's paid amount and connections stay in the totals
    assert f["connections"] == 35 and f["paid_usd"] == pytest.approx(1000 + 4000 + 1500)
    assert f["p50"] == pytest.approx(200.0)
    # on the investor's lens every site read consumption
    assert col["lenses"]["investor"]["take_up"] == 0
    # the pooled curve carries each step's basis and the count
    v = view([table, TABLES[1]])
    assert v["pooled"]["take_up"] == 1 and v["pooled"]["take_up_sites"] == ["Site 3"]
    assert v["pooled"]["basis_unrecorded"] == 19  # Uganda's pinned rows predate the column
    text = ax.schedule_csv(v)
    assert f"# {ax.TAKE_UP_WORDS}\n" in text
    rows = list(
        csv.DictReader(io.StringIO("\n".join(ln for ln in text.splitlines() if ln[:1] != "#")))
    )
    assert tuple(rows[0]) == ax.SCHEDULE_COLUMNS
    assert ax.SCHEDULE_COLUMNS[-3:] == ("affordable_basis", "code_sha", "step_versions")
    by = {(r["iso3"], r["n"]): r["affordable_basis"] for r in rows}
    assert by[("KEN", "3")] == "take_up" and by[("KEN", "1")] == "consumption"
    assert all(by[("UGA", str(r["n"]))] == "" for r in TABLES[1]["rows"] if r["status"] == "done")


def test_an_older_table_without_the_basis_reads_none() -> None:
    """The pinned sample was trimmed before the column: every step's basis is None, counted
    as unrecorded, and no site is called a take-up site."""
    v = view()
    for c in v["countries"]:
        assert all(s["basis"] is None for s in c["curve"])
        f = c["lenses"]["planner"]
        assert (f["take_up"], f["take_up_sites"]) == (0, [])
        assert f["basis_unrecorded"] == f["observations"] == len(c["curve"])
    assert v["pooled"]["basis_unrecorded"] == len(v["pooled"]["curve"])
    assert all(
        s["basis"] is None for s in ax.curve([_row(1, 10.0, 1.0, **{f"{ax.BASIS}@planner": 7.0})])
    )  # a number is never a basis


# ---------------------------------------------------------------------------- the API


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("across_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("across_home"))
    reg = app.state.services()[2]
    square = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}
    for bid, iso3 in (("b_20261101000001_uga", "UGA"), ("b_20261101000002_nga", "NGA")):
        sid = f"s_{iso3.lower()}"
        reg.upsert_site(sid, f"h_{sid}", sid, "draw", iso3, None, 0.0, 1.0, square, {}, bid)
        rid = f"r_{iso3.lower()}"
        reg.create_run(rid, sid, f"k_{rid}", "test", "c", "g", 1, {}, "f", batch_id=bid)
    return TestClient(app)


def test_the_api_answers_the_countries_side_by_side(client: TestClient) -> None:
    r = client.get("/api/across")
    assert r.status_code == 200, r.text
    v = r.json()
    assert [c["batch_id"] for c in v["countries"]] == [
        "b_20261101000001_uga",
        "b_20261101000002_nga",
    ]
    assert v["lens"] == "planner" and v["pooled"]["curve"] == []
    assert all(c["coverage"]["line"] for c in v["countries"])
    # the comparison's fields: each country's household-size basis, and the asymmetry as the module
    # words it from the coverage the answer carries
    sizes = {c["iso3"]: c["size_basis"] for c in v["countries"]}
    assert (sizes["UGA"]["value"], sizes["UGA"]["secondary"]) == (4.4, True)
    assert (sizes["NGA"]["value"], sizes["NGA"]["secondary"]) == (5.6, False)
    assert v["asymmetry"] == ax.asymmetry(v["countries"])
    one = client.get("/api/across", params={"batches": "b_20261101000002_nga", "lens": "investor"})
    assert [c["iso3"] for c in one.json()["countries"]] == ["NGA"]
    assert one.json()["asymmetry"] is None
    csv_text = client.get("/api/across/schedule.csv").text
    assert csv_text.startswith(f"# {ax.PIPELINE_CHECK}\n")
    assert "\n# lens: planner;" in csv_text
    assert client.get("/api/across", params={"lens": "lender"}).status_code == 400
    assert client.get("/api/across", params={"batches": "../runs"}).status_code == 404
    twice = "b_20261101000001_uga,b_20261101000001_uga"
    assert client.get("/api/across", params={"batches": twice}).status_code == 400


def test_the_download_pinned_to_the_pages_batches_ignores_a_newer_one(
    tmp_path: Path,
) -> None:
    MEMO.clear()
    ctx = synthetic.build(tmp_path / "data")
    app = create_app(profile="test", ctx=ctx, home=tmp_path / "home")
    reg = app.state.services()[2]
    square = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}

    def add(bid: str, sid: str, rid: str, at: str) -> None:
        reg.upsert_site(sid, f"h_{sid}", sid, "draw", "UGA", None, 0.0, 1.0, square, {}, bid)
        reg.create_run(rid, sid, f"k_{rid}", "test", "c", "g", 1, {}, "f", batch_id=bid)
        reg.db.execute("UPDATE runs SET created_at = %s WHERE run_id = %s", (at, rid))

    add("b_20261101000001_uga", "s_old", "r_old", "2026-11-01T00:00:01.000+00:00")
    c = TestClient(app)
    shown = [x["batch_id"] for x in c.get("/api/across").json()["countries"]]
    assert shown == ["b_20261101000001_uga"]
    add("b_20261102000001_uga", "s_new", "r_new", "2026-11-02T00:00:01.000+00:00")
    bare = c.get("/api/across/schedule.csv").text
    pinned = c.get(
        "/api/across/schedule.csv", params={"lens": "planner", "batches": ",".join(shown)}
    ).text
    assert "\n# UGA b_20261102000001_uga: " in bare
    assert "\n# UGA b_20261101000001_uga: " in pinned
    assert "b_20261102000001_uga" not in pinned


def test_a_batchs_answer_carries_its_coverage_line(client: TestClient) -> None:
    t = client.get("/api/batches/b_20261101000001_uga").json()
    assert t["coverage"]["line"].startswith("Uganda lacks census households by district")
    assert "coverage" not in copy.deepcopy(t["rows"][0])
