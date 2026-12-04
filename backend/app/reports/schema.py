"""The versioned JSON report contract (docs/api/REPORT_SCHEMA.md).

These models are the public shape of a run's results. They are deliberately separate from the database models: a
column can be renamed or split without breaking anyone who parses reports. A change that removes or renames a field,
or changes its meaning, needs a new SCHEMA_VERSION; adding an optional field does not.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0"

TestStatus = Literal["passed", "failed", "flaky", "error", "skipped", "needs_review"]
Classification = Literal["confirmed", "suspected", "flaky", "needs_clarification", "works_as_intended"]
Severity = Literal["critical", "high", "medium", "low"]
Verdict = Literal["passed", "failed", "partially_failed", "infrastructure_error", "timed_out", "cancelled"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Generator(Strict):
    name: Literal["TestPilot"] = "TestPilot"
    version: str


class ProjectInfo(Strict):
    id: str = Field(description="The project's public UUID")
    name: str
    base_url: str


class Browser(Strict):
    engine: str
    headless: bool = True


class Egress(Strict):
    filtering_proxy: bool = Field(description="Every browser connection went through the egress filtering proxy")
    os_isolated: bool | None = Field(default=None, description="The browser had no network of its own but the proxy (Linux namespaces). null = not recorded")
    private_targets_allowed: bool = Field(description="True only in local development (ALLOW_PRIVATE_TARGETS)")
    websockets_allowed: bool


class Environment(Strict):
    browser: Browser
    flake_retries: int = Field(description="How many times a failed test was re-run from a clean browser (0 = never re-verified)")
    egress: Egress


class RunInfo(Strict):
    id: int
    status: Literal["queued", "running", "completed", "failed", "cancelled", "timed_out"]
    verdict: Verdict = Field(description="passed | failed | partially_failed | infrastructure_error | timed_out | cancelled")
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    error: str | None = Field(description="Why the run itself failed, if it did; not a defect of the site")


class Defects(Strict):
    confirmed: int = Field(description="Reproduced on every re-run: a real, repeatable failure")
    suspected: int = Field(description="Failed, but was not (or could not be) re-verified")
    flaky: int = Field(description="Failed once and passed on re-run: intermittent")
    needs_clarification: int = Field(description="No defect proven; a person has to say what is expected")
    by_severity: dict[Severity, int] = Field(description="Confirmed and suspected defects only")


class Summary(Strict):
    total: int = Field(description="Tests the run was asked to execute")
    executed: int
    not_run: int = Field(description="total - executed: non-zero when the run was cancelled, timed out or crashed")
    passed: int
    failed: int
    flaky: int
    errors: int = Field(description="Infrastructure/automation errors: TestPilot could not execute the test; not a site defect")
    needs_review: int
    skipped: int
    defects: Defects


class Attempt(Strict):
    number: int = Field(description="1 is the original run; 2.. are re-runs from a clean browser")
    status: str
    failed_step: int | None
    error: str | None
    duration_ms: int


class Assertion(Strict):
    index: int
    action: str
    description: str
    status: Literal["passed", "failed", "error", "needs_review"]
    detail: str


class Evidence(Strict):
    screenshot: str | None = Field(description="Path relative to the API base URL, e.g. /evidence/runs/12/TC-001.png")
    console_errors: list[str]
    network_failures: list[dict]


class TestResult(Strict):
    __test__ = False
    key: str
    title: str
    category: str
    priority: str
    start_url: str
    final_url: str
    status: TestStatus
    reproducibility: Literal["reproducible", "intermittent", "inconclusive", "infrastructure"] | None
    duration_ms: int
    failed_step: int | None
    message: str | None
    attempts: list[Attempt]
    assertions: list[Assertion]
    defect_id: int | None
    evidence: Evidence


class Totals(Strict):
    tests: int
    passed: int
    failed: int
    flaky: int
    errors: int
    needs_review: int
    skipped: int
    duration_ms: int


class Suite(Strict):
    name: str = Field(description="The test category")
    totals: Totals
    tests: list[TestResult]


class DefectEvidence(Strict):
    screenshot: str | None
    console_logs: list[str]
    network_logs: list[dict]


class Defect(Strict):
    id: int
    title: str
    category: str
    severity: Severity
    status: Literal["open", "resolved", "ignored", "needs_review"]
    classification: Classification
    confidence: float | None = Field(description="0..1, computed from how the failure reproduced; null for questions")
    test_key: str | None
    affected_url: str
    description: str
    reproduction_steps: list[str]
    occurrences: int
    first_seen: datetime
    last_seen: datetime
    evidence: DefectEvidence


class InfrastructureError(Strict):
    test_key: str | None
    message: str


class Infrastructure(Strict):
    run_incomplete: bool
    errors: list[InfrastructureError]


class Report(Strict):
    schema_version: Literal["1.0"] = SCHEMA_VERSION  # type: ignore[assignment]
    generator: Generator
    project: ProjectInfo
    run: RunInfo
    environment: Environment
    summary: Summary
    suites: list[Suite]
    defects: list[Defect]
    infrastructure: Infrastructure
