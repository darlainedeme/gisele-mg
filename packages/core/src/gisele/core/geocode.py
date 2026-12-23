"""Coordinates typed or pasted into the search box.

The search box takes a place name, an address or coordinates. Coordinates are read here, with no
service: decimal degrees ("-25.9653, 32.5892", "-25,9653; 32,5892"), with hemisphere letters
("25.9653 S 32.5892 E"), degrees, minutes and seconds ("25°57'55.1\\"S 32°35'21.1\\"E", "25 57 55.1
S 32 35 21.1 E") or degrees and decimal minutes ("25°57.918'S 32°35.352'E"). A pair is read as
latitude then longitude, the order a pasted "lat, lon" has, unless hemisphere letters say otherwise;
a pair whose first number lies outside plus or minus 90 cannot be a latitude, so it is read as
longitude then latitude and the result says so. A pair whose numbers could both be latitudes, as
every Mozambican longitude can, is read the other way round when, as typed, it lands outside every
country the tool covers and the other way round inside one (`prefer_country`), and the result says
so too.

Each search hit carries the zoom the map flies to by its kind: a place 14, an address
16, coordinates 15.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

ZOOM = {"place": 14, "address": 16, "coordinates": 15}

# Nominatim hits that are an address or a single feature rather than a settlement
_ADDRESS_CATEGORIES = {
    "building",
    "highway",
    "amenity",
    "shop",
    "office",
    "craft",
    "tourism",
    "leisure",
    "man_made",
    "healthcare",
    "emergency",
    "railway",
    "aeroway",
    "power",
}
_ADDRESS_TYPES = {"road", "house_number", "house", "building", "amenity", "shop", "postcode"}


@dataclass(frozen=True)
class Coordinates:
    lat: float
    lon: float
    note: str | None
    text: str
    # the order is settled by hemisphere letters or by a number outside plus or minus 90,
    # so `prefer_country` leaves it alone
    settled: bool = False

    def hit(self) -> dict[str, Any]:
        """The search result the map flies to."""
        label = f"{self.lat:.6f}, {self.lon:.6f}"
        return {
            "name": label,
            "display_name": f"Coordinates {label} (latitude, longitude)",
            "lat": self.lat,
            "lon": self.lon,
            "bbox": None,
            "category": "coordinates",
            "type": "coordinates",
            "kind": "coordinates",
            "zoom": ZOOM["coordinates"],
            "osm": f"coordinates/{label}",
            "country_code": None,
            "geojson": {"type": "Point", "coordinates": [self.lon, self.lat]},
            "note": self.note,
        }


_TOKEN = re.compile(
    r"""
    (?P<hemi_before>[NSEWnsew])?\s*
    (?P<deg>[-+−]?\d+(?:[.,]\d+)?)\s*(?:[°º˚d:]\s*|\s+)?
    (?:(?P<min>\d+(?:[.,]\d+)?)\s*(?:['′’m:]\s*|\s+)?
       (?:(?P<sec>\d+(?:[.,]\d+)?)\s*(?:["″”s]|'')?\s*)?
    )?
    (?P<hemi_after>[NSEWnsew])?
    """,
    re.VERBOSE,
)


def _num(s: str) -> float:
    return float(s.replace(",", ".").replace("−", "-"))


def _one(part: str) -> tuple[float, str | None] | None:
    """One coordinate: its signed value and hemisphere letter, if any."""
    part = part.strip()
    if not part:
        return None
    m = _TOKEN.fullmatch(part)
    if m is None:
        return None
    deg = _num(m.group("deg"))
    minutes = _num(m.group("min")) if m.group("min") else 0.0
    seconds = _num(m.group("sec")) if m.group("sec") else 0.0
    if minutes >= 60 or seconds >= 60 or (minutes and not float(deg).is_integer()):
        return None
    value = abs(deg) + minutes / 60.0 + seconds / 3600.0
    hemi = (m.group("hemi_before") or m.group("hemi_after") or "").upper() or None
    negative = deg < 0 or str(m.group("deg")).startswith(("-", "−")) or hemi in ("S", "W")
    return (-value if negative else value), hemi


def _split(text: str) -> list[str] | None:
    """The two coordinates of a pair, split on a semicolon, a slash, a comma between
    two numbers, a hemisphere letter or the space between two decimal numbers."""
    t = " ".join(text.strip().split())
    for sep in (";", "/", "|"):
        if sep in t:
            parts = t.split(sep)
            return parts if len(parts) == 2 else None
    # a letter closing the first coordinate ("25.9 S 32.5 E", "25°57'S 32°35'E")
    m = re.match(r"^(.*?[NSns])[\s,]+(.*[EWew0-9].*)$", t)
    if m and re.search(r"\d", m.group(1)) and re.search(r"\d", m.group(2)):
        return [m.group(1), m.group(2)]
    m = re.match(r"^([NSns].*?)[\s,]+([EWew].*)$", t)
    if m:
        return [m.group(1), m.group(2)]
    # "lat, lon" with a comma between two numbers (a decimal comma has no space after it)
    m = re.match(r"^(.*\d[\"″”'′’°]?)\s*,\s+(.*)$", t) or re.match(r"^([^,]*),([^,]*)$", t)
    if m:
        return [m.group(1), m.group(2)]
    # two numbers side by side
    nums = re.findall(r"[-+−]?\d+(?:[.,]\d+)?", t)
    if len(nums) == 2 and not re.search(r"[°º˚'′’\"″”dms:]", t):
        return nums
    # degrees, minutes and seconds with spaces: "25 57 55.1 S 32 35 21.1 E" is split
    # above on the letter; without letters six numbers split three and three
    if len(nums) in (4, 6) and not re.search(r"[A-Za-z]", t.replace("d", "").replace("m", "")):
        half = len(nums) // 2
        return [" ".join(nums[:half]), " ".join(nums[half:])]
    return None


def parse_coordinates(text: str) -> Coordinates | None:
    """Coordinates in a search query, or None when it is not a pair of coordinates."""
    if not text or not re.search(r"\d", text) or re.search(r"[A-Za-z]{3,}", text):
        return None
    parts = _split(text)
    if parts is None:
        return None
    a, b = _one(parts[0]), _one(parts[1])
    if a is None or b is None:
        return None
    (x, hx), (y, hy) = a, b
    note = None
    settled = hx is not None or hy is not None
    if hx in ("E", "W") or hy in ("N", "S"):
        # the letters say which is which
        x, y = y, x
        hx, hy = hy, hx
        note = "read as longitude then latitude, as the hemisphere letters say"
    if hx in ("E", "W") or hy in ("N", "S"):
        return None  # two latitudes or two longitudes
    lat, lon = x, y
    if hx is None and hy is None and abs(lat) > 90 >= abs(lon):
        lat, lon = lon, lat
        settled = True
        note = (
            f"read as longitude, latitude: {x:g} is outside plus or minus 90, so it cannot be "
            "a latitude"
        )
    if abs(lat) > 90 or abs(lon) > 180:
        return None
    return Coordinates(lat=round(lat, 7), lon=round(lon, 7), note=note, text=text, settled=settled)


def prefer_country(c: Coordinates, where: Callable[[float, float], str | None]) -> Coordinates:
    """The pair the other way round when, read as latitude, longitude, it lands outside every
    country the tool covers and, read as longitude, latitude, inside one.

    `where(lon, lat)` names the covered country a point lies in, or None. The other
    order is asked first, so a pair already in the right order only costs a test the
    lookup can answer from each country's bounding box. A pair whose order hemisphere
    letters or the first rule settled keeps it."""
    if c.settled or abs(c.lon) > 90:
        return c
    other = where(c.lat, c.lon)  # the other order: longitude c.lat, latitude c.lon
    if other is None or where(c.lon, c.lat) is not None:
        return c
    return replace(
        c,
        lat=c.lon,
        lon=c.lat,
        settled=True,
        note=(
            "read as longitude, latitude: as typed the point lies outside every country "
            f"GISEle-L covers, and the other way round it lies in {other}"
        ),
    )


def kind_of(hit: dict[str, Any]) -> str:
    """A search hit's kind: a place (a settlement or an area) or an address."""
    if hit.get("kind") == "coordinates" or hit.get("category") == "coordinates":
        return "coordinates"
    category = str(hit.get("category") or "")
    addresstype = str(hit.get("addresstype") or "")
    rank = hit.get("place_rank")
    if addresstype in _ADDRESS_TYPES or category in _ADDRESS_CATEGORIES:
        return "address"
    if isinstance(rank, int | float) and rank >= 26:
        return "address"
    return "place"


def with_zoom(hit: dict[str, Any]) -> dict[str, Any]:
    kind = kind_of(hit)
    return {**hit, "kind": kind, "zoom": ZOOM[kind]}
