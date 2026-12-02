# Browser engine

## What agent-browser is (and is not)

[agent-browser](https://github.com/vercel-labs/agent-browser) (v0.45.0, Apache-2.0) is a native Rust CLI built for AI agents. It is **not a browser engine**. Each `--session <name>` gets its own background daemon, which drives a browser over the Chrome DevTools Protocol (or WebDriver BiDi for Firefox). Chrome for Testing is the default. TestPilot points it at the system Chrome (`BROWSER_EXECUTABLE_PATH=/usr/bin/google-chrome`) so it doesn't need to download another ~150 MB browser.

Capabilities TestPilot uses, all verified on 0.45.0 with Chrome 156:

| Need | agent-browser command |
|---|---|
| launch / isolate | `--session tp-<random> --idle-timeout 15m open` |
| navigate | `open -- <url>` |
| accessibility tree with refs | `snapshot -c -u` (full) / `snapshot -i -u` (interactive) |
| DOM inspection | `eval --stdin` (script on stdin) |
| interact | `click -- <sel>`, `fill <sel> -- <value>`, `type`, `press -- <key>`, `scroll` |
| state | `is visible|enabled <sel>`, `get count <sel>` |
| wait | `wait --text`, `wait --load load` |
| viewport | `set viewport W H` |
| evidence | `screenshot [--full] <path>`, `pdf <path>` |
| console / JS errors | `console`, `errors` (+ `--clear`) |
| network | `network requests` (+ `--clear`) |
| accessibility audit | `a11y` (embedded axe-core 4.12) |
| DNS pinning | `--args "--host-resolver-rules=MAP <host> <ip>"` at launch |
| close | `close` |

All commands use `--json`, so output is parsed, never scraped. A command that fails returns `{"success": false, "error": ...}`, which the adapter turns into `BrowserError`. Errors mentioning stale refs are flagged `stale_ref=True`.

Investigated but not used yet: `mcp` (stdio MCP server), `trace`, `record` (needs ffmpeg), `har`, `state save/load`, `auth` vault, `tab`/`frame`, `dashboard`, `stream`, `skills`. The `core` skill and its command reference were read (`agent-browser skills get core`), and its snapshot → act → re-snapshot rules shaped the design. The specialised skills it lists (`dogfood` for exploratory QA, `electron`, `derive-client`, …) have not been reviewed yet.

### Element references

Snapshot refs (`@e3`) belong to one document. After any navigation they fail with *"Ref @eN is from a document that is no longer loaded"*, which was verified. Tests run later in a fresh session, so TestPilot never stores refs. The in-page extraction script (`app/explorer/extract.js`) generates a stable CSS selector for each element: `#id`, then a unique `tag[data-testid|name|aria-label|href|type="…"]`, then an `nth-of-type` path. The accessibility snapshot is stored for context and future agentic flows.

## The interface

`app/browser/base.py` defines `BrowserSession` (`launch, close, navigate, get_snapshot, get_page_info, evaluate, click, fill, type, press, scroll, wait_for_text, wait_for_load, is_state, set_viewport, screenshot, pdf, get_console_errors, get_network_events, clear_observations, a11y_audit, get_current_url, get_title, get_session_state`) plus a `Capability` enum. Every method that needs a capability calls `self.require(cap)`, which raises `UnsupportedCapability` instead of silently returning nothing. Console and network reads return `[]` on engines without those capabilities. That counts as "no observations", and tests that need them are skipped up front.

`find_elements()` from the original spec is covered by `get_snapshot()` (refs + roles) and the extraction script.

## Engine selection

`app/browser/__init__.py: select_engine(purpose, extra)` takes the capabilities a purpose needs (`explore`, `execute`, `visual`, `report`) plus any a specific test declares. It tries the configured engine (`<PURPOSE>_ENGINE` or `BROWSER_ENGINE`), then falls back to Chrome. Before a test executes, its `required_capabilities` are checked against the session's engine; a mismatch gives `skipped` with the reason.

| Engine | Declared capabilities | Verified | Intended use |
|---|---|---|---|
| chrome | all | ✅ (test suite) | everything (default) |
| lightpanda | navigate, snapshot, interact, evaluate, console, network | ❌ not installed | fast exploration only: no renderer, so no screenshots, viewport layout or PDF |
| obscura | navigate, snapshot, interact, evaluate | ❌ | experimental; capabilities unconfirmed |
| firefox | all except a11y_audit | ❌ | cross-browser checks (Firefox 150+, BiDi) |

Lightpanda and Firefox aren't installed on the dev machine because of limited disk space. To enable one: install it, set e.g. `EXPLORE_ENGINE=lightpanda`, run `pytest tests/test_e2e.py`, then set `verified=True` in `ENGINES`.

Cloud providers (Browserbase, Browserless, Browser Use, Kernel, AgentCore) are supported by agent-browser through `-p <provider>` plus provider API keys. They aren't wired into TestPilot because the local MVP must not need paid infrastructure. Adding one means passing `-p` in `AgentBrowserSession.launch` behind a setting.

## Session lifecycle and isolation

- One session per job (exploration or run), with a random name `tp-<12 hex>`, so cookies, storage and tabs are never shared.
- `async with open_session(...)` always calls `close`, including on errors, cancellation and launch timeouts. `--idle-timeout 15m` reaps anything a crash leaves behind. The e2e suite asserts no `tp-` sessions remain.
- Per-command timeout (`BROWSER_COMMAND_TIMEOUT`, 45 s); the process is killed on timeout or cancellation.
- No debugging port is exposed: the daemon owns Chrome and talks to it over a local socket.

### Subprocess I/O

Command output is written to temporary files, not pipes. The first command of a session starts the long-lived daemon, which can inherit the pipe and hold it open, so reading to EOF hangs (observed under uvicorn's uvloop). The test suite runs on uvloop for this reason.

## Security boundaries

- Target URLs pass `security/url_guard.check_url` (scheme, credentials, DNS → public IPs only, metadata blocked).
- The validated IP is pinned in Chrome with `--host-resolver-rules`, which stops DNS rebinding for the target host.
- After every navigating step the current URL is re-validated. Unsafe destinations abort the test and blank the tab.
- **Limitation**: third-party subresources (CDNs, analytics) resolve normally inside Chrome. Fully containing browser egress needs a filtering proxy (`agent-browser --proxy`). This is on the roadmap.
- Page content is untrusted: it never reaches a shell, and it only reaches an LLM inside a fenced, escaped data block.
