"""The report's investor rows and the local view. Both read what the run already stored; no figure
moves."""

from __future__ import annotations

import re

from gisele.api import report as rp
from tests.api.test_report_engine import run
from tests.api.test_report_views import build, norm

# 1.3x in the words
OWN_1_3 = (
    "1.3x, the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public "
    "mini-grid loan discloses its covenant)"
)

LOCAL = re.compile(
    r"<table class=''><caption><b>Table \d+\.</b> The same in [A-Z]{3}.*?</table>", re.S
)
INVESTOR = re.compile(
    r"<table class=''><caption><b>Table \d+\.</b> The investor(?:'|&#x27;)s debt.*?</table>", re.S
)


INVESTOR_B9 = {
    "parameters": {"dscr_covenant": {"value": 1.3}},
    "metrics": {
        "headline": {
            "project_irr_real": 0.0834,
            "equity_irr_real": 0.1121,
            "dscr_min": 1.12,
            "dscr_avg": 1.61,
            "covenant_breach_years": [3, 4],
            "llcr": 1.85,
        }
    },
}


def test_the_investor_rows_read_block_9s_metrics() -> None:
    assert rp.investor_rows(INVESTOR_B9) == [
        ("Project return, real", "8.3%"),
        ("Equity return, real", "11.2%"),
        ("Lowest debt cover (DSCR)", "1.12"),
        ("Average debt cover", "1.61"),
        (f"Years below {OWN_1_3}", "3 and 4"),
        ("Loan life cover (LLCR)", "1.85"),
    ]
    # set after the run's engine reader is built, which keeps an investor block 9 with no
    # re-cost of its own out of a MicroGridsPy report
    d = run()
    base = d.read
    d.read = lambda name: INVESTOR_B9 if name == "block9@investor" else base(name)
    table = INVESTOR.findall(rp.build(d)[1])
    assert len(table) == 1
    assert "<td class=''>Loan life cover (LLCR)</td><td class='n'>1.85</td>" in table[0]
    # a report without an investor branch has no investor table
    assert not INVESTOR.findall(build())


def test_a_run_without_debt_says_so() -> None:
    b9 = {
        "parameters": {"dscr_covenant": {"value": 1.3}},
        "metrics": {
            "headline": {
                "project_irr_real": None,
                "equity_irr_real": None,
                "dscr_min": None,
                "dscr_avg": None,
                "covenant_breach_years": [],
                "llcr": None,
            }
        },
    }
    assert rp.investor_rows(b9) == [
        ("Project return, real", "n/a"),
        ("Equity return, real", "n/a"),
        ("Lowest debt cover (DSCR)", "no year services debt"),
        ("Average debt cover", "no year services debt"),
        (f"Years below {OWN_1_3}", "no year services debt"),
        ("Loan life cover (LLCR)", "no loan drawn"),
    ]
    b9["metrics"]["headline"].update(dscr_min=0.9, dscr_avg=1.4, covenant_breach_years=[3, 4, 7])
    assert dict(rp.investor_rows(b9))[f"Years below {OWN_1_3}"] == "3, 4 and 7"
    assert rp.investor_rows({}) == []


def test_the_local_view_is_off_by_default_and_adds_one_table() -> None:
    default = build()
    with_local = build(frozenset({"regulator", "local"}))
    assert not LOCAL.findall(default)
    tables = LOCAL.findall(with_local)
    assert len(tables) == 1
    # nothing else moves: without the table, its row in the list of sources and the
    # numbers of the tables after it, the page is the default's
    source_row = r"<tr><td class=''>Table \d+</td><td class=''>The same in [A-Z]{3}.*?</tr>"
    renumber = lambda p: re.sub(r"Table \d+", "Table N", p)  # noqa: E731
    stripped = re.sub(source_row, "", LOCAL.sub("", with_local), flags=re.S)
    assert norm(renumber(stripped)) == norm(renumber(default))


def test_the_local_amounts_are_the_usd_at_the_year_0_rate() -> None:
    d = run()
    code, fx0 = rp.local_rate(d.br("block9") or {}) or ("", 0.0)
    assert code and fx0 > 0
    table = LOCAL.findall(build(frozenset({"local"})))[0]
    for local, usd in re.findall(rf"{code} ([\d,]+) \(USD ([\d,]+)\)", table):
        # the cells round each amount to the unit, so they agree to within half a unit of each
        assert (
            abs(float(local.replace(",", "")) - float(usd.replace(",", "")) * fx0)
            <= 0.5 * fx0 + 0.5
        )
    assert rp.local_money(827.0, "MZN", 63.82) == "MZN 52,779 (USD 827)"
    assert rp.local_tariff(0.1255, "MZN", 63.82) == "MZN 8.01 a kWh (0.13 USD/kWh)"
    assert rp.views_of("local") == frozenset({"local"})
    assert frozenset({"regulator"}) == rp.DEFAULT_VIEWS
