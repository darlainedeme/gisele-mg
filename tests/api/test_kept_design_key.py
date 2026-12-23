"""A lens switch then reuses the kept design only where they are the same. With the switch off the
key is as before."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from gisele.api import network_run as nr
from gisele.api.runner import RunParams
from gisele.core.block7.network import Lifetime


class _Choice:
    def __init__(self, kind: str) -> None:
        self.kind = kind

    def design(self, table: Any) -> dict[str, Any]:
        return {"kind": self.kind, "feeders": 2} if self.kind == "lv_only" else {"kind": self.kind}


def _key(monkeypatch: Any, kind: str, usd: float, **assumptions: Any) -> dict[str, Any]:
    monkeypatch.setattr(nr, "candidates", lambda state: {})
    monkeypatch.setattr(nr, "life_for", lambda state: Lifetime(1.0, usd, {}, 40.0))
    monkeypatch.setattr(nr, "choose", lambda table, life: _Choice(kind))
    # the plant's year, which the key also follows, needs block 4's years
    monkeypatch.setattr(nr, "losses_year", lambda state: None)
    return nr.chosen_design(SimpleNamespace(params=RunParams(assumptions=assumptions)))


def test_with_the_pass_on_the_key_follows_the_lens_s_loss_value(monkeypatch: Any) -> None:
    planner, investor = _key(monkeypatch, "lv_only", 900.0), _key(monkeypatch, "lv_only", 400.0)
    assert planner != investor
    assert planner["economic_usd_per_peak_kw"] == 900.0 and planner["economic_ref_kw"] == 40.0
    assert _key(monkeypatch, "lv_only", 900.0) == planner  # the same value: reused


def test_with_the_pass_off_or_on_an_mv_design_the_key_is_as_before(monkeypatch: Any) -> None:
    off = {"block7.economic_conductors": False}
    assert _key(monkeypatch, "lv_only", 900.0, **off) == {"kind": "lv_only", "feeders": 2}
    assert _key(monkeypatch, "lv_only", 400.0, **off) == {"kind": "lv_only", "feeders": 2}
    assert _key(monkeypatch, "mv_lv", 900.0) == {"kind": "mv_lv"}
