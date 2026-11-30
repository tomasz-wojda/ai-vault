# Defect Reproduction and Remediation Verification

## Scope and Cross-Skill Handoff

Live production outages, active alert triage, telemetry queries, blast-radius containment, `SRE.log` updates, and blameless postmortems belong exclusively to `sre-incident-investigation` (Layer 6, governed by R-30/R-31/R-32).

`software-qa-engineer` owns non-production defect isolation, deterministic reproduction, automated regression test authoring, and remediation verification:

- **Outbound to SRE:** If an issue involves active production impact, elevated 5xx/latency alerts, pod crashes, or live production diagnostics, stop QA reproduction and hand off to `sre-incident-investigation`.
- **On request after SRE / Jira:** Once `sre-incident-investigation` establishes a root cause or corrective action (or `jira-worklog-processor` tracks a defect ticket), `software-qa-engineer` converts the trigger into a deterministic automated test and verifies the remediation before release. Neither skill invokes this one.

## 4-Stage QA Verification Workflow

### Stage 1 — Defect Intake and Trigger Extraction

Extract exact failure inputs from the ticket, PR, or post-incident report:
- Component, commit SHA or release version, and runtime environment/configuration.
- Input payloads, sequence of state transitions, concurrency conditions, or boundary values that triggered the failure.
- Expected behaviour (specification, contract, or invariant) versus observed defective behaviour.
- Confirmed root cause vs open hypotheses (never present an unverified guess as confirmed).

### Stage 2 — Deterministic Non-Production Reproduction

Reproduce the defect in an isolated local, ephemeral, or staging environment before evaluating any fix:
1. Match relevant configuration flags, dependency versions, schema state, and locale/timezone settings without copying raw production PII or secrets.
2. Strip away unrelated steps until only the minimal reproducible input and precondition set remains.
3. Measure reproduction reliability (always, intermittent under concurrency, or environment-specific). If intermittent, apply stress-loop repetition (`N=20..100`) or inject deterministic timing/clocks to make failure reliable.
4. Capture reproducible evidence: exact command, minimal fixture/input, stack trace, sanitized logs, and assertion diff.

### Stage 3 — Red-to-Green Regression Test Authoring

Every confirmed bug fix must be guarded by a permanent automated test at the lowest effective layer:
- **Red (Pre-Fix):** Write an automated test (Small unit, Medium integration/contract, or Large E2E) that executes the minimal trigger and fails with the exact defect signature against unpatched code.
- **Verify Failure Mode:** Confirm the test fails for the right reason (assertion mismatch or uncaught fault), not due to setup/fixture errors.
- **Green (Post-Fix):** Apply or check out the developer patch and confirm the new regression test passes deterministically across repeated runs.
- **Avoid Over-Mocking:** Do not mock the defective interaction itself; mock only out-of-scope external boundaries.

### Stage 4 — Remediation Verification and Blast-Radius Qualification

A passing unit test does not prove safe remediation. Before approving a fix:
1. **Direct Verification:** Confirm the original reproduction scenario and new regression test pass on the target build artifact.
2. **Boundary & Variant Probing:** Test adjacent inputs, reversed ordering, empty/null variants, and parallel invocations around the patched code path to ensure the fix addresses the defect class rather than one narrow input.
3. **Blast-Radius Regression:** Execute impacted module suites, contract checks, and downstream consumer workflows to detect unintended side effects.
4. **Upgrade / Rollback Compatibility:** If the fix modifies schema, serialized payloads, cache keys, or configuration, verify mixed-version compatibility and clean rollback behaviour.

## Standardized Defect Reporting

Search existing defect trackers for duplicates before filing. Redact all secrets, tokens, and customer PII.

```text
Title: <concise symptom and component>
Severity: Critical | High | Medium | Low
Priority: P0 | P1 | P2 | P3
Component / Version: <module, service, commit SHA or build tag>
Environment: <local / CI / staging, OS, runtime, relevant flags>
Related Ticket / Incident: <Jira key or SRE incident key, if any>

Preconditions:
- <minimal required state and configuration>

Reproduction Steps:
1. <exact deterministic step or command>
2. <input payload or action>

Expected Result: <documented requirement or invariant>
Actual Result: <observed failure, error code, or wrong state>
Reproduction Rate: <e.g., 10/10 runs or 3/20 under concurrency>

Evidence:
- <minimal sanitized log excerpt, stack trace, or assertion diff>

Failure Analysis:
- Trigger & Failing Layer: <confirmed trigger vs hypothesis>
- Blast Radius: <affected callers, workflows, or data>

Recommended Remediation & Regression Guard:
- <fix scope and target layer for automated regression test>
```

## Severity vs Priority Rubric

| Level | Severity (Technical Impact) | Priority (Fix Urgency) |
|---|---|---|
| Critical / P0 | Data corruption/loss, security boundary bypass, total core-flow outage | Immediate stop-ship / hotfix |
| High / P1 | Major workflow broken with no viable workaround; severe degradation | Must fix before release |
| Medium / P2 | Non-critical feature defect or major defect with documented workaround | Schedule in current/next sprint |
| Low / P3 | Cosmetic, minor UX friction, or edge-case polish | Backlog |

## Defect Lifecycle Verification Rules

- Never mark a defect closed solely on code review or CI pass of unrelated tests.
- Distinguish observed reproduction evidence, inferred failure analysis, and remediation recommendations.
- If a fix cannot be reproduced or verified due to missing environment parity, report `INCONCLUSIVE` and state the exact verification gap.
