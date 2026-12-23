"""Whether WeasyPrint can print a PDF here. It needs GTK's libraries (Pango and GObject), which
the Linux images and CI have and a bare Windows laptop does not: the tests that
print a PDF skip where the library cannot load, and run everywhere else."""

from __future__ import annotations

import pytest


def _missing() -> str | None:
    try:
        import weasyprint  # noqa: F401
    except OSError as e:
        return str(e).split(":")[0]
    return None


WHY = _missing()
needs_pdf = pytest.mark.skipif(
    WHY is not None, reason=f"WeasyPrint cannot load its system library here: {WHY}"
)
