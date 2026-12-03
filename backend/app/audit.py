"""Structured security/audit events: one JSON object per line on the `testpilot.audit` logger.

Never pass secrets in: values under a key that looks sensitive are replaced, and URLs must be logged without their
query string (use `safe_url`). Ship the logger's output to wherever you keep audit trails; it is plain stdlib logging.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

_log = logging.getLogger("testpilot.audit")
_SAFE_KEYS = {"token_id"}  # a numeric database id, not a credential
_SENSITIVE = ("token", "secret", "password", "authorization", "cookie", "api_key", "apikey")


def safe_url(url: str) -> str:
    """scheme://host/path with no credentials, query or fragment."""
    p = urlsplit(url)
    host = p.hostname or ""
    port = f":{p.port}" if p.port else ""
    return f"{p.scheme}://{host}{port}{p.path}"[:300]


def event(name: str, **fields: Any) -> None:
    clean = {k: ("[redacted]" if k not in _SAFE_KEYS and any(s in k.lower() for s in _SENSITIVE) else v) for k, v in fields.items()}
    _log.info(json.dumps({"event": name, "ts": datetime.now(UTC).isoformat(timespec="milliseconds"), **clean}, default=str))
