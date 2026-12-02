"""AI failure analysis: explains a bug from recorded evidence only."""

from datetime import UTC, datetime

from app.ai.llm import chat_json, untrusted
from app.config import settings
from app.models import Bug

SYSTEM = """You are a senior QA engineer analysing a failed automated browser test.
Use ONLY the evidence provided. Never invent stack traces, log lines, status codes or results.
Separate what the evidence proves from what you suspect.

Return:
{"summary": "<one or two sentences a developer can act on>",
 "failure_type": "application_defect"|"test_or_automation_issue"|"environment_or_network"|"unclear",
 "confirmed_facts": ["<facts directly visible in the evidence>"],
 "hypotheses": ["<possible root causes, each clearly a guess>"],
 "suggested_fixes": ["<concrete fixes for the most likely cause>"],
 "confidence": "low"|"medium"|"high",
 "evidence_used": ["<which evidence items you relied on>"]}"""


async def analyze_bug(bug: Bug, expected_result: str = "") -> dict:
    evidence = {
        "title": bug.title,
        "category": bug.category,
        "severity": bug.severity,
        "affected_url": bug.affected_url,
        "failed_step": bug.failed_step,
        "observed": bug.description,
        "expected_result": expected_result,
        "reproduction_steps": bug.reproduction_steps,
        "console_logs": bug.console_logs[:15],
        "failed_network_requests": bug.network_logs[:15],
        "screenshot_captured": bool(bug.screenshot_path),
    }
    result = await chat_json(SYSTEM, "Analyse this failure. Evidence:\n" + untrusted(evidence))
    keep = ("summary", "failure_type", "confirmed_facts", "hypotheses", "suggested_fixes", "confidence", "evidence_used")
    analysis = {k: result.get(k) for k in keep}
    analysis["model"] = settings.llm_model
    analysis["generated_at"] = datetime.now(UTC).isoformat()
    return analysis


REVIEW_SYSTEM = """You are a senior QA engineer. An automated browser test found a control or form whose effect it cannot judge:
it changed nothing observable (or an expectation was not met). The site owner has not said what it should do.
Use ONLY the evidence given. Propose, in plain words, the most plausible intended behavior and one question for the owner.
Return {"summary": "<proposed behavior in one or two sentences, starting with a verb>",
        "question": "<one short question for the owner>",
        "failure_type": "needs_owner_input", "confidence": "low"|"medium"|"high"}"""


async def propose_behavior(bug: Bug) -> dict:
    evidence = {
        "title": bug.title,
        "affected_url": bug.affected_url,
        "observed": bug.description,
        "steps": bug.reproduction_steps,
        "deterministic_guess": bug.proposal,
    }
    result = await chat_json(REVIEW_SYSTEM, "Evidence:\n" + untrusted(evidence))
    return {
        "summary": result.get("summary"),
        "question": result.get("question"),
        "failure_type": "needs_owner_input",
        "confidence": result.get("confidence"),
        "model": settings.llm_model,
        "generated_at": datetime.now(UTC).isoformat(),
    }
