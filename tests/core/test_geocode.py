"""Coordinates in the search box: decimal degrees, degrees, minutes and seconds, a pasted "lat,
lon", and a pair in the wrong order."""

from __future__ import annotations

import pytest

from gisele.core.geocode import ZOOM, kind_of, parse_coordinates, prefer_country, with_zoom

CASES = [
    ("-25.9653, 32.5892", -25.9653, 32.5892),
    ("-25.9653,32.5892", -25.9653, 32.5892),
    ("-25.9653 32.5892", -25.9653, 32.5892),
    ("-25,9653; 32,5892", -25.9653, 32.5892),
    ("-25.9653; 32.5892", -25.9653, 32.5892),
    ("25.9653 S, 32.5892 E", -25.9653, 32.5892),
    ("25.9653S 32.5892E", -25.9653, 32.5892),
    ("S 25.9653 E 32.5892", -25.9653, 32.5892),
    ("25°57'55.1\"S 32°35'21.1\"E", -(25 + 57 / 60 + 55.1 / 3600), 32 + 35 / 60 + 21.1 / 3600),
    ("25°57′55.1″S, 32°35′21.1″E", -(25 + 57 / 60 + 55.1 / 3600), 32 + 35 / 60 + 21.1 / 3600),
    ("25 57 55.1 S 32 35 21.1 E", -(25 + 57 / 60 + 55.1 / 3600), 32 + 35 / 60 + 21.1 / 3600),
    ("25°57.918'S 32°35.352'E", -(25 + 57.918 / 60), 32 + 35.352 / 60),
    ("32.5892 E, 25.9653 S", -25.9653, 32.5892),
    ("  -24.3, 34.9  ", -24.3, 34.9),
]


@pytest.mark.parametrize(("text", "lat", "lon"), CASES)
def test_coordinates_are_read_in_every_form(text: str, lat: float, lon: float) -> None:
    c = parse_coordinates(text)
    assert c is not None, text
    assert c.lat == pytest.approx(lat, abs=1e-6) and c.lon == pytest.approx(lon, abs=1e-6)


def test_a_pair_in_the_wrong_order_is_swapped_with_a_note() -> None:
    c = parse_coordinates("32.5892, -25.9653")
    assert c is not None
    # both lie within 90: read as lat, lon, the order a pasted pair has (prefer_country,
    # below, turns it round where only the other order lands in a covered country)
    assert (c.lat, c.lon) == (32.5892, -25.9653) and c.note is None
    c = parse_coordinates("132.5, -25.9")
    assert c is not None and (c.lat, c.lon) == (-25.9, 132.5)
    assert c.note is not None and "outside plus or minus 90" in c.note
    lettered = parse_coordinates("32.5892 E, 25.9653 S")
    assert lettered is not None and "hemisphere letters" in (lettered.note or "")


def test_a_pair_that_lands_in_the_country_only_the_other_way_round_is_swapped() -> None:
    """ "34.72, -24.35" is a valid latitude and longitude, in the Atlantic; the other way round it
    is in Inhambane. Mozambique here is its bounding box."""
    asked: list[tuple[float, float]] = []

    def where(lon: float, lat: float) -> str | None:
        asked.append((lon, lat))
        return "Mozambique" if 30.0 <= lon <= 41.2 and -27.1 <= lat <= -10.2 else None

    def read(text: str) -> tuple[float, float, str | None]:
        c = parse_coordinates(text)
        assert c is not None, text
        c = prefer_country(c, where)
        return c.lat, c.lon, c.note

    lat, lon, note = read("34.72, -24.35")
    assert (lat, lon) == (-24.35, 34.72)
    assert note == (
        "read as longitude, latitude: as typed the point lies outside every country "
        "GISEle-L covers, and the other way round it lies in Mozambique"
    )
    # the right order asks the lookup once, for the other order, and stays
    asked.clear()
    assert read("-24.35, 34.72") == (-24.35, 34.72, None)
    assert asked == [(-24.35, 34.72)]
    # outside both ways, or with a longitude that can't be a latitude: as typed
    assert read("10.5, 7.4") == (10.5, 7.4, None)
    assert read("-24.35, 134.72") == (-24.35, 134.72, None)
    # hemisphere letters, or the plus-or-minus-90 rule, settle the order
    lettered = read("34.72 N, 24.35 W")
    assert lettered[:2] == (34.72, -24.35)
    ranged = read("134.9, -24.3")
    assert ranged[:2] == (-24.3, 134.9) and "outside plus or minus 90" in (ranged[2] or "")


def test_a_pair_in_the_country_both_ways_stays_as_typed() -> None:
    c = parse_coordinates("8.5, 9.5")
    assert c is not None

    def nigeria(lon: float, lat: float) -> str | None:
        return "Nigeria" if 2.5 <= lon <= 14.8 and 4.1 <= lat <= 14.0 else None

    same = prefer_country(c, nigeria)
    assert (same.lat, same.lon, same.note) == (8.5, 9.5, None)


@pytest.mark.parametrize(
    "text",
    ["Fairview", "Marlow, Inhambane", "Rua 25 de Setembro 1200, Maputo", "", "12", "95, 200"],
)
def test_names_and_impossible_pairs_are_not_coordinates(text: str) -> None:
    assert parse_coordinates(text) is None


def test_each_hit_flies_to_its_zoom_by_kind() -> None:
    assert ZOOM == {"place": 14, "address": 16, "coordinates": 15}
    c = parse_coordinates("-24.3, 34.9")
    assert c is not None and c.hit()["zoom"] == 15 and c.hit()["kind"] == "coordinates"
    village = {"category": "place", "type": "village", "addresstype": "village", "place_rank": 19}
    road = {"category": "highway", "type": "residential", "addresstype": "road", "place_rank": 26}
    house = {"category": "place", "type": "house", "addresstype": "house_number", "place_rank": 30}
    assert kind_of(village) == "place" and with_zoom(village)["zoom"] == 14
    assert kind_of(road) == "address" and with_zoom(road)["zoom"] == 16
    assert kind_of(house) == "address"
