"""Mozambique's official facility lists as mirrored, offline: the shapefiles as HDX serves them,
written here with pyshp, parsed into the columns the twin reads."""

from __future__ import annotations

import io
import zipfile

import shapefile

from gisele.data.mirror import facilities as fac


def _zip(
    base: str, fields: list[tuple[str, str, int]], rows: list[tuple[tuple[float, float], list]]
) -> bytes:
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POINT, encoding="utf-8")
    for name, kind, size in fields:
        w.field(name, kind, size=size)
    for (x, y), rec in rows:
        w.point(x, y)
        w.record(*rec)
    w.close()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(base + ".shp", shp.getvalue())
        z.writestr(base + ".shx", shx.getvalue())
        z.writestr(base + ".dbf", dbf.getvalue())
        z.writestr(base + ".cpg", "UTF-8")
    return out.getvalue()


def test_the_health_list_keeps_each_unit_with_its_class() -> None:
    data = _zip(
        fac.MISAU.shapefile,
        [("CUUS", "C", 20), ("US", "C", 60), ("CC", "N", 4), ("CP", "N", 4), ("CD", "N", 4)],
        [
            ((34.5, -23.5), ["US-MOZ-90001", "Fairview", 12, 9, 5]),
            ((34.75, -23.25), ["US-MOZ-90002", "Marlow", 11, 9, 5]),
            ((0.0, 0.0), ["US-MOZ-90003", "no place", 13, 9, 5]),
        ],
    )
    fs = fac.parse_misau(data)
    assert list(fs.columns["id"]) == ["US-MOZ-90001", "US-MOZ-90002"]  # a point at 0,0 dropped
    assert list(fs.columns["classification"]) == [
        "Centro de Saúde Rural II",
        "Centro de Saúde Rural I",
    ]
    assert list(fs.columns["class_code"]) == [12, 11]
    assert fs.geometry[0].x == 34.5 and fs.geometry[0].y == -23.5


def test_the_school_network_keeps_classrooms_level_and_the_names_as_written() -> None:
    # HDX's text went cp850 to latin-1 to UTF-8: "Primária" arrives as "Prim\xa0ria"
    data = _zip(
        fac.INGD.shapefile,
        [
            ("NomeEsco_1", "C", 80),
            ("TotalSala", "N", 4),
            ("TipoEnergi", "C", 20),
            ("Provincia", "C", 30),
            ("Distrito", "C", 30),
            ("Localidade", "C", 30),
            ("Povoado", "C", 30),
        ],
        [
            (
                (34.501, -23.501),
                [
                    "Escola Prim\xa0ria  do 1\xa7 e 2\xa7 Graus de Fairview",
                    8,
                    "Painel Solar",
                    "Inhambane",
                    "Marlow",
                    "Fairview",
                    "Fairview",
                ],
            ),
            (
                (34.751, -23.251),
                [
                    'Escola Secund\xa0ria "12 de Outubro" de Marlow',
                    19,
                    "Rede P\xa3blica",
                    "Inhambane",
                    "Marlow",
                    "Marlow",
                    "Riverbend",
                ],
            ),
            (
                (34.752, -23.249),
                [
                    "Escola Prim\xa0ria  do 1\xa7 Grau de  Millbrook",
                    3,
                    "Nenhum",
                    "Inhambane",
                    "Marlow",
                    "Marlow",
                    "Millbrook",
                ],
            ),
        ],
    )
    fs = fac.parse_ingd(data)
    assert list(fs.columns["name"]) == [
        "Escola Primária do 1º e 2º Graus de Fairview",
        'Escola Secundária "12 de Outubro" de Marlow',
        "Escola Primária do 1º Grau de Millbrook",
    ]
    assert list(fs.columns["level"]) == [
        "primary, complete (EP1 and EP2)",
        "secondary",
        "primary, first cycle (EP1)",
    ]
    assert list(fs.columns["classrooms"]) == [8, 19, 3]
    assert list(fs.columns["energy"]) == ["Painel Solar", "Rede Pública", "Nenhum"]
    ids = list(fs.columns["id"])
    assert len(set(ids)) == 3 and all(i.startswith("ingd-") for i in ids)
    # the same rows give the same ids
    assert list(fac.parse_ingd(data).columns["id"]) == ids


def test_a_schools_level_is_read_from_its_name() -> None:
    cases = {
        "EPC de Lakeside": "primary, complete (EP1 and EP2)",
        "Escola Primária Completa Eduardo Mondlane": "primary, complete (EP1 and EP2)",
        "EP1 de Hilltop": "primary, first cycle (EP1)",
        "Escola Secundária Geral de Marlow": "secondary",
        "Instituto Industrial e Comercial": "technical",
        "Escola Primária de Eastfield": "primary",
        "Centro Comunitário": "not stated",
    }
    for name, level in cases.items():
        assert fac.school_level(name) == level, name
