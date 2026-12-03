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
| 4 | **Container / host network isolation** | Not provided by this repository. See *Remaining limits*. | deployment |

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

## Remaining limits (read before a multi-tenant release)

1. **No infrastructure egress isolation here.** The proxy and Chrome flags are enforced inside the Chrome process we start. A browser exploit (renderer escape) running as the API's OS user could open sockets directly. Defence layer 4 is a host/container rule that lets the browser **only** reach the proxy and the public internet, for example:
   - nftables/iptables on the worker host: `-m owner --uid-owner <browser-user> -d 127.0.0.1 -p tcp --dport <proxy range> -j ACCEPT`, then drop RFC 1918, `169.254.0.0/16`, loopback and `fe80::/10` for that user;
   - on cloud: require IMDSv2 with hop limit 1 (or disable IMDS) on worker instances, and no instance credentials on workers.

   This could not be built or verified in the development environment (no Docker, no root firewall access), so it is **documented, not delivered**.
2. **TLS-wrapped WebSockets** are tunnels. The destination is checked; the content is not. Left disabled by default for plaintext, and the block is best-effort for wss.
3. **Same-host trust.** The proxy listens on loopback. Another local process can use it (it only reaches public addresses, so it adds no access). A multi-user host should still run workers under a dedicated user.
4. **DNS is the system resolver.** A malicious resolver on the host could lie, but the check applies to what it returns; no answer is trusted if it is blocked.
5. **The target site can still see TestPilot's public IP** and receive anything the test sends it. This is inherent to testing a site.
6. **Bandwidth limits are volume caps, not rate limits.**

Until item 1 is in place and verified on the real deployment, **do not describe the system as safe for untrusted multi-tenant use.** For single-tenant or trusted-user deployments, layers 1–3 close F3 and are tested end to end.

## Operating it

- `ALLOW_PRIVATE_TARGETS` (default `false`): leave off in any shared deployment.
- Watch `testpilot.audit` for `egress.denied` events: one or two is a broken link; many from one run means the site under test is probing internal addresses.
