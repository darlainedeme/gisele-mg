from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

import numpy as np
import pytest
import shapely

from gisele.core.formats import gpkg
from gisele.data.adapters import HreaAdapter, WorldCoverAdapter
from gisele.data.mirror.grid import parse_voltage_kv, voltage_class


@pytest.mark.parametrize(
    ("text", "kv"),
    [
        ("33000", 33.0),
        ("33000;11000", 33.0),
        ("400000", 400.0),
        ("33 kV", 33.0),
        ("400", 0.4),
        (None, None),
        ("", None),
        ("medium", None),
    ],
)
def test_parse_voltage(text: str | None, kv: float | None) -> None:
    assert parse_voltage_kv(text) == kv


def test_voltage_classes() -> None:
    assert voltage_class(110.0, "power_line") == ("HV", "tag")
    assert voltage_class(33.0, "power_line") == ("MV", "tag")
    assert voltage_class(0.4, "minor_line") == ("LV", "tag")
    assert voltage_class(None, "minor_line") == ("MV", "assumed:minor_line")
    assert voltage_class(None, "power_line") == ("unknown", "none")


def _make_gpkg(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT, srs_id INTEGER PRIMARY KEY,
          organization TEXT, organization_coordsys_id INTEGER, definition TEXT, description TEXT);
        INSERT INTO gpkg_spatial_ref_sys VALUES ('WGS 84', 4326, 'EPSG', 4326, 'GEOGCS[]', '');
        CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT,
          identifier TEXT, description TEXT, last_change TEXT, min_x REAL, min_y REAL,
          max_x REAL, max_y REAL, srs_id INTEGER);
        INSERT INTO gpkg_contents (table_name, data_type) VALUES ('lines', 'features');
        CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT,
          geometry_type_name TEXT, srs_id INTEGER, z TINYINT, m TINYINT);
        INSERT INTO gpkg_geometry_columns VALUES ('lines', 'geom', 'LINESTRING', 4326, 0, 0);
        CREATE TABLE lines (fid INTEGER PRIMARY KEY, name TEXT, geom BLOB);
        """
    )
    for i, (x0, x1) in enumerate([(30.0, 30.5), (35.0, 35.5)]):
        wkb = shapely.to_wkb(shapely.LineString([(x0, -20), (x1, -20)]))
        header = b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", 4326)
        env = struct.pack("<4d", x0, x1, -20.0, -20.0)
        con.execute("INSERT INTO lines VALUES (?, ?, ?)", (i + 1, f"l{i}", header + env + wkb))
    con.commit()
    con.close()


def test_gpkg_reader(tmp_path: Path) -> None:
    path = tmp_path / "t.gpkg"
    _make_gpkg(path)
    tables = gpkg.feature_tables(path)
    assert tables[0].name == "lines" and tables[0].crs == "EPSG:4326"
    batches = list(gpkg.read_table(path, tables[0]))
    geoms = np.concatenate([b[0] for b in batches])
    assert len(geoms) == 2 and geoms[0].length == pytest.approx(0.5)
    within = list(gpkg.read_table(path, tables[0], bounds=(34.0, -21.0, 36.0, -19.0)))
    assert len(within[0][0]) == 1 and within[0][1]["name"] == ["l1"]


def test_hrea_year_selection() -> None:
    assert HreaAdapter.year_for(None) == 2020
    assert HreaAdapter.year_for(2022) == 2020
    assert HreaAdapter.year_for(2016) == 2016
    assert HreaAdapter.year_for(2005) == 2013


def test_worldcover_tile_names() -> None:
    assert WorldCoverAdapter.tile_name(34.73, -23.06) == "S24E033"
    assert WorldCoverAdapter.tile_name(32.6, 0.3) == "N00E030"
    assert WorldCoverAdapter.tile_name(-0.5, 5.2) == "N03W003"
