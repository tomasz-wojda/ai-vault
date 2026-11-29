# Flaky Test Management

## Definition and Cost

A test is **flaky** when it exhibits both passing and failing outcomes against the exact same code revision and test definition without code changes. Flaky tests erode engineering trust in CI gates, waste triage time, and hide real regressions when developers blindly re-run failed pipelines.

## Root-Cause Taxonomy

Classify every flaky failure before attempting a fix:

| Category | Typical Mechanism | Engineering Fix |
|---|---|---|
| Async / Timing Wait | Hardcoded `sleep()` shorter than slow CI execution; polling absent | Replace fixed sleeps with event-driven awaits or bounded condition polling with clear failure diagnostics |
| Concurrency / Race | Unsynchronized shared state, non-atomic read-modify-write, background goroutine/thread outliving test | Synchronize completion barriers, use thread-safe primitives, join/stop background workers in teardown |
| Test-Order / Shared State | Leaked DB rows, mutated globals, cached singletons, shared temp paths, unreset env vars | Enforce per-test state isolation, randomize test execution order in CI to surface coupling |
| External Dependency | Live third-party HTTP calls, DNS jitter, shared staging environment contention | Stub/mock external boundaries in Small/Medium tests; use local wiremock/containers |
| Clock / Calendar Drift | Wall-clock assertions crossing midnight, month-end, DST transitions, or TTL boundaries | Inject deterministic fake clocks; avoid real-time expiry windows in unit/integration tests |
| Resource Exhaustion | Memory pressure, ephemeral port collision (`bind: address already in use`), file descriptor exhaustion | Bind to port `0` (OS-assigned), close handles deterministically, bound parallel worker count |
| Non-Deterministic Ordering | Asserting exact order on hash maps, sets, or SQL queries without `ORDER BY` | Use unordered collection matchers or enforce explicit deterministic sorting |

## Detection and Reproduction Protocol

1. **Detect:** Track test pass/fail transitions on unchanged commits, retry-pass deltas, and duration outliers in CI history.
2. **Isolate Order Coupling:** Run the suspect test in isolation, then run it with randomized suite ordering and alongside its immediate predecessor/successor tests.
3. **Stress-Loop Reproduction:** Execute the test in a tight loop (`N=20..100` iterations) and under simulated CPU/parallel load to force nondeterministic failures quickly.
4. **Capture Diagnostics:** Log random seeds, timestamps, active threads/tasks, port numbers, and intermediate state transitions when a failure occurs.

## 5-Stage Quarantine Lifecycle

Never allow known-flaky tests to either block unrelated PRs indefinitely or be silently deleted without analysis:

1. **Detect & Confirm:** Verify the failure is nondeterministic (not a genuine intermittent production bug in the system under test).
2. **Quarantine:** Move or tag the test into a non-blocking quarantine suite that still executes on schedule so failure telemetry continues.
3. **Track with Owner & SLA:** Open a defect ticket with failure logs, taxonomy category, assigned owner, and remediation deadline.
4. **Fix & Stress-Verify:** Eliminate the root cause (not just symptoms) and verify deterministic passes across a stress loop (`>= 50` consecutive runs locally and across multiple CI runs).
5. **Promote or Retire:** Restore the stabilized test to the blocking CI gate. If the test duplicates lower-layer coverage and provides no unique signal, retire it explicitly with justification.

## Prohibited Anti-Patterns

- **Arbitrary `sleep()` inflation:** Turning `sleep(100ms)` into `sleep(5000ms)` slows CI without eliminating the race condition.
- **Unbounded or Silent Retries:** Auto-retrying failing tests without recording flakiness hides genuine race conditions in production code.
- **Permanent Quarantine:** A quarantine bucket without an SLA becomes a graveyard that masks regressions.
- **Ignoring Flaky Production Bugs:** Always check whether intermittent test failures expose a real concurrency or state bug in application code before blaming the test harness.
