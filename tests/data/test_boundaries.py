"""geoBoundaries' admin 1 to 3: read in the API's and the GeoJSON's
published shapes from fixtures (no network in CI), each unit joined to its parents by its
representative point, the version from the release commit, mirrored in its own namespace so
no run's catalogue digest moves, and points located at each level."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.data import boundaries as gb
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore

COMMIT = "9469f09"


def _fc(units: list[tuple[str, str, shapely.Polygon]]) -> bytes:
    return json.dumps(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "shapeName": name,
                        "shapeISO": "",
                        "shapeID": sid,
                        "shapeGroup": "XYZ",
                        "shapeType": "ADM",
                    },
                    "geometry": shapely.geometry.mapping(g),
                }
                for sid, name, g in units
            ],
        }
    ).encode()


# a country 4 by 2 degrees: two provinces, four districts, eight posts
ADM1 = [("P-W", "West", shapely.box(0, 0, 2, 2)), ("P-E", "East", shapely.box(2, 0, 4, 2))]
ADM2 = [(f"D{i}", f"District {i}", shapely.box(i, 0, i + 1, 2)) for i in range(4)]
ADM3 = [
    (f"S{i}{j}", f"Post {i}{j}", shapely.box(i, j, i + 1, j + 1))
    for i in range(4)
    for j in range(2)
]
FILES = {"ADM1": _fc(ADM1), "ADM2": _fc(ADM2), "ADM3": _fc(ADM3)}


def _meta(adm: str) -> dict[str, Any]:
    return {
        "boundaryID": f"XYZ-{adm}-1",
        "boundaryISO": "XYZ",
        "boundaryType": adm,
        "boundaryLicense": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
        "licenseSource": "a national statistics office",
        "boundarySource": "a national statistics office",
        "buildDate": "Dec 12, 2023",
        "sourceDataUpdateDate": "2022",
        "gjDownloadURL": f"https://github.com/wmgeolab/geoBoundaries/raw/{COMMIT}/releaseData/gbOpen/XYZ/{adm}/geoBoundaries-XYZ-{adm}.geojson",
    }


def _get_json(levels: tuple[str, ...]):  # type: ignore[no-untyped-def]
    def get(url: str) -> Any:
        adm = url.rstrip("/").rsplit("/", 1)[-1]
        if adm not in levels:
            raise gb.Missing(f"404 for {adm}")
        assert url == gb.meta_url("XYZ", adm)
        return [_meta(adm)]  # some clients get a list of one

    return get


def _get_bytes(url: str) -> bytes:
    # the files are asked for at GitHub's LFS host, never at github.com's raw link
    assert url.startswith("https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/")
    return FILES[url.rsplit("-", 1)[-1].removesuffix(".geojson")]


def test_the_release_links_go_to_the_lfs_host() -> None:
    raw = "https://github.com/wmgeolab/geoBoundaries/raw/9469f09/releaseData/gbOpen/MOZ/ADM3/geoBoundaries-MOZ-ADM3.geojson"
    assert gb.lfs_url(raw) == (
        "https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/9469f09/"
        "releaseData/gbOpen/MOZ/ADM3/geoBoundaries-MOZ-ADM3.geojson"
    )
    assert gb.lfs_url("https://example.org/a.geojson") == "https://example.org/a.geojson"


def test_each_unit_carries_its_parents_and_the_version_is_the_commit() -> None:
    levels, missing = gb.fetch_levels("XYZ", _get_json(gb.LEVELS), _get_bytes)
    assert missing == [] and list(levels) == list(gb.LEVELS)
    table, record = gb.build("XYZ", levels)
    rows = table.to_pylist()
    assert [r["level"] for r in rows].count("admin3") == 8 and len(rows) == 14
    post = next(r for r in rows if r["id"] == "S31")
    assert (post["admin1_id"], post["admin1"], post["admin2_id"], post["admin2"]) == (
        "P-E",
        "East",
        "D3",
        "District 3",
    )
    district = next(r for r in rows if r["id"] == "D1")
    assert district["admin1"] == "West" and district["admin2"] == "District 1"
    assert [r["commit"] for r in record] == [COMMIT] * 3
    assert all(r["fetched_from"].startswith("https://media.githubusercontent.com/") for r in record)
    assert all("CC BY 4.0" in r["licence"] for r in record)
    assert gb.version_of(record) == f"gbopen-{COMMIT}"


def test_mirrored_in_its_own_namespace_and_located(tmp_path: Path) -> None:
    MEMO.clear()
    store = LocalStore(tmp_path)
    entry = gb.run(store, "XYZ", _get_json(gb.LEVELS), _get_bytes)
    assert entry.dataset_id == gb.DATASET and entry.version == f"gbopen-{COMMIT}"
    assert entry.bbox == (0.0, 0.0, 4.0, 2.0) and "CC BY 4.0" in entry.licence
    assert [lv["level"] for lv in entry.extra["levels"]] == ["admin1", "admin2", "admin3"]
    # the shared catalogue a run's digest reads is untouched
    assert not store.exists("catalogue/index.parquet")
    assert store.exists(f"{gb.NAMESPACE}/index.parquet")
    got = gb.load(store, "XYZ")
    assert got is not None and got[1].version == entry.version
    table = got[0]
    hits = gb.locate(table, np.array([0.5, 3.5, 9.0]), np.array([1.5, 0.5, 9.0]), "admin3")
    assert hits[0] is not None and hits[0]["id"] == "S01" and hits[0]["admin1"] == "West"
    assert hits[1] is not None and hits[1]["id"] == "S30" and hits[1]["admin2"] == "District 3"
    assert hits[2] is None
    assert gb.load(store, "ABC") is None


def test_a_level_the_release_lacks_is_named_and_none_at_all_refuses(tmp_path: Path) -> None:
    levels, missing = gb.fetch_levels("XYZ", _get_json(("ADM1", "ADM2")), _get_bytes)
    assert list(levels) == ["ADM1", "ADM2"]
    assert missing == [{"level": "admin3", "why": "404 for ADM3"}]
    table, _record = gb.build("XYZ", levels)
    assert set(table.column("level").to_pylist()) == {"admin1", "admin2"}
    with pytest.raises(gb.Missing):
        gb.run(LocalStore(tmp_path), "XYZ", _get_json(()), _get_bytes)
