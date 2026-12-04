"""API contracts and the allowlisted test-step schema.

Every test step - rule-generated or AI-generated - must validate against TestStep.
Anything outside this action vocabulary is rejected before it can reach a browser.
"""

from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    computed_field,
    model_validator,
)

from app.executor.reliability import run_verdict
from app.models import (
    BugCategory,
    BugStatus,
    ExecutionStatus,
    JobStatus,
    Priority,
    TestCategory,
)
from app.storage import url_for

Action = Literal[
    "navigate",
    "click",
    "fill",
    "press",
    "wait_for_text",
    "set_viewport",
    "assert_url",
    "assert_text_visible",
    "assert_element",
    "assert_http_ok",
    "assert_no_console_errors",
    "assert_no_failed_requests",
    "assert_no_horizontal_overflow",
    "assert_field_invalid",
    "assert_max_length",
    "assert_no_a11y_violations",
    "observe",  # remember the page state; later assert_effect / assert_no_success_feedback compare against it
    "assert_effect",  # something observable changed since `observe` (else: needs review, not a failure)
    "assert_no_bad_text",  # no "undefined", "NaN", "[object Object]", "{{ }}" or placeholder text rendered
    "assert_no_success_feedback",  # no new "thank you / sent / success" text since `observe`
    "assert_text_absent",
]
ALLOWED_KEYS = {"Enter", "Tab", "Escape", "ArrowDown", "ArrowUp", "Space"}

_REQUIRED: dict[str, tuple[str, ...]] = {
    "navigate": ("url",),
    "click": ("selector",),
    "fill": ("selector", "value"),
    "press": ("key",),
    "wait_for_text": ("text",),
    "assert_text_absent": ("text",),
    "set_viewport": ("width", "height"),
    "assert_url": ("match", "value"),
    "assert_text_visible": ("text",),
    "assert_element": ("selector", "state"),
    "assert_field_invalid": ("selector",),
    "assert_max_length": ("selector", "value"),
}


class TestStep(BaseModel):
    __test__ = False
    model_config = ConfigDict(extra="forbid")

    action: Action
    description: str = Field(default="", max_length=300)
    url: str | None = Field(default=None, max_length=2048)
    selector: str | None = Field(default=None, max_length=500)
    value: str | None = Field(default=None, max_length=5000)
    key: str | None = None
    text: str | None = Field(default=None, max_length=500)
    width: int | None = Field(default=None, ge=200, le=3840)
    height: int | None = Field(default=None, ge=200, le=3000)
    match: Literal["equals", "contains", "not_contains", "path_equals"] | None = None
    state: Literal["visible", "hidden", "exists", "enabled", "disabled"] | None = None
    # Written by an AI journey: a failure means "the engine cannot tell if this is a bug", so it goes to review.
    soft: bool = False

    @model_validator(mode="after")
    def _check_fields(self) -> "TestStep":
        missing = [f for f in _REQUIRED.get(self.action, ()) if getattr(self, f) is None]
        if missing:
            raise ValueError(f"action '{self.action}' requires: {', '.join(missing)}")
        if self.action == "press" and self.key not in ALLOWED_KEYS:
            raise ValueError(f"key must be one of {sorted(ALLOWED_KEYS)}")
        return self

    @property
    def is_assertion(self) -> bool:
        return self.action.startswith("assert_")


class PlannedTest(BaseModel):
    """Shape the planner (rules or LLM) must produce."""

    model_config = ConfigDict(extra="ignore")

    title: str = Field(max_length=300)
    description: str = Field(default="", max_length=2000)
    category: TestCategory
    priority: Priority = Priority.medium
    preconditions: list[str] = Field(default_factory=list, max_length=10)
    start_url: str
    steps: list[TestStep] = Field(min_length=1, max_length=25)
    expected_result: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _needs_assertion(self) -> "PlannedTest":
        if not any(s.is_assertion for s in self.steps):
            raise ValueError("a test needs at least one assert_* step")
        return self


# ---------- API ----------


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class WithScreenshot(ORM):
    screenshot_path: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def screenshot_url(self) -> str | None:
        return url_for(self.screenshot_path)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: HttpUrl
    description: str = Field(default="", max_length=2000)
    authorized: bool = Field(description="User confirms they own or may test this site")

    @model_validator(mode="after")
    def _must_authorize(self) -> "ProjectCreate":
        if not self.authorized:
            raise ValueError("You must confirm you are authorized to test this website")
        return self


class ProjectOut(ORM):
    id: str = Field(validation_alias="public_id", description="Random UUID; the integer row id is never exposed")
    name: str
    base_url: str
    description: str
    created_at: datetime
    updated_at: datetime


class ProjectSummary(ProjectOut):
    pages: int = 0
    test_cases: int = 0
    runs: int = 0
    open_bugs: int = 0
    last_exploration_status: JobStatus | None = None
    last_run_status: JobStatus | None = None


class JobOut(ORM):
    id: int
    project_id: str = Field(validation_alias="project_uid")
    status: JobStatus
    progress: int
    current_action: str
    log: list[str]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ExplorationOut(JobOut):
    pages_found: int


class PageSummary(ORM):
    id: int
    url: str
    title: str
    page_type: str
    depth: int
    http_status: int | None
    discovered_at: datetime
    counts: dict[str, int] = Field(default_factory=dict)


class PageOut(WithScreenshot):
    id: int
    exploration_id: int
    url: str
    title: str
    page_type: str
    depth: int
    http_status: int | None
    headings: list[dict]
    links: list[dict]
    forms: list[dict]
    buttons: list[dict]
    inputs: list[dict]
    navigation: list[dict]
    accessibility_tree: str
    a11y_violations: list[dict]
    console_errors: list[str]
    failed_requests: list[dict]
    discovered_at: datetime


class GenerateRequest(BaseModel):
    use_ai: bool = False
    replace_existing: bool = True


class GenerateResult(BaseModel):
    created: int
    rule_based: int
    ai_generated: int
    ai_rejected: int
    ai_error: str | None = None
    journeys: int = 0


class TestCaseOut(ORM):
    __test__ = False
    id: int
    key: str
    page_id: int | None
    title: str
    description: str
    category: TestCategory
    priority: Priority
    preconditions: list[str]
    start_url: str
    steps: list[TestStep]
    expected_result: str
    required_capabilities: list[str]
    source: str
    enabled: bool
    last_status: ExecutionStatus | None
    created_at: datetime


class TestCasePatch(BaseModel):
    __test__ = False
    enabled: bool


class RunCreate(BaseModel):
    test_case_ids: list[int] | None = None  # None = all enabled


class ExecutionOut(WithScreenshot):
    id: int
    test_case_id: int | None
    test_key: str
    test_title: str
    status: ExecutionStatus
    step_results: list[dict]
    attempts: list[dict] = Field(default_factory=list)
    reproducibility: str | None = None
    failed_step: int | None
    error_message: str | None
    final_url: str
    console_errors: list[str]
    network_failures: list[dict]
    bug_id: int | None
    duration_ms: int


class RunOut(JobOut):
    project_name: str
    total: int
    passed: int
    failed: int
    errored: int
    needs_review: int = 0
    flaky: int = 0
    os_isolated: bool | None = Field(default=None, description="Was the browser isolated by the operating system? null = not recorded")
    current_test: str
    current_url: str
    test_case_ids: list[int] | None
    last_screenshot: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def verdict(self) -> str:
        """passed | failed | partially_failed | infrastructure_error | timed_out | cancelled (or running/queued)."""
        return run_verdict(self.status, self.passed, self.failed, self.errored)

    @computed_field
    @property
    def last_screenshot_url(self) -> str | None:
        return url_for(self.last_screenshot)


class BugOut(WithScreenshot):
    id: int
    project_id: str = Field(validation_alias="project_uid")
    run_id: int | None
    test_key: str | None
    title: str
    description: str
    category: BugCategory
    severity: Priority
    status: BugStatus
    affected_url: str
    failed_step: str | None
    reproduction_steps: list[str]
    console_logs: list[str]
    network_logs: list[dict]
    ai_analysis: dict | None
    proposal: str | None = None
    expected_behavior: str | None = None
    classification: str
    confidence: float | None = None
    occurrences: int
    first_seen: datetime
    last_seen: datetime


class BugPatch(BaseModel):
    status: BugStatus | None = None
    expected_behavior: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _something(self) -> "BugPatch":
        if self.status is None and self.expected_behavior is None:
            raise ValueError("send a status, an expected_behavior, or both")
        return self


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class TestCasePage(Page[TestCaseOut]):
    """A page of test cases plus what the filters and the "n of m enabled" label need."""

    __test__ = False
    enabled_total: int = 0
    categories: list[str] = Field(default_factory=list)


class DashboardStats(BaseModel):
    projects: int
    explorations: int
    test_runs: int
    test_cases: int
    passed: int
    failed: int
    errored: int
    needs_review: int = 0
    open_bugs: int
    success_rate: float | None
    bugs_by_severity: dict[str, int]
    recent_activity: list[dict]


class IsolationOut(BaseModel):
    mode: str  # required | auto | off
    available: bool
    resource_limits: bool  # memory, process and CPU caps are enforced
    reason: str


class SettingsOut(BaseModel):
    llm_enabled: bool
    llm_model: str
    llm_base_url: str
    llm_model_available: bool | None = None  # None = unknown (not configured or endpoint cannot list models)
    llm_models: list[str] = Field(default_factory=list)
    browser_engine: str
    engines: dict[str, dict]
    allow_private_targets: bool
    browser_isolation: IsolationOut
    max_pages: int
    max_depth: int
    max_concurrent_jobs: int
    database: str


# ---------- API tokens ----------

TokenScope = Literal[
    "projects:read", "projects:write", "tests:read", "tests:write", "runs:read", "runs:write",
    "bugs:read", "bugs:write", "reports:read",
]


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    scopes: list[TokenScope] = Field(min_length=1, max_length=20, description="What the token may do. There is no default and no admin scope")
    project_id: str | None = Field(default=None, description="Public id of the one project it is limited to; null = all your projects")
    expires_in_days: int | None = Field(default=90, ge=1, le=365, description="null = never expires (discouraged)")


class TokenRotate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grace_hours: int = Field(default=0, ge=0, le=72, description="Keep the old token working this long, so CI secrets can be swapped")


class TokenOut(ORM):
    id: str = Field(validation_alias="public_id")
    name: str
    prefix: str = Field(description="Shown so you can recognise a token; not enough to use it")
    scopes: list[str]
    project_id: str | None = Field(description="Public id of the project it is limited to, or null for all")
    project_name: str | None = None
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    status: Literal["active", "expired", "revoked"]


class TokenCreated(TokenOut):
    token: str = Field(description="The secret. Shown once, now; only its hash is stored")


class LoginStatus(BaseModel):
    saved: bool
    saved_at: str | None = None
    saved_url: str | None = None
    open: bool = False  # is a login browser running right now?
    problem: str | None = None


class LoginStart(BaseModel):
    url: str | None = Field(default=None, max_length=2048, description="Sign-in page; defaults to the project's address")


class LoginInput(BaseModel):
    """One action on the login page. x and y are fractions of the picture, so the client may scale it freely."""

    type: Literal["click", "type", "press", "scroll", "goto"]
    x: float = Field(default=0, ge=0, le=1)
    y: float = Field(default=0, ge=0, le=1)
    text: str = Field(default="", max_length=2048)
    key: Literal["Enter", "Tab", "Escape", "Backspace", "ArrowDown", "ArrowUp", "Space"] = "Enter"
    dy: int = Field(default=400, ge=-2000, le=2000)


class SiteNode(BaseModel):
    id: int
    url: str
    title: str
    http_status: int | None
    depth: int
    signed_in: bool


class Tally(BaseModel):
    cases: int
    passed: int
    failed: int
    error: int
    flaky: int
    needs_review: int
    skipped: int
    not_run: int
    pass_rate: float | None


class NamedTally(Tally):
    name: str


class SectionTally(NamedTally):
    open_bugs: int


class RunPoint(BaseModel):
    id: int
    created_at: datetime
    total: int
    passed: int
    failed: int
    flaky: int
    errored: int
    needs_review: int


class Analytics(BaseModel):
    totals: Tally
    sections: list[SectionTally]
    categories: list[NamedTally]
    severities: dict[str, int]
    open_bugs: int
    pages: int
    signed_in_pages: int
    runs: list[RunPoint]  # oldest first
