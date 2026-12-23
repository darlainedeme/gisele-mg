"""Mozambique's 2017 census households and population by district, and INE's projections by province
and residence, as two small tables for the homestead calibration.

    uv run --with openpyxl --with xlrd python scripts/ine_moz_2017.py --dir <downloads>

The files are INE's own (www.ine.gov.mz, "Censo 2017" document library), one workbook per
province of the IV RGPH 2017 definitive results, and one projections workbook per province
(folder "Projecções da população 2017 - 2050"). INE's server sends its certificate without the
DigiCert intermediate, so fetch them with that intermediate (cacerts.digicert.com,
"DigiCert Global G2 TLS RSA SHA256 2020 CA1") added to the trusted bundle, never with checks
off. The tables used:

- Quadro 7, "Agregados familiares por tamanho, segundo distrito e área de residência": the
  households of each district (total only; urban and rural for the province as a whole).
- Quadro 52, "População por tipo de habitação e sexo, segundo área de residência e distrito":
  the population in private dwellings ("Particular") of each district, and of the province's
  urban and rural areas.
- The projections' "Quadro Resumo": projected population by residence and year.

It writes `ine_moz_districts_2017_v1.csv` (one row per district, matched to Overture's county
names) and `ine_moz_projections_v1.csv` (province, residence, year, persons) into the data
package's tables.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

TABLES = Path(__file__).parents[1] / "packages/data/src/gisele/data/tables"
PROVINCES = {
    "Niassa": "MZ-A",
    "Cabo_Delgado": "MZ-P",
    "Nampula": "MZ-N",
    "Zambezia": "MZ-Q",
    "Tete": "MZ-T",
    "Manica": "MZ-B",
    "Sofala": "MZ-S",
    "Inhambane": "MZ-I",
    "Gaza": "MZ-G",
    "Maputo_Provincia": "MZ-L",
    "Maputo_Cidade": "MZ-MPM",
}
SOURCE = (
    "INE Moçambique, IV Recenseamento Geral da População e Habitação 2017, resultados "
    "definitivos, Quadros 7 and 52 (www.ine.gov.mz, Censo 2017)"
)
PROJ_SOURCE = (
    "INE Moçambique, Projecções da população 2017-2050, Quadro Resumo (www.ine.gov.mz, Censo 2017)"
)
# INE's spelling against Overture's, where the two differ beyond accents and prefixes
ALIASES = {
    "NACALAPORTO": "NACALA",
    "KAMAXAQUENI": "KAMAXAKENI",
    "KAMPFUMO": "KAMPFUMU",
}


def plain(s: str) -> str:
    """Upper case, no accents, no prefixes, letters only."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper()
    for pre in ("DISTRITO MUNICIPAL DE ", "DISTRITO MUNICIPAL ", "DISTRITO DE ", "DISTRITO DA "):
        s = s.replace(pre, "")
    s = re.sub(r"^CIDADE D[AE] ", "", s)
    s = re.sub(r"[^A-Z]", "", s)
    return ALIASES.get(s, s)


def _rows(ws: Any) -> list[list[Any]]:
    out = []
    for row in ws.iter_rows(values_only=True):
        vals = list(row)
        while vals and vals[-1] in (None, ""):
            vals.pop()
        if vals:
            out.append(vals)
    return out


def _label(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _is_total(lab: str) -> str | None:
    k = lab.replace(" ", "").upper()
    return {"TOTAL": "total", "URBANA": "urban", "RURAL": "rural"}.get(k)


def census(path: Path) -> dict[str, Any]:
    """Quadro 7's households and Quadro 52's private-dwelling population, by district."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    households: dict[str, float] = {}
    areas: dict[str, dict[str, float]] = {"households": {}, "persons": {}}
    names: dict[str, str] = {}
    for vals in _rows(wb["Q7"]):
        lab = _label(vals[0])
        if len(vals) < 2 or not isinstance(vals[1], (int, float)):
            continue
        if lab.upper().startswith("QUADRO"):
            continue
        kind = _is_total(lab)
        if kind:
            areas["households"][kind] = float(vals[1])
        elif lab and not lab[0].isdigit():
            households[plain(lab)] = float(vals[1])
            names[plain(lab)] = lab
    if "Q52" not in wb.sheetnames:
        q3 = _q3(wb)
        return {**q3, "households": households, "names": names, "hh_areas": areas["households"]}
    q52 = _rows(wb["Q52"])
    col = None
    for vals in q52[:8]:
        for j, v in enumerate(vals):
            if isinstance(v, str) and v.strip().lower().startswith("particular"):
                col = j
                break
        if col is not None:
            break
    if col is None:
        raise ValueError(f"{path.name}: no 'Particular' column in Quadro 52")
    persons: dict[str, float] = {}
    persons_all: dict[str, float] = {}
    for vals in q52:
        lab = _label(vals[0])
        if len(vals) <= col or lab.upper().startswith(("QUADRO", "NOTA")):
            continue
        if not isinstance(vals[col], (int, float)):
            continue
        kind = _is_total(lab)
        if kind:
            areas["persons"][kind] = float(vals[col])
        elif lab and not lab[0].isdigit():
            persons[plain(lab)] = float(vals[col])
            persons_all[plain(lab)] = float(vals[1]) if isinstance(vals[1], (int, float)) else 0.0
    return {
        "households": households,
        "persons": persons,
        "persons_all": persons_all,
        "names": names,
        "hh_areas": areas["households"],
        "pp_areas": areas["persons"],
        "persons_table": "Quadro 52 (private dwellings)",
    }


def _q3(wb: Any) -> dict[str, Any]:
    """Quadro 3's population by district (all dwellings), where a workbook has no Quadro 52
    (Zambézia's): the private-dwelling share is above 99.5% wherever both exist."""
    persons: dict[str, float] = {}
    areas: dict[str, float] = {}
    for vals in _rows(wb["Q3"]):
        lab = _label(vals[0])
        if len(vals) < 2 or not isinstance(vals[1], (int, float)):
            continue
        if lab.upper().startswith(("QUADRO", "NOTA", "HOMENS", "MULHERES")) or lab[:1].isdigit():
            continue
        kind = _is_total(lab)
        if kind:
            areas[kind] = float(vals[1])
        elif lab:
            persons[plain(lab)] = float(vals[1])
    return {
        "persons": persons,
        "persons_all": dict(persons),
        "pp_areas": areas,
        "persons_table": "Quadro 3 (all dwellings; this workbook has no Quadro 52)",
    }


def projections(path: Path) -> list[tuple[int, str, float]]:
    """(year, residence, persons) from the projections' summary sheet."""
    import xlrd

    book = xlrd.open_workbook(str(path))
    sheet = next(s for s in book.sheets() if s.name.strip().lower().startswith("quadro resumo"))
    cols = {"total": 1}
    for r in range(min(sheet.nrows, 6)):
        for c in range(sheet.ncols):
            v = str(sheet.cell_value(r, c)).strip().upper()
            if v in ("URBANA", "URBANO", "RURAL"):
                cols["rural" if v == "RURAL" else "urban"] = c
    out = []
    for r in range(sheet.nrows):
        year = sheet.cell_value(r, 0)
        if isinstance(year, float) and 2000 < year < 2100:
            row = sheet.row_values(r)
            got = {k: row[c] for k, c in cols.items() if c < len(row)}
            if "urban" not in got:  # a city with no rural area (Maputo): all of it urban
                got["urban"], got["rural"] = got["total"], 0.0
            for one, other in (("urban", "rural"), ("rural", "urban")):
                if not isinstance(got.get(one), float) and isinstance(got.get(other), float):
                    got[one] = got["total"] - got[other]
            for res, v in got.items():
                if isinstance(v, float):
                    out.append((int(year), res, v))
    return out


def match(ine: list[str], overture: list[str]) -> dict[str, str]:
    """INE's district (plain) to Overture's county name, exact on the plain form first, then
    the closest spelling (reported, so a wrong guess shows)."""
    by_plain = {plain(o): o for o in overture}
    out: dict[str, str] = {}
    left = list(overture)
    for k in ine:
        if k in by_plain:
            out[k] = by_plain[k]
            left.remove(by_plain[k])
    for k in ine:
        if k in out:
            continue
        guess = difflib.get_close_matches(k, [plain(o) for o in left], n=1, cutoff=0.6)
        if guess:
            o = next(x for x in left if plain(x) == guess[0])
            out[k] = o
            left.remove(o)
            print(f"  close match: {k} -> {o}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", required=True, help="the downloaded INE workbooks")
    ap.add_argument("--admin", required=True, help="Overture's districts (JSON: names, provinces)")
    ap.add_argument("--out", default=str(TABLES))
    a = ap.parse_args(argv)
    d = Path(a.dir)
    adm = json.loads(Path(a.admin).read_text())
    over: dict[str, list[str]] = {}
    for n, pi in zip(adm["dist_names"], adm["dist_prov"], strict=True):
        over.setdefault(adm["prov_codes"][pi], []).append(n)
    rows, prov_rows, proj_rows = [], [], []
    for stem, code in PROVINCES.items():
        c = census(d / f"census_{stem}.xlsx")
        m = match(list(c["households"]), over.get(code, []))
        missing = [k for k in c["households"] if k not in m]
        unused = sorted(set(over.get(code, [])) - set(m.values()))
        if missing or unused:
            print(f"  {code}: INE without a county {missing}, counties without INE {unused}")
        for k, hh in c["households"].items():
            rows.append(
                {
                    "iso3": "MOZ",
                    "province_code": code,
                    "district_ine": c["names"][k],
                    "district": m.get(k, ""),
                    "households_2017": int(hh),
                    "persons_private_2017": int(c["persons"].get(k, 0)),
                    "persons_2017": int(c["persons_all"].get(k, 0)),
                    "persons_table": c["persons_table"],
                    "source": SOURCE,
                }
            )
        hh_a, pp_a = dict(c["hh_areas"]), dict(c["pp_areas"])
        hh_a.setdefault("total", sum(c["households"].values()))
        pp_a.setdefault("total", sum(c["persons"].values()))
        if code == "MZ-MPM":  # the capital: all of it urban
            hh_a.setdefault("urban", hh_a["total"])
            pp_a.setdefault("urban", pp_a["total"])
            hh_a.setdefault("rural", 0.0)
            pp_a.setdefault("rural", 0.0)
        for a_ in (hh_a, pp_a):  # a part the sheet labels differently: the total less the other
            for one, other in (("urban", "rural"), ("rural", "urban")):
                if one not in a_ and other in a_:
                    a_[one] = a_["total"] - a_[other]
        for kind in ("total", "urban", "rural"):
            hh = hh_a.get(kind)
            pp = pp_a.get(kind)
            prov_rows.append(
                {
                    "iso3": "MOZ",
                    "province_code": code,
                    "residence": kind,
                    "households_2017": None if hh is None else int(hh),
                    "persons_private_2017": None if pp is None else int(pp),
                    "source": SOURCE,
                }
            )
        for year, res, v in projections(d / f"proj_{stem}.xls"):
            proj_rows.append(
                {
                    "iso3": "MOZ",
                    "province_code": code,
                    "residence": res,
                    "year": year,
                    "persons": round(v),
                    "source": PROJ_SOURCE,
                }
            )
    out = Path(a.out)
    for name, data in (
        ("ine_moz_districts_2017_v1.csv", rows),
        ("ine_moz_provinces_2017_v1.csv", prov_rows),
        ("ine_moz_projections_v1.csv", proj_rows),
    ):
        with (out / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)
        print(f"{name}: {len(data)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
