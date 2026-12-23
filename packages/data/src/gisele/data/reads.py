"""A data source that fails to load fails the run loudly, naming the source (the same rule as
PVGIS). Before, HREA, the RAMP archetype library, the history series and the relative wealth index
each turned a read error into a quiet "unavailable", and the run went on as if the data had nothing
to say: a precompute partition or a site whose HREA read failed read as dark.

"No data here" stays a status, not an error: no catalogue entry, no survey row, no tile, a
point outside the raster. Only an exception while reading is one. GDAL already asks each
request again twice (raster.py); `read_or_fail` waits and reads once more after each of
`READ_BACKOFF_S`, so a short outage of the mirror or the source passes, then raises
`SourceUnreadable`. An object missing from the store is raised at once: asking again finds
it missing again.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from gisele.data.storage import NotFound

LOG = logging.getLogger("gisele.data.reads")

# a placeholder: about a minute in all, beyond GDAL's own two quick retries per request
READ_BACKOFF_S: tuple[float, ...] = (5.0, 15.0, 40.0)


class SourceUnreadable(RuntimeError):
    """A data source could not be read: the step, and with it the run, fails naming it."""


def read_or_fail[T](
    source: str, read: Callable[[], T], sleep: Callable[[float], None] = time.sleep
) -> T:
    """`read()`, asked again after each wait in `READ_BACKOFF_S`; then `SourceUnreadable`
    naming `source` and the last error."""
    waits = READ_BACKOFF_S
    for attempt in range(len(waits) + 1):
        try:
            return read()
        except NotFound as exc:
            raise SourceUnreadable(
                f"{source} could not be read: {type(exc).__name__}: {exc}"
            ) from exc
        except Exception as exc:
            if attempt == len(waits):
                raise SourceUnreadable(
                    f"{source} could not be read: {type(exc).__name__}: {exc}"[:500]
                ) from exc
            LOG.warning(
                "%s could not be read (%s), read again in %.0f s",
                source,
                type(exc).__name__,
                waits[attempt],
            )
            sleep(waits[attempt])
    raise AssertionError("unreachable")  # pragma: no cover
