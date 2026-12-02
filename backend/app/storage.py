"""Evidence files (screenshots, PDFs) on local disk; the DB stores relative paths only.

ponytail: local filesystem served at /evidence. Swap new_path/url_for for Supabase
Storage (or any S3 API) when the API runs on more than one machine.
"""

from pathlib import Path

from app.config import settings


def new_path(*parts: str) -> tuple[Path, str]:
    """Absolute path to write to, plus the relative key to store in the DB."""
    rel = "/".join(parts)
    path = settings.storage_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, rel


def url_for(rel: str | None) -> str | None:
    return f"/evidence/{rel}" if rel else None
