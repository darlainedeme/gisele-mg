"""Which buildings a run leaves out as already served.

"Treat the whole community as unelectrified", on by default: no building is excluded, so
every residential homestead and every facility is a potential customer. The evidence of
service (a lit building with a mapped or modelled line near it, a DRE Atlas record) stays
on the context page as a warning, and the business page shows the verdict with the served
buildings excluded as a sensitivity line.

With the switch off, a building is served when it is lit in HREA for the as-of year and an
OSM-mapped line lies within the drop distance (`gisele.core.block1.served`). A gridfinder
line alone is a model and never serves a building; a DRE Atlas mini-grid record flags the
site without excluding a building. A homestead is served when one of its buildings is, so
its household leaves the customers with it. The switch is a block 2 input, so it is part
of the run key.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.params import param

ON, OFF = "on", "off"
LABEL = "Treat the whole community as unelectrified"
SENSITIVITY = "served_excluded"  # the business page's line: this run with the switch off

PARAMS = {
    "whole_community_unelectrified": param(
        ON,
        None,
        "treat the whole community as unelectrified. On, the default: no building is excluded "
        "as served, every residential homestead and every facility is a potential customer, and "
        "the context page keeps the served evidence as a warning. Off: a building lit in HREA "
        "for the as-of year with an OSM-mapped line within the drop distance is served and "
        "excluded with its homestead; a gridfinder line alone or a DRE Atlas record never "
        "excludes a building",
        choices=(
            (ON, "On: every homestead and facility is a potential customer"),
            (OFF, "Off: a building lit with a mapped line within the drop distance is served"),
        ),
    ),
}


def switch(value: Any) -> tuple[bool, str | None]:
    """Whether the community is treated as unelectrified, and why the default stands when
    the value is not one of the two."""
    v = str(value).strip().lower()
    if v in (ON, "true", "1", "yes"):
        return True, None
    if v in (OFF, "false", "0", "no"):
        return False, None
    return True, f"unknown value {value!r} for '{LABEL}': on used"


@dataclass
class Excluded:
    served: np.ndarray  # bool per building: left out of the customers as already served
    unelectrified: bool
    buildings: int  # served by the rule, before the homestead carries it to its buildings
    homesteads: int  # homesteads with a served building


def excluded(
    served_evidence: np.ndarray, homestead: np.ndarray | None, unelectrified: bool
) -> Excluded:
    """The buildings left out as served: none when the community is treated as
    unelectrified, else the lit ones a mapped line reaches and every building of their
    homesteads (`homestead` holds each building's homestead id, "" where it has none)."""
    n = len(served_evidence)
    hit = np.asarray(served_evidence, dtype=bool)
    homes: set[str] = set()
    if homestead is not None and n:
        homes = {str(h) for h in np.asarray(homestead, dtype=object)[hit] if h}
    if unelectrified:
        return Excluded(np.zeros(n, dtype=bool), True, int(hit.sum()), len(homes))
    out = hit.copy()
    if homes and homestead is not None:
        out |= np.isin(np.asarray(homestead, dtype=object).astype(str), list(homes))
    return Excluded(out, False, int(hit.sum()), len(homes))
