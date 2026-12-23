"""Seen and said (Mapillary left out): what is written, photographed and reported about a site's
place, read on request from keyless public services and kept per site, never a step of a run. No
block reads it, so a run's key and outputs cannot depend on it.

- Text: the site's district and province as Overture's divisions theme names them, through
  each division's Wikidata id: the Wikidata item (label, description, population) and its
  Wikipedia article's summary, Portuguese first, then English.
- Photos: Wikimedia Commons files within `photos_radius_km` of the site.
- News: leads by district over `news_months`, from GDELT (articles), ReliefWeb (reports; it asks
  callers for an approved `appname`, read from the environment's `RELIEFWEB_APPNAME` only) and GDACS
  (hazard events near the site, or of orange or red alert in the country). Each item is a lead,
  never a fact: its headline, source, date and link, marked unverified, and nothing else of the
  article.

A source that does not answer reads "not reached" with its reason and the rest still show. Each
section that answered is kept for the day under sha256 of the section, the day, the site's AOI hash
and the code version. The news key also says whether ReliefWeb is set up, never the appname, so a
day's answer read without it is not served once it is.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import quote

from gisele.core.params import param
from gisele.core.types import AOI, Artefact
from gisele.data.cache import Cache, cache_key
from gisele.data.sources import OVERTURE_RELEASE

CODE_VERSION = "seen/1"
RELIEFWEB_APPNAME = "RELIEFWEB_APPNAME"  # the variable's name; its value is never written

# ReliefWeb takes the appname in the query string, and httpx logs every request's full URL
# at INFO (as basemap.py, for its key)
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)
USER_AGENT = "GISEle-L/0.1 (https://github.com/darlainedeme/gisele-mg; mini-grid pre-feasibility)"
TIMEOUT_S = 30.0

PARAMS = {
    "languages": param(
        ("pt", "en"),
        None,
        "the Wikipedia editions read, in order: Portuguese first, then English",
    ),
    "photos_radius_km": param(10.0, "km", "Commons photos within 10 km of the site"),
    "photos_max": param(12, "photos", "how many Commons photos the tab shows (placeholder)"),
    "news_months": param(24, "months", "news leads by district for 24 months"),
    "news_max": param(8, "items per source", "how many leads each source gives (placeholder)"),
    "gdacs_radius_km": param(
        100.0,
        "km",
        "a GDACS event whose point lies within this distance of the site is listed whatever "
        "its alert; an orange or red event anywhere in the country is listed too (placeholder)",
    ),
    "gdacs_event_types": param(
        ("TC", "FL", "EQ", "DR", "VO"),
        None,
        "the GDACS event types read: cyclones, floods, earthquakes, droughts and volcanoes. "
        "Forest fires are left out: over 24 months GDACS listed hundreds of green fire events in "
        "Mozambique (routine burning), which buried the 14 other events and took one 3.7 s page "
        "each (placeholder)",
    ),
}
# GDELT's DOC 2.0 API searches a rolling window of the last three months, whatever is asked
GDELT_MONTHS = 3

WIKIDATA = "https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"
WIKIPEDIA = "https://{lang}.wikipedia.org/api/rest_v1/page/summary/{title}"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
RELIEFWEB = "https://api.reliefweb.int/v2/reports"
GDACS = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
COUNTRY_NAMES = {
    "MOZ": "Mozambique",
    "KEN": "Kenya",
    "UGA": "Uganda",
    "RWA": "Rwanda",
    "NGA": "Nigeria",
}
LICENCES = {
    "text": "Wikidata CC0 1.0; Wikipedia text CC BY-SA 4.0, with its article's link",
    "photos": "each file's own licence and author, as Commons gives them (mostly CC BY-SA)",
    "news": "headline, source, date and link only; each article stays its publisher's",
}

GetJson = Callable[[str, dict[str, Any] | None], Any]
Divisions = Callable[[float, float], list[dict[str, Any]]]


class NotReached(Exception):
    """A source did not answer, or answered with an error; the message says which."""


def http_json(url: str, params: dict[str, Any] | None = None) -> Any:
    import httpx

    try:
        r = httpx.get(
            url,
            params=params,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=TIMEOUT_S,
            follow_redirects=True,
        )
    except httpx.HTTPError as e:
        raise NotReached(type(e).__name__) from None
    if r.status_code != 200:
        raise NotReached(f"HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError:
        raise NotReached("not JSON") from None


# ------------------------------------------------------------------ divisions and Wikidata


def overture_divisions(lon: float, lat: float) -> list[dict[str, Any]]:
    """The district and province whose area holds the point, with each one's Wikidata id, from
    Overture's divisions theme (division areas for the containment, divisions for the id)."""
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import shapely

    from gisele.data import overture as ov

    areas = ov.read_live("division_areas", (lon - 0.001, lat - 0.001, lon + 0.001, lat + 0.001))
    geoms = shapely.from_wkb(areas.column("geometry").to_numpy(zero_copy_only=False))
    point = shapely.Point(lon, lat)
    held, boxes = {}, []
    for r, g in zip(areas.to_pylist(), geoms, strict=True):
        if g is not None and r["subtype"] in ("county", "region") and g.contains(point):
            held[r["division_id"]] = r
            boxes.append(g.bounds)
    if not held:
        return []
    # each division's point lies in its own area, so the areas' bounds prune the row groups
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    from gisele.data.sources import OVERTURE_S3

    path = f"{OVERTURE_S3}/{OVERTURE_RELEASE}/theme=divisions/type=division"
    flt = (
        pc.field("id").isin(list(held))
        & (pc.field("bbox", "xmin") <= x1)
        & (pc.field("bbox", "xmax") >= x0)
        & (pc.field("bbox", "ymin") <= y1)
        & (pc.field("bbox", "ymax") >= y0)
    )
    table = ds.dataset(path, filesystem=ov._fs(), format="parquet").to_table(
        filter=flt, columns=["id", "subtype", "names", "wikidata"]
    )
    out = []
    for r in table.to_pylist():
        out.append(
            {
                "division_id": r["id"],
                "subtype": r["subtype"],
                "name": (r["names"] or {}).get("primary") or held[r["id"]].get("name"),
                "wikidata": r["wikidata"],
            }
        )
    order = {"county": 0, "region": 1}
    return sorted(out, key=lambda d: (order.get(d["subtype"], 3), d["division_id"]))


def _claim_amount(claims: dict[str, Any], prop: str) -> tuple[float | None, str | None]:
    """The latest value of a quantity claim and its year (P585, point in time)."""
    best: tuple[str, float] | None = None
    for c in claims.get(prop, []):
        try:
            amount = float(c["mainsnak"]["datavalue"]["value"]["amount"])
        except (KeyError, TypeError, ValueError):
            continue
        when = ""
        for q in (c.get("qualifiers") or {}).get("P585", []):
            when = str(q.get("datavalue", {}).get("value", {}).get("time", ""))[1:5]
        if best is None or when > best[0]:
            best = (when, amount)
    return (best[1], best[0] or None) if best else (None, None)


def wikidata_item(qid: str, get: GetJson) -> dict[str, Any]:
    body = get(WIKIDATA.format(qid=qid), None)
    e = body["entities"][qid]
    langs = [str(x) for x in PARAMS["languages"].value]

    def first(field: str) -> str | None:
        for lang in langs:
            v = (e.get(field) or {}).get(lang, {}).get("value")
            if v:
                return str(v)
        return None

    population, year = _claim_amount(e.get("claims") or {}, "P1082")
    return {
        "qid": qid,
        "label": first("labels"),
        "description": first("descriptions"),
        "population": population,
        "population_year": year,
        "sitelinks": {
            lang: e["sitelinks"][f"{lang}wiki"]["title"]
            for lang in langs
            if f"{lang}wiki" in (e.get("sitelinks") or {})
        },
        "link": f"https://www.wikidata.org/wiki/{qid}",
    }


def wikipedia_summary(lang: str, title: str, get: GetJson) -> dict[str, Any]:
    body = get(WIKIPEDIA.format(lang=lang, title=quote(title.replace(" ", "_"), safe="")), None)
    return {
        "lang": lang,
        "title": body.get("title") or title,
        "extract": body.get("extract"),
        "link": ((body.get("content_urls") or {}).get("desktop") or {}).get("page")
        or f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
    }


def text_section(divisions: list[dict[str, Any]], get: GetJson) -> dict[str, Any]:
    """The district's and the province's Wikidata items, each with its Wikipedia summary in
    the first language that answers."""
    items, notes = [], []
    for d in divisions:
        if d["subtype"] not in ("county", "region") or not d.get("wikidata"):
            continue
        item = wikidata_item(str(d["wikidata"]), get)
        item["level"] = "district" if d["subtype"] == "county" else "province"
        item["division"] = d["name"]
        item["wikipedia"] = None
        for lang, title in item.pop("sitelinks").items():
            try:
                item["wikipedia"] = wikipedia_summary(lang, title, get)
                break
            except NotReached as e:
                note = f"{lang}.wikipedia.org not reached ({e})"
                if note not in notes:
                    notes.append(note)
        items.append(item)
    if not items:
        note = "no Wikidata id on the site's district or province in Overture's divisions"
        return {"available": True, "items": [], "note": note}
    return {"available": True, "items": items, "note": "; ".join(notes) or None}


# ------------------------------------------------------------------ photos


def photos_section(lon: float, lat: float, get: GetJson) -> dict[str, Any]:
    radius_m = int(float(PARAMS["photos_radius_km"].value) * 1000)
    body = get(
        COMMONS_API,
        {
            "action": "query",
            "format": "json",
            "generator": "geosearch",
            "ggscoord": f"{lat}|{lon}",
            "ggsradius": min(radius_m, 10_000),  # the API's ceiling
            "ggsnamespace": 6,
            "ggslimit": int(PARAMS["photos_max"].value),
            "prop": "imageinfo|coordinates",
            "iiprop": "url|extmetadata",
            "iiurlwidth": 320,
        },
    )
    items = []
    for page in ((body.get("query") or {}).get("pages") or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        coords = (page.get("coordinates") or [{}])[0]
        items.append(
            {
                "title": str(page.get("title", "")).removeprefix("File:"),
                "thumb": info.get("thumburl"),
                "link": info.get("descriptionurl"),
                "author": _plain((meta.get("Artist") or {}).get("value")),
                "licence": (meta.get("LicenseShortName") or {}).get("value"),
                "km": round(float(coords["dist"]) / 1000, 1) if "dist" in coords else None,
            }
        )
    items.sort(key=lambda p: (p["km"] is None, p["km"] or 0.0, p["title"]))
    return {"available": True, "items": items, "note": None}


def _plain(html: str | None) -> str | None:
    """Commons gives the author as HTML; the tab shows its text."""
    if not html:
        return None
    import re

    return re.sub(r"<[^>]+>", "", html).strip() or None


# ------------------------------------------------------------------ news


def _lead(headline: str, source: str, via: str, day: str | None, link: str) -> dict[str, Any]:
    return {
        "headline": headline,
        "source": source,
        "via": via,
        "date": day,
        "link": link,
        "unverified": True,
    }


def gdelt_leads(district: str, country: str, get: GetJson) -> list[dict[str, Any]]:
    body = get(
        GDELT,
        {
            "query": f'"{district}" {country}',
            "mode": "artlist",
            "format": "json",
            "sort": "datedesc",
            "maxrecords": int(PARAMS["news_max"].value),
            "timespan": f"{min(int(PARAMS['news_months'].value), GDELT_MONTHS)}months",
        },
    )
    out = []
    for a in (body or {}).get("articles") or []:
        seen = str(a.get("seendate", ""))
        day = f"{seen[:4]}-{seen[4:6]}-{seen[6:8]}" if len(seen) >= 8 else None
        out.append(_lead(a.get("title", ""), a.get("domain", ""), "GDELT", day, a.get("url", "")))
    return out


def reliefweb_leads(
    district: str, country: str, since: date, get: GetJson, appname: str
) -> list[dict[str, Any]]:
    body = get(
        RELIEFWEB,
        {
            "appname": appname,
            "query[value]": f'"{district}"',
            "filter[operator]": "AND",
            "filter[conditions][0][field]": "country",
            "filter[conditions][0][value]": country,
            "filter[conditions][1][field]": "date.created",
            "filter[conditions][1][value][from]": f"{since.isoformat()}T00:00:00+00:00",
            "sort[]": "date.created:desc",
            "limit": int(PARAMS["news_max"].value),
            "fields[include][]": ["title", "url_alias", "date.original", "source.shortname"],
        },
    )
    out = []
    for d in (body or {}).get("data") or []:
        f = d.get("fields") or {}
        src = ", ".join(s.get("shortname", "") for s in f.get("source") or []) or "ReliefWeb"
        day = str((f.get("date") or {}).get("original", ""))[:10] or None
        link = f.get("url_alias") or f"https://reliefweb.int/node/{d.get('id')}"
        out.append(_lead(f.get("title", ""), src, "ReliefWeb", day, link))
    return out


def gdacs_leads(
    lon: float, lat: float, country: str, since: date, today: date, get: GetJson
) -> list[dict[str, Any]]:
    """GDACS events in the country over the window: near the site at any alert, or orange or
    red anywhere in it. GDACS pages its list a hundred at a time."""
    import numpy as np

    from gisele.data.risks import km_between

    radius = float(PARAMS["gdacs_radius_km"].value)
    kept: list[tuple[str, dict[str, Any]]] = []
    for page in range(1, 11):
        body = get(
            GDACS,
            {
                "country": country,
                "fromDate": since.isoformat(),
                "toDate": today.isoformat(),
                "alertlevel": "green;orange;red",
                "eventlist": ";".join(str(t) for t in PARAMS["gdacs_event_types"].value),
                "pageNumber": page,
            },
        )
        feats = (body or {}).get("features") or []
        for f in feats:
            p = f.get("properties") or {}
            xy = (f.get("geometry") or {}).get("coordinates") or [None, None]
            near = False
            if xy[0] is not None:
                d = km_between(lon, lat, np.array([float(xy[0])]), np.array([float(xy[1])]))
                near = bool(d[0] <= radius)
            if near or str(p.get("alertlevel", "")).lower() in ("orange", "red"):
                url = p.get("url") or {}
                link = str(url.get("report") or "") if isinstance(url, dict) else str(url)
                day = str(p.get("fromdate", ""))[:10] or None
                kept.append((day or "", _lead(p.get("name", ""), "GDACS", "GDACS", day, link)))
        if len(feats) < 100:
            break
    kept.sort(key=lambda kv: kv[0], reverse=True)
    return [lead for _, lead in kept[: int(PARAMS["news_max"].value)]]


def months_before(day: date, months: int) -> date:
    """The same day `months` calendar months earlier (the month's last day where it is short)."""
    import calendar

    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))


def news_section(
    district: str | None,
    iso3: str | None,
    lon: float,
    lat: float,
    today: date,
    get: GetJson,
) -> dict[str, Any]:
    country = COUNTRY_NAMES.get(iso3 or "", iso3 or "")
    since = months_before(today, int(PARAMS["news_months"].value))
    sources: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []

    def run(name: str, fn: Callable[[], list[dict[str, Any]]]) -> None:
        try:
            got = fn()
        except NotReached as e:
            sources[name] = {"available": False, "note": f"not reached ({e})", "count": 0}
            return
        sources[name] = {"available": True, "note": None, "count": len(got)}
        items.extend(got)

    if district:
        run("GDELT", lambda: gdelt_leads(district, country, get))
        sources["GDELT"]["window"] = f"last {GDELT_MONTHS} months (the API's own window)"
        appname = reliefweb_appname()
        if appname:
            run("ReliefWeb", lambda: reliefweb_leads(district, country, since, get, appname))
        else:
            sources["ReliefWeb"] = {
                "available": False,
                "note": "not set up: ReliefWeb asks for an approved appname (RELIEFWEB_APPNAME)",
                "count": 0,
            }
    run("GDACS", lambda: gdacs_leads(lon, lat, country, since, today, get))
    items.sort(key=lambda i: i["date"] or "", reverse=True)
    return {
        "available": any(s["available"] for s in sources.values()),
        "items": items,
        "sources": sources,
        "district": district,
        "since": since.isoformat(),
        "note": None if district else "no district for this site; GDACS only",
    }


# ------------------------------------------------------------------ the answer


def reliefweb_appname() -> str:
    """ReliefWeb's approved appname from the environment, or empty: never from code."""
    return os.environ.get(RELIEFWEB_APPNAME, "").strip()


def news_sources() -> str:
    """Which news sources the news section reads, for its cache key: the appname's presence,
    never its value."""
    return "gdelt+reliefweb+gdacs" if reliefweb_appname() else "gdelt+gdacs"


def _section(
    name: str,
    aoi_hash: str,
    day: str,
    cache: Cache | None,
    fn: Callable[[], dict[str, Any]],
    sources: str | None = None,
) -> dict[str, Any]:
    # text and photos keep their keys; the news key adds the sources it read
    key = cache_key(
        f"seen-{name}", day, aoi_hash, f"{CODE_VERSION}|{sources}" if sources else CODE_VERSION
    )
    hit = cache.get(key) if cache is not None else None
    if hit is not None:
        cached: dict[str, Any] = hit.payload
        return cached
    try:
        out = fn()
    except NotReached as e:
        return {"available": False, "items": [], "note": f"not reached ({e})"}
    except Exception as e:  # a source's answer the reader did not expect: shown, not raised
        return {"available": False, "items": [], "note": f"not read ({type(e).__name__})"}
    if cache is not None and out.get("available"):
        cache.put(key, Artefact(payload=out, provenance=()))
    return out


def view(
    site: dict[str, Any],
    aoi: AOI,
    cache: Cache | None,
    get: GetJson | None = None,
    divisions: Divisions | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """The Seen and said answer for a stored site: text, photos and news, each with its
    sources, licences and whether it was reached."""
    get = get or http_json
    divisions = divisions or overture_divisions
    day = today or datetime.now(UTC).date()
    card = site.get("site_card") or {}
    c = aoi.shape().centroid
    lon, lat = float(c.x), float(c.y)
    district = ((card.get("district") or {}).get("value")) or None
    key = cache_key("seen-divisions", OVERTURE_RELEASE, aoi.hash, CODE_VERSION)
    hit = cache.get(key) if cache is not None else None
    divs: list[dict[str, Any]] | None = hit.payload if hit is not None else None
    div_note = None
    if divs is None:
        try:
            divs = divisions(lon, lat)
            if cache is not None:
                cache.put(key, Artefact(payload=divs, provenance=()))
        except Exception as e:
            divs, div_note = [], f"Overture's divisions not read ({type(e).__name__})"
    if not district:
        district = next((d["name"] for d in divs if d["subtype"] == "county"), None)

    stamp = day.isoformat()
    with ThreadPoolExecutor(3) as ex:
        text = ex.submit(_section, "text", aoi.hash, stamp, cache, lambda: text_section(divs, get))
        photos = ex.submit(
            _section, "photos", aoi.hash, stamp, cache, lambda: photos_section(lon, lat, get)
        )
        news = ex.submit(
            _section, "news", aoi.hash, stamp, cache,
            lambda: news_section(district, aoi.iso3, lon, lat, day, get), news_sources(),
        )  # fmt: skip
        sections = {"text": text.result(), "photos": photos.result(), "news": news.result()}
    if div_note:
        sections["text"]["note"] = "; ".join(n for n in (div_note, sections["text"]["note"]) if n)
    for name, sec in sections.items():
        sec["licence"] = LICENCES[name]
    return {
        **sections,
        "divisions": divs,
        "read_on": stamp,
        "rule": {
            k: {"value": v.value, "unit": v.unit, "basis": v.basis} for k, v in PARAMS.items()
        },
        "note": "read on request and kept for the day; no step of the run reads it",
    }
