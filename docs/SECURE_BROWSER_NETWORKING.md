# Secure browser networking

Milestone 2, 2026-12-03. Companion to [SECURITY_THREAT_MODEL.md](SECURITY_THREAT_MODEL.md) (threats T1–T3, finding F3).

TestPilot drives a real Chrome to pages it does not control. Those pages can ask the browser to fetch anything the TestPilot host can reach: `http://127.0.0.1:…`, the private network, or `http://169.254.169.254/` (cloud metadata). This document describes the controls that stop that, and what they do **not** cover.

## The rule

> **Policy is decided on the address the socket connects to, never on the text of the URL.**

A hostname, a decimal/octal/hex IP, `[::ffff:127.0.0.1]`, a redirect target or a DNS answer is only a way of *naming* an address. The only thing that matters is the IP we actually connect to, so that is what we check, and we connect to exactly the IP we checked.

## Layers (defence in depth)

| # | Layer | What it does | Where |
|---|---|---|---|
| 1 | **URL validation** | Scheme must be http/https; malformed URLs, userinfo tricks and metadata host names are refused early, with a clear message for the user. Applied when a project is created and at the start of every exploration and run. | `security/url_guard.py` → `netpolicy.py` |
| 2 | **Filtering egress proxy** | One proxy per browser session on `127.0.0.1:<random>`. Every request and every `CONNECT` tunnel the browser makes is resolved, checked and connected here. This is the layer that closes F3 (sub-resources, redirects, IP literals, WebSocket). | `security/egress_proxy.py` |
| 3 | **Browser configuration** | Chrome is started so it has no way to reach the network except the proxy (flags below). If the proxy is gone, Chrome fails closed instead of going direct. | `browser/adapters/agent_browser.py` |
| 4 | **OS isolation** | The browser and its driver run in their own Linux namespaces with no network but a unix socket to layer 2, no host files and no privileges. See *Layer 4*. | `security/sandbox.py`, `sandbox_agent.py` |

## Address policy

Checked on **every** IP a name resolves to. One blocked answer makes the whole name unusable (a name with one public and one private record is a rebinding setup, not a site).

Always blocked, even with `ALLOW_PRIVATE_TARGETS=true`:

| Range | Why |
|---|---|
| `0.0.0.0/8`, `::` | unspecified (routes to localhost on Linux) |
| `169.254.0.0/16`, `fe80::/10` | link-local, includes `169.254.169.254` |
| `fd00:ec2::/32` | AWS metadata over IPv6 |
| `100.64.0.0/10` | shared address space, includes Alibaba metadata `100.100.100.200` |
| `192.0.0.0/24` | includes Oracle metadata `192.0.0.192` |
| `198.18.0.0/15` | benchmarking |
| `224.0.0.0/4`, `ff00::/8` | multicast |
| `240.0.0.0/4` | reserved, includes broadcast |
| `100::/64`, `2001::/32` (Teredo), `2002::/16` (6to4) | discard / tunnels that hide an IPv4 address |
| names `metadata`, `metadata.google.internal`, `instance-data`, `*.internal` | metadata aliases |

Blocked unless `ALLOW_PRIVATE_TARGETS=true` (off by default; for testing sites on your own machine or LAN): loopback (`127/8`, `::1`), RFC 1918, `fc00::/7`, anything else that is not globally routable.

IPv4-mapped (`::ffff:a.b.c.d`) and NAT64 (`64:ff9b::/96`) addresses are unwrapped and judged as the embedded IPv4 address.

`ALLOW_PRIVATE_TARGETS` does not weaken the always-blocked list: a developer testing `localhost:3000` still cannot be tricked into reaching metadata.

## How a request is handled

1. Chrome sends `CONNECT host:port` (https and WebSocket) or an absolute-URI `GET http://host/…` (plain http) to the proxy.
2. The proxy parses the target (rejecting userinfo, bad ports, bad hosts, non-http(s) schemes), resolves it **once** with the system resolver, and checks every answer.
3. It opens the TCP connection **to the checked IP literal**, never to the name. There is no second lookup, so the answer cannot change between check and use (DNS rebinding).
4. For plain http it rewrites `Host` from the URL, forces `Connection: close` (so one request = one checked connection; no smuggling a second request to another host over a kept-alive socket) and strips hop-by-hop headers.
5. Redirects are not followed by the proxy. The browser follows them and issues a new request, which goes through steps 1–4 again, so every hop in a chain is re-validated.
6. Inside a `CONNECT` tunnel the proxy looks at the first bytes. A plaintext WebSocket handshake (`Upgrade: websocket`) is refused unless `EGRESS_ALLOW_WEBSOCKETS=true`. TLS-wrapped WebSocket cannot be inspected without breaking TLS; it is a tunnel to an address that has already passed the policy, so the destination guarantee still holds (see *Remaining limits*).
7. Limits apply to every connection (below).

### Denials are distinct from network failures

| Outcome | Response to the browser | Log event |
|---|---|---|
| Policy refused | `403` with `X-TestPilot-Egress: denied; code=<code>` | `egress.denied` (destination, code) |
| Policy allowed, connect/DNS failed | `502` with `X-TestPilot-Egress: error` | `egress.connect_failed` (destination, kind) |
| Allowed and relayed | normal | `egress.closed` (destination, IP, bytes, seconds) |

A session also logs `egress.proxy_started` and `egress.proxy_stopped` (totals: allowed, denied, errors, bytes), all on the `testpilot.audit` logger as one JSON line each.

Denial codes: `ip_loopback`, `ip_private`, `ip_link_local`, `ip_metadata`, `ip_unspecified`, `ip_multicast`, `ip_reserved`, `ip_shared_address_space`, `ip_teredo`, `ip_6to4`, … (from the address policy), `host_blocked`, `malformed`, `unresolvable`, `scheme`, `websocket_disabled`, `upgrade_unsupported`, `proxy_self`, `limit`, `budget`.

After a run, `browser.log_egress` adds a line to the run's own log ("Egress policy blocked N outbound request(s) … (ip_loopback x3, …). They were not counted as defects of the site."), so the user sees that a page tried something. Sensitive request data is never logged: only host, port and code are recorded, never headers, bodies or query strings, and URLs go through `audit.safe_url` (userinfo, query and fragment removed).

A refused sub-resource is also filtered from the test's recorded "network failures", so the bug detector does not report TestPilot's own policy as a bug in the site under test.

## Chrome configuration

Passed through `AGENT_BROWSER_ARGS` so that any restart of the browser (crash, relaunch by the driver) keeps them:

| Flag | Purpose |
|---|---|
| `--proxy-server=http://127.0.0.1:<port>` | all http/https/ws/wss through the proxy |
| `--proxy-bypass-list=<-loopback>` | by default Chrome does **not** proxy `localhost`; this forces it through the proxy too |
| `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1` | Chrome itself resolves nothing; only the proxy address is resolvable. A direct connection attempt gets NXDOMAIN instead of an answer |
| `--disable-quic` | QUIC/HTTP3 is UDP and does not use the proxy |
| `--webrtc-ip-handling-policy=disable_non_proxied_udp`, `--force-webrtc-ip-handling-policy` | WebRTC cannot open direct UDP sockets |
| `--disable-features=DnsOverHttps,AsyncDns,WebTransport` | no resolver or transport that bypasses the proxy |
| `--disable-background-networking`, `--disable-component-update`, `--no-pings` | no browser-initiated traffic |

`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` and friends are removed from the browser subprocess environment so an operator's proxy setting cannot replace ours. Only the `chrome` engine is supported; any other engine is **refused** (fails closed) because we cannot prove its network behaviour.

Browser lifecycle: popups and new tabs, iframes, workers, service workers, top-level navigations, download links and a restarted browser all share the same Chrome process and flags, so they are all filtered. Each is covered by a real-browser test.

## Limits

Defaults, all overridable by environment (see `backend/.env.example`):

| Limit | Default | Setting |
|---|---|---|
| Concurrent connections per session | 64 | `EGRESS_MAX_CONNECTIONS` |
| Connect timeout | 10 s | — |
| Time to send request line + headers | 15 s | — |
| Idle (no bytes either way) | 60 s | `EGRESS_IDLE_TIMEOUT` |
| Lifetime of one connection | 600 s | — |
| Bytes per connection (up + down) | 200 MB | `EGRESS_MAX_CONNECTION_MB` |
| Bytes per browser session | 1024 MB | `EGRESS_MAX_SESSION_MB` |
| WebSockets | refused | `EGRESS_ALLOW_WEBSOCKETS=true` to permit |

The proxy also refuses to connect to its own port (`proxy_self`), so a page cannot loop the proxy into itself.

## Verification

All of these run in CI (`backend/tests`) with controlled local servers and **mocked DNS**. Nothing contacts a real metadata service.

- `test_egress.py` (128 cases, including parametrised ones): policy for IPv4/IPv6 loopback, private, link-local, metadata, unspecified, multicast, mapped/NAT64/6to4/Teredo; every encoding of an internal address judged by the real `getaddrinfo`; multiple DNS answers; rebinding (answer changes between lookups, proxy still connects to the first checked IP); redirect chains public→private; malformed URLs; unsupported schemes; userinfo; HTTP request smuggling attempts; limits; WebSocket handshake; fail-closed behaviour; the proxy refusing to be its own destination; the audit log distinguishing denials from failures and never containing secrets.
- `test_egress_browser.py` (10 tests, real Chrome → real proxy → real sockets): a hostile page that tries `fetch` (loopback, `localhost`, `[::1]`, decimal/hex/octal/zero/IPv4-mapped literals, `169.254.169.254`, names that rebind or resolve to a mix of public and private addresses, an https `CONNECT`, a redirect from an allowed origin), `XMLHttpRequest`, WebSocket (`ws` and `wss`), `EventSource`, `sendBeacon`, `<img>`, `<iframe>`, a Worker and a Service Worker, all aimed at a "forbidden" listener; the assertion is **zero connections reached the listener** and that the audit shows the denials. Plus: popups, top-level navigation, download links, Chrome flags present on the real process, restart keeps filtering, a killed proxy makes the browser fail closed, and a launch that is cancelled or fails closes the daemon and proxy.
- Mutation checks: with the proxy flags or the policy removed, these tests fail, which shows they test the protection and not a coincidence. The same was done for two defects found while verifying M2: a browser launch cancelled midway left the daemon and proxy running, and a relay writing into a connection the browser had already closed raised under uvloop. Both now have regression tests that fail without the fix.

## Layer 4: OS isolation of the browser

Added 2026-12-04. Layers 2 and 3 only bind a Chrome that obeys its flags. Layer 4 assumes it does not.

Each browser session gets its own sandbox, built from unprivileged Linux namespaces (no root, no container runtime, standard library only):

| Boundary | Effect |
|---|---|
| network namespace | a private loopback and a `dummy` interface (`192.0.2.1/32`) that leads nowhere. No route exists, so IPv4, IPv6, UDP, QUIC, DNS and WebRTC have nothing to travel over. Host loopback, the LAN and metadata addresses are unreachable. The dummy device is there because Chrome with loopback alone reports `navigator.onLine = false`, and sites then show an offline screen instead of themselves (found on a real site) |
| way out | the egress proxy listens on a **unix socket** (no TCP port on the host); a relay inside the sandbox forwards `127.0.0.1:3128` to it |
| mount namespace | new read-only root with system directories and Chrome; private size-bounded `/tmp` and `/dev/shm`. No home directory, `.env`, Docker socket, ssh-agent, D-Bus or other session's files |
| no writable host path | the one shared directory (sockets) is remounted read-only before the first command. Screenshots, PDFs and the printed report cross as bytes over the control socket, so a compromised browser cannot plant a symlink or fill the host disk |
| PID and user namespaces | sees only its own processes; same unprivileged user; all capabilities dropped; `no_new_privs`. Chrome's own renderer sandbox stays on inside (seccomp mode 2, no `--no-sandbox`) |
| limits | cgroup via `systemd-run --user`: memory 3 GiB with no swap, 1024 tasks, 4 CPUs; rlimits: 4096 files, 256 MB per file, no core dumps; 512 MB `/tmp`; one hour per session, 20 minutes idle |
| environment | built from nothing: no database URL, API key or token from the API process |

**Fail closed.** If the sandbox dies mid-session, commands fail; the adapter never switches to an unisolated browser. If the proxy dies, the browser has no path at all.

**Modes** (`BROWSER_SANDBOX`):

| Value | When the host cannot isolate |
|---|---|
| `required` | no browser starts. **Use this on any shared or production host** |
| `auto` (default) | the browser runs without layer 4; `sandbox.unavailable` is audited, the job log warns, the run is stored with `os_isolated = false` and the reports say so |
| `off` | layer 4 is not used (same recording as above) |

**Diagnostics.** Settings shows whether this host isolates the browser and whether resource caps apply. Audit events: `sandbox.status`, `sandbox.started`, `sandbox.stopped`, `sandbox.unavailable`. A sandbox that cannot start reports the kernel's reason.

### Deployment requirements

| Environment | Needs | Verified |
|---|---|---|
| development (Linux) | unprivileged user namespaces, `unshare` (util-linux), `ip` (iproute2), the kernel `dummy` module, `/usr/bin/python3`, native `agent-browser`, Chrome or Chromium; `systemd --user` for resource caps | **yes**, Linux 7.0 on the development machine (`test_sandbox.py`) |
| CI (GitHub `ubuntu-latest`) | `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0` | see IMPLEMENTATION_STATUS |
| staging / production on a VM | the same, `BROWSER_SANDBOX=required`, a service user with lingering enabled (`loginctl enable-linger`) so `systemd-run --user` works; check Settings shows resource caps | **no deployment exists to verify** |
| inside Docker or Kubernetes | nested user namespaces are usually blocked by the runtime's seccomp/AppArmor profile; either allow them for the worker or run workers on VMs. Without `systemd`, memory/CPU/PID caps must come from the container runtime | **no** |
| macOS / Windows | not supported; `auto` runs unisolated and says so | — |

Cloud hosts additionally: require IMDSv2 with hop limit 1 and give workers no instance credentials (the sandbox already has no route to metadata; this covers the host itself).

## Remaining limits (read before a multi-tenant release)

1. **Layer 4 is verified on one development machine, not on a deployment.** Run `tests/test_sandbox.py` on the real worker host with `BROWSER_SANDBOX=required` before relying on it there.
2. **A shared kernel is the last wall.** There is no seccomp filter of our own and no VM boundary: a kernel exploit from inside the sandbox escapes it. For hostile tenants at scale, put workers on separate VMs or a microVM runtime.
3. **The API process itself is not sandboxed.** It holds the database credentials and talks to the LLM provider; layer 4 protects it *from* the browser.
4. **Resource caps need `systemd --user`.** Without it the sandbox still isolates network and files, and says caps are missing. CPU, memory and PID limits are per session, not per tenant; there are no quotas.
5. **TLS-wrapped WebSockets** are tunnels. The destination is checked; the content is not.
6. **DNS is the system resolver** on the host side; no answer is trusted if it is blocked.
7. **The target site sees TestPilot's public IP** and receives whatever the test sends it. Inherent to testing a site.
8. **Bandwidth limits are volume caps, not rate limits.**

## Operating it

- `ALLOW_PRIVATE_TARGETS` (default `false`): leave off in any shared deployment.
- Watch `testpilot.audit` for `egress.denied` events: one or two is a broken link; many from one run means the site under test is probing internal addresses.
