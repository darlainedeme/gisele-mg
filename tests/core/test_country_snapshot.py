"""The country table's snapshot rows (v0-2026-11-16, G2) and block 1's Country and region rows from
them (block1/24)."""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import importlib.util
from pathlib import Path
from typing import Any

import pytest

from gisele.core.block1 import snapshot as snap
from gisele.core.types import Status, Tag
from gisele.data import adapters

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "country-table@v0-2026-11-16"
TABLES = ROOT / "packages" / "data" / "src" / "gisele" / "data" / "tables"
LEXICON = ROOT / "packages" / "web" / "src" / "content" / "lexicon.csv"

# the country table's two files by its version: block 1's key reads the table through its version
# string alone, so an edit to either file that kept the version would let a run serve block 1's old
# cached output. A change to either file fails here until COUNTRY_TABLE.version moves and its digest
# is written in its place: the sha256's first 16 hex digits, as tests/code_versions.lock.json keeps
# a module's (a whole digest reads as a secret to scripts/check_secrets.py).
TABLE_FILES = ("country_table_v0.csv", "country_snapshot_v0.csv")
CONTENTS = {"v0-2026-11-16": "fbc49e06dd1c7eb1"}


def _script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "country_snapshot", ROOT / "scripts" / "country_snapshot.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(iso3: str, province: str | None) -> dict[str, snap.Row]:
    out = snap.rows(adapters.COUNTRY_TABLE.snapshot(iso3), province, SOURCE)
    keys = [r.key for r in out]
    assert len(keys) == len(set(keys)), keys
    return {r.key: r for r in out}


def test_the_script_keeps_every_row_of_the_packaged_table() -> None:
    mod = _script()
    body = mod.TARGET.read_text("utf-8")
    assert mod.build(body) == body
    # access and population everywhere, the regulator by country
    assert body.count("\n") - 1 == 121
    counts = {
        iso: len(adapters.COUNTRY_TABLE.snapshot(iso))
        for iso in ("MOZ", "KEN", "NGA", "RWA", "TZA", "UGA", "ZMB")
    }
    assert counts == {"MOZ": 96, "KEN": 4, "NGA": 4, "RWA": 4, "TZA": 5, "UGA": 4, "ZMB": 4}
    assert adapters.COUNTRY_TABLE.snapshot("XXX") == []


def test_a_site_in_niassa_reads_its_country_and_its_province_each_with_its_own_citation() -> None:
    rows = _rows("MOZ", "Niassa")
    wb = rows["country.access_share.sdg_7_1_1"]
    assert (wb.value.value, wb.value.unit, wb.value.tag) == (36.9, "% of people", Tag.PROXY)
    # the label names the measure and the year; the page names the series from the lexicon
    assert wb.label == "Mozambique, people with electricity: 2024"
    assert wb.value.sources == (
        SOURCE,
        "World Bank, World Development Indicators / Tracking SDG7 (2024): "
        "https://data.worldbank.org/indicator/EG.ELC.ACCS.ZS?locations=MZ",
    )
    assert rows["country.access_share_rural.sdg_7_1_1"].value.value == 12.3
    assert rows["country.population.un_wpp"].value.value == 35_632_000
    assert rows["country.regulator"].value.value == "Autoridade Reguladora de Energia (ARENE)"
    assert rows["country.regulator"].value.unit is None
    # the province: Statistics Norway and INE's 2022 survey counts people, INE's counts
    # households, the ministry's is administrative; each its own key and denominator
    ssb = rows["province.access_share.ine_ssb_sdg_7_1_1"]
    assert (ssb.value.value, ssb.value.unit) == (33.0, "% of people")
    assert rows["country.access_share.ine_ssb_sdg_7_1_1"].value.value == 40.0
    assert rows["province.access_share.ine_grid_only"].value.unit == "% of households"
    assert (
        rows["province.access_share.mireme_administrative"].value.unit == "% reported by ministry"
    )
    assert rows["province.population.ine_projection"].value.value == 2_349_195
    rural_pop = rows["province.population_rural.ine_rural_projection"]
    assert rural_pop.label == "Niassa, population, rural: 2023"
    # a plotted bar's reading says so, in the label and the note
    rural = rows["province.access_share_rural.ine_ssb_sdg_7_1_1"]
    assert rural.label.endswith(": 2022, approx.")
    assert (rural.value.note or "").startswith("Approx.: read from a plotted bar")
    # every row carries the table's version and its own source with its URL
    for r in rows.values():
        assert r.value.sources[0] == SOURCE and "https://" in r.value.sources[1], r.key


@pytest.mark.parametrize(
    ("name", "area"),
    [
        ("Cidade de Maputo", "Maputo City"),
        ("Maputo", "Maputo Province"),
        ("Zambézia", "Zambézia"),
        ("Zambezia", "Zambézia"),
        ("Cabo Delgado", "Cabo Delgado"),
    ],
)
def test_overture_s_region_names_find_the_snapshot_s_provinces(name: str, area: str) -> None:
    rows = _rows("MOZ", name)
    assert rows["province.population.ine_projection"].label.startswith(f"{area}, population")


def test_a_province_the_snapshot_lacks_adds_none_and_other_countries_read_their_own() -> None:
    assert not [k for k in _rows("MOZ", "Atlantis") if k.startswith("province.")]
    assert not [k for k in _rows("MOZ", None) if k.startswith("province.")]
    zmb = _rows("ZMB", "Lusaka")
    assert list(zmb) == [
        "country.access_share.sdg_7_1_1",
        "country.access_share_rural.sdg_7_1_1",
        "country.population.un_wpp",
        "country.regulator",
    ]
    assert zmb["country.regulator"].value.value == "Energy Regulation Board (ERB)"
    tza = _rows("TZA", None)
    assert tza["country.regulator.zanzibar"].label.startswith(
        "Tanzania, electricity regulator, Zanzibar:"
    )


def test_a_blank_the_source_leaves_says_which_and_why() -> None:
    rows = _rows("MOZ", "Cidade de Maputo")
    rural = rows["province.access_share_rural.ine_ssb_sdg_7_1_1"].value
    assert rural.status == Status.UNAVAILABLE and rural.value is None
    assert (
        rural.note
        == "Not applicable: The report treats Maputo City as urban and shows no rural bar."
    )
    pop = rows["province.population_rural.ine_rural_projection"].value
    assert pop.status == Status.UNAVAILABLE
    assert pop.note == "Not found: The rural cell is marked with an ellipsis in the source."


def test_block_1_adds_the_rows_in_their_own_section_and_moves_nothing_else(tmp_path: Path) -> None:
    from gisele.api.pipeline import make_site, new_pool
    from gisele.api.sitedata import SiteData
    from gisele.core.block0.site import EntryMode, SiteInput
    from gisele.core.block1.context import SNAPSHOT_VERSION, ContextInputs, compute_context
    from tests.fixtures import golden, synthetic

    adapters.MEMO.clear()
    ctx = synthetic.build(tmp_path / "data")
    site = make_site(ctx, golden.SITE, SiteInput(mode=EntryMode.DRAW, name="snapshot"))
    assert site.ok and site.aoi and site.card
    data = SiteData(ctx.for_run(), site.aoi, site.card, new_pool())
    row, prov = data.get("country")
    base = ContextInputs(
        aoi=data.aoi,
        card=data.card,
        grid=data.get("grid"),
        infrastructure=data.get("infrastructure"),
        buildings=data.get("attributes")[0],
        worldpop=data.get("worldpop"),
        worldcover=data.get("worldcover"),
        protected=data.get("protected"),
        country=row,
        country_source=f"{prov.dataset_id}@{prov.version}",
        hrea_year=None,
        as_of_year=int(data.card.run_year),
    )
    before = compute_context(base)
    after = compute_context(
        dataclasses.replace(base, snapshot=adapters.COUNTRY_TABLE.snapshot("MOZ"))
    )
    added = [i for i in after.indicators if i.section == snap.SECTION]
    assert added and all(i.key.startswith(("country.", "province.")) for i in added)
    assert after.code_version == SNAPSHOT_VERSION == "block1/24"
    # every other row and field is what it was
    assert [i for i in after.indicators if i.section != snap.SECTION] == before.indicators
    assert (
        after.model_copy(
            update={"indicators": before.indicators, "code_version": before.code_version}
        )
        == before
    )


def _table_digest() -> str:
    h = hashlib.sha256()
    for name in TABLE_FILES:
        h.update(name.encode() + b"\0" + (TABLES / name).read_bytes() + b"\0")
    return h.hexdigest()[:16]


def test_the_table_files_are_the_ones_their_version_names() -> None:
    version = adapters.COUNTRY_TABLE.version
    assert version in CONTENTS, f"{version} is new: write its files' digest in CONTENTS"
    assert _table_digest() == CONTENTS[version], (
        "the country table's files changed under the same version: move "
        "COUNTRY_TABLE.version so every run's key moves with them, then write the new digest"
    )


def test_every_series_block_1_shows_has_a_row_in_the_lexicon() -> None:
    """The page names each series by the lexicon's reader name, found by the series id that ends the
    row's key."""
    spellings: set[str] = set()
    with LEXICON.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for col in ("internal", "also_written_as"):
                spellings.update(x.strip() for x in r[col].split(";") if x.strip())
    assert set(snap.SERIES) <= spellings, set(snap.SERIES) - spellings
    shown = {r["variant"] for r in adapters.COUNTRY_TABLE.snapshot("MOZ") if snap.key_of(r)}
    assert shown - {"principal"} <= set(snap.SERIES)
