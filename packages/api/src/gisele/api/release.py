"""The setting lives where the server is deployed, in the `GISELE_VIEW` environment variable,
not in the run's assumptions: it changes no number and no stored output, only what a route
serves from them.

- granular (the default, also when unset or empty): a step's download is its stored
  output, one row per building; the field plan gives its sampled homes as points; the
  report's downloaded copy is the preview's page, buildings drawn.
- release: a step's download gives its buildings as 100 m cell totals with no building id
  and no coordinate, the field plan gives every home as its 100 m cell, and the report's
  download, PDF and zip are a copy to hand out with the households only in cells.

Any other value reads as release, so a typo protects rather than exposes. The code of the
protections stays in both settings (the cells, the few-buildings rule, the guard that
serves no download when the buildings table cannot be read)."""

from __future__ import annotations

import os
from collections.abc import Mapping

VARIABLE = "GISELE_VIEW"
GRANULAR = "granular"
RELEASE = "release"
DEFAULT = GRANULAR


def mode(env: Mapping[str, str] | None = None) -> str:
    """The view this server serves: `granular` when the variable is unset, empty or
    `granular`, otherwise `release` (an unknown value protects)."""
    raw = (os.environ if env is None else env).get(VARIABLE, "")
    value = raw.strip().lower()
    if value in ("", GRANULAR):
        return GRANULAR
    return RELEASE


def protected(env: Mapping[str, str] | None = None) -> bool:
    """Whether this server applies the release protections."""
    return mode(env) == RELEASE
