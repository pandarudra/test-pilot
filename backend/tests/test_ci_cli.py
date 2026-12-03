"""The CI script, end to end: a real API server, real Chrome, the real script, and the exit codes it promises.

The policy function is also tested alone against the documented example reports.
"""

import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest
import xmlschema

from app.auth import HEADER, sign
from app.config import settings

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "ci" / "testpilot.py"
spec = importlib.util.spec_from_file_location("testpilot_ci", SCRIPT)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
EXAMPLES = ROOT / "docs" / "api" / "examples"
JENKINS = xmlschema.XMLSchema(str(Path(__file__).parent / "schemas" / "junit-10.xsd"))


def example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.json").read_text())


def with_run(report: dict, **run) -> dict:
    r = json.loads(json.dumps(report))
    r["run"].update(run)
    return r


# ---------- policy ----------


def test_exit_code_for_each_documented_outcome():
    assert ci.decide(example("passed"))[0] == ci.OK
    assert ci.decide(example("failed"))[0] == ci.FAILED
    assert ci.decide(example("infrastructure_error"))[0] == ci.INFRASTRUCTURE
    assert ci.decide(with_run(example("passed"), verdict="timed_out"))[0] == ci.TIMEOUT
    assert ci.decide(with_run(example("passed"), verdict="cancelled"))[0] == ci.CANCELLED
    code, notes = ci.decide(example("flaky"))
    assert code == ci.OK and any("flaky" in n and n.startswith("WARNING") for n in notes)  # visible, not blocking
    assert ci.decide(example("flaky"), fail_on_flaky=True)[0] == ci.UNSTABLE


def test_flaky_is_never_reported_as_a_defect_and_infrastructure_never_as_one_either():
    assert ci.decide(example("flaky"))[0] != ci.FAILED
    assert ci.decide(example("infrastructure_error"))[0] != ci.FAILED


def test_severity_threshold():
    failed = example("failed")  # one confirmed HIGH defect
    assert ci.decide(failed, fail_on="critical")[0] == ci.OK
    assert ci.decide(failed, fail_on="high")[0] == ci.FAILED
    assert ci.decide(failed, fail_on="medium")[0] == ci.FAILED
    assert ci.decide(failed, fail_on="any")[0] == ci.FAILED
    assert ci.decide(failed, fail_on="none")[0] == ci.OK


def test_category_gate():
    failed = example("failed")
    assert ci.decide(failed, categories={"functional"})[0] == ci.FAILED
    assert ci.decide(failed, categories={"accessibility", "form"})[0] == ci.OK


def test_suspected_defects_only_count_when_asked():
    r = example("failed")
    r["defects"][0]["classification"] = "suspected"
    assert ci.decide(r)[0] == ci.OK
    assert ci.decide(r, include_suspected=True)[0] == ci.FAILED


def test_resolved_or_ignored_defects_do_not_fail_the_build():
    r = example("failed")
    r["defects"][0]["status"] = "resolved"
    assert ci.decide(r)[0] == ci.OK


def test_infra_warn_downgrades_only_infrastructure_problems():
    code, notes = ci.decide(example("infrastructure_error"), infra="warn")
    assert code == ci.OK and notes[0].startswith("WARNING")
    # a timeout or cancellation is never downgraded
    assert ci.decide(with_run(example("infrastructure_error"), verdict="timed_out"), infra="warn")[0] == ci.TIMEOUT
    # a real defect still fails the build
    mixed = example("failed")
    mixed["summary"]["errors"] = 1
    assert ci.decide(mixed, infra="warn")[0] == ci.FAILED


def test_defects_outrank_isolated_infrastructure_errors_but_not_a_broken_run():
    mixed = example("failed")
    mixed["summary"]["errors"] = 1
    assert ci.decide(mixed)[0] == ci.FAILED
    ok = example("passed")
    ok["summary"]["errors"] = 1
    assert ci.decide(ok)[0] == ci.INFRASTRUCTURE  # some tests could not run: do not call the build green
    broken = with_run(example("failed"), verdict="infrastructure_error")
    assert ci.decide(broken)[0] == ci.INFRASTRUCTURE


# ---------- usage errors never need a server ----------


def cli(*args: str, env: dict | None = None, timeout: float = 240) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if not k.startswith(("TESTPILOT_", "GITHUB_"))}
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=timeout, env={**base, **(env or {})}, check=False)


PROJECT = "00000000-0000-4000-8000-000000000000"


def test_usage_errors():
    assert cli("run", "--url", "https://x.example", "--project", PROJECT).returncode == ci.USAGE  # no token
    t = {"TESTPILOT_TOKEN": "tp_secret"}
    for args in (["--url", "ftp://x", "--project", PROJECT], ["--url", "https://x.example", "--project", "nope"],
                 ["--url", "https://x.example", "--project", PROJECT, "--fail-on", "sometimes"], ["--project", PROJECT]):
        assert cli("run", *args, env=t).returncode == ci.USAGE, args


def test_a_token_is_never_sent_over_plain_http_to_another_host():
    r = cli("run", "--url", "http://testpilot.example.com", "--project", PROJECT, env={"TESTPILOT_TOKEN": "tp_secret"})
    assert r.returncode == ci.USAGE and "plain http" in r.stderr and "tp_secret" not in r.stdout + r.stderr


def test_the_token_is_not_accepted_as_an_argument():
    r = cli("run", "--token", "tp_secret", "--url", "https://x.example", "--project", PROJECT)
    assert r.returncode == ci.USAGE and "tp_secret" not in r.stdout + r.stderr  # no abbreviation to --token-env either


def test_an_unreachable_server_is_an_infrastructure_failure_not_a_pass():
    port = free_port()
    r = cli("run", "--url", f"http://127.0.0.1:{port}", "--project", PROJECT, env={"TESTPILOT_TOKEN": "tp_secret"})
    assert r.returncode == ci.INFRASTRUCTURE and "cannot reach TestPilot" in r.stderr and "tp_secret" not in r.stdout + r.stderr


# ---------- end to end ----------

browser_needed = pytest.mark.skipif(shutil.which("agent-browser") is None, reason="agent-browser CLI not installed")
NO_ERRORS = [{"action": "assert_no_console_errors", "description": "No JavaScript errors"}]
CAPS = ["navigate", "interact", "evaluate"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, extra_env: dict | None = None):
        self.dir = Path(tempfile.mkdtemp(prefix="testpilot-ci-"))
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{self.dir / 'ci.db'}", "STORAGE_DIR": str(self.dir / "storage"),
               "INTERNAL_AUTH_SECRET": settings.internal_auth_secret, "ALLOW_PRIVATE_TARGETS": "true", "LLM_BASE_URL": "", "LLM_API_KEY": "",
               "LLM_MODEL": "", **(extra_env or {})}
        cwd = ROOT / "backend"
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=cwd, env=env, check=True, capture_output=True)
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port)],
                                     cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    break
            time.sleep(0.1)
        self.http = httpx.Client(base_url=self.url, timeout=60)

    def as_user(self, user: str = "ci-owner") -> dict:
        return {HEADER: sign(user)}

    def project(self, site: str, tests: list[tuple[str, str]], user: str = "ci-owner") -> str:
        """Create a project and add tests (start path, title) directly in the database. Returns the project id."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.models import Priority, TestCase, TestCategory

        r = self.http.post("/api/projects", json={"name": "ci", "base_url": site + "/", "authorized": True}, headers=self.as_user(user))
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        engine = create_engine(f"sqlite:///{self.dir / 'ci.db'}")
        with Session(engine) as s:
            from sqlalchemy import select

            from app.models import Project

            project_id = s.scalar(select(Project.id).where(Project.public_id == pid))
            for n, (path, title) in enumerate(tests, 1):
                s.add(TestCase(project_id=project_id, key=f"TC-{n:03d}", title=title, category=TestCategory.functional, priority=Priority.medium,
                               start_url=site + path, steps=NO_ERRORS, required_capabilities=CAPS))
            s.commit()
        engine.dispose()
        return pid

    def token(self, scopes: list[str], project: str | None = None, user: str = "ci-owner") -> str:
        r = self.http.post("/api/tokens", json={"name": "ci", "scopes": scopes, "project_id": project}, headers=self.as_user(user))
        assert r.status_code == 201, r.text
        return r.json()["token"]

    def runs(self, project: str, user: str = "ci-owner") -> list[dict]:
        return self.http.get(f"/api/projects/{project}/runs", headers=self.as_user(user)).json()["items"]

    def wait_for_running_run(self, project: str, seconds: float = 90) -> dict:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for r in self.runs(project):
                if r["status"] == "running" and r["total"]:
                    return r
            time.sleep(0.3)
        raise AssertionError("no run started")

    def stop(self):
        self.http.close()
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


@pytest.fixture(scope="module")
def server():
    s = Server()
    yield s
    s.stop()


FULL = ["runs:read", "runs:write", "reports:read"]


def run_cli(server: Server, project: str, token: str, tmp: Path, *extra: str, env: dict | None = None):
    args = ["run", "--url", server.url, "--project", project, "--poll", "1", "--junit", str(tmp / "j.xml"), "--json", str(tmp / "r.json"), *extra]
    return cli(*args, env={"TESTPILOT_TOKEN": token, **(env or {})})


@browser_needed
def test_a_green_run_exits_0_and_writes_valid_reports(server, fixture_site, tmp_path):
    p = server.project(fixture_site, [("/set-state.html", "Writes state"), ("/whoami.html", "Clean state")])
    tok = server.token(FULL, project=p)
    r = run_cli(server, p, tok, tmp_path)
    assert r.returncode == ci.OK, r.stdout + r.stderr
    assert tok not in r.stdout + r.stderr  # the secret never reaches the log
    JENKINS.validate(str(tmp_path / "j.xml"))
    report = json.loads((tmp_path / "r.json").read_text())
    assert report["run"]["verdict"] == "passed" and report["summary"]["passed"] == 2 and report["schema_version"] == "1.0"


@browser_needed
def test_a_confirmed_defect_exits_1_and_the_policy_can_relax_it(server, fixture_site, tmp_path):
    p = server.project(fixture_site, [("/set-state.html", "fine"), ("/always-broken.html", "Broken page")])
    tok = server.token(FULL, project=p)
    r = run_cli(server, p, tok, tmp_path)
    assert r.returncode == ci.FAILED, r.stdout + r.stderr
    assert "defect" in r.stdout and tok not in r.stdout + r.stderr
    report = json.loads((tmp_path / "r.json").read_text())
    assert report["summary"]["defects"]["confirmed"] == 1 and report["suites"][0]["tests"][1]["reproducibility"] == "reproducible"
    xml = (tmp_path / "j.xml").read_text()
    assert 'type="ConfirmedDefect"' in xml
    JENKINS.validate(xml)
    # the same results under a more lenient policy
    assert run_cli(server, p, tok, tmp_path, "--fail-on", "none").returncode == ci.OK
    assert run_cli(server, p, tok, tmp_path, "--fail-category", "accessibility").returncode == ci.OK


@browser_needed
def test_a_flaky_test_is_a_warning_unless_you_ask_for_unstable(server, fixture_site, tmp_path):
    httpx.get(fixture_site + "/__reset")
    p = server.project(fixture_site, [("/flaky-once.html", "Flaky page")])
    tok = server.token(FULL, project=p)
    r = run_cli(server, p, tok, tmp_path, env={"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"), "GITHUB_OUTPUT": str(tmp_path / "out.txt")})
    assert r.returncode == ci.OK, r.stdout + r.stderr
    assert "::warning::WARNING: 1 flaky" in r.stdout
    xml = (tmp_path / "j.xml").read_text()
    assert "<flakyFailure" in xml and "<failure" not in xml  # visible in the report, not an application failure
    JENKINS.validate(xml)
    assert "unstable" not in (tmp_path / "summary.md").read_text() and "| 0 | 0 | 1 |" in (tmp_path / "summary.md").read_text()
    assert "exit-code=0" in (tmp_path / "out.txt").read_text() and "flaky=1" in (tmp_path / "out.txt").read_text()
    # the secret is only ever in the ::add-mask:: line, which the Actions runner replaces with ***
    leaked = [line for line in (r.stdout + r.stderr).splitlines() if tok in line and not line.startswith("::add-mask::")]
    assert leaked == []
    httpx.get(fixture_site + "/__reset")
    r2 = run_cli(server, p, tok, tmp_path, "--fail-on-flaky")
    assert r2.returncode == ci.UNSTABLE, r2.stdout + r2.stderr


@browser_needed
def test_when_testpilot_itself_cannot_run_the_tests_the_build_does_not_pass(fixture_site, tmp_path):
    s = Server({"AGENT_BROWSER_BIN": "/nonexistent/agent-browser"})
    try:
        p = s.project(fixture_site, [("/set-state.html", "never runs")])
        tok = s.token(FULL, project=p)
        r = run_cli(s, p, tok, tmp_path)
        assert r.returncode == ci.INFRASTRUCTURE, r.stdout + r.stderr
        report = json.loads((tmp_path / "r.json").read_text())
        assert report["run"]["verdict"] == "infrastructure_error" and report["summary"]["defects"]["confirmed"] == 0
        assert 'type="IncompleteRun"' in (tmp_path / "j.xml").read_text()  # the JUnit file cannot be read as green either
        assert run_cli(s, p, tok, tmp_path, "--infra", "warn").returncode == ci.OK  # the owner may choose to merely be warned
    finally:
        s.stop()


@browser_needed
def test_exceeding_the_time_budget_cancels_the_run_and_exits_4(server, fixture_site, tmp_path):
    p = server.project(fixture_site, [("/set-state.html", f"slow {i}") for i in range(30)])
    tok = server.token(FULL, project=p)
    r = run_cli(server, p, tok, tmp_path, "--timeout", "6")
    assert r.returncode == ci.TIMEOUT, r.stdout + r.stderr
    assert "cancelling run" in r.stdout
    assert server.runs(p)[0]["status"] == "cancelled"  # no work left running on the server
    assert 'type="IncompleteRun"' in (tmp_path / "j.xml").read_text()


@browser_needed
def test_a_run_cancelled_by_someone_else_exits_5_and_a_busy_project_is_refused(server, fixture_site, tmp_path):
    p = server.project(fixture_site, [("/set-state.html", f"slow {i}") for i in range(30)])
    tok = server.token(FULL, project=p)
    env = {**os.environ, "TESTPILOT_TOKEN": tok}
    args = [sys.executable, str(SCRIPT), "run", "--url", server.url, "--project", p, "--poll", "1", "--junit", str(tmp_path / "j.xml"), "--json", str(tmp_path / "r.json")]
    first = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        run = server.wait_for_running_run(p)
        (tmp_path / "second").mkdir()
        second = run_cli(server, p, tok, tmp_path / "second")
        assert second.returncode == ci.INFRASTRUCTURE and "already in progress" in second.stderr  # not a second run, and not a pass
        assert server.http.post(f"/api/runs/{run['id']}/cancel", headers=server.as_user()).status_code == 200
        out, err = first.communicate(timeout=120)
    finally:
        if first.poll() is None:
            first.kill()
    assert first.returncode == ci.CANCELLED, out + err
    assert json.loads((tmp_path / "r.json").read_text())["run"]["verdict"] == "cancelled"


@browser_needed
def test_cancelling_the_ci_job_cancels_the_run_on_the_server(server, fixture_site, tmp_path):
    p = server.project(fixture_site, [("/set-state.html", f"slow {i}") for i in range(30)])
    tok = server.token(FULL, project=p)
    args = [sys.executable, str(SCRIPT), "run", "--url", server.url, "--project", p, "--poll", "1", "--junit", str(tmp_path / "j.xml"), "--json", str(tmp_path / "r.json")]
    proc = subprocess.Popen(args, env={**os.environ, "TESTPILOT_TOKEN": tok}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        server.wait_for_running_run(p)
        proc.send_signal(signal.SIGTERM)  # what a CI system sends when a job is cancelled
        out, err = proc.communicate(timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == ci.CANCELLED, out + err
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and server.runs(p)[0]["status"] not in ("cancelled", "completed"):
        time.sleep(0.5)
    assert server.runs(p)[0]["status"] == "cancelled"


def test_bad_credentials_are_an_infrastructure_failure_with_a_helpful_message(server, tmp_path):
    p = server.http.post("/api/projects", json={"name": "x", "base_url": "http://127.0.0.1:9/", "authorized": True}, headers=server.as_user("someone-else")).json()["id"]
    wrong = f"tp_{'0' * 12}_{'A' * 43}"
    r = run_cli(server, p, wrong, tmp_path)
    assert r.returncode == ci.INFRASTRUCTURE and "refused the API token" in r.stderr and wrong not in r.stdout + r.stderr
    # a valid token of another user cannot reach the project: same answer as a project that does not exist
    other = server.token(FULL, user="intruder")
    r = run_cli(server, p, other, tmp_path)
    assert r.returncode == ci.INFRASTRUCTURE and "not found" in r.stderr
    # a token without the needed scope is refused, with the reason
    weak = server.token(["runs:read"], user="someone-else")
    r = run_cli(server, p, weak, tmp_path)
    assert r.returncode == ci.INFRASTRUCTURE and "runs:write" in r.stderr
