"""Block 5's resource adapters, offline against the fake APIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from gisele.core.types import Artefact
from gisele.data import resource
from gisele.data.adapters import MEMO, DataContext
from gisele.data.cache import Cache
from tests.fixtures import synthetic
from tests.fixtures.pvgis_fake import TMY_YEARS, FakeSolarApis


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> DataContext:
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("synthetic_resource"))


def test_pvgis_typical_year_is_stitched_from_the_tmy_months(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", fake)
    a = resource.SOLAR.fetch_point(ctx.for_run(), synthetic.LAT0, synthetic.LON0, "MOZ")
    p = a.payload
    assert a.available and a.provenance[0].dataset_id == "pvgis"
    kw = np.asarray(p["pv_kw_per_kwp"])
    assert kw.shape == (8760,) and kw.min() >= 0
    # one seriescalc request per year of the database, plus tmy, PVcalc, PVcalc flat and the
    # horizon; the hourly years kept are the TMY's, every other year by its total alone
    assert sum(u.endswith("/seriescalc") for u in fake.calls) == 19
    assert len(fake.calls) == 23
    assert len(p["per_year"]) == len(set(TMY_YEARS))
    # local hours: the sun peaks around local noon (UTC+2 at 34.7 E)
    assert 10 <= int(np.argmax(kw.reshape(365, 24).mean(0))) <= 12
    assert p["utc_offset_h"] == 2
    assert len(p["monthly_kwh_per_kwp_longterm"]) == 12


def test_nasa_power_when_pvgis_fails_and_the_run_allows_it(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(fail_pvgis=True))
    a = resource.SOLAR.fetch_point(
        ctx.for_run(), synthetic.LAT0, synthetic.LON0, "MOZ", fallback_nasa=True
    )
    assert a.available
    assert a.provenance[0].dataset_id == "nasa-power"
    assert "in its place (Study options)" in (a.note or "")
    assert len(a.payload["pv_kw_per_kwp"]) == 8760


def test_point_cache_answers_the_second_call(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", fake)
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    a = resource.SOLAR.fetch_point(c, -23.0601, 34.7302, "MOZ")
    n = len(fake.calls)
    b = resource.SOLAR.fetch_point(c, -23.0598, 34.7299, "MOZ")  # the same 0.01 degree point
    assert len(fake.calls) == n
    assert a.payload["pv_kw_per_kwp"] == b.payload["pv_kw_per_kwp"]


def test_a_pvgis_blip_does_not_persist(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PVGIS down for one call, the run allowing NASA POWER: that call gets NASA POWER's year, kept
    under its own key and never under PVGIS's; the next call asks PVGIS again and keeps its
    answer."""
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    lat, lon = -23.35, 34.72
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(fail_pvgis=True))
    a = resource.SOLAR.fetch_point(c, lat, lon, "MOZ", fallback_nasa=True)
    assert resource.source_of(a) == "nasa-power" and "NASA POWER" in (a.note or "")
    assert c.point_cache.get(resource.SOLAR.key("pvgis", lat, lon)) is None
    assert c.point_cache.get(resource.SOLAR.key("nasa-power", lat, lon)) is not None
    up = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", up)
    b = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert resource.source_of(b) == "pvgis"
    assert any("re.jrc.ec.europa.eu" in u for u in up.calls)
    n = len(up.calls)
    again = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert resource.source_of(again) == "pvgis" and len(up.calls) == n  # from the cache


def test_the_fallback_answers_from_its_own_key_while_pvgis_stays_down(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    down = FakeSolarApis(fail_pvgis=True)
    monkeypatch.setattr(resource.SOLAR, "http", down)
    first = resource.SOLAR.fetch_point(c, -23.10, 34.70, "MOZ", fallback_nasa=True)
    asked = sum("power.larc.nasa.gov" in u for u in down.calls)
    second = resource.SOLAR.fetch_point(c, -23.10, 34.70, "MOZ", fallback_nasa=True)
    assert sum("power.larc.nasa.gov" in u for u in down.calls) == asked  # NASA not asked again
    assert resource.source_of(second) == "nasa-power"
    assert second.payload["pv_kw_per_kwp"] == first.payload["pv_kw_per_kwp"]


def test_the_fallback_stored_under_pvgis_key_before_the_fix_is_replaced(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NASA POWER's year under PVGIS's key is asked again, and PVGIS's answer replaces it."""
    from gisele.data.cache import cache_key

    assert resource.SOLAR.key("pvgis", 0.35, 32.58) == cache_key(
        "solar-point",
        "pvgis-5.3|power|holes=PVGIS-ERA5;loss=14.0;optimalangles=1;peakpower=1;"
        "per_year_rule=longterm-where-broken/358;raddatabase=PVGIS-SARAH3,PVGIS-ERA5",
        "pt:0.35,32.58",
        "solar/1",
    )
    assert resource.SOLAR.key("nasa-power", 0.35, 32.58) == cache_key(
        "solar-point", "nasa-power-hourly-2023", "pt:0.35,32.58", "solar/1"
    )
    lat, lon = -23.20, 34.60
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(fail_pvgis=True))
    old = resource.SOLAR.fetch_point(c, lat, lon, "MOZ", fallback_nasa=True)
    c.point_cache.put(resource.SOLAR.key("pvgis", lat, lon), old)  # as the old code stored it
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis())
    fresh = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert resource.source_of(fresh) == "pvgis"
    kept = c.point_cache.get(resource.SOLAR.key("pvgis", lat, lon))
    assert kept is not None and resource.source_of(kept) == "pvgis"


def test_south_of_the_equator_the_array_faces_north(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """South of the equator every PV request (PVcalc and each seriescalc) asks for aspect 180, north
    on PVGIS's convention (0 south, 90 west, -90 east), with the inclination alone optimised; north
    of it the optimal angles stay. The request is kept with the result, and a year cached under the
    old request never answers."""
    from gisele.data.cache import cache_key

    fake = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", fake)
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    lat, lon = -23.31, 34.66
    # a year cached under the optimal-angles request, as before the fix
    legacy = cache_key("solar-point", "pvgis-5.3|power", f"pt:{lat:.2f},{lon:.2f}", "solar/1")
    assert resource.SOLAR.key("pvgis", lat, lon) != legacy
    c.point_cache.put(
        legacy, resource.SOLAR.fetch_point(ctx.for_run(), synthetic.LAT0, synthetic.LON0, "MOZ")
    )
    fake.calls.clear()
    fake.params.clear()
    a = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert any(u.endswith("/PVcalc") for u in fake.calls)  # asked, not served the old year
    # every request but the flat reference
    pv = [
        q
        for u, q in zip(fake.calls, fake.params, strict=True)
        if u.endswith("calc") and q.get("angle") != 0
    ]
    assert pv and all(
        q["aspect"] == 180 and q["optimalinclination"] == 1 and "optimalangles" not in q for q in pv
    )
    m = a.payload["mounting"]
    assert m["azimuth_deg"] == 180.0
    assert m["request"] == {
        "peakpower": 1,
        "loss": resource.PV_LOSS_PCT,
        "aspect": 180,
        "optimalinclination": 1,
        "raddatabase": "PVGIS-SARAH3",
    }
    assert c.point_cache.get(resource.SOLAR.key("pvgis", lat, lon)) is not None
    # north of the equator: PVGIS's optimal angles, and the key they were cached under
    fake.params.clear()
    b = resource.SOLAR.fetch_point(ctx.for_run(), 0.35, 32.58, "UGA")
    assert all(
        q.get("optimalangles") == 1 and "aspect" not in q
        for q in fake.params
        if "loss" in q and q.get("angle") != 0  # but the flat reference
    )
    assert b.payload["mounting"]["request"] == {
        **resource.OPTIMAL_ANGLES,
        "raddatabase": "PVGIS-SARAH3",
    }
    # a year cached there before the fix kept no request: it was the optimal angles
    old = Artefact(payload={**b.payload, "mounting": {"slope_deg": 1.0}}, provenance=b.provenance)
    c.point_cache.put(resource.SOLAR.key("pvgis", 0.35, 32.58), old)
    n = len(fake.calls)
    hit = resource.SOLAR.fetch_point(c, 0.35, 32.58, "UGA")
    assert len(fake.calls) == n and hit.payload["mounting"]["request"] == resource.OPTIMAL_ANGLES
    # a point that rounds to the equator keeps the optimal angles
    assert resource.pv_request(resource.point_key(-0.001, 32.58)[0]) == resource.OPTIMAL_ANGLES


def test_solar_atlas_and_dem_from_the_mirrors(ctx: DataContext) -> None:
    g = resource.SOLAR_ATLAS.sample(ctx.for_run(), synthetic.LAT0, synthetic.LON0, "MOZ")
    assert g.payload["PVOUT"] == pytest.approx(4.35 * 365, rel=1e-4)
    b = (synthetic.LON0 - 0.02, synthetic.LAT0 - 0.02, synthetic.LON0 + 0.02, synthetic.LAT0 + 0.02)
    d = resource.DEM.fetch_bounds(ctx.for_run(), b, "MOZ")
    assert d.available and d.provenance[0].dataset_id == "copernicus-dem-glo30"
    assert np.isfinite(d.payload.data).all()
    assert 20 < float(np.nanmedian(d.payload.data)) < 70


class _Flaky:
    """A client that fails with `errors` in turn, then answers."""

    def __init__(self, errors: list[Exception]) -> None:
        self.errors = list(errors)
        self.asked = 0

    def get(self, url: str, params: dict[str, object], timeout: float) -> object:
        import httpx

        self.asked += 1
        if self.errors:
            raise self.errors.pop(0)
        req = httpx.Request("GET", url)
        return httpx.Response(200, json={"ok": True}, request=req)


def _status(code: int) -> Exception:
    import httpx

    req = httpx.Request("GET", "https://re.jrc.ec.europa.eu/api/v5_3/tmy")
    return httpx.HTTPStatusError("x", request=req, response=httpx.Response(code, request=req))


def test_a_slow_service_is_asked_again_before_it_counts_as_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A slow answer or a busy machine must not switch a run's solar year. Timeouts, dropped
    connections and 5xx are asked again with backoff; the answer that finally comes is the run's."""
    import httpx

    waits: list[float] = []
    flaky = _Flaky(
        [httpx.ReadTimeout("slow"), httpx.ConnectError("dropped"), _status(503), _status(429)]
    )
    monkeypatch.setattr(resource, "_client", flaky)
    out = resource.http_json("https://re.jrc.ec.europa.eu/api/v5_3/tmy", {}, sleep=waits.append)
    assert out == {"ok": True} and flaky.asked == 5
    assert waits == [5.0, 10.0, 20.0, 40.0]


def test_a_refusal_is_raised_at_once_and_an_outage_after_the_patience(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 4xx says the same on every machine (the point outside the service's coverage): no
    second request. An outage longer than the patience is raised, and PVGIS is down."""
    import httpx

    waits: list[float] = []
    refused = _Flaky([_status(400)])
    monkeypatch.setattr(resource, "_client", refused)
    with pytest.raises(httpx.HTTPStatusError):
        resource.http_json("https://re.jrc.ec.europa.eu/api/v5_3/tmy", {}, sleep=waits.append)
    assert refused.asked == 1 and waits == []
    down = _Flaky([httpx.ConnectError("down")] * 100)
    monkeypatch.setattr(resource, "_client", down)
    clock = [0.0]
    monkeypatch.setattr(resource.time, "monotonic", lambda: clock[0])

    def sleep(s: float) -> None:
        waits.append(s)
        clock[0] += s

    with pytest.raises(httpx.ConnectError):
        resource.http_json("https://re.jrc.ec.europa.eu/api/v5_3/tmy", {}, sleep=sleep)
    assert sum(waits) <= resource.PATIENCE_S
    assert waits[:6] == list(resource.BACKOFF_S) and set(waits[6:]) <= {160.0}


def test_a_pvgis_that_gives_no_year_fails_the_run_by_default(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No silent switch to NASA POWER. With the Study options switch off, the default, a PVGIS that
    gives no year raises, naming PVGIS and the switch, NASA POWER is never asked, and a NASA POWER
    year cached by an earlier run with the switch on is not read either."""
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    lat, lon = -23.40, 34.80
    down = FakeSolarApis(fail_pvgis=True)
    monkeypatch.setattr(resource.SOLAR, "http", down)
    with pytest.raises(resource.SolarUnavailable, match="PVGIS did not answer for 10 minutes"):
        resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert not any("power.larc.nasa.gov" in u for u in down.calls)
    resource.SOLAR.fetch_point(c, lat, lon, "MOZ", fallback_nasa=True)  # cached for later
    with pytest.raises(resource.SolarUnavailable) as err:
        resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert "Solar source when PVGIS is down" in str(err.value)


def test_pvgis_is_tagged_measured_and_every_fetch_says_its_source(
    ctx: DataContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """M for PVGIS's year, P for NASA POWER's."""
    import json
    import logging

    from gisele.core.types import Tag

    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    lat, lon = -23.45, 34.85
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis())
    caplog.set_level(logging.INFO, logger="gisele.data.solar")
    fresh = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert fresh.tag == Tag.MEASURED
    rec = resource.solar_record(fresh)
    assert rec["source"] == "pvgis" and rec["service_version"] == "5.3"
    assert rec["label"] == f"PVGIS 5.3, {rec['dataset']}" and rec["tag"] == "measured"
    old = fresh.provenance[0].model_copy(update={"tag": Tag.PROXY})
    c.point_cache.put(
        resource.SOLAR.key("pvgis", lat, lon),
        resource.Artefact(payload=fresh.payload, provenance=(old,)),
    )
    again = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert again.tag == Tag.MEASURED
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(fail_pvgis=True))
    nasa = resource.SOLAR.fetch_point(c, -23.50, 34.90, "MOZ", fallback_nasa=True)
    assert nasa.tag == Tag.PROXY and resource.solar_record(nasa)["tag"] == "proxy"
    lines = [
        json.loads(r.getMessage().split("solar fetch ", 1)[1])
        for r in caplog.records
        if r.name == "gisele.data.solar" and r.getMessage().startswith("solar fetch ")
    ]
    assert [(x["event"], x["source"]) for x in lines] == [
        ("fetched", "pvgis"),
        ("cached", "pvgis"),
        ("fetched", "nasa-power"),
    ]
    assert lines[0]["version"].startswith("5.3-") and lines[0]["point"] == "-23.45,34.85"
    assert "PVGIS did not answer" in lines[2]["fallback"]


# --------------------------------------------------------------- the PVGIS record

SARAH3 = "PVGIS-SARAH3"
# Naming the database and asking every year must leave every byte of it
TODAY = {
    (-23.06, 34.73, "MOZ"): {
        "pv_kw_per_kwp": "69c3cac368f817d1",
        "per_year": "fb1556c5470248b4",
        "tmy_months": "c4427513ccd0a64c",
    },
    (0.35, 32.58, "UGA"): {
        "pv_kw_per_kwp": "ae41140d9ded67d7",
        "per_year": "956ee4a9a60f270b",
        "tmy_months": "c4427513ccd0a64c",
    },
}


def _digest(x: object) -> str:
    import hashlib
    import json

    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()[:16]


def test_the_typical_year_is_todays_byte_for_byte() -> None:
    for (lat, lon, iso3), want in TODAY.items():
        p = resource.pvgis_point(lat, lon, iso3, FakeSolarApis())
        assert {k: _digest(p[k]) for k in want} == want


def test_every_pvgis_request_names_the_database(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every call that reads the radiation database names it, PVGIS-SARAH3 (tmy too: PVGIS 5.3 takes
    `raddatabase` there); the horizon reads the DEM alone and names none. The database and the rule
    are kept with the year."""
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", fake)
    a = resource.SOLAR.fetch_point(ctx.for_run(), -23.33, 34.61, "MOZ")
    for url, q in zip(fake.calls, fake.params, strict=True):
        if url.endswith("/printhorizon"):
            assert "raddatabase" not in q
        else:
            assert q["raddatabase"] == SARAH3, url
    p = a.payload
    assert p["database"] == p["database_asked"] == SARAH3
    assert p["database_rule"] == resource.DATABASE_RULE
    assert p["mounting"]["request"]["raddatabase"] == SARAH3
    assert p["meteo_data"]["radiation_db"] == SARAH3 and p["meteo_data"]["year_min"] == 2005
    assert a.provenance[0].version == "5.3-PVGIS-SARAH3"


def test_the_cache_key_carries_the_database(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NASA POWER's key does not move."""
    from gisele.data.cache import cache_key

    lat, lon = -23.37, 34.67
    label = (
        "aspect=180;holes=PVGIS-ERA5;loss=14.0;optimalinclination=1;peakpower=1;"
        "per_year_rule=longterm-where-broken/358;raddatabase=PVGIS-SARAH3,PVGIS-ERA5"
    )
    key = resource.SOLAR.key("pvgis", lat, lon)
    assert key == cache_key(
        "solar-point", f"pvgis-5.3|power|{label}", f"pt:{lat:.2f},{lon:.2f}", "solar/1"
    )
    before_358 = cache_key(
        "solar-point",
        "pvgis-5.3|power|aspect=180;holes=PVGIS-ERA5;loss=14.0;optimalinclination=1;"
        "peakpower=1;raddatabase=PVGIS-SARAH3,PVGIS-ERA5",
        f"pt:{lat:.2f},{lon:.2f}",
        "solar/1",
    )
    assert key != before_358
    holes_read_as_zero = cache_key(
        "solar-point",
        "pvgis-5.3|power|aspect=180;loss=14.0;optimalinclination=1;peakpower=1;"
        "raddatabase=PVGIS-SARAH3,PVGIS-ERA5",
        f"pt:{lat:.2f},{lon:.2f}",
        "solar/1",
    )
    assert key != holes_read_as_zero
    before = cache_key(  # The key
        "solar-point",
        "pvgis-5.3|power|aspect=180;loss=14.0;optimalinclination=1;peakpower=1",
        f"pt:{lat:.2f},{lon:.2f}",
        "solar/1",
    )
    assert key != before
    c = ctx.for_run()
    c.point_cache = Cache.local(tmp_path)
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", fake)
    old = resource.SOLAR.fetch_point(ctx.for_run(), lat, lon, "MOZ")
    stale = {k: v for k, v in old.payload.items() if k not in ("annual_kwh_per_kwp_by_year",)}
    c.point_cache.put(before, Artefact(payload=stale, provenance=old.provenance))
    fake.calls.clear()
    fresh = resource.SOLAR.fetch_point(c, lat, lon, "MOZ")
    assert any(u.endswith("/PVcalc") for u in fake.calls)
    assert fresh.payload["pv_kw_per_kwp"] == old.payload["pv_kw_per_kwp"]
    assert c.point_cache.get(key) is not None


def test_outside_sarah3_pvgis_s_global_database_answers(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where PVGIS refuses SARAH3 as outside its coverage (HTTP 400), every call is asked
    again of PVGIS-ERA5, PVGIS 5.3's own choice there, and the year says so. A point over
    the sea, refused in other words, is not asked again."""
    fake = FakeSolarApis()
    monkeypatch.setattr(resource.SOLAR, "http", fake)
    a = resource.SOLAR.fetch_point(ctx.for_run(), 10.0, 105.0, None)
    p = a.payload
    assert p["database"] == p["database_asked"] == "PVGIS-ERA5"
    assert p["mounting"]["request"]["raddatabase"] == "PVGIS-ERA5"
    assert a.provenance[0].version == "5.3-PVGIS-ERA5"
    assert len(p["annual_kwh_per_kwp_by_year"]) == 19
    asked = [q.get("raddatabase") for u, q in zip(fake.calls, fake.params, strict=True)]
    assert set(asked) == {SARAH3, "PVGIS-ERA5", None}  # None: the horizon
    from tests.fixtures.pvgis_fake import refusal

    assert resource.out_of_coverage(
        refusal(  # PVGIS 5.3's words, 19 Oct 2026
            "Location out of the spatial coverage of the radiation database selected. Please, "
            "selectanother database (PVGIS-ERA5)."
        )
    )
    assert not resource.out_of_coverage(
        refusal("Location over the sea. Please, select another location")
    )
    assert not resource.out_of_coverage(ConnectionError("down"))


def test_every_year_s_yield_and_sd_y_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """The annual yield of each of the database's 19 years on the typical year's basis (365 days, 29
    February dropped), PVGIS's SD_y and its E_y, with the hourly series kept for the TMY years
    alone."""
    from tests.fixtures.pvgis_fake import _pv_year

    fake = FakeSolarApis()
    lat, lon = -23.06, 34.73
    p = resource.pvgis_point(lat, lon, "MOZ", fake)
    by_year = p["annual_kwh_per_kwp_by_year"]
    assert list(by_year) == [str(y) for y in range(2005, 2024)]
    for y in (2005, 2008, 2016, 2023):  # 2008 and 2016 are leap years
        kw = np.asarray(_pv_year(lat, lon, y))
        hand = kw.sum() - (kw[59 * 24 : 60 * 24].sum() if len(kw) == 8784 else 0.0)
        # the fake's replies round each hour to 0.01 W, as PVGIS does
        assert by_year[str(y)] == pytest.approx(hand, abs=0.01)
    assert p["sd_y_kwh_per_kwp"] == fake.annual_sd(lat, lon)
    assert p["annual_kwh_per_kwp_longterm"] > 0
    assert sorted(p["per_year"]) == [str(y) for y in sorted(set(TMY_YEARS))]
    assert p["years_available"] == [2005, 2023]


def test_the_years_come_from_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    """The year range is PVGIS's reply's, not the code's: a year it adds is asked after the
    first round, a year it drops is not read, and the typical year does not move."""
    today = resource.pvgis_point(-23.06, 34.73, "MOZ", FakeSolarApis())
    longer = FakeSolarApis(years=(2005, 2024))
    p = resource.pvgis_point(-23.06, 34.73, "MOZ", longer)
    assert list(p["annual_kwh_per_kwp_by_year"])[-1] == "2024"
    assert len(p["annual_kwh_per_kwp_by_year"]) == 20
    assert sum(u.endswith("/seriescalc") for u in longer.calls) == 20
    shorter = resource.pvgis_point(-23.06, 34.73, "MOZ", FakeSolarApis(years=(2007, 2023)))
    assert min(shorter["annual_kwh_per_kwp_by_year"]) == "2007"
    for q in (p, shorter):
        assert q["pv_kw_per_kwp"] == today["pv_kw_per_kwp"]
        assert q["per_year"] == today["per_year"]


def test_a_reply_from_another_database_is_refused() -> None:
    """A typical year is never stitched from a database other than the one asked for."""
    fake = FakeSolarApis()

    def wrong(url: str, params: dict[str, object]) -> object:
        reply = fake(url, params)
        if url.endswith("/tmy"):
            reply = {**reply, "inputs": {"meteo_data": {"radiation_db": "PVGIS-ERA5"}}}
        return reply

    with pytest.raises(ValueError, match="tmy answered from PVGIS-ERA5, asked for PVGIS-SARAH3"):
        resource.pvgis_point(-23.06, 34.73, "MOZ", wrong)


def _holed(fake: FakeSolarApis, holes: dict[str, set[int]], day: str = "0115") -> object:
    """The fake with a satellite outage: every hour of `day` (MMDD) of the named databases' years
    answered with no radiation and the sun's height 0, as PVGIS 5.3 answers SARAH3's holes."""

    def http(url: str, params: dict[str, object]) -> object:
        reply = fake(url, params)
        db = str(params.get("raddatabase", SARAH3))
        if url.endswith("/seriescalc") and int(str(params["startyear"])) in holes.get(db, set()):
            rows = [
                {**r, "P": 0.0, "H_sun": 0.0} if str(r["time"])[4:8] == day else r
                for r in reply["outputs"]["hourly"]  # type: ignore[index]
            ]
            reply = {**reply, "outputs": {"hourly": rows}}  # type: ignore[dict-item]
        return reply

    return http


def test_a_hole_in_sarah3_is_filled_from_era5() -> None:
    """A SARAH3 day with no radiation while the sun is up is filled from PVGIS-ERA5's same hours on
    the same PV system, asked only for the years with holes, and the year says which hours. On the
    fake ERA5 gives SARAH3's numbers, so the filled typical year is the one without the outage at
    every hour but the day's twilight, the sun 3 degrees up at most, which stays at 0."""
    lat, lon = -23.06, 34.73
    today = resource.pvgis_point(lat, lon, "MOZ", FakeSolarApis())
    fake = FakeSolarApis()
    # 15 January 2015 is in the typical year (January's TMY year), 2010 is not
    p = resource.pvgis_point(lat, lon, "MOZ", _holed(fake, {SARAH3: {2010, 2015}}))
    got, want = np.asarray(p["pv_kw_per_kwp"]), np.asarray(today["pv_kw_per_kwp"])
    off = np.flatnonzero(got != want)
    assert len(off) <= 2 and (got[off] == 0).all() and want[off].max() < 0.01
    assert want[off].sum() < 1e-4 * want.sum()
    for y, kwh in today["annual_kwh_per_kwp_by_year"].items():
        assert p["annual_kwh_per_kwp_by_year"][y] == pytest.approx(kwh, rel=1e-4)
    era5 = [
        int(q["startyear"])
        for u, q in zip(fake.calls, fake.params, strict=True)
        if u.endswith("/seriescalc") and q.get("raddatabase") == "PVGIS-ERA5"
    ]
    assert sorted(era5) == [2010, 2015]
    day = [f"20150115:{h:02d}10" for h in range(24)]
    up = int((resource.sun_height_deg(lat, lon, day) > resource.HOLE_SUN_DEG).sum())
    assert 10 <= up <= 14
    h = p["holes"]
    assert h["rule"] == resource.HOLE_RULE and h["filled_from"] == "PVGIS-ERA5"
    assert h["filled_hours_by_year"] == {"2010": up, "2015": up}
    assert h["typical_year_filled_hours"] == up
    assert h["typical_year_filled_days"] == ["2015-01-15"]
    assert today["holes"]["filled_from"] is None and today["holes"]["filled_hours_by_year"] == {}


def test_a_hole_era5_cannot_fill_fails_the_fetch(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An outage in both databases' same hours fails the fetch, never zero sun; a run stops naming
    PVGIS unless it takes NASA POWER's year (the Study options switch). Where ERA5 is the database
    asked, outside SARAH3, a hole has nothing to fill it and fails."""
    both = {SARAH3: {2015}, "PVGIS-ERA5": {2015}}
    with pytest.raises(ValueError, match=r"no radiation for .* in SARAH3 or ERA5, the first 2015"):
        resource.pvgis_point(-23.06, 34.73, "MOZ", _holed(FakeSolarApis(), both))
    with pytest.raises(ValueError, match="PVGIS-ERA5 has no radiation for"):
        resource.pvgis_point(10.0, 105.0, None, _holed(FakeSolarApis(), both))
    monkeypatch.setattr(resource.SOLAR, "http", _holed(FakeSolarApis(), both))
    with pytest.raises(resource.SolarUnavailable, match="no radiation for"):
        resource.SOLAR.fetch_point(ctx.for_run(), -23.51, 34.91, "MOZ")
    a = resource.SOLAR.fetch_point(ctx.for_run(), -23.51, 34.91, "MOZ", fallback_nasa=True)
    assert resource.source_of(a) == "nasa-power"


def test_night_shade_and_a_lit_hour_are_not_holes() -> None:
    """A hole needs all three (`HOLE_RULE`): the sun more than 3 degrees up by NOAA's solar
    position, no radiation on the plane, and PVGIS's own sun height 0."""
    lat, lon = -15.0678, 39.12632
    zero = {"P": 0.0, "Gb(i)": 0.0, "Gd(i)": 0.0, "Gr(i)": 0.0, "H_sun": 0.0}
    rows = [
        {"time": "20080517:0004", **zero},  # night
        {"time": "20080517:1004", **zero},  # the outage: the sun 54 degrees up
        {"time": "20080517:1004", **zero, "H_sun": 54.1},  # PVGIS sees the sun: shade
        {"time": "20080517:1004", **zero, "Gd(i)": 80.0},  # diffuse light on the plane
        {"time": "20080517:1004", "P": 0.0},  # no H_sun: not PVGIS's 0
        {
            "time": "20080516:1004",
            "P": 640.2,
            "Gb(i)": 702.1,
            "Gd(i)": 98.3,
            "Gr(i)": 4.4,
            "H_sun": 54.4,
        },  # the day before, lit
    ]
    assert resource.holes(rows, lat, lon).tolist() == [False, True, False, False, False, False]
    sun = resource.sun_height_deg(lat, lon, ["20080517:0004", "20080517:1004"])
    assert sun[0] < -30 and sun[1] == pytest.approx(54.0, abs=1.0)
    assert resource.holes([], lat, lon).size == 0


# PVGIS's per-year optimum broken near the equator ---------


@pytest.fixture
def quick_breaks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resource, "BROKEN_WAIT_S", (0.0, 0.0))


def _series_asked(fake: FakeSolarApis) -> list[dict[str, Any]]:
    return [q for u, q in zip(fake.calls, fake.params, strict=True) if u.endswith("/seriescalc")]


def test_a_year_answering_500_puts_the_whole_site_on_the_long_term_angles(
    quick_breaks: None,
) -> None:
    fake = FakeSolarApis(broken=frozenset({2006, 2012}))
    p = resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    m = p["mounting"]
    assert m["rule"] == resource.LONGTERM_RULE
    assert m["per_year_optimum_broke"] == {
        "years_http_500": [2006, 2012],
        "years_flat": [],
        "years_cleared_on_confirmation": [],
    }
    # PVcalc's long-term angles: its inclination, and the aspect it was asked for south of
    # the equator
    assert m["request"]["angle"] == m["slope_deg"] and m["request"]["aspect"] == 180
    asked = _series_asked(fake)
    # each broken year asked three times at the per-year optimum before it counts, every year once
    # more at the long-term angles, then each broken year once more at its per-year optimum, the
    # confirmation: the whole site, one tilt rule
    first = [q for q in asked if "angle" not in q]
    again = [q for q in asked if "angle" in q]
    assert sum(int(q["startyear"]) == 2006 for q in first) == 4
    assert sorted(int(q["startyear"]) for q in again) == list(range(2005, 2024))
    assert all("optimalinclination" not in q and "optimalangles" not in q for q in again)
    assert len(p["annual_kwh_per_kwp_by_year"]) == 19


def test_a_500_that_clears_on_the_confirmation_keeps_the_per_year_optimum(
    quick_breaks: None,
) -> None:
    """A transient 500 past the three asks: once the long-term requests have answered, the year
    asked once more answers, so the site keeps its per-year optimum with that year, and the record
    says which years cleared."""
    holds = resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", FakeSolarApis())
    fake = FakeSolarApis(outage={2010: 3})
    p = resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    m = p["mounting"]
    assert "per_year_optimum_broke" not in m
    assert m["per_year_500_cleared"] == {"years_http_500": [2010], "rule": resource.CLEARED_RULE}
    assert m["rule"] == holds["mounting"]["rule"] and "angle" not in m["request"]
    # the numbers are the per-year path's: every year, the typical year and the record
    # but for the cleared years named
    assert {k: v for k, v in p.items() if k != "mounting"} == {
        k: v for k, v in holds.items() if k != "mounting"
    }
    assert {k: v for k, v in m.items() if k != "per_year_500_cleared"} == holds["mounting"]
    asked = [q for q in _series_asked(fake) if int(q["startyear"]) == 2010]
    assert [("angle" in q) for q in asked] == [False, False, False, True, False]


def test_a_500_that_holds_on_the_confirmation_switches_the_site(quick_breaks: None) -> None:
    """One year's 500 clears and another's holds: the broken optimum answers 500 every
    time, so the whole site goes to the long-term angles, and both are named."""
    fake = FakeSolarApis(broken=frozenset({2006}), outage={2010: 3})
    p = resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    m = p["mounting"]
    assert m["rule"] == resource.LONGTERM_RULE and "per_year_500_cleared" not in m
    assert m["per_year_optimum_broke"] == {
        "years_http_500": [2006],
        "years_flat": [],
        "years_cleared_on_confirmation": [2010],
    }


def test_a_flat_year_puts_the_whole_site_on_the_long_term_angles(quick_breaks: None) -> None:
    fake = FakeSolarApis(flat=frozenset({2005, 2009}))
    p = resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    assert p["mounting"]["per_year_optimum_broke"] == {
        "years_http_500": [],
        "years_flat": [2005, 2009],
    }
    by_year = p["annual_kwh_per_kwp_by_year"]
    # the flat years' third of a year is asked again: every year now near the long term
    assert min(by_year.values()) >= 0.9 * p["annual_kwh_per_kwp_longterm"]


def test_a_site_whose_per_year_optimum_holds_is_asked_as_before() -> None:
    fake = FakeSolarApis()
    p = resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    asked = _series_asked(fake)
    assert len(asked) == 19 and not any("angle" in q for q in asked)
    m = p["mounting"]
    assert set(m) == {"slope_deg", "azimuth_deg", "loss_pct", "technology", "request", "rule"}
    assert m["rule"] == "facing north, the inclination optimised by PVGIS (south of the equator)"


def test_a_collapsed_year_no_trigger_catches_fails_the_fetch(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSolarApis(low=frozenset({2010}))
    with pytest.raises(ValueError, match=r"year\(s\) 2010 \(\d+\) kWh/kWp under 70%"):
        resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(low=frozenset({2010})))
    with pytest.raises(resource.SolarUnavailable, match="under 70%"):
        resource.SOLAR.fetch_point(ctx.for_run(), synthetic.LAT0 + 0.3, synthetic.LON0, "MOZ")


# PVcalc's optimal angles broken too, at some points north of the equator

NORTH_OF_EQUATOR = (1.5, 33.5)
EVERY_YEAR = frozenset(range(2005, 2024))


def _calc_asked(fake: FakeSolarApis) -> list[dict[str, Any]]:
    """PVcalc's requests but the flat reference, which is asked beside them in one round."""
    return [
        q
        for u, q in zip(fake.calls, fake.params, strict=True)
        if u.endswith("/PVcalc") and q.get("angle") != 0
    ]


def _flat_asked(fake: FakeSolarApis) -> list[dict[str, Any]]:
    return [
        q
        for u, q in zip(fake.calls, fake.params, strict=True)
        if u.endswith("/PVcalc") and q.get("angle") == 0
    ]


def test_a_broken_pvcalc_optimum_takes_the_equator_facing_long_term_angles(
    quick_breaks: None,
) -> None:
    fake = FakeSolarApis(calc_broken=True, broken=EVERY_YEAR)
    p = resource.pvgis_point(*NORTH_OF_EQUATOR, "UGA", fake)
    m = p["mounting"]
    assert m["longterm_optimum_broke"] == {
        "rule": resource.CALC_RULE,
        "aspect": resource.ASPECT_SOUTH,
        "optimalinclination": 1,
    }
    assert m["rule"] == resource.LONGTERM_RULE
    assert m["per_year_optimum_broke"]["years_http_500"] == sorted(EVERY_YEAR)
    assert m["request"]["aspect"] == resource.ASPECT_SOUTH == m["azimuth_deg"]
    assert m["request"]["angle"] == m["slope_deg"] == 2.0
    # PVcalc at its optimum three times (the first and BROKEN_WAIT_S), the equator-facing
    # request once, then the optimum once more, the confirmation
    asked = _calc_asked(fake)
    assert ["optimalangles" in q for q in asked] == [True, True, True, False, True]
    assert asked[3]["aspect"] == 0 and asked[3]["optimalinclination"] == 1
    assert len(p["annual_kwh_per_kwp_by_year"]) == 19


def test_a_pvcalc_500_that_clears_keeps_the_optimal_angles(quick_breaks: None) -> None:
    """PVcalc's optimum answers 500 past the three asks and then answers: an outage, so the
    site keeps PVcalc's optimal angles, and its record and every number are as they were."""
    holds = resource.pvgis_point(*NORTH_OF_EQUATOR, "UGA", FakeSolarApis())
    fake = FakeSolarApis(calc_outage=3)
    p = resource.pvgis_point(*NORTH_OF_EQUATOR, "UGA", fake)
    assert "longterm_optimum_broke" not in p["mounting"]
    assert p == holds
    assert ["optimalangles" in q for q in _calc_asked(fake)] == [True, True, True, False, True]


def test_a_northern_site_whose_pvcalc_answers_is_asked_as_before() -> None:
    fake = FakeSolarApis()
    p = resource.pvgis_point(*NORTH_OF_EQUATOR, "UGA", fake)
    assert "longterm_optimum_broke" not in p["mounting"]
    asked = _calc_asked(fake)
    assert len(asked) == 1 and asked[0]["optimalangles"] == 1 and "aspect" not in asked[0]


def test_a_500_at_both_angle_rules_is_pvgis_down(quick_breaks: None) -> None:
    import httpx

    fake = FakeSolarApis(broken=frozenset({2006}), broken_always=True)
    with pytest.raises(httpx.HTTPStatusError) as got:
        resource.pvgis_point(synthetic.LAT0, synthetic.LON0, "MOZ", fake)
    assert got.value.response.status_code == 500 and resource.may_pass(got.value)


def test_http_json_raises_a_500_at_once_without_retry_500(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    class Client:
        def __init__(self, codes: list[int]) -> None:
            self.codes, self.asked = codes, 0

        def get(self, url: str, params: Any = None, timeout: float = 0) -> httpx.Response:
            code = self.codes[min(self.asked, len(self.codes) - 1)]
            self.asked += 1
            return httpx.Response(code, json={"ok": code}, request=httpx.Request("GET", url))

    url = "https://re.jrc.ec.europa.eu/api/v5_3/seriescalc"
    for codes, retry, asked in (
        ([500, 200], False, 1),
        ([500, 200], True, 2),
        ([503, 200], False, 2),
    ):
        client = Client(codes)
        monkeypatch.setattr(resource, "_client", client)
        if asked == 1:
            with pytest.raises(httpx.HTTPStatusError):
                resource.http_json(url, {}, sleep=lambda s: None, retry_500=retry)
        else:
            assert resource.http_json(url, {}, sleep=lambda s: None, retry_500=retry) == {"ok": 200}
        assert client.asked == asked


# PVcalc's optimum below flat (near the equator in Kenya): asked for its optimal angles,
# PVcalc answered slope 0 with a nonsense azimuth and 551 kWh/kWp, where flat yields 1,766, and
# every per-year optimum there landed on 0 degrees too ---------------------------

BELOW_FLAT = (0.7, 38.5)


def test_every_point_is_asked_flat_once_beside_its_optimum() -> None:
    fake = FakeSolarApis()
    p = resource.pvgis_point(*BELOW_FLAT, "KEN", fake)
    assert "longterm_optimum_broke" not in p["mounting"]
    flat = _flat_asked(fake)
    assert len(flat) == 1 and flat[0]["angle"] == 0 and flat[0]["aspect"] == resource.ASPECT_SOUTH
    assert "optimalangles" not in flat[0] and "optimalinclination" not in flat[0]
    assert [("optimalangles" in q) for q in _calc_asked(fake)] == [True]


def test_an_optimum_below_flat_takes_the_equator_facing_long_term_angles() -> None:
    healthy = resource.pvgis_point(*BELOW_FLAT, "KEN", FakeSolarApis())
    fake = FakeSolarApis(calc_below_flat=True, flat=EVERY_YEAR)
    p = resource.pvgis_point(*BELOW_FLAT, "KEN", fake)
    m = p["mounting"]
    broke = m["longterm_optimum_broke"]
    lt = healthy["annual_kwh_per_kwp_longterm"]
    assert broke["rule"] == resource.BELOW_FLAT_RULE
    assert broke["flat_kwh_per_kwp"] == pytest.approx(lt, abs=0.01)
    assert broke["optimum_kwh_per_kwp"] == pytest.approx(lt / 3, abs=0.01)
    assert broke["aspect"] == resource.ASPECT_SOUTH and broke["optimalinclination"] == 1
    # the long-term yield the page shows and the guard reads is the equator-facing one,
    # never the broken third
    assert p["annual_kwh_per_kwp_longterm"] == pytest.approx(lt, abs=0.01)
    assert sum(p["monthly_kwh_per_kwp_longterm"]) == pytest.approx(lt, abs=0.1)
    assert m["rule"] == resource.LONGTERM_RULE
    assert m["per_year_optimum_broke"]["years_flat"] == sorted(EVERY_YEAR)
    assert m["request"]["aspect"] == resource.ASPECT_SOUTH == m["azimuth_deg"]
    assert m["request"]["angle"] == m["slope_deg"] == 1.0
    assert p["annual_kwh_per_kwp_by_year"] == healthy["annual_kwh_per_kwp_by_year"]
    asked = _calc_asked(fake)
    assert ["optimalangles" in q for q in asked] == [True, False]
    assert asked[1]["aspect"] == 0 and asked[1]["optimalinclination"] == 1


def test_an_equator_facing_answer_below_flat_too_takes_flat() -> None:
    fake = FakeSolarApis(calc_below_flat=True, facing_below_flat=True, flat=EVERY_YEAR)
    p = resource.pvgis_point(*BELOW_FLAT, "KEN", fake)
    m = p["mounting"]
    broke = m["longterm_optimum_broke"]
    assert broke["rule"] == resource.BELOW_FLAT_RULE
    assert broke["angle"] == 0 and broke["aspect"] == resource.ASPECT_SOUTH
    assert m["slope_deg"] == 0.0 and m["request"]["angle"] == 0.0
    healthy = resource.pvgis_point(*BELOW_FLAT, "KEN", FakeSolarApis())
    assert p["annual_kwh_per_kwp_longterm"] == pytest.approx(
        healthy["annual_kwh_per_kwp_longterm"], abs=0.01
    )


def test_south_of_the_equator_an_answer_below_flat_takes_flat_without_asking_again() -> None:
    # south of the equator the point already asks the north-facing inclination, so a reply below
    # flat takes flat at once
    lat, lon = -0.5, 39.5
    fake = FakeSolarApis(facing_below_flat=True)
    p = resource.pvgis_point(lat, lon, "KEN", fake)
    broke = p["mounting"]["longterm_optimum_broke"]
    assert broke["rule"] == resource.BELOW_FLAT_RULE and broke["angle"] == 0
    assert len(_calc_asked(fake)) == 1 and len(_flat_asked(fake)) == 1


def test_a_pvcalc_500_whose_facing_answer_is_below_flat_takes_flat_and_says_both(
    quick_breaks: None,
) -> None:
    fake = FakeSolarApis(calc_broken=True, facing_below_flat=True, broken=EVERY_YEAR)
    p = resource.pvgis_point(*NORTH_OF_EQUATOR, "UGA", fake)
    broke = p["mounting"]["longterm_optimum_broke"]
    assert broke["rule"] == resource.BELOW_FLAT_RULE and broke["angle"] == 0
    assert broke["pvcalc_500"]["rule"] == resource.CALC_RULE
    assert p["mounting"]["slope_deg"] == 0.0


# PVcalc's long-term optimum outside PVGIS's own aspect range (in northern Kenya):
# slope 0 with azimuth -965, which seriescalc then refuses with HTTP 400 ------------

ASPECT_OUT = (3.5, 40.5)


def _series_aspects(fake: FakeSolarApis) -> set[float]:
    return {
        float(q["aspect"])
        for u, q in zip(fake.calls, fake.params, strict=True)
        if u.endswith("/seriescalc") and "aspect" in q
    }


def test_a_flat_optimum_with_an_azimuth_out_of_range_takes_the_equator_facing_aspect(
    quick_breaks: None,
) -> None:
    fake = FakeSolarApis(calc_angles=(0.0, -965.0), broken=EVERY_YEAR)
    p = resource.pvgis_point(*ASPECT_OUT, "KEN", fake)
    # never the -965 PVGIS would refuse: a flat plane has no azimuth, so the aspect taken is
    # the equator-facing one, which changes no kWh
    assert _series_aspects(fake) == {float(resource.ASPECT_SOUTH)}
    m = p["mounting"]
    assert m["slope_deg"] == 0.0 and m["azimuth_deg"] == float(resource.ASPECT_SOUTH)
    fix = m["longterm_azimuth_out_of_range"]
    assert fix["rule"] == resource.AZIMUTH_RULE
    assert fix["azimuth_answered"] == -965.0 and fix["azimuth_taken"] == resource.ASPECT_SOUTH
    assert p["annual_kwh_per_kwp_longterm"] > 0


def test_the_refused_aspect_is_what_fails(quick_breaks: None) -> None:
    # the fake refuses an aspect out of range as PVGIS does: asked at -965 it answers 400
    fake = FakeSolarApis()
    with pytest.raises(Exception, match="aspect"):
        fake(
            f"{resource.PVGIS_API}/seriescalc",
            {
                "lat": ASPECT_OUT[0],
                "lon": ASPECT_OUT[1],
                "angle": 0.0,
                "aspect": -965.0,
                "startyear": 2005,
            },
        )


def test_a_tilted_optimum_with_an_azimuth_out_of_range_fails_the_fetch(
    quick_breaks: None,
) -> None:
    # a tilted plane's azimuth matters, so it is not guessed
    fake = FakeSolarApis(calc_angles=(12.0, 400.0), broken=EVERY_YEAR)
    with pytest.raises(ValueError, match="outside PVGIS's own -180 to 180"):
        resource.pvgis_point(*ASPECT_OUT, "KEN", fake)


def test_an_azimuth_in_range_is_kept_as_answered(quick_breaks: None) -> None:
    # The other point's slope 0 with azimuth 8 is in range: asked and stored as PVGIS gave it
    fake = FakeSolarApis(calc_angles=(0.0, 8.0), broken=EVERY_YEAR)
    p = resource.pvgis_point(*ASPECT_OUT, "KEN", fake)
    assert _series_aspects(fake) == {8.0}
    assert p["mounting"]["azimuth_deg"] == 8.0
    assert "longterm_azimuth_out_of_range" not in p["mounting"]
