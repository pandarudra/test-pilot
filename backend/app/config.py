"""Runtime settings, read once from the environment (.env is loaded if present)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite+aiosqlite:///{BACKEND_DIR / 'testpilot.db'}"
    # Supabase / Heroku style URLs -> async driver.
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    return url


@dataclass(frozen=True)
class Settings:
    port: int = int(os.getenv("PORT", "8080"))
    database_url: str = _database_url()
    cors_origins: tuple[str, ...] = tuple(
        o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()
    )
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", f"http://127.0.0.1:{os.getenv('PORT', '8080')}")
    storage_dir: Path = Path(os.getenv("STORAGE_DIR", str(BACKEND_DIR / "storage")))

    # Browser
    browser_engine: str = os.getenv("BROWSER_ENGINE", "chrome")
    browser_executable: str = os.getenv("BROWSER_EXECUTABLE_PATH", "")
    agent_browser_bin: str = os.getenv("AGENT_BROWSER_BIN", "agent-browser")
    browser_command_timeout: float = float(os.getenv("BROWSER_COMMAND_TIMEOUT", "45"))

    # Auth: the Next.js app signs every request it forwards; the API trusts nothing else.
    internal_auth_secret: str = os.getenv("INTERNAL_AUTH_SECRET", "")

    # Behind a reverse proxy the client address is in X-Forwarded-For. Only turn this on if that proxy sets the header
    # itself (a client can write anything else): it decides which address failed token logins are counted against.
    trust_forwarded_for: bool = _bool("TRUST_FORWARDED_FOR")
    token_failures_per_window: int = int(os.getenv("TOKEN_FAILURE_LIMIT", "10"))  # failed logins per address per 5 minutes
    token_requests_per_minute: int = int(os.getenv("TOKEN_REQUESTS_PER_MINUTE", "600"))

    # Safety / limits
    allow_private_targets: bool = _bool("ALLOW_PRIVATE_TARGETS")
    # High enough to cover a whole site; they exist so an endless one (a calendar, generated links) still stops.
    max_pages: int = int(os.getenv("CRAWL_MAX_PAGES", "500"))
    max_depth: int = int(os.getenv("CRAWL_MAX_DEPTH", "20"))
    max_concurrent_jobs: int = int(os.getenv("MAX_CONCURRENT_JOBS", "2"))
    job_timeout_seconds: float = float(os.getenv("JOB_TIMEOUT_SECONDS", "14400"))
    # Deeper exploration. Clicking buttons is as safe as the button tests; submitting forms sends sample data to the
    # site, so it is off unless you point TestPilot at a staging site.
    explore_probe_buttons: bool = _bool("EXPLORE_PROBE_BUTTONS", True)
    explore_submit_forms: bool = _bool("EXPLORE_SUBMIT_FORMS", False)
    # A failed test is re-run this many more times from a clean state before it may be called a confirmed defect.
    # 0 turns re-verification off; failures are then only ever "suspected".
    flake_retries: int = int(os.getenv("FLAKE_RETRIES", "2"))
    # Egress proxy every browser connection goes through (see docs/SECURE_BROWSER_NETWORKING.md). ws:// is off by default.
    egress_allow_websockets: bool = _bool("EGRESS_ALLOW_WEBSOCKETS")
    egress_max_connections: int = int(os.getenv("EGRESS_MAX_CONNECTIONS", "64"))
    egress_idle_timeout: float = float(os.getenv("EGRESS_IDLE_TIMEOUT", "60"))
    egress_max_conn_bytes: int = int(os.getenv("EGRESS_MAX_CONNECTION_MB", "200")) * 1024 * 1024
    egress_max_session_bytes: int = int(os.getenv("EGRESS_MAX_SESSION_MB", "4096")) * 1024 * 1024
    # OS-level isolation of the browser (docs/SECURE_BROWSER_NETWORKING.md, layer 4). "required": no browser starts
    # without it (use this in any shared deployment); "auto": use it when the host supports it, otherwise run
    # unisolated and say so in the audit log and the report; "off": never.
    browser_sandbox: str = os.getenv("BROWSER_SANDBOX", "auto").lower()
    sandbox_memory_mb: int = int(os.getenv("SANDBOX_MEMORY_MB", "3072"))
    sandbox_tasks: int = int(os.getenv("SANDBOX_MAX_TASKS", "1024"))
    sandbox_cpu_percent: int = int(os.getenv("SANDBOX_CPU_PERCENT", "400"))  # 400 = four cores; 0 = no CPU cap
    sandbox_tmp_mb: int = int(os.getenv("SANDBOX_TMP_MB", "512"))
    sandbox_file_mb: int = int(os.getenv("SANDBOX_MAX_FILE_MB", "256"))
    sandbox_max_seconds: int = int(os.getenv("SANDBOX_MAX_SECONDS", "14400"))
    # With a saved login the engine is acting on a real account. Off (default): behind the login only navigation is
    # clicked, and form and button tests are generated switched off. Turn on for a throwaway test account.
    auth_allow_actions: bool = _bool("AUTH_ALLOW_ACTIONS")
    journeys_per_exploration: int = int(os.getenv("JOURNEYS_PER_EXPLORATION", "3"))
    # Recording is slow on free models (one call per step). Stop starting work after this long so the job survives.
    journey_budget_seconds: float = float(os.getenv("JOURNEY_BUDGET_SECONDS", "420"))

    # LLM (any OpenAI-compatible endpoint: Gemini, NVIDIA build.nvidia.com, ...)
    llm_base_url: str = os.getenv("LLM_BASE_URL", "").rstrip("/")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_timeout: float = float(os.getenv("LLM_TIMEOUT", "90"))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)


settings = Settings()
