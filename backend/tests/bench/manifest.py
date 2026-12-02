"""Maps findings (bugs and needs-review questions) to the planted defects in site/. See GROUND_TRUTH.md."""

import re

# id -> (regex over "title | affected_url | description", short name)
DEFECTS: dict[str, tuple[str, str]] = {
    "D01": (r"sale\.html.*(404|Broken link)|Broken link.*sale\.html", "broken hero link"),
    "D02": (r"Subscribe to newsletter.*no visible effect", "dead newsletter button"),
    "D03": (r"Accessibility violations on [^|]*127\.0\.0\.1:\d+/ \|", "image alt / contrast"),
    "D04": (r"Add Gadget.*no visible effect", "Add Gadget does nothing"),
    "D05": (r"Accessibility violations on [^|]*products\.html", "unlabelled select"),
    "D06": (r"Total: \$0", "cart total stays $0"),
    "D07": (r"processOrder", "checkout throws"),
    "D08": (r"Form on [^|]*login\.html accepts", "login accepts empty credentials"),
    "D09": (r"Broken text on [^|]*account\.html", "'undefined' text"),
    "D10": (r"Form on [^|]*contact\.html accepts", "contact form lies about success"),
    "D11": (r"overflow on [^|]*faq\.html", "mobile overflow"),
    "D12": (r"Accessibility violations on [^|]*faq\.html", "unnamed accordion button"),
    "D13": (r"faq-meta", "API 500 on load"),
    "D14": (r"terms\.html", "broken footer link"),
}


def score(findings: list[dict]) -> dict:
    """findings: dicts with status, category, title, affected_url, description."""
    found: dict[str, list[str]] = {d: [] for d in DEFECTS}
    unmatched: list[str] = []
    for f in findings:
        text = f"{f['title']} | {f['affected_url']} | {f.get('description', '')}"
        hit = False
        for d, (pattern, _) in DEFECTS.items():
            if re.search(pattern, text):
                found[d].append(f"{f['status']}: {f['title']}")
                hit = True
        if not hit:
            unmatched.append(f"{f['status']}: {f['title']}")
    hits = [d for d, v in found.items() if v]
    return {
        "found": hits,
        "missed": [d for d in DEFECTS if d not in hits],
        "recall": f"{len(hits)}/{len(DEFECTS)}",
        "findings": len(findings),
        "duplicates": sum(len(v) - 1 for v in found.values() if len(v) > 1),
        "unmatched_findings": unmatched,
        "as_question": [d for d in hits if all(x.startswith("needs_review") for x in found[d])],
    }
