"""The report's maps name the tariff and the lens they are drawn at, in the app's words (every map
and figure names them)."""

from __future__ import annotations

from gisele.api.report import drawn_at

AT = ", drawn at the offer tariff, USD 0.104/kWh"


def test_a_map_on_one_lens_names_it() -> None:
    assert drawn_at(0.1039, "planner") == f"{AT}, on the planner's lens"


def test_a_map_both_lenses_share_says_so() -> None:
    assert drawn_at(0.104, None) == f"{AT}, on both lenses"


def test_no_offer_no_words() -> None:
    assert drawn_at(None, "investor") == ""
