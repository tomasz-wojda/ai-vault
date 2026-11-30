# Non-Functional Testing, Exploratory Charters, and Report Templates

## Session-Based Test Management (SBTM)

Structure exploratory testing into focused, timeboxed charters rather than ad-hoc clicking:

```text
Charter: Explore <target component / workflow>
         With <inputs, tools, personas, or fault conditions>
         To Discover <risks, edge cases, or failure modes>
Timebox: <30–90 minutes>
Build / Env: <version and non-production environment>
Oracles: <specs, contracts, comparable behaviour, invariants>
```

During each session:
- Record executed probes, unexpected observations, data used, and open questions in real time.
- Follow anomalies immediately when they indicate systemic weakness, then return to the charter.
- Convert any confirmed defect into a reproducible report and automated regression candidate.

## Expanded Exploratory Tours and Heuristics

| Tour | Focus & High-Yield Probes |
|---|---|
| Shopping | Pricing, discounts, tax rounding, idempotent checkout, partial failures, cancellation/refund state |
| Student | Data import/export, CSV/JSON/Excel edge cases, schema evolution, round-trip fidelity |
| International | Non-ASCII/UTF-8, RTL text, currencies, date formats, timezones, DST transitions, restricted networks |
| Landmark | Rapid navigation across core states, browser back/forward, refresh mid-flow, deep links, stale tabs |
| All Nighter | Long sessions, token expiry/refresh, memory growth, pagination drift, log/cache accumulation |
| Artisan | Feature flags, admin overrides, advanced filters, non-default configuration combinations |
| Bad Neighborhood | Malformed payloads, slow/failing downstream mocks, quota exhaustion, corrupted inputs, double submits |
| Personalization | Role boundaries, multi-tenant switching, custom preferences, permission revocation mid-session |

Heuristic checklists for rapid probing:
- **Zero / One / Many:** Empty state, single item, large collection crossing pagination/batch limits.
- **CRUD + Interrupted Transitions:** Create, read, update, delete, cancel mid-flight, retry after partial write.
- **Goldilocks Inputs:** Too small, exact boundary, too large, wrong type, missing, duplicated.

## Non-Production Performance, Concurrency, and Resilience Testing

Never run load, stress, or fault-injection tests against production endpoints or shared customer infrastructure. Execute exclusively in isolated non-production environments with explicit objectives:

- **Baseline & Load Testing:** Measure p50/p95/p99 latency, throughput, error rate, CPU, memory, DB pool saturation, and queue depth under expected peak traffic with realistic data cardinality.
- **Stress & Spike Testing:** Push beyond nominal capacity to identify breaking points, queueing behavior, backpressure (`429`/`503`), and clean recovery once load subsides.
- **Soak / Endurance Testing:** Run sustained load over hours to expose memory leaks, connection pool leaks, disk growth, and cache fragmentation.
- **Concurrency & Race Testing:** Fire parallel conflicting mutations (e.g., concurrent balance updates, duplicate webhook deliveries, simultaneous resource creation) to verify locking, optimistic concurrency control, and idempotency.
- **Resilience & Fault Injection (Staging):** Simulate downstream latency, timeouts, connection resets, and dependency `5xx` responses to verify bounded timeouts, retry backoff/jitter, circuit breakers, and graceful fallbacks.

## Compatibility and Accessibility Baseline

- **Compatibility:** Verify supported OS/runtime versions, browsers/viewports, client SDK versions, and database/dependency version matrices defined by product requirements.
- **Accessibility (UI Changes):** Verify keyboard-only navigation, visible focus order, semantic labels/ARIA attributes, color contrast, screen-reader error announcements, and zoom/reflow usability.

## Complete QA Test Assessment Report Template

Use this template for formal change, release, or system assessments. Never report unexecuted checks as executed; separate observed evidence from inferred risk.

```text
# Test Assessment

Target: <service / PR / release / ticket>
Verification mode: CHANGE | SYSTEM | REGRESSION | REPRODUCTION (comma-separated when combined)
Scope: <included and explicitly excluded areas>
Environment & Version: <env, build/commit SHA, key feature flags>

## Summary
<Concise overall verdict and top 2–3 engineering takeaways.>

## Architecture & Impact
- Affected components, interfaces, and downstream dependencies.
- Key assumptions and explicit unknowns.

## Risk & Coverage Matrix
| Capability | Risk (I x L) | Layers Executed | Result | Evidence / Notes |
|---|---|---|---|---|
| <capability> | <score> | Static / Small / Medium / Large / Exploratory | PASS / FAIL / NOT RUN | <test ref or log> |

## Execution Summary
- Automated suites run (exact commands, pass/fail/skip counts, duration).
- Exploratory charters executed and key probes.
- Test data and environment constraints.

## Findings
- <Severity | Component | Reproducible Evidence | Impact | Defect Ref>

## Defect & Failure Analysis
- Confirmed defect triggers, failing layers, and reproduction proof (clearly separated from unconfirmed hypotheses).

## Remediation & Regression Guard
- Required fixes, verification criteria, and automated regression tests added or required.

## Residual Risks & Limitations
- Untested areas, environment gaps, flaky tests observed, and accepted trade-offs.

## Recommendation
PASS | PASS WITH RISKS | FAIL | INCONCLUSIVE
- Rationale and explicit conditions (if PASS WITH RISKS or INCONCLUSIVE).
```
