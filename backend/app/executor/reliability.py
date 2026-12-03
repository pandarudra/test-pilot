"""How much a failure can be trusted. Pure functions, no I/O, no LLM: the same attempts always give the same answer.

A test that fails is re-run from a clean state. What the re-runs show decides whether the failure may be called a
confirmed defect (it reproduces), a flaky one (it came and went) or neither (we could not tell).
"""

# Attempt statuses are TestExecution statuses; an attempt is {"status": str, "failed_step": int | None, ...}.
REPRODUCIBLE, INTERMITTENT, INCONCLUSIVE, INFRASTRUCTURE = "reproducible", "intermittent", "inconclusive", "infrastructure"

CONFIRMED, SUSPECTED, FLAKY = "confirmed", "suspected", "flaky"
NEEDS_CLARIFICATION, WORKS_AS_INTENDED = "needs_clarification", "works_as_intended"
_RANK = {FLAKY: 0, SUSPECTED: 1, CONFIRMED: 2}


def classify_attempts(attempts: list[dict]) -> str | None:
    """None when there is nothing to judge: the first attempt did not fail, or it was never re-run."""
    first, rest = attempts[0], attempts[1:]
    if first["status"] not in ("failed", "error") or not rest:
        return None
    if any(a["status"] == "passed" for a in rest):
        return INTERMITTENT
    if all(a["status"] == "error" for a in (first, *rest)):
        return INFRASTRUCTURE
    if all(a["status"] == first["status"] and a.get("failed_step") == first.get("failed_step") for a in rest):
        return REPRODUCIBLE
    return INCONCLUSIVE


def bug_classification(reproducibility: str | None) -> str:
    """Only a failure that reproduced is confirmed. One that was never re-run (retries off) stays a suspicion."""
    return {REPRODUCIBLE: CONFIRMED, INTERMITTENT: FLAKY}.get(reproducibility or "", SUSPECTED)


def confidence(reproducibility: str | None, attempts: int) -> float:
    """Deterministic and deliberately coarse. It says how often the failure was seen, not how severe it is."""
    if reproducibility == REPRODUCIBLE:
        return 0.95 if attempts >= 3 else 0.85
    return {INTERMITTENT: 0.3, INCONCLUSIVE: 0.4, INFRASTRUCTURE: 0.0}.get(reproducibility or "", 0.5)


def stronger(old: str, new: str) -> bool:
    """True when `new` is better evidence than `old`. Classifications outside the ladder never change this way."""
    return old in _RANK and new in _RANK and _RANK[new] > _RANK[old]


def run_verdict(status: str, passed: int, failed: int, errored: int) -> str:
    """One word for a whole run, so a CI gate can tell 'the site is broken' from 'our side broke'."""
    if status in ("queued", "running"):
        return status
    if status in ("cancelled", "timed_out"):
        return status
    if status == "failed":  # the job itself crashed
        return "infrastructure_error"
    if failed:
        return "partially_failed" if passed else "failed"
    return "infrastructure_error" if errored and not passed else "passed"  # errors stay visible in the run's own count
