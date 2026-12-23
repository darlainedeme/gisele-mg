"""The secret scanner itself."""

from __future__ import annotations

import gzip
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "check_secrets", ROOT / "scripts" / "check_secrets.py"
)
assert _spec is not None
assert _spec.loader is not None
check_secrets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_secrets)


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "text",
    [
        "url = '" + "postgres" + "ql://user:pw@host/db'",
        "token = '" + "a" + "k-" + "A1b2C3d4E5f6G7h8'",
        "secret = '" + "a" + "s-" + "Zz9Yy8Xx7Ww6Vv5U'",
        "key = '" + "0123456789abcdef" * 4 + "'",
    ],
)
def test_flags_secret_shapes(tmp_path: Path, text: str) -> None:
    assert check_secrets.scan([_write(tmp_path, "leak.py", text)])


@pytest.mark.parametrize(
    "text",
    [
        "the as-of year is 2022",
        "a task-scheduler mask-value",
        "short hex deadbeef and a sha256 prefix 0123456789abcdef",
        "fails on patterns like `" + "postgres" + "ql://`, as the docs put it",
    ],
)
def test_ignores_ordinary_text(tmp_path: Path, text: str) -> None:
    assert not check_secrets.scan([_write(tmp_path, "ok.md", text)])


def test_lockfile_hex_is_exempt(tmp_path: Path) -> None:
    lock = _write(tmp_path, "uv.lock", 'hash = "sha256:' + "ab" * 32 + '"')
    assert not check_secrets.scan([lock])


def test_only_the_exact_allowed_hashes_pass(tmp_path: Path) -> None:
    """A public file's hash is let through by its exact value, and the rule still flags any other
    64-character hex string, on its own or beside an allowed one."""
    assert check_secrets.HEX_ALLOWED  # one public file's hash per country's index file
    for i, allowed in enumerate(sorted(check_secrets.HEX_ALLOWED)):
        assert not check_secrets.scan([_write(tmp_path, f"a{i}.py", f'sha = "{allowed}"')])
        assert not check_secrets.scan([_write(tmp_path, f"b{i}.md", f"sha256 `{allowed.upper()}`")])
        other = allowed[:-1] + ("0" if allowed[-1] != "0" else "1")
        assert other not in check_secrets.HEX_ALLOWED
        assert check_secrets.scan([_write(tmp_path, f"c{i}.py", f'sha = "{other}"')])
        assert check_secrets.scan([_write(tmp_path, f"d{i}.py", f'x = "{allowed}", "{other}"')])


def test_repository_is_clean() -> None:
    assert check_secrets.scan(check_secrets.committed_files()) == []


def test_reads_inside_a_gzipped_file(tmp_path: Path) -> None:
    # the browser tests' recording is gzipped: the scan reads what it holds
    leak = tmp_path / "answer.gz"
    leak.write_bytes(gzip.compress(('{"dsn": "' + "postgres" + 'ql://u:p@h/d"}').encode()))
    assert check_secrets.scan([leak])
    clean = tmp_path / "clean.gz"
    clean.write_bytes(gzip.compress(b'{"site": "Riverbend"}'))
    assert check_secrets.scan([clean]) == []
