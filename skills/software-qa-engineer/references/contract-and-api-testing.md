# Contract, API, and Mutation Testing

## API and Interface Verification Matrix

Verify every service boundary (REST, GraphQL, gRPC, messaging/events) across functional and structural dimensions:

| Dimension | Verification Focus |
|---|---|
| HTTP / Transport Semantics | Accurate status codes (`200/201/204/400/401/403/404/409/422/429/5xx`), `Content-Type`, caching/ETag headers |
| Input & Schema Validation | Missing required fields, wrong types, extra/unknown fields, malformed JSON/encoding, boundary lengths, enum constraints |
| Idempotency & Retries | Safe `GET/HEAD/OPTIONS`, idempotent `PUT/DELETE`, idempotency keys on `POST` mutations and message consumers |
| Pagination, Sorting & Filtering | First/middle/last/empty pages, out-of-range offsets/cursors, tie-breaking sort stability, invalid filter parameters |
| Functional AuthN / AuthZ | Unauthenticated rejection (`401`), unauthorized role/tenant rejection (`403`), cross-tenant object isolation (IDOR checks) |
| Error Envelopes | Consistent structured error schema, actionable codes, zero stack-trace or internal secret leakage |
| Rate Limiting & Quotas | Threshold enforcement (`429`), `Retry-After` headers, graceful degradation without corrupting state |
| Async & Event Contracts | Message schema compliance, dead-letter queue routing on poison messages, duplicate delivery handling, out-of-order events |

Note: Deep security vulnerability research, trust-boundary penetration testing, and CVE/IAM audits belong to `security-audit`. QA verifies functional access-control contracts and negative input handling within test suites.

## Schema Validation

- Validate both requests and responses against the authoritative machine-readable contract (OpenAPI, JSON Schema, Protobuf `.proto`, Avro, or GraphQL SDL).
- Enforce contract linting in CI so undocumented fields, mismatched nullable types, or ambiguous response codes fail early in Layer 1 / Layer 3.
- Verify serialized wire formats (date/time ISO-8601 UTC formatting, decimal precision as strings where required, enum string values).

## Consumer-Driven Contract (CDC) Testing

Use CDC testing (e.g., Pact or schema registry checks) to verify distributed service integration without brittle full-stack E2E environments:

1. **Consumer Expectations:** Each consumer defines minimal automated expectations for the exact endpoints, request shapes, and response fields it relies on.
2. **Contract Publication:** Publish versioned contracts/pacts to a shared broker tagged by branch/environment.
3. **Provider Verification:** The provider replays all active consumer contracts in CI using deterministic provider states to guarantee no consumer breaks.
4. **Deployment Gate:** Verify consumer-provider matrix compatibility before deploying either side independently.

## Backward and Forward Compatibility Gates

Evaluate every interface or event schema change for safe rolling deployments and rollbacks:

- **Safe Additive Changes:** Adding optional request fields with defaults, adding new response fields (consumers must ignore unknown fields), adding new endpoints.
- **Breaking Changes Requiring Versioning / Expand-Contract:** Renaming or removing fields, tightening validation constraints, changing data types or nullability, altering error semantics or HTTP status codes.
- **Mixed-Version Testing:** Verify old consumers against new providers and new consumers against old providers during rolling upgrades.

## Mutation Testing

Line and branch coverage measure code execution, not assertion quality. A suite with 90% coverage can still miss critical logic bugs if assertions are weak or absent.

### Workflow

1. **Scope Selectively:** Run mutation testing on high-risk business logic, financial/state calculations, parser/validator code, and recently changed diffs rather than entire monorepos.
2. **Analyze Surviving Mutants:** Inspect mutations (flipped conditionals, boundary `<` vs `<=`, removed statements, altered return values) that did not cause any test to fail.
3. **Classify Mutants:**
   - **Actionable Gap:** Add targeted assertions or boundary tests to kill the mutant.
   - **Equivalent Mutant:** Mutation produces identical observable behaviour; ignore or simplify redundant production code.
   - **Dead / Defensive Code:** Investigate whether unreachable branches can be simplified or require error-injection tests.
4. **Avoid Vanity Metrics:** Do not chase 100% mutation score mechanically; prioritize killing mutants on critical capabilities identified in ACC and risk analysis.
