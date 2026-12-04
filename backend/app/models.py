"""Persistence models.

ponytail: page elements, test steps, step results and evidence paths live in JSON
columns on their parent rows instead of separate tables. They are always read and
written as a whole; split them out when something needs to query them individually.
"""

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"
    timed_out = "timed_out"  # hit JOB_TIMEOUT_SECONDS: partial results are kept, the run is not a verdict on the site


class ExecutionStatus(StrEnum):
    passed = "passed"
    failed = "failed"
    error = "error"  # infrastructure / automation problem, not an app defect
    skipped = "skipped"
    flaky = "flaky"  # failed, then passed when re-run: not a pass, not a confirmed defect. Evidence of the failure is kept
    review = "needs_review"  # no defect proven, but a human has to answer a question (see Bug.expected_behavior)


class TestCategory(StrEnum):
    __test__ = False
    navigation = "navigation"
    button = "button"
    form = "form"
    input_validation = "input_validation"
    negative = "negative"
    responsive = "responsive"
    accessibility = "accessibility"
    functional = "functional"


class Priority(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class BugCategory(StrEnum):
    functional = "functional"
    ui = "ui"
    navigation = "navigation"
    network = "network"
    validation = "validation"
    accessibility = "accessibility"
    performance = "performance"


class BugStatus(StrEnum):
    open = "open"
    resolved = "resolved"
    ignored = "ignored"  # also "works as intended" for needs_review items
    needs_review = "needs_review"  # not a proven bug: something the engine cannot judge without the owner's answer


def _enum(e: type[StrEnum]) -> Enum:
    return Enum(e, native_enum=False, length=20, values_callable=lambda x: [m.value for m in x])


def _ts(**kw: Any) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, **kw)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)  # internal only: never put this in a URL or response
    # The id people see: a random UUID, so URLs cannot be counted or guessed.
    public_id: Mapped[str] = mapped_column(String(36), unique=True, index=True, default=lambda: str(uuid.uuid4()))
    # Better Auth user id. Nullable only for rows created before sign-in existed (see claim_orphans).
    owner_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(String(2048))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(onupdate=utcnow)

    explorations: Mapped[list["Exploration"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    pages: Mapped[list["DiscoveredPage"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    test_cases: Mapped[list["TestCase"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    runs: Mapped[list["TestRun"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    bugs: Mapped[list["Bug"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class _Job:
    @property
    def project_uid(self) -> str:
        """The project's public id, which is what the API reports as `project_id`. Each job table
        defines `project` (joined-loaded, so this never triggers a lazy load)."""
        return self.project.public_id  # type: ignore[attr-defined]

    @property
    def project_name(self) -> str:
        return self.project.name  # type: ignore[attr-defined]

    """Columns shared by explorations and test runs (long-running background jobs)."""

    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus), default=JobStatus.queued, index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0..100
    current_action: Mapped[str] = mapped_column(String(500), default="")
    log: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _ts()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Exploration(_Job, Base):
    __tablename__ = "explorations"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    pages_found: Mapped[int] = mapped_column(Integer, default=0)
    # AI-recorded multi-step flows (PlannedTest dicts); generate_tests turns them into test cases.
    journeys: Mapped[list[dict]] = mapped_column(JSON, default=list)

    project: Mapped[Project] = relationship(back_populates="explorations", lazy="joined")
    pages: Mapped[list["DiscoveredPage"]] = relationship(back_populates="exploration")


class DiscoveredPage(Base):
    __tablename__ = "discovered_pages"
    __table_args__ = (
        UniqueConstraint("exploration_id", "normalized_url"),
        Index("ix_pages_project_exploration", "project_id", "exploration_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    exploration_id: Mapped[int] = mapped_column(ForeignKey("explorations.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(2048))
    normalized_url: Mapped[str] = mapped_column(String(2048))
    title: Mapped[str] = mapped_column(String(500), default="")
    page_type: Mapped[str] = mapped_column(String(50), default="content")
    depth: Mapped[int] = mapped_column(Integer, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    headings: Mapped[list[dict]] = mapped_column(JSON, default=list)
    links: Mapped[list[dict]] = mapped_column(JSON, default=list)
    forms: Mapped[list[dict]] = mapped_column(JSON, default=list)
    buttons: Mapped[list[dict]] = mapped_column(JSON, default=list)
    inputs: Mapped[list[dict]] = mapped_column(JSON, default=list)
    navigation: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # Element counts, computed once when the page is saved, so list views never load the big JSON columns.
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    accessibility_tree: Mapped[str] = mapped_column(Text, default="")
    a11y_violations: Mapped[list[dict]] = mapped_column(JSON, default=list)
    console_errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    failed_requests: Mapped[list[dict]] = mapped_column(JSON, default=list)
    screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    discovered_at: Mapped[datetime] = _ts()

    project: Mapped[Project] = relationship(back_populates="pages")
    exploration: Mapped[Exploration] = relationship(back_populates="pages")


class TestCase(Base):
    __tablename__ = "test_cases"
    __table_args__ = (
        UniqueConstraint("project_id", "key"),
        Index("ix_test_cases_project_category", "project_id", "category"),
    )
    __test__ = False  # not a pytest class

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    page_id: Mapped[int | None] = mapped_column(ForeignKey("discovered_pages.id", ondelete="SET NULL"), nullable=True)
    key: Mapped[str] = mapped_column(String(20))  # human id, e.g. TC-007
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[TestCategory] = mapped_column(_enum(TestCategory))
    priority: Mapped[Priority] = mapped_column(_enum(Priority), default=Priority.medium)
    preconditions: Mapped[list[str]] = mapped_column(JSON, default=list)
    start_url: Mapped[str] = mapped_column(String(2048))
    steps: Mapped[list[dict]] = mapped_column(JSON, default=list)  # validated app.schemas.TestStep
    expected_result: Mapped[str] = mapped_column(Text, default="")
    required_capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(10), default="rule")  # rule | ai
    enabled: Mapped[bool] = mapped_column(default=True)
    last_status: Mapped[ExecutionStatus | None] = mapped_column(_enum(ExecutionStatus), nullable=True)
    created_at: Mapped[datetime] = _ts()

    project: Mapped[Project] = relationship(back_populates="test_cases")


class TestRun(_Job, Base):
    __tablename__ = "test_runs"
    __test__ = False

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    test_case_ids: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)  # None = all enabled
    total: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    errored: Mapped[int] = mapped_column(Integer, default=0)
    needs_review: Mapped[int] = mapped_column(Integer, default=0)
    flaky: Mapped[int] = mapped_column(Integer, default=0)
    os_isolated: Mapped[bool | None] = mapped_column(nullable=True)  # was the browser in the OS sandbox? null = not recorded
    current_test: Mapped[str] = mapped_column(String(300), default="")
    current_url: Mapped[str] = mapped_column(String(2048), default="")
    last_screenshot: Mapped[str | None] = mapped_column(String(500), nullable=True)

    project: Mapped[Project] = relationship(back_populates="runs", lazy="joined")
    executions: Mapped[list["TestExecution"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="TestExecution.id"
    )


class TestExecution(Base):
    __tablename__ = "test_executions"
    __test__ = False

    __table_args__ = (Index("ix_test_executions_run_status", "run_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("test_runs.id", ondelete="CASCADE"), index=True)
    test_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("test_cases.id", ondelete="SET NULL"), nullable=True, index=True
    )
    test_key: Mapped[str] = mapped_column(String(20))
    test_title: Mapped[str] = mapped_column(String(300))
    status: Mapped[ExecutionStatus] = mapped_column(_enum(ExecutionStatus))
    step_results: Mapped[list[dict]] = mapped_column(JSON, default=list)
    failed_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # One entry per attempt: {status, failed_step, error, duration_ms}. The first attempt is the one reported above.
    attempts: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # reproducible | intermittent | inconclusive | infrastructure; null when the test passed or was never re-run.
    reproducibility: Mapped[str | None] = mapped_column(String(20), nullable=True)
    final_url: Mapped[str] = mapped_column(String(2048), default="")
    console_errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    network_failures: Mapped[list[dict]] = mapped_column(JSON, default=list)
    screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    bug_id: Mapped[int | None] = mapped_column(ForeignKey("bugs.id", ondelete="SET NULL"), nullable=True, index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _ts()

    run: Mapped[TestRun] = relationship(back_populates="executions")


class Bug(Base):
    __tablename__ = "bugs"
    __table_args__ = (
        UniqueConstraint("project_id", "fingerprint"),
        Index("ix_bugs_project_status_seen", "project_id", "status", "last_seen"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("test_runs.id", ondelete="SET NULL"), nullable=True)
    test_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[BugCategory] = mapped_column(_enum(BugCategory), index=True)
    severity: Mapped[Priority] = mapped_column(_enum(Priority), index=True)
    status: Mapped[BugStatus] = mapped_column(_enum(BugStatus), default=BugStatus.open, index=True)
    affected_url: Mapped[str] = mapped_column(String(2048), default="")
    failed_step: Mapped[str | None] = mapped_column(Text, nullable=True)
    reproduction_steps: Mapped[list[str]] = mapped_column(JSON, default=list)
    console_logs: Mapped[list[str]] = mapped_column(JSON, default=list)
    network_logs: Mapped[list[dict]] = mapped_column(JSON, default=list)
    screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ai_analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    proposal: Mapped[str | None] = mapped_column(Text, nullable=True)  # what the engine thinks the control should do
    expected_behavior: Mapped[str | None] = mapped_column(Text, nullable=True)  # the owner's answer
    # confirmed | suspected | flaky | needs_clarification | works_as_intended (see executor/reliability.py)
    classification: Mapped[str] = mapped_column(String(20), default="suspected")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    first_seen: Mapped[datetime] = _ts()
    last_seen: Mapped[datetime] = _ts()

    project: Mapped[Project] = relationship(back_populates="bugs", lazy="joined")

    @property
    def project_uid(self) -> str:
        return self.project.public_id


class ApiToken(Base):
    """A credential for machines (CI). Only a hash is stored: the secret is shown once, when it is created.

    owner_id is the tenant (the signed-in user who created it); project_id narrows it to one project, null means every
    project of that owner (the "organization" scope until organizations exist, see docs/API_TOKENS.md)."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)  # internal only
    public_id: Mapped[str] = mapped_column(String(36), unique=True, index=True, default=lambda: str(uuid.uuid4()))
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    key_id: Mapped[str] = mapped_column(String(12), unique=True)  # the visible, non-secret half: tp_<key_id>_<secret>
    token_hash: Mapped[str] = mapped_column(String(64))  # sha256 of the whole token
    scopes: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rotated_from_id: Mapped[int | None] = mapped_column(ForeignKey("api_tokens.id", ondelete="SET NULL"), nullable=True)

    project: Mapped[Project | None] = relationship(lazy="joined")
