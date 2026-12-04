"""Seed a throwaway TestPilot for .github/workflows/action-e2e.yml: two projects, a few tests, three tokens.

Runs on the GitHub runner against the API the workflow started (temporary SQLite, fixture site). It reuses the
helpers of test_ci_cli.py, writes ids to GITHUB_OUTPUT and puts the tokens, masked, in GITHUB_ENV.

    uv run python -m tests.gha_setup <api-url> <site-url> <dir holding the API's ci.db>
"""

import os
import sys
from pathlib import Path

import httpx

from tests.test_ci_cli import FULL, Server


def main(api: str, site: str, data_dir: str) -> None:
    server = Server.__new__(Server)  # the workflow already started the API: only borrow the seeding helpers
    server.url, server.dir = api, Path(data_dir)
    server.http = httpx.Client(base_url=api, timeout=60)
    healthy = [("/set-state.html", "Writes state"), ("/whoami.html", "Clean state")]
    projects = {
        "passing": server.project(site, healthy),
        "broken": server.project(site, [("/always-broken.html", "Always broken")]),
        "flaky": server.project(site, [("/flaky-once.html", "Breaks on the first load only")]),
        "slow": server.project(site, [(path, f"{title} {n}") for n in range(10) for path, title in healthy]),
        "other": server.project(site, healthy, user="someone-else"),
    }
    tokens = {name: server.token(FULL, project=projects[name]) for name in ("passing", "broken", "flaky", "slow")}
    tokens["revoked"] = server.token(FULL, project=projects["passing"])
    listed = server.http.get("/api/tokens", headers=server.as_user()).json()
    revoked_id = next(t["id"] for t in listed if tokens["revoked"].startswith(t["prefix"]))
    server.http.delete(f"/api/tokens/{revoked_id}", headers=server.as_user()).raise_for_status()

    for value in tokens.values():
        print(f"::add-mask::{value}")  # before anything can echo it (GitHub prints each step's env block)
    with open(os.environ["GITHUB_ENV"], "a") as f:
        f.writelines(f"TOKEN_{name.upper()}={value}\n" for name, value in tokens.items())
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.writelines(f"{name}={value}\n" for name, value in projects.items())


if __name__ == "__main__":
    main(*sys.argv[1:4])
