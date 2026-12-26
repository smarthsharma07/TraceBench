# Future External API Security Design

**Status:** Design only. The V1 executor must continue to accept loopback
targets only. Do not enable public targets until the controls and acceptance
tests below are implemented and reviewed.

## Current behavior and gap

`validate_target()` allows `127.0.0.1`, `::1`, and `localhost`. URL
credentials are rejected by `RunConfig`. The current executor disables
redirect following and ambient environment proxies, uses finite connection
limits and a timeout, and retains HTTPX's default TLS certificate
verification.

The current validation checks that all `localhost` resolver answers are
loopback, but HTTPX resolves the hostname when opening a connection. Those are
separate resolution steps. This reduces exposure to a bad resolver answer but
does **not** prevent a time-of-check/time-of-use DNS rebinding attack. The
actual connection peer is not pinned.

## Proposed request pipeline

1. **Parse and canonicalize.** Accept only explicit `https` for hosted public
   targets by default. Parse with a strict URL parser; reject userinfo,
   fragments, malformed ports, control characters, ambiguous IP encodings,
   unsupported schemes, and non-HTTP ports unless policy allows them.
   Normalize IDNs to their ASCII form before policy checks. Preserve the
   original hostname as the HTTP authority.
2. **Resolve once per new connection.** Resolve A and AAAA records through a
   controlled resolver with bounded timeouts. Reject empty, malformed, or
   excessive answer sets. Reject the hostname if **any** answer is not
   globally routable under a maintained special-use prefix policy. Include
   loopback, private, link-local, unspecified, multicast, carrier-grade NAT,
   documentation, reserved, IPv4-mapped IPv6, unique-local IPv6, and metadata
   ranges. Do not accept a mixed public/private answer set.
3. **Pin the socket peer.** Use a reviewed HTTPX/httpcore transport or network
   backend that connects directly to one of the validated numeric addresses.
   The transport must not invoke a second hostname lookup. Keep the original
   hostname for the HTTP `Host`/`:authority`, TLS SNI, and certificate
   hostname verification. Do not simply replace the request URL with an IP
   unless the transport correctly preserves all three. Record/test the
   connected peer address without logging request secrets.
4. **Bound pooling.** Scope connection pools to the origin and validated
   address set. Revalidate before creating each new socket; do not reuse a pool
   entry after policy or DNS state changes. Cap total, per-user, and per-host
   connections and close idle connections promptly.
5. **Redirects.** Keep redirects disabled by default. If product requirements
   later require them, follow them manually with a small hop limit. Parse and
   validate every `Location`, repeat DNS policy and address pinning, reject
   HTTPS-to-HTTP downgrade, reject userinfo, and never forward authorization,
   cookies, or custom sensitive headers across origins. Test with a mock
   transport so prohibited destinations are never contacted.
6. **TLS.** Require certificate verification and normal trust roots. Preserve
   the original DNS hostname for SNI and SAN/CN verification while connecting
   to a pinned IP. Never use `verify=False` or trust a user-supplied CA bundle
   without an explicit product decision. HTTPS failures must fail closed.
7. **Headers and credentials.** Enforce limits on header count, key/value
   bytes, and total header bytes. Reject hop-by-hop and transport-controlled
   headers such as `Host`, `Connection`, `Transfer-Encoding`, and
   `Content-Length`. Allow API credentials only in an ephemeral request;
   never persist them, put them in URLs, or log request objects. Do not
   automatically forward credentials to redirects.
8. **Request and response bounds.** Limit JSON/body bytes before parsing and
   before each send. Use streaming responses, enforce a maximum wire and
   decompressed byte count, close the stream immediately when exceeded, and
   avoid buffering unused response bodies. Bound content decoding, redirects,
   header parsing, queue size, total run duration, and sample retention.
9. **Timeouts and budgets.** Configure separate connect, read, write, and pool
   timeouts plus an overall run deadline. Enforce per-user and global request,
   concurrency, byte, and time budgets. Do not rely on the current per-process
   single-active-run guard after horizontal scaling.
10. **Network defense in depth.** Run execution workers in an egress-restricted
    network namespace. Deny loopback, private, link-local, metadata, control
    plane, and internal service ranges at the network layer. Application
    validation and egress policy must agree; neither replaces the other.

## Required acceptance tests

- Mock DNS with only public IPv4, only public IPv6, empty results, malformed
  answers, special-use answers, mixed public/private answers, and changes
  between resolutions.
- Inject a recording transport and assert the TCP connect receives the exact
  validated IP, while HTTP authority, TLS SNI, and certificate checks use the
  original host. A DNS validation unit test alone does not prove pinning.
- Exercise IPv4/IPv6, IDN, IPv4-mapped IPv6, alternate numeric forms, credentials
  in URL, malformed authorities, and blocked ports without making real
  external requests.
- Use a mock transport to prove redirect-to-private/metadata, redirect loops,
  cross-origin credential forwarding, and HTTPS downgrade are blocked.
- Use a local HTTPS fixture with a trusted test certificate and a self-signed
  certificate; verify valid hostname succeeds and invalid/untrusted certificate
  fails. Never disable verification in the test client.
- Test environment proxy variables are ignored, and assert size/decompression
  caps stop reads before unbounded allocation.
- Verify API keys, cookies, request bodies, URL query strings, and exception
  text never appear in SQLite records or captured logs.

## Rollout

Keep the loopback-only policy as the default. Implement and independently
review the transport and limits behind an explicit server-side feature flag;
the browser must not choose to bypass them. Start with a small reviewed
hostname allowlist and low quotas, collect redacted policy-denial metrics, and
expand only after the actual-peer tests, egress controls, and abuse limits pass.
