"""The Relative Wealth Index's credit on the server: one constant in the words, on every download
that holds a value read from the index, in the report, and as the wealth layer's source line in both
views."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest

from gisele.api import across as ax
from gisele.api import portfolio as pf
from gisele.api import run_tiles as rtl
from gisele.api import rwi_credit as rc

OWNER_WORDS = (
    "Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock (2022), "
    "PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and used as a "
    "demand input). Non-commercial use only."
)


def test_the_credit_is_the_words_with_its_two_links() -> None:
    assert rc.CREDIT == OWNER_WORDS
    assert rc.DATA_URL == "https://data.humdata.org/dataset/relative-wealth-index"
    assert rc.LICENCE_URL == "https://creativecommons.org/licenses/by-nc/4.0/legalcode"
    # in files, the two links follow the credit on the same line
    assert f"{OWNER_WORDS} {rc.DATA_URL} {rc.LICENCE_URL}" == rc.FILE_LINE
    assert "\n" not in rc.FILE_LINE
    assert rc.comment_line() == f"# {rc.FILE_LINE}\n"


def test_on_a_page_the_name_and_the_licence_are_links() -> None:
    html = rc.html()
    assert f'<a href="{rc.DATA_URL}" rel="noreferrer">Relative Wealth Index</a>' in html
    assert f'<a href="{rc.LICENCE_URL}" rel="noreferrer">CC BY-NC 4.0</a>' in html
    assert html.count("<a ") == 2


@pytest.mark.parametrize("old", rc.OLD_FORMS)
def test_every_older_wording_is_credited_as_served(old: str) -> None:
    note = f"3 cell(s) under the site. {old}"
    assert rc.credited(note) == f"3 cell(s) under the site. {OWNER_WORDS}"
    # a full stop after the old form is the credit's own, never doubled
    assert rc.credited(f"filter the list. {old}.") == f"filter the list. {OWNER_WORDS}"
    served = rc.credited_json({"a": [note, 1.5, None], "b": {"c": old}})
    assert served == {
        "a": [f"3 cell(s) under the site. {OWNER_WORDS}", 1.5, None],
        "b": {"c": OWNER_WORDS},
    }
    body = f'{{"note":"{old}","n":2}}'.encode()
    assert rc.credited_bytes(body) == f'{{"note":"{OWNER_WORDS}","n":2}}'.encode()
    for text in (rc.credited(note), str(served), rc.credited_bytes(body).decode()):
        assert "CIESIN" not in text and "fine for research" not in text


def test_a_value_with_no_older_wording_is_served_as_it_is() -> None:
    value: dict[str, Any] = {"rows": [{"rwi": 0.2, "name": "Riverbend"}]}
    assert rc.credited_json(value) is value
    assert rc.credited_bytes(b'{"n":1}') == b'{"n":1}'


def test_a_csv_written_with_the_credit_reads_back_without_it() -> None:
    text = rc.comment_line() + "key,value\r\nblock3.a,1\r\n"
    assert rc.without_comments(text) == "key,value\r\nblock3.a,1\r\n"
    assert rc.without_comments("﻿# a\n# b\nx,y\n") == "x,y\n"
    assert rc.without_comments("x,y\n# not a header\n") == "x,y\n# not a header\n"


def test_a_study_carries_it_only_where_its_households_read_the_index() -> None:
    assert rc.reads_index({"wealth": {"source": "rwi"}})
    assert not rc.reads_index({"wealth": {"source": "site_rank"}})
    assert not rc.reads_index({}) and not rc.reads_index(None)


def test_the_wealth_layer_names_the_credit_however_it_was_stored() -> None:
    stored = {
        "layers": [
            {"id": "pv-yield", "source": {"attribution": "PVGIS"}},
            {
                "id": "wealth-cells",
                "source": {
                    "dataset": {"id": "meta-rwi", "version": "v1"},
                    "attribution": "Relative Wealth Index, Meta and CIESIN (Chi et al. 2022)",
                    "licence": "Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)",
                },
            },
        ]
    }
    served = rtl.credited(stored)
    wealth = served["layers"][1]["source"]
    assert wealth == {
        "dataset": {"id": "meta-rwi", "version": "v1"},
        "attribution": OWNER_WORDS,
        "licence": "",
    }
    assert served["layers"][0] == stored["layers"][0]
    # the stored manifest, which may be held in memory, is not changed
    assert "CIESIN" in stored["layers"][1]["source"]["attribution"]
    assert rtl.credited({"layers": []}) == {"layers": []}


def test_the_zip_gains_the_credit_once() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("site-1/report.html", "<p>report</p>")
    data = rc.with_zip_note(buf.getvalue())
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.namelist() == ["site-1/report.html", rc.ZIP_NOTE]
        assert z.read(rc.ZIP_NOTE).decode() == rc.WHERE + "\n"
        assert z.read("site-1/report.html") == b"<p>report</p>"
    assert rc.with_zip_note(data) == data
    assert rc.with_zip_note(b"not a zip") == b"not a zip"


def test_the_portfolio_and_across_files_carry_it() -> None:
    threshold = {"label": "USD 1,000 per connection", "basis": "the country's default"}
    text = pf.to_csv([], threshold)
    assert f"# {rc.WHERE}\n" in text
    assert ax.RWI_LICENCE_WHERE == rc.WHERE
    assert rc.FILE_LINE in rc.WHERE


def test_an_assumption_set_with_the_credit_line_imports_as_without_it() -> None:
    from gisele.api import assumptions as asm

    text = "key,value\nblock3.wiring_usd,90\n"
    assert asm.import_set(rc.comment_line() + text) == asm.import_set(text)


def test_the_report_credits_the_index_only_where_the_households_read_it() -> None:
    from gisele.api import report

    class Run:
        def __init__(self, source: str) -> None:
            self.source = source

        def br(self, step: str) -> dict[str, Any]:
            assert step == "block3"
            return {"wealth": {"source": self.source}}

    note = report.rwi_note(Run("rwi"))  # type: ignore[arg-type]
    assert rc.html() in note and "data-credit='rwi'" in note
    assert report.rwi_note(Run("site_rank")) == ""  # type: ignore[arg-type]
