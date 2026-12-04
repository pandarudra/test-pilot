"""The Excel workbook testers work in: dashboard with charts, section breakdown, test case library, execution log,
defect register, printable test script, lists and a guide.

Everything that comes from a website is written with write_string, never as a formula or link. Formulas are ours, and
carry their computed value so viewers that do not recalculate still show the numbers.
"""

import io
from urllib.parse import urlsplit

import xlsxwriter

from app.login_session import AUTH_PRECONDITION
from app.metrics import section_of, summarize

STATUS = {
    "passed": "Pass", "failed": "Fail", "error": "Blocked", "skipped": "Skipped", "flaky": "Flaky",
    "needs_review": "Needs Review", "not_run": "Not Run",
}
STATUS_ORDER = ["Pass", "Fail", "Blocked", "Skipped", "Flaky", "Needs Review", "Not Run", "In Progress"]
STATUS_COLOR = {"Pass": "#2A78D6", "Fail": "#D03B3B", "Blocked": "#C98500", "Skipped": "#9AA0A6", "Flaky": "#E07B39",
                "Needs Review": "#7B61C4", "Not Run": "#C9CDD2"}
TEST_TYPE = {
    "navigation": "End-to-end", "button": "Positive", "form": "Positive", "input_validation": "Negative",
    "negative": "Negative", "responsive": "Responsive", "accessibility": "Accessibility", "functional": "Positive",
}
BUG_STATUS = {"open": "Open", "resolved": "Resolved", "ignored": "Rejected", "needs_review": "Needs Review"}
LEVELS = ["Critical", "High", "Medium", "Low"]
DEFECT_STATUS = ["Open", "Triaged", "In Progress", "Ready for Retest", "Resolved", "Closed", "Rejected", "Duplicate", "Needs Review"]
TEST_TYPES = ["Positive", "Negative", "CRUD", "Workflow", "End-to-end", "Security", "Visual", "Responsive", "Accessibility", "Regression", "Exploratory"]
CELL_MAX = 32_000
FIRST = 6  # first data row (1-based) on the table sheets


class _Book:
    def __init__(self, out: io.BytesIO):
        self.wb = xlsxwriter.Workbook(out, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
        f = self.wb.add_format
        self.title = f({"bold": True, "font_size": 18, "font_color": "#14324A"})
        self.lead = f({"italic": True, "font_color": "#5F6B76"})
        self.head = f({"bold": True, "font_color": "white", "bg_color": "#14324A", "border": 1, "border_color": "#D5DBE0", "valign": "vcenter", "text_wrap": True})
        self.cell = f({"text_wrap": True, "valign": "top", "border": 1, "border_color": "#D5DBE0"})
        self.entry = f({"text_wrap": True, "valign": "top", "border": 1, "border_color": "#D5DBE0", "bg_color": "#FFF6CC"})
        self.pct = f({"num_format": "0%", "valign": "top", "border": 1, "border_color": "#D5DBE0"})
        self.kpi_label = f({"bold": True, "align": "center", "font_color": "#5F6B76", "bg_color": "#EEF3F7", "border": 1, "border_color": "#D5DBE0"})
        self.kpi = f({"bold": True, "font_size": 22, "align": "center", "valign": "vcenter", "bg_color": "#EEF3F7", "border": 1, "border_color": "#D5DBE0"})
        self.kpi_pct = f({"bold": True, "font_size": 22, "align": "center", "valign": "vcenter", "num_format": "0%", "bg_color": "#EEF3F7", "border": 1, "border_color": "#D5DBE0"})

    def sheet(self, name: str, title: str, lead: str):
        ws = self.wb.add_worksheet(name)
        ws.write_string("A2", title, self.title)
        ws.write_string("A3", lead, self.lead)
        return ws

    def table(self, ws, columns: list[tuple[str, int]], rows: int) -> None:
        for i, (name, width) in enumerate(columns):
            ws.set_column(i, i, width)
            ws.write_string(FIRST - 2, i, name, self.head)
        ws.freeze_panes(FIRST - 1, 1)
        ws.autofilter(FIRST - 2, 0, FIRST - 2 + max(rows, 1), len(columns) - 1)

    def row(self, ws, r: int, values: list, formats: dict[int, object] | None = None) -> None:
        """`r` is 1-based. Strings are always written as text."""
        for c, v in enumerate(values):
            fmt = (formats or {}).get(c, self.cell)
            if v is None or v == "":
                ws.write_blank(r - 1, c, None, fmt)
            elif isinstance(v, int | float):
                ws.write_number(r - 1, c, v, fmt)
            else:
                ws.write_string(r - 1, c, str(v)[:CELL_MAX], fmt)


def _date(dt) -> str:
    return dt.strftime("%Y-%m-%d") if dt else ""


def _case_row(case) -> list:
    steps = [s for s in case.steps if not s.get("action", "").startswith("assert_") and s.get("action") != "observe"]
    checks = [s for s in case.steps if s.get("action", "").startswith("assert_")]
    manual = [f"Open {case.start_url}", *(s.get("description") or s.get("action") for s in steps),
              *("Check: " + (s.get("description") or s.get("action")) for s in checks)]
    data = [f"{s.get('selector')} = {s.get('value')}" for s in case.steps if s.get("action") == "fill"]
    signed_in = AUTH_PRECONDITION in (case.preconditions or [])
    return [
        case.key, section_of(case.start_url), urlsplit(case.start_url).path or "/", case.title, case.description,
        "\n".join(case.preconditions or []), "\n".join(data), "\n".join(f"{i}. {s}" for i, s in enumerate(manual, 1)),
        case.expected_result, str(case.priority).title(), TEST_TYPE.get(str(case.category), "Positive"),
        "Signed-in user" if signed_in else "Anonymous visitor", "", "Yes" if case.enabled else "No", "Yes", "", "",
        f"Source: {case.source}; category: {case.category}",
    ]


CASE_COLUMNS = [("Case ID", 11), ("Module", 16), ("Feature / Page", 24), ("Scenario", 40), ("Objective", 34), ("Preconditions", 28),
                ("Test Data", 28), ("Manual Steps", 55), ("Expected Result", 45), ("Priority", 10), ("Test Type", 15),
                ("User Role", 17), ("Environment", 14), ("Active", 9), ("Automation Candidate", 14), ("Owner", 14),
                ("Last Reviewed", 14), ("Notes", 30)]
LOG_COLUMNS = [("Run ID", 11), ("Execution ID", 13), ("Case ID", 10), ("Test Date", 12), ("Tester", 18), ("Build / Version", 14),
               ("Environment", 24), ("Browser / Device", 17), ("Status", 13), ("Duration (min)", 13), ("Actual Result", 45),
               ("Evidence Link", 36), ("Defect ID", 12), ("Severity", 11), ("Retest Status", 14), ("Notes", 28),
               ("Expected Result", 45), ("Module", 16), ("Scenario", 40), ("Completion Check", 22)]
DEFECT_COLUMNS = [("Defect ID", 11), ("Execution ID", 13), ("Summary", 48), ("Module", 16), ("Severity", 11), ("Priority", 11),
                  ("Status", 15), ("Raised By", 13), ("Owner", 14), ("Raised Date", 13), ("Target Fix", 13),
                  ("Retest Result", 14), ("Evidence Link", 36), ("Environment / Build", 30), ("Notes", 45)]


def build(project, cases: list, run, executions: list, bugs: list) -> bytes:
    """`run` and `executions` may be empty: the workbook is then a ready-to-fill manual testing sheet."""
    out = io.BytesIO()
    book = _Book(out)
    wb = book.wb
    host = urlsplit(project.base_url).netloc
    by_case = {c.id: c for c in cases}
    bug_by_id = {b.id: b for b in bugs}

    # Created in reading order; filled in whatever order the cached values need.
    dash = book.sheet("Dashboard", f"Functional testing dashboard: {project.name}"[:200],
                      f"{project.base_url}. " + (f"Results of run {run.id}." if run else "No run yet: record results in Execution Log."))
    sect = book.sheet("Sections", "Section by section", "A section is the first part of the page address. Counts follow the Execution Log.")
    lib = book.sheet("Test Cases", "Functional test case library", "Generated by TestPilot. Add your own rows below; keep steps observable.")
    logs = book.sheet("Execution Log", "Execution log", "One row per case. Yellow columns are for the tester.")
    defects = book.sheet("Defects", "Defect register", "One row per finding. Check the classification in Notes before treating it as confirmed.")
    script = book.sheet("Test Script", "Printable test script", "Choose a Case ID; the sheet fills itself from the library.")
    lists = wb.add_worksheet("Lists & Setup")
    guide = book.sheet("Guide", "How to use this workbook", "For manual testers.")

    # ---------- lists ----------
    modules = sorted({section_of(c.start_url) for c in cases} | {section_of(b.affected_url) for b in bugs})
    columns = {"Modules": modules, "Execution Status": STATUS_ORDER, "Level": LEVELS, "Test Type": TEST_TYPES,
               "Defect Status": DEFECT_STATUS, "Browser / Device": ["Chrome desktop", "Chrome mobile", "Edge desktop", "Firefox desktop", "Safari desktop", "Safari mobile"]}
    lists.set_column(0, len(columns) - 1, 22)
    refs = {}
    for c, (name, values) in enumerate(columns.items()):
        lists.write_string(0, c, name, book.head)
        for r, v in enumerate(values, 1):
            lists.write_string(r, c, v, book.cell)
        col = "ABCDEF"[c]
        refs[name] = f"='Lists & Setup'!${col}$2:${col}${max(len(values), 1) + 1}"

    # ---------- test cases ----------
    last_case = max(FIRST + len(cases) + 200, 505)
    book.table(lib, CASE_COLUMNS, len(cases))
    case_row_of = {}
    for r, case in enumerate(cases, FIRST):
        case_row_of[case.id] = r
        book.row(lib, r, _case_row(case))
    for col, choices in (("J", LEVELS), ("N", ["Yes", "No"]), ("O", ["Yes", "No", "Maybe"])):
        lib.data_validation(f"{col}{FIRST}:{col}{last_case}", {"validate": "list", "source": choices})
    lib.data_validation(f"K{FIRST}:K{last_case}", {"validate": "list", "source": refs["Test Type"]})

    # ---------- execution log ----------
    entries = []  # (execution or None, case or None)
    ran = set()
    for ex in executions:
        entries.append((ex, by_case.get(ex.test_case_id)))
        ran.add(ex.test_case_id)
    entries += [(None, c) for c in cases if c.enabled and c.id not in ran]
    last_log = max(FIRST + len(entries) + 500, 1005)
    book.table(logs, LOG_COLUMNS, len(entries))
    exec_of_bug: dict[int, int] = {}
    log_rows: list[tuple[str, str]] = []  # (module, status), for the cached values on Sections
    attention = 0
    for r, (ex, case) in enumerate(entries, FIRST):
        status = STATUS.get(str(ex.status), "Not Run") if ex else "Not Run"
        bug = bug_by_id.get(ex.bug_id) if ex and ex.bug_id else None
        if bug:
            exec_of_bug[bug.id] = ex.id
        responsive = bool(case) and str(case.category) == "responsive"
        values = [
            f"RUN-{run.id}" if run else "", f"EX-{ex.id}" if ex else "", ex.test_key if ex else case.key,
            _date(ex.created_at) if ex else "", "TestPilot (automated)" if ex else "", "", host,
            "Chrome mobile" if responsive else "Chrome desktop", status,
            round(ex.duration_ms / 60000, 2) if ex else "",
            (ex.error_message or "All checks passed.") if ex else "",
            f"/evidence/{ex.screenshot_path}" if ex and ex.screenshot_path else "",
            f"BUG-{bug.id}" if bug else "", str(bug.severity).title() if bug else "",
            "Pending" if bug and str(bug.status) == "open" else "", f"Reproducibility: {ex.reproducibility}" if ex and ex.reproducibility else "",
        ]
        yellow = {i: book.entry for i in (3, 4, 5, 8, 10, 11, 12, 13, 14, 15)}
        book.row(logs, r, values, yellow)
        module = section_of(case.start_url) if case else section_of(ex.final_url)
        log_rows.append((module, status))
        expected = case.expected_result if case else ""
        title = case.title if case else ex.test_title
        if case:  # looked up live from the library, as in the manual workbook
            for col, index, cached in (("Q", 9, expected), ("R", 2, module), ("S", 4, title)):
                logs.write_formula(f"{col}{r}", f'=IF($C{r}="","",IFERROR(VLOOKUP($C{r},\'Test Cases\'!$A${FIRST}:$R${last_case},{index},FALSE),"Unknown Case ID"))', book.cell, cached)
        else:  # the case was regenerated since this run: keep what actually ran instead of looking up another case
            logs.write_string(f"Q{r}", expected, book.cell)
            logs.write_string(f"R{r}", module, book.cell)
            logs.write_string(f"S{r}", title[:CELL_MAX], book.cell)
        check = "Not run" if status == "Not Run" else "Add Defect ID" if status == "Fail" and not bug else "Complete"
        attention += check == "Add Defect ID"
        logs.write_formula(
            f"T{r}",
            f'=IF($C{r}="","",IF($I{r}="Not Run","Not run",IF(OR($D{r}="",$E{r}="",$I{r}=""),"Missing required fields",'
            f'IF(AND($I{r}="Fail",$M{r}=""),"Add Defect ID",IF(AND($I{r}="Pass",$K{r}=""),"Add actual result","Complete")))))',
            book.cell, check,
        )
    logs.data_validation(f"I{FIRST}:I{last_log}", {"validate": "list", "source": refs["Execution Status"]})
    logs.data_validation(f"N{FIRST}:N{last_log}", {"validate": "list", "source": LEVELS})
    logs.data_validation(f"O{FIRST}:O{last_log}", {"validate": "list", "source": ["Not Required", "Pending", "Pass", "Fail"]})
    for status, color in STATUS_COLOR.items():
        logs.conditional_format(f"I{FIRST}:I{last_log}", {"type": "cell", "criteria": "==", "value": f'"{status}"',
                                                         "format": wb.add_format({"font_color": color, "bold": True})})

    # ---------- defects ----------
    last_defect = max(FIRST + len(bugs) + 200, 505)
    book.table(defects, DEFECT_COLUMNS, len(bugs))
    for r, b in enumerate(bugs, FIRST):
        level = str(b.severity).title()
        confidence = f", confidence {round(b.confidence * 100)}%" if b.confidence is not None else ""
        book.row(defects, r, [
            f"BUG-{b.id}", f"EX-{exec_of_bug[b.id]}" if b.id in exec_of_bug else "", b.title, section_of(b.affected_url), level, level,
            BUG_STATUS.get(str(b.status), str(b.status)), "TestPilot", "", _date(b.first_seen), "", "Not Retested",
            f"/evidence/{b.screenshot_path}" if b.screenshot_path else "", b.affected_url,
            f"Classification: {b.classification}{confidence}; seen {b.occurrences} time(s)\n{b.description}",
        ])
    defects.data_validation(f"E{FIRST}:F{last_defect}", {"validate": "list", "source": LEVELS})
    defects.data_validation(f"G{FIRST}:G{last_defect}", {"validate": "list", "source": refs["Defect Status"]})
    defects.data_validation(f"L{FIRST}:L{last_defect}", {"validate": "list", "source": ["Not Retested", "Pass", "Fail"]})

    # ---------- sections ----------
    status_cols = STATUS_ORDER[:7]
    headers = ["Section", "Test cases", *status_cols, "Pass rate", "Open defects"]
    sect.set_column(0, 0, 24)
    sect.set_column(1, len(headers) - 1, 13)
    for i, h in enumerate(headers):
        sect.write_string(FIRST - 2, i, h, book.head)
    log_range = lambda col: f"'Execution Log'!${col}${FIRST}:${col}${last_log}"
    open_by_module = {m: sum(1 for b in bugs if str(b.status) == "open" and section_of(b.affected_url) == m) for m in modules}
    for r, module in enumerate(modules, FIRST):
        sect.write_string(f"A{r}", module, book.cell)
        sect.write_formula(f"B{r}", f"=COUNTIF('Test Cases'!$B${FIRST}:$B${last_case},$A{r})", book.cell,
                           sum(1 for c in cases if section_of(c.start_url) == module))
        counts = {s: sum(1 for m, st in log_rows if m == module and st == s) for s in status_cols}
        for i, s in enumerate(status_cols):
            col = chr(ord("C") + i)
            sect.write_formula(f"{col}{r}", f'=COUNTIFS({log_range("R")},$A{r},{log_range("I")},"{s}")', book.cell, counts[s])
        judged = counts["Pass"] + counts["Fail"]
        sect.write_formula(f"J{r}", f'=IF(C{r}+D{r}=0,"n.a.",C{r}/(C{r}+D{r}))', book.pct, counts["Pass"] / judged if judged else "n.a.")
        sect.write_formula(f"K{r}", f'=COUNTIFS(Defects!$D${FIRST}:$D${last_defect},$A{r},Defects!$G${FIRST}:$G${last_defect},"Open")',
                           book.cell, open_by_module[module])
    end = FIRST + max(len(modules), 1) - 1

    def by_section(title: str, position: str, sheet) -> None:
        chart = wb.add_chart({"type": "bar", "subtype": "stacked"})
        for i, s in enumerate(status_cols):
            col = chr(ord("C") + i)
            chart.add_series({"name": s, "categories": f"=Sections!$A${FIRST}:$A${end}", "values": f"=Sections!${col}${FIRST}:${col}${end}",
                              "fill": {"color": STATUS_COLOR[s]}, "gap": 60})
        chart.set_title({"name": title, "name_font": {"size": 12}})
        chart.set_y_axis({"reverse": True})
        chart.set_legend({"position": "bottom"})
        chart.set_size({"width": 920, "height": max(320, 26 * len(modules) + 140)})
        sheet.insert_chart(position, chart)

    by_section("Results by section", f"A{end + 3}", sect)

    # ---------- dashboard ----------
    dash.set_column(0, 11, 14)
    total = {s: sum(1 for _, st in log_rows if st == s) for s in status_cols}
    active = sum(1 for c in cases if c.enabled)
    open_defects = sum(1 for b in bugs if str(b.status) == "open")
    count = lambda s: (f'=COUNTIF({log_range("I")},"{s}")', total[s])
    kpis = [
        ("Active cases", f"=COUNTIF('Test Cases'!$N${FIRST}:$N${last_case},\"Yes\")", active),
        ("Executions", f'=COUNTIF({log_range("C")},"?*")-COUNTIF({log_range("I")},"Not Run")', len(executions)),
        ("Passed", *count("Pass")), ("Failed", *count("Fail")), ("Blocked", *count("Blocked")), ("Not run", *count("Not Run")),
    ]
    for i, (label, formula, value) in enumerate(kpis):
        left, right = chr(ord("A") + 2 * i), chr(ord("B") + 2 * i)
        dash.merge_range(f"{left}6:{right}6", label, book.kpi_label)
        dash.merge_range(f"{left}7:{right}8", "", book.kpi)
        dash.write_formula(f"{left}7", formula, book.kpi, value)
    judged = total["Pass"] + total["Fail"]
    second = [
        ("Pass rate", '=IF((E7+G7)=0,"n.a.",E7/(E7+G7))', total["Pass"] / judged if judged else "n.a.", book.kpi_pct),
        ("Open defects", f'=COUNTIF(Defects!$G${FIRST}:$G${last_defect},"Open")', open_defects, book.kpi),
        ("Flaky", *count("Flaky"), book.kpi), ("Needs review", *count("Needs Review"), book.kpi),
        ("Skipped", *count("Skipped"), book.kpi), ("Rows to attend", f'=COUNTIF({log_range("T")},"Add*")+COUNTIF({log_range("T")},"Missing*")', attention, book.kpi),
    ]
    for i, (label, formula, value, fmt) in enumerate(second):
        left, right = chr(ord("A") + 2 * i), chr(ord("B") + 2 * i)
        dash.merge_range(f"{left}10:{right}10", label, book.kpi_label)
        dash.merge_range(f"{left}11:{right}12", "", fmt)
        dash.write_formula(f"{left}11", formula, fmt, value)

    # Chart source tables, to the right of the figures.
    dash.set_column("N:N", 16)
    dash.write_row("N5", ["Status", "Count"], book.head)
    for r, s in enumerate(status_cols, 6):
        dash.write_string(f"N{r}", s, book.cell)
        dash.write_formula(f"O{r}", f'=COUNTIF({log_range("I")},N{r})', book.cell, total[s])
    dash.write_row("N15", ["Severity (open)", "Count"], book.head)
    for r, level in enumerate(LEVELS, 16):
        dash.write_string(f"N{r}", level, book.cell)
        dash.write_formula(f"O{r}", f'=COUNTIFS(Defects!$E${FIRST}:$E${last_defect},N{r},Defects!$G${FIRST}:$G${last_defect},"Open")', book.cell,
                           sum(1 for b in bugs if str(b.status) == "open" and str(b.severity).title() == level))
    types = summarize(cases, {ex.test_case_id: str(ex.status) for ex in executions}, bugs)["categories"]
    dash.write_row("N22", ["Test category", "Cases", "Passed", "Failed"], book.head)
    for r, row in enumerate(types, 23):
        dash.write_row(f"N{r}", [row["name"].replace("_", " "), row["cases"], row["passed"], row["failed"]], book.cell)

    pie = wb.add_chart({"type": "doughnut"})
    pie.add_series({"name": "Results", "categories": "=Dashboard!$N$6:$N$12", "values": "=Dashboard!$O$6:$O$12",
                    "points": [{"fill": {"color": STATUS_COLOR[s]}} for s in status_cols], "data_labels": {"value": True}})
    pie.set_title({"name": "Execution status", "name_font": {"size": 12}})
    pie.set_size({"width": 460, "height": 320})
    dash.insert_chart("A14", pie)
    sev = wb.add_chart({"type": "column"})
    sev.add_series({"name": "Open defects", "categories": "=Dashboard!$N$16:$N$19", "values": "=Dashboard!$O$16:$O$19",
                    "points": [{"fill": {"color": c}} for c in ("#8E1B1B", "#D03B3B", "#C98500", "#9AA0A6")], "data_labels": {"value": True}})
    sev.set_title({"name": "Open defects by severity", "name_font": {"size": 12}})
    sev.set_legend({"none": True})
    sev.set_size({"width": 460, "height": 320})
    dash.insert_chart("G14", sev)
    if types:
        cat = wb.add_chart({"type": "column"})
        for col, name, color in (("O", "Cases", "#7A8B99"), ("P", "Passed", STATUS_COLOR["Pass"]), ("Q", "Failed", STATUS_COLOR["Fail"])):
            cat.add_series({"name": name, "categories": f"=Dashboard!$N$23:$N${22 + len(types)}", "values": f"=Dashboard!${col}$23:${col}${22 + len(types)}",
                            "fill": {"color": color}})
        cat.set_title({"name": "Results by test category", "name_font": {"size": 12}})
        cat.set_legend({"position": "bottom"})
        cat.set_size({"width": 920, "height": 320})
        dash.insert_chart("A31", cat)
    by_section("Results by section", "A49", dash)

    # ---------- printable script ----------
    script.set_column("A:A", 20)
    script.set_column("B:B", 100)
    first = cases[0] if cases else None
    script.write_string("A6", "Case ID", book.head)
    script.write_string("B6", first.key if first else "", book.entry)
    script.data_validation("B6", {"validate": "list", "source": f"='Test Cases'!$A${FIRST}:$A${last_case}"})
    cached = _case_row(first) if first else [""] * len(CASE_COLUMNS)
    for r, index in enumerate(range(2, 13), 8):
        script.write_string(f"A{r}", CASE_COLUMNS[index - 1][0], book.head)
        script.write_formula(f"B{r}", f'=IFERROR(VLOOKUP($B$6,\'Test Cases\'!$A${FIRST}:$R${last_case},{index},FALSE)&"","")', book.cell, cached[index - 1])
    script.set_row(14, 150)  # manual steps
    script.write_string("A20", "Execution notes", book.head)
    script.merge_range("A21:B25", "", book.entry)
    script.set_landscape()
    script.fit_to_pages(1, 1)

    # ---------- guide ----------
    guide.set_column("A:A", 26)
    guide.set_column("B:B", 100)
    rows = [
        ("Dashboard", "Totals and charts. They follow the Test Cases, Execution Log and Defects sheets."),
        ("Sections", "The same results broken down by part of the site."),
        ("Test Cases", "One behaviour per row. Add your own cases below the generated ones with a new Case ID."),
        ("Execution Log", "Record the observed result, status and evidence. Add a new row for a retest instead of overwriting history."),
        ("Defects", "TestPilot files findings here; add your own and link the Execution ID."),
        ("Test Script", "Pick a Case ID in the yellow cell, then print or save as PDF."),
        ("Pass / Fail", "Pass: every expected result occurred. Fail: one did not; add a Defect ID and evidence."),
        ("Blocked", "The test could not be carried out (environment, access or automation problem). Not a defect of the site."),
        ("Flaky", "Failed once, passed when repeated. Not a pass."),
        ("Needs Review", "TestPilot cannot tell whether this is a bug; the owner has to say what should happen."),
        ("Evidence links", "Paths starting /evidence open inside TestPilot for signed-in users. Never capture passwords or personal data."),
    ]
    guide.write_row("A5", ["Item", "What to do"], book.head)
    for r, row in enumerate(rows, FIRST):
        book.row(guide, r, list(row))

    dash.activate()
    wb.close()
    return out.getvalue()
