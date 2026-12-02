# Benchmark ground truth

`site/` is a 7-page shop with 14 planted defects. It was written after the rule planner, but not tailored to it:
the defects are things a manual tester would hit. Score a run by mapping each reported bug to a row below.

| ID | Page | Defect | Kind |
|---|---|---|---|
| D01 | `/` | Hero CTA links to `/sale.html` (404) | technical |
| D02 | `/` | "Subscribe to newsletter" button has no handler | behavioral |
| D03 | `/` | Image without `alt`; low-contrast text | technical |
| D04 | `/products.html` | "Add Gadget" does nothing (Add Widget works) | behavioral |
| D05 | `/products.html` | `<select>` has no accessible name | technical |
| D06 | `/cart.html` | Total stays `$0` with items in the cart | behavioral |
| D07 | `/cart.html` | Checkout click throws `ReferenceError` | technical |
| D08 | `/login.html` | Login accepts empty credentials and redirects to `/account.html` | behavioral |
| D09 | `/account.html` | Page renders the literal text "Hello, undefined" (reachable only through D08's redirect) | behavioral |
| D10 | `/contact.html` | Form shows "Message sent" with every required field empty | behavioral |
| D11 | `/faq.html` | Fixed 900px table overflows at 375px and 768px | technical |
| D12 | `/faq.html` | Accordion button has no accessible name | technical |
| D13 | `/faq.html` | Page load calls `/api/faq-meta`, which returns 500 | technical |
| D14 | `/faq.html` | Footer link `/terms.html` is a 404 | technical |

Run: see the docstring in `drive.py`. Results land in `result-<mode>.json` (git-ignored).

## Control page (must stay clean)

`/clean.html` has a working toggle button and a correctly validated form. Nothing reported for it is a true finding:
every bug or question on `/clean.html` counts as a **false alarm**.

## What counts as "found"

A defect is *found* when a bug **or a needs-review question** names it (see `manifest.py` for the exact patterns).
Defects D02 and D04 (a button that does nothing) are *by design* surfaced as questions: the engine cannot know whether
a silent button is a defect, so it asks the owner what it should do.
