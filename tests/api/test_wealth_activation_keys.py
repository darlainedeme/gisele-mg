"""The run key takes the catalogue digest (`Orchestrator.run_key`), and the digest every
unsuperseded entry for the site's country (`Orchestrator.catalogue_digest`)."""

from __future__ import annotations

from types import SimpleNamespace

from gisele.api.runner import Orchestrator
from gisele.core.types import Mode
from gisele.data import wealth
from gisele.data.catalogue import Catalogue, CatalogueEntry


def _digest(cat: Catalogue, iso3: str) -> str:
    me = SimpleNamespace(ctx=SimpleNamespace(catalogue=cat, public=None))
    return str(Orchestrator.catalogue_digest(me, SimpleNamespace(iso3=iso3)))  # type: ignore[arg-type]


def _tiles(iso3: str) -> CatalogueEntry:
    return CatalogueEntry(
        dataset_id=wealth.TILES_ID,
        version=wealth.tiles_version(),
        iso3=iso3,
        mode=Mode.MIRROR,
        uri=f"test://{iso3}/tiles.parquet",
        format="parquet",
        licence="ODbL-1.0",
        attribution="test",
        checksum="sha256:test",
    )


def test_activation_moves_the_country_s_run_keys_and_no_other_country_s() -> None:
    cat = Catalogue()
    before = {iso3: _digest(cat, iso3) for iso3 in ("NGA", "MOZ")}
    cat.add(wealth.register_rwi("NGA"))
    with_index = _digest(cat, "NGA")
    assert with_index != before["NGA"]
    cat.add(_tiles("NGA"))
    with_both = _digest(cat, "NGA")
    assert with_both not in (before["NGA"], with_index)
    # another country's runs keep their keys
    assert _digest(cat, "MOZ") == before["MOZ"]
