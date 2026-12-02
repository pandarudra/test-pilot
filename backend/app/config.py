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

    # Safety / limits
    allow_private_targets: bool = _bool("ALLOW_PRIVATE_TARGETS")
    max_pages: int = int(os.getenv("CRAWL_MAX_PAGES", "15"))
    max_depth: int = int(os.getenv("CRAWL_MAX_DEPTH", "2"))
    max_concurrent_jobs: int = int(os.getenv("MAX_CONCURRENT_JOBS", "2"))
    job_timeout_seconds: float = float(os.getenv("JOB_TIMEOUT_SECONDS", "900"))
    # Deeper exploration. Clicking buttons is as safe as the button tests; submitting forms sends sample data to the
    # site, so it is off unless you point TestPilot at a staging site.
    explore_probe_buttons: bool = _bool("EXPLORE_PROBE_BUTTONS", True)
    explore_submit_forms: bool = _bool("EXPLORE_SUBMIT_FORMS", False)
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
