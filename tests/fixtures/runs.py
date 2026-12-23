"""Waiting on a run in the API tests: the orchestrator's `wait`, at the budget below, and
a failure that says the run had not finished rather than a missing output further on."""

from __future__ import annotations

from typing import Any

# On CI's runners a run of the synthetic site with a new offer (blocks 3 to 12 again, both lenses)
# took more than the orchestrator's default 120 s, against 68 s on four local cores; the budget
# stays under the 600 s pytest gives a test (when the runners slowed to 87 to 110 min for the suite
# and a run of the synthetic site passed 280 s), so a run that truly hangs still fails here.
WAIT_S = 560.0


def wait_finished(orch: Any, run_id: str) -> dict[str, Any]:
    """Until the run has finished, done or failed; its registry row."""
    orch.wait(run_id, timeout=WAIT_S)
    run = orch.registry.get_run(run_id) or {}
    assert run.get("status") not in (None, "running"), (
        f"{run_id} had not finished when wait returned: {run.get('status')}"
    )
    return dict(run)
