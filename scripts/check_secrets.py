#!/usr/bin/env python3
"""Fail if a committed file looks like it carries a secret.

Patterns:
- a Postgres connection string (the scheme followed by a URL body),
- token ids and secrets (`ak-` or `as-` followed by token characters),
- a 64-character hex string (the shape of a storage secret).

Lockfiles are exempt from the hex rule only, because they carry sha256 digests
of packages by design. Elsewhere the hex rule lets through only the exact values
in `HEX_ALLOWED`, each a public file's hash. When the real secret variables are
present in the environment (never in a test run), their exact values are
searched too.

A gzipped file (the recorded example's answers) is read decompressed, so the scan covers what it
holds.

The patterns are assembled from fragments so this file does not match itself.
Exit code 0 when clean, 1 when something matched. Matches are reported by file
and line with the matched text masked, so the report never repeats a secret.
"""

from __future__ import annotations

import gzip
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The scheme followed by a URL body. The bare scheme in prose is not a connection string.
_PG = "post" + "gres" + r"(?:ql)?" + ":" + "//" + r"[^\s`'\"<>)]+"
_TOKEN = r"\b" + "(?:a" + "k|a" + "s)" + "-" + r"[A-Za-z0-9]{12,}\b"
_HEX64 = r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])"

PATTERNS: dict[str, re.Pattern[str]] = {
    "postgres connection string": re.compile(_PG),
    "token id or secret": re.compile(_TOKEN),
    "64-character hex string": re.compile(_HEX64),
}
HEX_EXEMPT = {"uv.lock", "package-lock.json", "pnpm-lock.yaml"}
# Exact values let through the hex rule, one by one, never a pattern. Each is a public file's hash,
# with the file it names; the rule itself is unchanged.
HEX_ALLOWED = {
    # public file hash: the sha256 of HDX's Relative Wealth Index file for Mozambique
    # (moz_relative_wealth_index.csv of 2021-04-08), checked in gisele/data/wealth.py
    "7ee3e55fe1992e7f739faae0da774c7528e7c73cca03b9715b2e8ba0944b8e7c",
    # public file hash: the sha256 of HDX's Relative Wealth Index file for Nigeria
    # (nga_relative_wealth_index.csv of 2021-04-08), checked in gisele/data/wealth.py
    "7a694a10122432a29a7ee68ae29df3adae72b735714a6b0cf269173471cb126a",
    # public file hash: the sha256 of HDX's Relative Wealth Index file for Uganda
    # (uga_relative_wealth_index.csv of 2021-04-08), checked in gisele/data/wealth.py
    "b46a31c185993fa137e4b1fcddda5a26240ae1b677862efacc8e01144c9997f4",
    # public file hash: the sha256 of HDX's Relative Wealth Index file for Rwanda
    # (rwa_relative_wealth_index.csv of 2021-04-08), checked in gisele/data/wealth.py
    "c3a01a2d497754a013377238c7e64ce7a8b0e2a5dbcd3c58cccd6353e4ac8009",
    # public file hash: the sha256 of HDX's Relative Wealth Index file for Kenya
    # (ken_relative_wealth_index.csv of 2021-04-08), checked in gisele/data/wealth.py
    "3b7c9b3d6c79dcd4b490b87ec6755a387798e048241a47dad5d3d9522c5294e4",
}
SECRET_VARS = (
    "GISELE_S3_ENDPOINT",
    "GISELE_S3_KEY_ID",
    "GISELE_S3_SECRET",
    "SATELLITE_TILES_KEY",
    "EARTHDATA_TOKEN",
)
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".parquet", ".tif", ".zip"}


# folders a copy without git (a downloaded archive) may hold that are never committed
BUILT = {".venv", "node_modules", "__pycache__", "static", ".mypy_cache", ".ruff_cache"}


def committed_files() -> list[Path]:
    """What git tracks, or every file of a downloaded archive but the built folders."""
    if not (ROOT / ".git").exists():
        found: list[Path] = []
        for folder, inside, names in os.walk(ROOT):
            inside[:] = [d for d in inside if d not in BUILT]
            found += [Path(folder) / name for name in names]
        return found
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.decode()
    return [ROOT / p for p in out.split("\0") if p]


def secret_values() -> dict[str, str]:
    values = {}
    for name in SECRET_VARS:
        value = os.environ.get(name, "")
        if len(value) >= 8:  # ignore empty or trivially short values
            values[name] = value
    return values


def read_text(path: Path) -> str | None:
    """A file's text; a gzipped one's decompressed, whatever its bytes, so nothing it holds
    is skipped. None for a file that is not text."""
    try:
        if path.suffix.lower() == ".gz":
            return gzip.decompress(path.read_bytes()).decode("utf-8", errors="replace")
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError, EOFError, gzip.BadGzipFile):
        return None


def scan(paths: list[Path]) -> list[str]:
    findings: list[str] = []
    secrets = secret_values()
    for path in paths:
        if path.suffix.lower() in BINARY_SUFFIXES or not path.is_file():
            continue
        text = read_text(path)
        if text is None:
            continue
        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in PATTERNS.items():
                hits = [m.group(0) for m in pattern.finditer(line)]
                if label.startswith("64"):
                    if path.name in HEX_EXEMPT:
                        continue
                    hits = [h for h in hits if h.lower() not in HEX_ALLOWED]
                if hits:
                    findings.append(f"{rel}:{lineno}: {label}")
            for name, value in secrets.items():
                if value in line:
                    findings.append(f"{rel}:{lineno}: value of {name}")
    return findings


def main() -> int:
    paths = [Path(p).resolve() for p in sys.argv[1:]] or committed_files()
    findings = scan(paths)
    if findings:
        print("Possible secrets in committed files (matched text not shown):")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print(f"Secret scan clean: {len(paths)} files checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
