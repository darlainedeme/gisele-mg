from __future__ import annotations

from pathlib import Path

import pytest

from gisele.api import db


def test_connect_uses_sqlite_for_paths(tmp_path: Path) -> None:
    database = db.connect(tmp_path / "reg.sqlite")
    assert database.dialect == "sqlite"
    database.close()


def test_a_failed_transaction_rolls_back(tmp_path: Path) -> None:
    database = db.connect(tmp_path / "reg.sqlite")
    database.execute("CREATE TABLE things (id text PRIMARY KEY)")
    with pytest.raises(Exception, match="syntax"):
        database.transaction(
            [("INSERT INTO things (id) VALUES (%s)", ("a",)), ("NOT SQL AT ALL", ())]
        )
    assert database.query("SELECT id FROM things") == []
    database.close()
