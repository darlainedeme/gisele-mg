"""Seen and said: text through the Overture division's Wikidata id with Portuguese first, Commons
photos, and news leads that carry their headline, source, date and link marked unverified and
nothing else; a source that does not answer reads "not reached" while the rest show; each section
kept for the day; nothing of the run moving.

Every outside service is a stub (no network in CI)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import seen
from gisele.api.app import create_app
from gisele.core.types import AOI
from gisele.data.adapters import MEMO
from gisele.data.cache import Cache
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON, LAT = 36.78, -13.67
TODAY = date(2026, 10, 28)
DIVISIONS = [
    {"division_id": "d1", "subtype": "county", "name": "Chigubo", "wikidata": "Q2444738"},
    {"division_id": "d2", "subtype": "region", "name": "Gaza", "wikidata": "Q466538"},
    {"division_id": "d3", "subtype": "country", "name": "Moçambique", "wikidata": "Q1029"},
]
NEWS_KEYS = {"headline", "source", "via", "date", "link", "unverified"}


def _entity(qid: str, label: str, pop: str | None) -> dict[str, Any]:
    claims = {}
    if pop:
        claims["P1082"] = [
            {
                "mainsnak": {"datavalue": {"value": {"amount": "+150000"}}},
                "qualifiers": {"P585": [{"datavalue": {"value": {"time": "+2007-00-00T"}}}]},
            },
            {
                "mainsnak": {"datavalue": {"value": {"amount": pop}}},
                "qualifiers": {"P585": [{"datavalue": {"value": {"time": "+2017-00-00T"}}}]},
            },
        ]
    return {
        "entities": {
            qid: {
                "labels": {"pt": {"value": label}, "en": {"value": label + " (en)"}},
                "descriptions": {"en": {"value": "district of Mozambique"}},
                "claims": claims,
                "sitelinks": {
                    "ptwiki": {"title": f"{label} (distrito)"},
                    "enwiki": {"title": f"{label} District"},
                },
            }
        }
    }


class Web:
    """The outside services, canned. `down` names hosts that do not answer."""

    def __init__(self) -> None:
        self.down: set[str] = set()
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def __call__(self, url: str, params: dict[str, Any] | None = None) -> Any:
        self.calls.append((url, params))
        host = url.split("/")[2]
        if host in self.down:
            raise seen.NotReached("HTTP 403")
        if "wikidata.org" in url:
            qid = url.rsplit("/", 1)[1].removesuffix(".json")
            return _entity(qid, "Chigubo" if qid == "Q2444738" else "Gaza", "+194775")
        if "wikipedia.org" in url:
            lang = host.split(".")[0]
            title = url.rsplit("/", 1)[1]
            return {
                "title": title.replace("_", " "),
                "extract": f"{lang} text",
                "content_urls": {"desktop": {"page": f"https://{host}/wiki/{title}"}},
            }
        if "commons" in url:
            return {
                "query": {
                    "pages": {
                        "2": {
                            "title": "File:Far.jpg",
                            "coordinates": [{"dist": 8200.0}],
                            "imageinfo": [{"thumburl": "t2", "descriptionurl": "d2"}],
                        },
                        "1": {
                            "title": "File:Near.jpg",
                            "coordinates": [{"dist": 1500.0}],
                            "imageinfo": [
                                {
                                    "thumburl": "t1",
                                    "descriptionurl": "d1",
                                    "extmetadata": {
                                        "Artist": {"value": '<a href="u">Ana</a>'},
                                        "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                    },
                                }
                            ],
                        },
                    }
                }
            }
        if "gdeltproject" in url:
            return {
                "articles": [
                    {
                        "title": "Chigubo road",
                        "domain": "example.mz",
                        "seendate": "20260901T120000Z",
                        "url": "https://example.mz/a",
                        "language": "Portuguese",
                        "socialimage": "https://example.mz/i.jpg",
                    }
                ]
            }
        if "reliefweb" in url:
            return {
                "data": [
                    {
                        "id": 9,
                        "fields": {
                            "title": "Gaza update",
                            "url_alias": "https://reliefweb.int/report/x",
                            "date": {"original": "2026-05-02T00:00:00+00:00"},
                            "source": [{"shortname": "OCHA"}],
                            "body": "the article's text, never kept",
                        },
                    }
                ]
            }
        if "gdacs" in url:

            def ev(name: str, lon: float, lat: float, alert: str, day: str) -> dict[str, Any]:
                return {
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {
                        "name": name, "alertlevel": alert, "fromdate": f"{day}T00:00:00",
                        "url": {"report": f"https://gdacs.org/{name}"},
                    },
                }  # fmt: skip

            return {
                "features": [
                    ev("near-green", LON + 0.5, LAT, "Green", "2026-01-10"),
                    ev("far-green", LON + 3.0, LAT, "Green", "2026-02-10"),
                    ev("far-red", LON + 3.0, LAT, "Red", "2025-03-01"),
                ]
            }
        raise AssertionError(url)


def _aoi() -> AOI:
    geom = shapely.box(LON - 0.005, LAT - 0.005, LON + 0.005, LAT + 0.005)
    return AOI(
        geometry=shapely.geometry.mapping(geom), buffer_m=200, crs="EPSG:32737", iso3="MOZ",
        hash="h" * 64,
    )  # fmt: skip


SITE = {"site_card": {"district": {"value": "Chigubo"}}}


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    monkeypatch.setenv("RELIEFWEB_APPNAME", "gisele-test")
    return Web()


def _view(web: Web, cache: Cache | None = None, **kw: Any) -> dict[str, Any]:
    return seen.view(
        SITE, _aoi(), cache, get=web, divisions=lambda x, y: DIVISIONS, today=TODAY, **kw
    )


def test_text_reads_the_divisions_wikidata_portuguese_first(web: Web) -> None:
    v = _view(web)
    items = v["text"]["items"]
    assert [i["level"] for i in items] == ["district", "province"]  # never the country
    d = items[0]
    assert d["qid"] == "Q2444738" and d["label"] == "Chigubo"
    assert d["population"] == 194775.0 and d["population_year"] == "2017"
    assert d["wikipedia"]["lang"] == "pt" and d["wikipedia"]["extract"] == "pt text"
    assert d["link"] == "https://www.wikidata.org/wiki/Q2444738"
    assert "CC BY-SA" in v["text"]["licence"]


def test_english_when_portuguese_does_not_answer(web: Web) -> None:
    web.down.add("pt.wikipedia.org")
    t = _view(web)["text"]
    assert t["items"][0]["wikipedia"]["lang"] == "en"
    assert t["items"][0]["wikipedia"]["title"] == "Chigubo District"
    assert t["note"] == "pt.wikipedia.org not reached (HTTP 403)"  # once, not per item


def test_photos_nearest_first_with_author_and_licence(web: Web) -> None:
    p = _view(web)["photos"]
    assert [i["title"] for i in p["items"]] == ["Near.jpg", "Far.jpg"]
    assert p["items"][0] == {
        "title": "Near.jpg", "thumb": "t1", "link": "d1", "author": "Ana",
        "licence": "CC BY-SA 4.0", "km": 1.5,
    }  # fmt: skip
    _, params = next(c for c in web.calls if "commons" in c[0])
    assert params is not None and params["ggsradius"] == 10_000 and params["ggsnamespace"] == 6


def test_news_items_carry_only_headline_source_date_and_link_unverified(web: Web) -> None:
    n = _view(web)["news"]
    assert n["available"] and n["since"] == "2024-10-28"
    for item in n["items"]:
        assert set(item) == NEWS_KEYS and item["unverified"] is True
    by = {i["headline"]: i for i in n["items"]}
    assert by["Chigubo road"] == {
        "headline": "Chigubo road", "source": "example.mz", "via": "GDELT",
        "date": "2026-09-01", "link": "https://example.mz/a", "unverified": True,
    }  # fmt: skip
    assert by["Gaza update"]["source"] == "OCHA"
    # GDACS: near at any alert, far only at orange or red
    assert {"near-green", "far-red"} <= set(by) and "far-green" not in by
    assert [i["date"] for i in n["items"]] == sorted((i["date"] for i in n["items"]), reverse=True)
    assert "window" in n["sources"]["GDELT"]
    gd = next(p for u, p in web.calls if "gdacs" in u)
    assert gd is not None and gd["eventlist"] == "TC;FL;EQ;DR;VO"
    rw = next(p for u, p in web.calls if "reliefweb" in u)
    assert rw is not None and rw["appname"] == "gisele-test" and rw["query[value]"] == '"Chigubo"'


def test_a_source_not_reached_leaves_the_others(web: Web, monkeypatch: pytest.MonkeyPatch) -> None:
    web.down.add("api.gdeltproject.org")
    monkeypatch.delenv("RELIEFWEB_APPNAME")
    n = _view(web)["news"]
    assert n["sources"]["GDELT"] == {
        "available": False, "note": "not reached (HTTP 403)", "count": 0,
        "window": "last 3 months (the API's own window)",
    }  # fmt: skip
    assert "approved appname" in n["sources"]["ReliefWeb"]["note"]
    assert n["available"] and {i["via"] for i in n["items"]} == {"GDACS"}
    web.down.add("commons.wikimedia.org")
    p = _view(web)["photos"]
    assert not p["available"] and p["note"] == "not reached (HTTP 403)" and p["items"] == []


def test_sections_are_kept_for_the_day_only_when_they_answered(web: Web, tmp_path: Path) -> None:
    cache = Cache(LocalStore(tmp_path))
    web.down.add("commons.wikimedia.org")
    _view(web, cache)
    n = len(web.calls)
    web.down.clear()
    second = _view(web, cache)
    later = web.calls[n:]
    assert second["photos"]["available"]  # photos were not kept, so read again
    assert all("commons" in u for u, _ in later)
    third = seen.view(
        SITE, _aoi(), cache, get=web, divisions=lambda x, y: [], today=date(2026, 10, 29)
    )
    assert third["read_on"] == "2026-10-29"
    assert third["divisions"] == DIVISIONS  # divisions keyed on the Overture release, kept


def test_the_news_key_follows_reliefweb_and_never_holds_the_appname(
    web: Web, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A day's news read without ReliefWeb is not served once the appname is set, the text and
    photos stay kept, and the appname shows nowhere in the answer or the cache."""
    cache = Cache(LocalStore(tmp_path))
    monkeypatch.delenv("RELIEFWEB_APPNAME")
    first = _view(web, cache)
    assert "approved appname" in first["news"]["sources"]["ReliefWeb"]["note"]
    n = len(web.calls)
    monkeypatch.setenv("RELIEFWEB_APPNAME", "gisele-test")
    second = _view(web, cache)
    later = [u for u, _ in web.calls[n:]]
    assert second["news"]["sources"]["ReliefWeb"] == {"available": True, "note": None, "count": 1}
    assert any("reliefweb" in u for u in later)
    assert not any("wikidata" in u or "commons" in u for u in later)  # kept for the day
    assert "gisele-test" not in json.dumps(second)
    for f in tmp_path.rglob("*"):
        if f.is_file():
            assert b"gisele-test" not in f.read_bytes(), f


# ------------------------------------------------------------------ through the API


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("seen_data"))
    ctx.point_cache = Cache(LocalStore(tmp_path_factory.mktemp("seen_cache")))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("seen_home"))
    )
    lon0, lat0 = synthetic.LON0, synthetic.LAT0
    box = shapely.box(lon0 - 0.01, lat0 - 0.01, lon0 + 0.01, lat0 + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(box)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    orch, _ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    return {"client": client, "run_id": run_id, "orch": orch, "registry": registry}


def test_the_endpoint_reads_and_nothing_of_the_run_moves(
    env: dict[str, Any], web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seen, "http_json", web)
    monkeypatch.setattr(seen, "overture_divisions", lambda x, y: DIVISIONS)
    orch, run_id, registry = env["orch"], env["run_id"], env["registry"]
    blocks = [dict(b) for b in registry.get_blocks(run_id)]
    stored = {b: orch.read(run_id, b, "output.json") for b in ("block1", "block2", "block5")}
    r = env["client"].get(f"/api/runs/{run_id}/seen")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"text", "photos", "news", "divisions", "read_on", "rule"}
    assert body["text"]["items"][0]["qid"] == "Q2444738"
    assert {b: orch.read(run_id, b, "output.json") for b in stored} == stored
    assert [dict(b) for b in registry.get_blocks(run_id)] == blocks
    assert json.dumps(body)  # serialisable as it stands


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/seen").status_code == 404
