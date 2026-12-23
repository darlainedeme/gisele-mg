"""Wind, biomass with its seasonal limit and hydro's reading start on, each provisional, and a batch
still sizes no unconfirmed hydro."""

from __future__ import annotations

from gisele.core.block5 import siting

FLIPPED = (
    "wind_option",
    "biomass_option",
    "residue_seasonal",
    "hydro_option",
)


def test_the_four_sources_start_on_and_say_provisional() -> None:
    for name in FLIPPED:
        p = siting.PARAMS[name]
        assert p.value is True, name
        assert "provisional" in p.basis and "on by default" in p.basis, name
        # written for a reader outside the project: the decision's reference is in the methods
        # record, which the note names
        assert "sources-on-by-default" in p.basis, name
        assert "slice" not in p.basis, name


def test_the_batch_hydro_sizing_switch_stays_off_by_default() -> None:
    """What it checks: the switch a batch reads before it sizes hydro stays off, with its note; a
    batch is not run here."""
    p = siting.PARAMS["hydro_batch_sizing"]
    assert p.value is False
    assert "off by default" in p.basis


def test_block_5_moved_its_version_so_no_stored_default_is_reused() -> None:
    # a run stored at block5/20 with no assumptions had every source off; its key must not
    # answer today's default, so the step's version moved
    assert siting.CODE_VERSION == "block5/33"
    # the key is block5/22; with its proposal off a run prints block5/21
    assert siting.SOURCES_OUTPUT_VERSION == "block5/25"
    assert siting.UNSELECTED_OUTPUT_VERSION == "block5/25"
