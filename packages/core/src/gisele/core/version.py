"""Package and code versions.

`__version__` is the distribution version. `CODE_VERSION` enters every cache key, so it changes
whenever a block or adapter changes what it computes. Each block and adapter also carries its own
version string, which is what the per-block and per-adapter cache keys use.
"""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from importlib import metadata
from pathlib import Path

try:
    __version__ = metadata.version("gisele-mg")
except metadata.PackageNotFoundError:
    # Source folders on PYTHONPATH without an install (the hosted image) carry
    # the version in GISELE_VERSION, set at deploy time from pyproject.toml.
    __version__ = os.environ.get("GISELE_VERSION", "0.0.0+unknown")

# Bump the suffix when any block's output changes for the same inputs.
CODE_VERSION = f"{__version__}+m3.0"


@lru_cache(maxsize=1)
def git_sha() -> str:
    """The git commit of the running code, for run manifests.

    Hosted images carry it in GISELE_GIT_SHA, baked at deploy time. A source
    checkout asks git. Anything else reports "unknown" rather than failing.
    """
    env = os.environ.get("GISELE_GIT_SHA")
    if env:
        return env
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            try:
                out = subprocess.run(
                    ["git", "-C", str(parent), "rev-parse", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=True,
                )
                return out.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                return "unknown"
    return "unknown"
