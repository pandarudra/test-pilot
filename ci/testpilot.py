#!/usr/bin/env python3
"""TestPilot for CI: start a run, wait for it, download the reports, and exit with a code that means something.

Standard library only (Python 3.9+), so a CI job needs nothing installed. Full documentation: docs/CI_INTEGRATION.md.

    export TESTPILOT_TOKEN=tp_...            # an API token with runs:read, runs:write, reports:read
    python ci/testpilot.py run --url https://testpilot.example.com --project <project id>

Exit codes (the first line that applies wins):
    5  the run was cancelled              4  the run exceeded its time budget
    3  TestPilot could not run the tests reliably: it crashed, nothing could be executed, the API was unreachable or
       refused the token. This is NOT a verdict on your site.
    1  the site has confirmed defects over your policy (or failed tests, in the categories you gate on)
    2  unstable: flaky tests were found and --fail-on-flaky is set
    0  success
    64 the command was used wrongly (missing token, bad URL, ...)
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OK, FAILED, UNSTABLE, INFRASTRUCTURE, TIMEOUT, CANCELLED, USAGE = 0, 1, 2, 3, 4, 5, 64
SEVERITIES = ["low", "medium", "high", "critical"]
TERMINAL = {"completed", "failed", "cancelled", "timed_out"}
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SUPPORTED_SCHEMA_MAJOR = "1"


class Fatal(Exception):
    """Something that must end the job with `code`; the message is for the person reading the log."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# ---------- policy: a pure function of the JSON report ----------


def decide(report: dict, *, fail_on: str = "any", fail_on_flaky: bool = False, include_suspected: bool = False,
           categories: set[str] | None = None, infra: str = "fail") -> tuple[int, list[str]]:
    """(exit code, reasons) for a finished run. Never contacts anything."""
    run, s = report["run"], report["summary"]
    notes: list[str] = []
    verdict = run["verdict"]
    if verdict == "cancelled":
        return CANCELLED, ["the run was cancelled"]
    if verdict == "timed_out":
        return TIMEOUT, [f"TestPilot's own job timeout was reached after {s['executed']} of {s['total']} tests"]
    if verdict == "infrastructure_error":
        why = run.get("error") or f"{s['errors']} test(s) hit automation errors and none passed"
        if infra == "fail":
            return INFRASTRUCTURE, [f"TestPilot could not run the tests reliably: {why}"]
        notes.append(f"WARNING (infrastructure, not blocking by request): {why}")
    elif s["errors"] and infra == "fail":
        notes.append(f"{s['errors']} test(s) could not be executed (infrastructure); see the report")

    wanted = SEVERITIES.index("low" if fail_on == "any" else fail_on) if fail_on != "none" else None
    classes = {"confirmed", "suspected"} if include_suspected else {"confirmed"}
    bad = []
    if wanted is not None:
        for d in report["defects"]:
            if d["status"] == "open" and d["classification"] in classes and SEVERITIES.index(d["severity"]) >= wanted:
                cat = next((t["category"] for suite in report["suites"] for t in suite["tests"] if t["defect_id"] == d["id"]), d["category"])
                if categories is None or cat in categories or d["category"] in categories:
                    bad.append(d)
    if bad:
        worst = max(bad, key=lambda d: SEVERITIES.index(d["severity"]))
        return FAILED, [f"{len(bad)} {'/'.join(sorted(classes))} defect(s) at or above '{'low' if fail_on == 'any' else fail_on}' (worst: {worst['severity']}: {worst['title']})", *notes]
    if s["errors"] and infra == "fail" and verdict != "infrastructure_error":
        return INFRASTRUCTURE, [*notes, "TestPilot could not execute some tests; treating the build as unreliable (use --infra warn to allow)"]
    if s["flaky"]:
        msg = f"{s['flaky']} flaky test(s): failed once and passed when re-run"
        if fail_on_flaky:
            return UNSTABLE, [msg]
        notes.append("WARNING: " + msg + " (not blocking; use --fail-on-flaky to block)")
    return OK, notes


# ---------- talking to the API ----------


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to wherever it points. Treat it as an error instead."""

    def redirect_request(self, *a, **kw):
        return None


class Api:
    def __init__(self, base: str, token: str, timeout: float = 30.0):
        self.base, self.token, self.timeout = base.rstrip("/"), token, timeout
        self.opener = urllib.request.build_opener(NoRedirect)

    def redact(self, text: str) -> str:
        return text.replace(self.token, "***") if self.token else text

    def call(self, method: str, path: str, body: dict | None = None, retries: int = 4) -> tuple[int, bytes]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/json, application/xml",
            "User-Agent": "testpilot-ci/1", **({"Content-Type": "application/json"} if data is not None else {}),
        })
        for attempt in range(retries + 1):
            try:
                with self.opener.open(req, timeout=self.timeout) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                payload = e.read()
                if e.code in (502, 503, 504) and method == "GET" and attempt < retries:
                    time.sleep(min(2 ** attempt, 15))
                    continue
                if e.code == 429 and attempt < retries:
                    time.sleep(min(int(e.headers.get("Retry-After", "5") or 5), 60))
                    continue
                return e.code, payload
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if method == "GET" and attempt < retries:
                    time.sleep(min(2 ** attempt, 15))
                    continue
                raise Fatal(INFRASTRUCTURE, self.redact(f"cannot reach TestPilot at {self.base}: {getattr(e, 'reason', e)}")) from None
        raise Fatal(INFRASTRUCTURE, "unreachable")

    def json(self, method: str, path: str, body: dict | None = None, ok: tuple[int, ...] = (200, 202)):
        status, raw = self.call(method, path, body)
        if status in ok:
            return json.loads(raw)
        detail = ""
        with contextlib.suppress(Exception):
            detail = json.loads(raw).get("detail", "")
        detail = self.redact(str(detail))[:300]
        if status in (401, 403):
            raise Fatal(INFRASTRUCTURE, f"TestPilot refused the API token ({status}): {detail or 'check the token, its scopes and expiry'}")
        if status == 404:
            raise Fatal(INFRASTRUCTURE, f"not found ({path.split('?')[0]}): {detail or 'check --project and that the token covers it'}")
        if status == 409:
            raise Fatal(INFRASTRUCTURE, f"TestPilot cannot start the run right now: {detail}")
        raise Fatal(INFRASTRUCTURE, f"unexpected answer {status} from {method} {path.split('?')[0]}: {detail}")


# ---------- the run ----------


def say(msg: str) -> None:
    print(msg, flush=True)


def gh(kind: str, msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::{kind}::{msg.replace(chr(10), ' ')}", flush=True)


def write(path: str, data: bytes) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def summary_markdown(report: dict, code: int, reasons: list[str]) -> str:
    s, run = report["summary"], report["run"]
    head = {OK: "passed", FAILED: "failed", UNSTABLE: "unstable", INFRASTRUCTURE: "infrastructure problem", TIMEOUT: "timed out", CANCELLED: "cancelled"}[code]
    lines = [f"### TestPilot: {head}", "", f"Project **{report['project']['name']}**, run {run['id']} (verdict `{run['verdict']}`)", "",
             "| passed | failed | flaky | errors | needs review |", "|---|---|---|---|---|",
             f"| {s['passed']} | {s['failed']} | {s['flaky']} | {s['errors']} | {s['needs_review']} |", ""]
    lines += [f"- {r}" for r in reasons]
    for d in report["defects"]:
        if d["classification"] in ("confirmed", "suspected") and d["status"] == "open":
            lines.append(f"- **{d['severity']}** {d['classification']}: {d['title']} ({d['affected_url']})")
    return "\n".join(lines) + "\n"


def export_outputs(report: dict | None, code: int, run_id: int | None) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    if not out:
        return
    pairs = {"exit-code": code, "run-id": run_id or "", "verdict": report["run"]["verdict"] if report else "",
             "confirmed-defects": report["summary"]["defects"]["confirmed"] if report else "", "flaky": report["summary"]["flaky"] if report else ""}
    with open(out, "a") as f:
        f.writelines(f"{k}={v}\n" for k, v in pairs.items())


def run_command(a: argparse.Namespace) -> int:
    if a.token_env.startswith("tp_"):  # someone passed the token itself: say so without repeating it
        raise Fatal(USAGE, "--token-env takes the NAME of an environment variable, not the token. Never put a token on the command line.")
    token = os.environ.get(a.token_env, "").strip()
    if not token:
        raise Fatal(USAGE, f"environment variable {a.token_env} is not set. Store the API token as a CI secret and expose it as {a.token_env}.")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::add-mask::{token}")
    url = (a.url or os.environ.get("TESTPILOT_URL", "")).strip()
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise Fatal(USAGE, "--url (or TESTPILOT_URL) must be the base URL of TestPilot, e.g. https://testpilot.example.com")
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1") and not a.allow_http:
        raise Fatal(USAGE, "refusing to send an API token over plain http. Use https, or pass --allow-http if the network is trusted.")
    project = (a.project or os.environ.get("TESTPILOT_PROJECT", "")).strip()
    if not UUID.match(project):
        raise Fatal(USAGE, "--project (or TESTPILOT_PROJECT) must be the project's id (a UUID, shown in its URL).")
    if a.fail_on not in ("any", "none", *SEVERITIES):
        raise Fatal(USAGE, f"--fail-on must be one of any, none, {', '.join(SEVERITIES)}")
    categories = {c.strip() for c in a.fail_category.split(",") if c.strip()} or None
    ids = [int(x) for x in a.test_case_ids.split(",") if x.strip()] if a.test_case_ids else None

    api = Api(url, token)
    started = time.monotonic()
    run = api.json("POST", f"/api/projects/{project}/runs", {"test_case_ids": ids})
    run_id = run["id"]
    say(f"TestPilot run {run_id} started ({run['total']} tests). Budget {a.timeout}s.")

    cancelled_by_us = []

    def stop(signum, _frame):  # the CI system is cancelling this job: do not leave work running on the server
        cancelled_by_us.append(signum)
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    last = ""
    status = run["status"]
    try:
        while status not in TERMINAL:
            if time.monotonic() - started > a.timeout:
                say(f"Time budget of {a.timeout}s exceeded: cancelling run {run_id}.")
                api.call("POST", f"/api/runs/{run_id}/cancel")
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and api.json("GET", f"/api/runs/{run_id}")["status"] not in TERMINAL:
                    time.sleep(1)
                timed_out = True
                break
            time.sleep(a.poll)
            run = api.json("GET", f"/api/runs/{run_id}")
            status = run["status"]
            line = f"{status}: {run['passed']} passed, {run['failed']} failed, {run.get('flaky', 0)} flaky, {run['errored']} errors of {run['total']}"
            if line != last:
                say(line)
                last = line
        else:
            timed_out = False
    except KeyboardInterrupt:
        with contextlib.suppress(Fatal):
            api.call("POST", f"/api/runs/{run_id}/cancel")
        say(f"Interrupted: run {run_id} was cancelled on the server.")
        export_outputs(None, CANCELLED, run_id)
        return CANCELLED

    status_j, raw_json = api.call("GET", f"/api/runs/{run_id}/report.json")
    status_x, raw_xml = api.call("GET", f"/api/runs/{run_id}/report.junit.xml")
    if status_j != 200 or status_x != 200:
        raise Fatal(INFRASTRUCTURE, f"could not download the reports (json {status_j}, junit {status_x}); the run itself is {status}")
    try:
        report = json.loads(raw_json)
    except json.JSONDecodeError:
        raise Fatal(INFRASTRUCTURE, "the JSON report is not valid JSON") from None
    if str(report.get("schema_version", "")).split(".")[0] != SUPPORTED_SCHEMA_MAJOR:
        raise Fatal(INFRASTRUCTURE, f"report schema {report.get('schema_version')} is not supported by this script (expects {SUPPORTED_SCHEMA_MAJOR}.x): update ci/testpilot.py")
    write(a.junit, raw_xml)
    write(a.json, raw_json)
    say(f"Wrote {a.junit} and {a.json}")

    if timed_out:
        code, reasons = TIMEOUT, [f"the run did not finish within {a.timeout}s and was cancelled"]
    else:
        code, reasons = decide(report, fail_on=a.fail_on, fail_on_flaky=a.fail_on_flaky, include_suspected=a.include_suspected, categories=categories, infra=a.infra)
    for r in reasons:
        say(r)
        if r.startswith("WARNING"):
            gh("warning", r)
        elif code != OK:
            gh("error", r)
    s = report["summary"]
    say(f"Result: {report['run']['verdict']} | passed {s['passed']}, failed {s['failed']}, flaky {s['flaky']}, errors {s['errors']}, "
        f"confirmed defects {s['defects']['confirmed']} | exit {code}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(summary_markdown(report, code, reasons))
    export_outputs(report, code, run_id)
    return code


class Parser(argparse.ArgumentParser):
    """argparse echoes the values it rejects. A token typed on the command line by mistake must not reach the log."""

    def error(self, message: str):
        message = re.sub(r"(unrecognized arguments:).*", r"\1 <not shown>", message)
        message = re.sub(r"tp_\S+", "tp_***", message)
        self.exit(USAGE, f"testpilot: invalid arguments: {message}\n")


def main(argv: list[str] | None = None) -> int:
    p = Parser(description="Run TestPilot from CI.", allow_abbrev=False, epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="start a run and wait for the result", allow_abbrev=False)
    r.add_argument("--url", help="TestPilot base URL (or TESTPILOT_URL)")
    r.add_argument("--project", help="project id (or TESTPILOT_PROJECT)")
    r.add_argument("--token-env", default="TESTPILOT_TOKEN", help="name of the environment variable holding the API token (default %(default)s). The token is never accepted as an argument")
    r.add_argument("--test-case-ids", help="comma-separated internal test case ids; default: all enabled tests")
    r.add_argument("--timeout", type=float, default=1800, help="seconds before the run is cancelled and the job exits 4 (default %(default)s)")
    r.add_argument("--poll", type=float, default=5, help="seconds between status checks")
    r.add_argument("--junit", default="testpilot-junit.xml")
    r.add_argument("--json", default="testpilot-report.json")
    r.add_argument("--fail-on", default="any", help="fail on confirmed defects of at least this severity: critical|high|medium|low|any|none (default any)")
    r.add_argument("--include-suspected", action="store_true", help="also fail on defects that were not re-verified")
    r.add_argument("--fail-category", default="", help="only gate on defects in these categories (comma-separated), e.g. functional,form")
    r.add_argument("--fail-on-flaky", action="store_true", help="exit 2 when flaky tests are found")
    r.add_argument("--infra", choices=("fail", "warn"), default="fail", help="what an infrastructure problem does to the build (default fail)")
    r.add_argument("--allow-http", action="store_true", help="allow a token to be sent over plain http to a non-local host")
    a = p.parse_args(argv)
    try:
        return run_command(a)
    except Fatal as e:
        msg = str(e)
        print(f"testpilot: {msg}", file=sys.stderr, flush=True)
        gh("error", msg)
        export_outputs(None, e.code, None)
        return e.code
    except Exception as e:  # never let a bug in this script look like a pass
        print(f"testpilot: unexpected error: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        gh("error", f"unexpected error: {type(e).__name__}")
        return INFRASTRUCTURE


if __name__ == "__main__":
    sys.exit(main())
