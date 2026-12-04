"""Deterministic test generation from the page inventory. Works without any LLM."""

from urllib.parse import urlsplit

from app.config import settings
from app.explorer.crawler import DESTRUCTIVE_WORDS, should_follow
from app.login_session import AUTH_PRECONDITION
from app.models import DiscoveredPage, Priority, TestCategory
from app.schemas import PlannedTest, TestStep
from app.security.url_guard import normalize_url

# Each link target is tested once across the whole site, and every page gets layout and accessibility checks.
MAX_LINK_TESTS_PER_PAGE = 100
MAX_BUTTON_TESTS_PER_PAGE = 30
# Behind a login, a test that presses things acts on a real account: generated switched off (see AUTH_ALLOW_ACTIONS).
ACTS_ON_ACCOUNT = "Acts on your logged-in account: enable only for a test account."
VIEWPORTS = {"mobile": (375, 812), "tablet": (768, 1024)}


def sample_value(field: dict) -> str | None:
    """A valid-looking value for a form field, or None if we should not fill it."""
    t, name = field.get("type", "text"), (field.get("name") or field.get("label") or "").lower()
    if t in ("checkbox", "radio", "file", "select", "range", "color", "hidden"):
        return None
    values = {
        "email": "testpilot.qa@example.com",
        "tel": "5551234567",
        "url": "https://example.com",
        "date": "2025-01-15",
        "number": field.get("min") or "5",
        "password": "TestPilot#2026",
        "search": "test",
        "textarea": "Automated test message from TestPilot.",
    }
    if t in values:
        value = values[t]
    elif "email" in name:
        value = values["email"]
    elif "phone" in name or "tel" in name:
        value = values["tel"]
    elif "name" in name:
        value = "Test User"
    else:
        value = "TestPilot sample"
    if field.get("maxlength"):
        value = value[: field["maxlength"]]
    if field.get("minlength") and len(value) < field["minlength"]:
        value = value + "x" * (field["minlength"] - len(value))
    return value


def _health(page: DiscoveredPage) -> PlannedTest:
    return PlannedTest(
        title=f"Page loads cleanly: {page.title or page.url}",
        description="Loads the page and checks the HTTP status, JavaScript console errors and failed requests.",
        category=TestCategory.functional,
        priority=Priority.high if page.depth == 0 else Priority.medium,
        start_url=page.url,
        steps=[
            TestStep(action="assert_http_ok", description="Document responds with 2xx/3xx"),
            TestStep(action="assert_no_console_errors", description="No JavaScript errors"),
            TestStep(action="assert_no_failed_requests", description="No failed same-site requests"),
            TestStep(action="assert_no_bad_text", description="No 'undefined', 'NaN' or template text on the page"),
        ],
        expected_result="Page returns a successful status with no console errors, failed requests or broken text.",
    )


def _link_tests(page: DiscoveredPage, base_url: str, tested: set[str]) -> list[PlannedTest]:
    out = []
    for link in page.links:
        if len(out) >= MAX_LINK_TESTS_PER_PAGE:
            break
        href = link["href"]
        target = normalize_url(href)
        if not link.get("visible") or target in tested or target == normalize_url(page.url):
            continue
        if not should_follow(href, base_url):
            continue
        tested.add(target)
        path = urlsplit(target).path or "/"
        out.append(
            PlannedTest(
                title=f"Link '{link['text'] or path}' navigates to {path}",
                description=f"Clicks the link on {page.url} and verifies the destination loads.",
                category=TestCategory.navigation,
                priority=Priority.high if link.get("in_nav") else Priority.medium,
                start_url=page.url,
                steps=[
                    TestStep(action="click", selector=link["selector"], description=f"Click '{link['text']}'"),
                    TestStep(action="assert_url", match="path_equals", value=path, description=f"URL path is {path}"),
                    TestStep(action="assert_http_ok", description="Destination responds successfully"),
                ],
                expected_result=f"Browser lands on {path} and it loads successfully.",
            )
        )
    return out


def _form_tests(page: DiscoveredPage) -> list[PlannedTest]:
    out = []
    for i, form in enumerate(page.forms, 1):
        submit = form.get("submit")
        fields = [f for f in form.get("fields", []) if f.get("visible")]
        if not submit or not fields:
            continue
        label = f"form #{i} on {page.title or page.url}"
        required = [f for f in fields if f.get("required")]
        if required:
            first = required[0]
            stay = [TestStep(action="assert_url", match="path_equals", value=urlsplit(page.url).path or "/",
                             description="Stays on the form page")]
            if form.get("method") == "get" and first.get("name"):
                stay.append(TestStep(action="assert_url", match="not_contains", value=f"{first['name']}=",
                                     description="Form was not submitted"))
            out.append(
                PlannedTest(
                    title=f"Empty submission is blocked: {label}",
                    description="Submits the form with every field empty; required fields must be flagged invalid.",
                    category=TestCategory.form,
                    priority=Priority.high,
                    start_url=page.url,
                    steps=[
                        TestStep(action="observe", description="Remember the page before submitting"),
                        TestStep(action="click", selector=submit["selector"], description="Submit empty form"),
                        *stay,
                        TestStep(action="assert_field_invalid", selector=first["selector"],
                                 description=f"'{first['label'] or first['name']}' is flagged invalid"),
                        TestStep(action="assert_no_success_feedback",
                                 description="No 'thank you / sent / success' message for an empty form"),
                    ],
                    expected_result="The form is not submitted, no success message appears, and the first required field reports an error.",
                )
            )
        for f in fields:
            if f.get("type") == "email":
                fill = [
                    TestStep(action="fill", selector=o["selector"], value=sample_value(o) or "", description=f"Fill {o['name']}")
                    for o in required if o is not f and sample_value(o) is not None
                ]
                out.append(
                    PlannedTest(
                        title=f"Invalid email is rejected: {f['label'] or f['name']} ({label})",
                        description="Enters a malformed email address and submits.",
                        category=TestCategory.input_validation,
                        priority=Priority.high,
                        start_url=page.url,
                        steps=[
                            *fill,
                            TestStep(action="fill", selector=f["selector"], value="not-an-email", description="Enter malformed email"),
                            TestStep(action="observe", description="Remember the page before submitting"),
                            TestStep(action="click", selector=submit["selector"], description="Submit"),
                            TestStep(action="assert_field_invalid", selector=f["selector"], value="not-an-email",
                                     description="Email flagged invalid and form not submitted"),
                            TestStep(action="assert_no_success_feedback",
                                     description="No success message for a malformed email"),
                        ],
                        expected_result="The malformed email is flagged and the form is not accepted.",
                    )
                )
            if f.get("maxlength") and f.get("type") in ("text", "textarea", "search", "email", "tel", "url"):
                out.append(
                    PlannedTest(
                        title=f"Max length {f['maxlength']} enforced: {f['label'] or f['name']}",
                        description="Types more characters than the field's maxlength allows.",
                        category=TestCategory.input_validation,
                        priority=Priority.low,
                        start_url=page.url,
                        steps=[
                            TestStep(action="fill", selector=f["selector"], value="a" * (f["maxlength"] + 10),
                                     description=f"Enter {f['maxlength'] + 10} characters"),
                            TestStep(action="assert_max_length", selector=f["selector"], value=str(f["maxlength"]),
                                     description=f"Value is at most {f['maxlength']} characters"),
                        ],
                        expected_result=f"The field keeps at most {f['maxlength']} characters.",
                    )
                )
        fillable = [(f, sample_value(f)) for f in fields if sample_value(f) is not None]
        if fillable:
            out.append(
                PlannedTest(
                    title=f"Valid submission succeeds: {label}",
                    description="Fills every field with valid data and submits. Sends real data to the site.",
                    category=TestCategory.form,
                    priority=Priority.medium,
                    preconditions=["Submits real data: enable only if the form is safe to submit (e.g. staging)."],
                    start_url=page.url,
                    steps=[
                        *[TestStep(action="fill", selector=f["selector"], value=v, description=f"Fill {f['name'] or f['label']}")
                          for f, v in fillable],
                        TestStep(action="observe", description="Remember the page before submitting"),
                        TestStep(action="click", selector=submit["selector"], description="Submit"),
                        TestStep(action="assert_http_ok", description="Result page responds successfully"),
                        TestStep(action="assert_no_console_errors", description="No JavaScript errors"),
                        TestStep(action="assert_no_failed_requests", description="No failed requests"),
                        TestStep(action="assert_no_bad_text", description="No broken text after submitting"),
                        TestStep(action="assert_effect", description="The visitor gets some feedback or lands somewhere new"),
                    ],
                    expected_result="The form submits without errors and the visitor sees a result.",
                )
            )
    return out


def _button_tests(page: DiscoveredPage) -> list[PlannedTest]:
    out = []
    for b in page.buttons:
        if b.get("in_form") or not b.get("visible") or not b.get("text"):
            continue
        if any(w in b["text"].lower() for w in DESTRUCTIVE_WORDS):
            continue
        out.append(
            PlannedTest(
                title=f"Button '{b['text']}' is usable",
                description="Checks the button is visible and enabled, clicks it and checks for errors.",
                category=TestCategory.button,
                priority=Priority.medium,
                start_url=page.url,
                steps=[
                    TestStep(action="assert_element", selector=b["selector"], state="visible", description="Button visible"),
                    TestStep(action="assert_element", selector=b["selector"], state="enabled", description="Button enabled"),
                    TestStep(action="observe", description="Remember the page before clicking"),
                    TestStep(action="click", selector=b["selector"], description=f"Click '{b['text']}'"),
                    TestStep(action="assert_no_console_errors", description="Click raises no JavaScript errors"),
                    TestStep(action="assert_no_failed_requests", description="Click causes no failed requests"),
                    TestStep(action="assert_no_bad_text", description="Click leaves no broken text"),
                    TestStep(action="assert_effect", description=f"Clicking '{b['text']}' visibly does something"),
                ],
                expected_result="The button responds without errors and something visible changes.",
            )
        )
    return out[:MAX_BUTTON_TESTS_PER_PAGE]


def _responsive_tests(page: DiscoveredPage) -> list[PlannedTest]:
    return [
        PlannedTest(
            title=f"No horizontal overflow on {name}: {page.title or page.url}",
            description=f"Renders the page at {w}x{h} and checks nothing overflows horizontally.",
            category=TestCategory.responsive,
            priority=Priority.medium,
            start_url=page.url,
            steps=[
                TestStep(action="set_viewport", width=w, height=h, description=f"{name} viewport {w}x{h}"),
                TestStep(action="navigate", url=page.url, description="Reload at this size"),
                TestStep(action="assert_no_horizontal_overflow", description="Content fits the viewport width"),
            ],
            expected_result=f"The page fits a {w}px wide screen without horizontal scrolling.",
        )
        for name, (w, h) in VIEWPORTS.items()
    ]


def _a11y_test(page: DiscoveredPage) -> PlannedTest:
    return PlannedTest(
        title=f"No serious accessibility violations: {page.title or page.url}",
        description="Runs an axe-core audit and fails on serious or critical WCAG violations.",
        category=TestCategory.accessibility,
        priority=Priority.medium,
        start_url=page.url,
        steps=[TestStep(action="assert_no_a11y_violations", description="axe-core: no serious/critical violations")],
        expected_result="No serious or critical accessibility violations.",
    )


def _mark_signed_in(page: DiscoveredPage, tests: list[PlannedTest]) -> None:
    navigation = {b["selector"] for b in page.buttons if b.get("in_nav")}
    for t in tests:
        marks = [AUTH_PRECONDITION]
        presses = t.category in (TestCategory.form, TestCategory.input_validation) or (
            t.category == TestCategory.button and not any(s.selector in navigation for s in t.steps)
        )
        if presses and not settings.auth_allow_actions:
            marks.append(ACTS_ON_ACCOUNT)
        t.preconditions = [*marks, *t.preconditions]


def generate(pages: list[DiscoveredPage], base_url: str) -> list[tuple[PlannedTest, int]]:
    """Returns (test, page_id) pairs."""
    tested_links: set[str] = set()
    out: list[tuple[PlannedTest, int]] = []
    for page in pages:
        if page.http_status and page.http_status >= 400:
            tests = [_health(page)]
        else:
            tests = [_health(page), *_link_tests(page, base_url, tested_links), *_form_tests(page), *_button_tests(page),
                     *_responsive_tests(page), _a11y_test(page)]
        if (page.counts or {}).get("authenticated"):
            _mark_signed_in(page, tests)
        out += [(t, page.id) for t in tests]
    return out
