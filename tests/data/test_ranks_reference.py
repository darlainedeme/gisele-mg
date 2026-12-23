"""The ranks' reference table read: "none built" is a settled answer, a store that does not answer
is not. A report in a country with no table built may be kept; one whose read failed may not."""

from __future__ import annotations

from pathlib import Path

from gisele.data import ranks as dr
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore, StoreError


class Down(LocalStore):
    """A store that does not answer."""

    def get_bytes(self, key: str) -> bytes:
        raise StoreError("the store did not answer")


def test_none_built_is_a_settled_answer(tmp_path: Path) -> None:
    MEMO.clear()
    assert dr.reference(LocalStore(tmp_path), "XYZ") == (None, False)
    assert dr.load(LocalStore(tmp_path), "XYZ") is None


def test_a_store_that_fails_is_told_apart_and_read_again(tmp_path: Path) -> None:
    MEMO.clear()
    assert dr.reference(Down(tmp_path), "XYZ") == (None, True)
    assert dr.load(Down(tmp_path), "XYZ") is None
    # nothing is kept for the process: the next read, once the store answers, tries again
    assert dr.reference(LocalStore(tmp_path), "XYZ") == (None, False)
