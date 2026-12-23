"""The day and week picker under the dispatch day: the figure carries the design year's hours as
block 6 stored them (`dispatch_8760.parquet`), each series in whole watts, and the screen draws any
day or week of them; print and the zip's copy never see them. On MicroGridsPy's re-cost, which sizes
typical days, the picker reads the preview's year and says so."""

from __future__ import annotations

import html
import io
import json
import re
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.api import report as rp
from gisele.api import report_interactive as ri
from tests.api import test_report as tr
from tests.fixtures.pdf import needs_pdf

SPEC = re.compile(r" data-dispatch='([^']*)'")
CAP = 20.0  # the usable battery, kWh


def year(days: int = 365) -> dict[str, np.ndarray]:
    """A design year a reader can check by eye: a 10 kW base and an evening peak, sun by day,
    no sun in days 100 to 106 (the cloudiest week), a higher load in days 300 to 306 and
    load going unserved in days 200 to 206."""
    h = np.arange(days * 24)
    hod, day = h % 24, h // 24
    load = 10.0 + 4.0 * ((hod >= 18) & (hod <= 21))
    load = load + 6.0 * ((day >= 300) & (day <= 306))
    sun = np.clip(np.sin((hod - 6) / 12 * np.pi), 0, None) * 30.0
    sun = sun * ~((day >= 100) & (day <= 106))
    pv_used = np.minimum(sun, load)
    unserved = 2.5 * ((day >= 200) & (day <= 206) & (hod == 20))
    return {
        "load_kw": load,
        "network_losses_kw": load * 0.02,
        "pv_available_kw": sun,
        "pv_used_kw": pv_used,
        "pv_curtailed_kw": np.clip(sun - load, 0, None) * 0.5,
        "battery_charge_kw": np.clip(sun - load, 0, None) * 0.5,
        "battery_discharge_kw": np.clip(load - pv_used - unserved, 0, None) * 0.6,
        "battery_soc_kwh": 10.0 + 5.0 * np.sin(h / 24 * 2 * np.pi),
        "genset_kw": np.clip(load - pv_used - unserved, 0, None) * 0.4,
        "unserved_kw": unserved,
    }


def parquet(cols: dict[str, np.ndarray]) -> bytes:
    """The file as the runner writes it (`runner._block6`)."""
    n = len(next(iter(cols.values())))
    t = {"hour": pa.array(np.arange(n, dtype=np.int16))}
    t.update({k: pa.array(np.asarray(v, dtype=np.float32)) for k, v in cols.items()})
    sink = io.BytesIO()
    pq.write_table(pa.table(t), sink, compression="zstd")
    return sink.getvalue()


def outputs(cols: dict[str, np.ndarray]) -> dict[str, Any]:
    """The report's test outputs with block 6's first week, design year and battery, as a
    full sizing stores them."""
    outs = tr.outputs()
    b6 = outs["block6@planner"]
    b6["design_year"] = 5
    b6["sizes"]["battery_kwh_usable"] = CAP
    wk = slice(0, 168)
    b6["first_week"] = {
        "load": [float(v) for v in cols["load_kw"][wk]],
        "pv_used": [float(v) for v in cols["pv_used_kw"][wk]],
        "battery_net": [
            float(v) for v in (cols["battery_discharge_kw"] - cols["battery_charge_kw"])[wk]
        ],
        "genset": [float(v) for v in cols["genset_kw"][wk]],
        "soc": [float(v) for v in cols["battery_soc_kwh"][wk]],
    }
    return outs


def reader(raw: bytes | None) -> Any:
    def file(step: str, name: str) -> bytes | None:
        hit = step in ("block6", "block6@planner") and name == "dispatch_8760.parquet"
        return raw if hit else None

    return file


def specs(page: str) -> list[dict[str, Any]]:
    return [json.loads(html.unescape(m)) for m in SPEC.findall(page)]


def test_the_hours_ride_on_the_dispatch_figure_as_stored() -> None:
    cols = year()
    raw = parquet(cols)
    _, page = rp.build(tr.run_data(outputs(cols), file=reader(raw)))
    got = specs(page)
    assert len(got) == 1
    spec = got[0]
    stored = pq.read_table(io.BytesIO(raw))

    def watts(name: str) -> list[int]:
        return [round(float(v) * 1000) for v in stored.column(name).to_numpy()]

    s = spec["series"]
    assert s["load"] == watts("load_kw") and len(s["load"]) == 8760
    assert s["pv"] == watts("pv_used_kw") and s["genset"] == watts("genset_kw")
    assert s["unserved"] == watts("unserved_kw") and s["spilled"] == watts("pv_curtailed_kw")
    soc = stored.column("battery_soc_kwh").to_numpy()
    assert s["soc"] == [round(1000 * float(v) / CAP) for v in soc]
    assert spec["year"] == 5 and spec["tag"] == "D" and "note" not in spec
    presets = {p["label"]: (p["mode"], p["day"]) for p in spec["presets"]}
    assert presets["the cloudiest week"] == ("week", 100)
    assert presets["the week of the highest load"] == ("week", 300)
    assert presets["the week with the most unserved"] == ("week", 200)
    # the printed day is the first week's most typical day, the one the printed figure draws
    assert presets["the printed day"][0] == "day" and 0 <= presets["the printed day"][1] < 7
    assert spec["presets"][0]["label"] == "the printed day"


def test_a_series_that_is_zero_all_year_is_left_out() -> None:
    cols = year()
    cols["genset_kw"] = np.zeros(8760)
    cols["unserved_kw"] = np.zeros(8760)
    spec = rp.dispatch_spec(tr.run_data(outputs(cols), file=reader(parquet(cols))), 0)
    assert spec is not None
    assert "genset" not in spec["series"] and "unserved" not in spec["series"]
    assert "the week with the most unserved" not in [p["label"] for p in spec["presets"]]


@needs_pdf
def test_print_and_the_zip_drop_the_hours(monkeypatch: pytest.MonkeyPatch) -> None:
    import weasyprint

    cols = year()
    _, page = rp.build(tr.run_data(outputs(cols), file=reader(parquet(cols))))
    assert " data-dispatch='" in page
    got: list[str] = []

    class Printer:
        def __init__(self, string: str) -> None:
            got.append(string)

        def write_pdf(self) -> bytes:
            return b"%PDF"

    monkeypatch.setattr(weasyprint, "HTML", Printer)
    rp.render_pdf(page)
    assert "data-dispatch" not in got[0]
    assert rp.TAG_ATTR.sub("", page.replace(rp.report_template.SCRIPT, "")) == got[0]
    zipped = rp.MAP_ATTR.sub("", page)
    assert "data-dispatch" not in zipped and zipped.count("<figure") == page.count("<figure")


def test_no_stored_hours_no_picker() -> None:
    cols = year()
    _, page = rp.build(tr.run_data(outputs(cols), file=reader(None)))
    # the printed day is still drawn, from block 6's first week; only the picker is absent
    assert "A typical day of dispatch in the first week of the design year." in page
    assert " data-dispatch='" not in page


def test_mgpy_recost_reads_the_previews_hours_and_says_so() -> None:
    cols = year()
    raw = parquet(cols)
    d = tr.run_data(outputs(cols), file=reader(raw), engine="mgpy")
    # on the re-cost, block 6's files read as absent: its sizing is MicroGridsPy's
    assert d.file("block6@planner", "dispatch_8760.parquet") is None
    spec = rp.dispatch_spec(d, 0)
    assert spec is not None and spec["note"] == rp.DISPATCH_NOTE_MGPY
    assert spec["series"]["load"][:3] == [round(float(v) * 1000) for v in cols["load_kw"][:3]]


def test_the_picker_fetches_nothing_and_hides_in_print() -> None:
    assert "irepDispatch" in ri.SCRIPT
    assert not re.search(r"https?:|//cdn|@import|url\(|fetch\(|XMLHttpRequest", ri.SCRIPT)
    assert re.search(
        r"@media print \{ \.irep-dispatch \{ display: none !important; \} \}", ri.STYLE
    )
