"""How a MicroGridsPy solve fails, without Pyomo: the bridge reads these where the port's
modules are not imported yet."""

from __future__ import annotations


class SolveFailed(RuntimeError):
    """No solver could solve the instance, or the solve ended without an optimum."""


class SafetyLimit(SolveFailed):
    """A solve or a step still short of convergence at its safety limit: it fails with no answer,
    since a solver's best at a deadline depends on the machine."""
