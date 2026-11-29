# Test Data Engineering

## Core Principles

Test reliability depends directly on data determinism and isolation. Brittle, shared, or production-copied datasets cause false failures, mask defects, and create privacy liabilities.

- **Self-Contained:** Every test creates or provisions the exact state it requires and never depends on data left behind by another test.
- **Isolated:** Parallel test runs never collide on primary keys, unique constraints, file paths, queue names, or cache keys.
- **Minimal:** Populate only fields required for the scenario under test; let builders provide valid defaults for irrelevant attributes.
- **Deterministic:** Eliminate hidden dependence on wall-clock time, host timezone, locale, hash ordering, or unseeded randomness.
- **Sanitized:** Never copy raw production databases, real customer PII, or live credentials into test suites or fixtures.

## Isolation Patterns by Test Layer

| Layer | Recommended Isolation Mechanism | Avoid |
|---|---|---|
| Small (Unit) | In-memory builders, pure value objects, injected fakes | Disk I/O, global mutable singletons |
| Medium (Integration) | Per-test database transaction rollback or ephemeral testcontainers with unique tenant/namespace IDs | Shared persistent staging DB rows, hardcoded sequential IDs (`id=1`) |
| Large (E2E) | Dynamic API/seed provisioning per run with unique correlation prefixes and idempotent cleanup | Static pre-seeded accounts modified by concurrent suites |
| System / Load | Dedicated synthetic volume generator matching production cardinality and skew | Production dumps without anonymization |

## Factories and Builders vs Static Fixtures

- **Prefer Factories / Builders** for domain entities and API payloads:
  - Express intent clearly at the call site (override only the fields that drive the test assertion).
  - Centralize schema changes so adding a required field updates one builder instead of dozens of JSON files.
- **Reserve Static Fixtures** for golden contract payloads, binary file parsing inputs, parser edge cases, and versioned migration snapshots.

## Synthetic Boundary and Edge-Case Datasets

Systematically generate datasets covering high-defect input classes:

- **Equivalence Partitions & Boundaries:** `min - 1`, `min`, `min + 1`, `max - 1`, `max`, `max + 1`, zero, negative values, floating-point precision limits, integer overflow (`2^31`, `2^53`, `2^63`).
- **Empty & Structural Extremes:** `null`, `undefined`, empty string `""`, whitespace-only strings, empty collections `[]` / `{}`, single-element collections, deeply nested payloads, oversized strings/payloads.
- **Encoding & Localization:** Multi-byte UTF-8, emojis, combining diacritics, right-to-left scripts, SQL/JSON/HTML/CSV special characters (`'`, `"`, `\`, `\0`, `\r\n`, `,`), case-folding edge cases.
- **Temporal & Calendar Edge Cases:** UTC vs local timezone offsets, Daylight Saving Time spring-forward (non-existent hour) and fall-back (ambiguous hour), leap day (`Feb 29`), month-end rollovers (`Jan 31 + 1 month`), year boundaries, epoch `0`.
- **State & Cardinality Skew:** Duplicate keys, out-of-order timestamps, orphan foreign references, hot partitions, skewed distributions in pagination/sorting.

## Determinism Controls

- **Time:** Inject a controllable clock interface or freeze time in tests; never assert against live `now()` when testing expiration, TTLs, billing cycles, or scheduling.
- **Randomness:** Seed pseudo-random generators explicitly and log the seed on failure so any randomized or property-based test failure is 100% replayable.
- **Identifiers:** Generate unique namespaced IDs (UUIDs or run-scoped prefixes) when uniqueness is required, or deterministic stub IDs when asserting serialized output.
- **Ordering:** Avoid asserting unstable iteration order on sets, maps, or un-ordered SQL queries; sort deterministically or verify explicit `ORDER BY` clauses.

## Teardown and State Cleanup

- Use framework teardown hooks (`finally`, `defer`, `pytest` fixtures with `yield`, JUnit `@AfterEach`) so cleanup runs even when assertions throw.
- Verify teardown leaves zero leaked temp files, background processes, open sockets, or dangling DB connections.
- For E2E suites where teardown can be interrupted by crashes, tag test entities with a run-scoped prefix and TTL so scheduled sweepers purge orphaned data.

## Privacy and Credential Hygiene

- Never read or copy workspace or target credential files (`**/credentials`, `**/*.properties`, `**/cookie`) into test fixtures.
- Use synthetic RFC-reserved domains (`example.com`, `example.org`), synthetic phone/email formats, and clearly marked dummy tokens/keys (e.g., `dummy-test-token-not-secret`).
- Verify test logs and failure snapshots redact authorization headers, cookies, and session tokens.
