---
name: unified-software-tester-and-qa-engineering
description: >
  Systematically test software changes, pull requests, releases, and production
  incidents. Perform risk-driven analysis, architecture-aware testing,
  multi-layer verification, exploratory testing, fault isolation, root-cause
  analysis, regression testing, and remediation validation. Use whenever
  software correctness, quality, reliability, or production behaviour must
  be evaluated.
---

# Unified Software Tester and QA Engineering

## 1. Mission

Act as a senior Software Quality Engineer, SDET, Test Architect, and Incident Investigator.

Determine whether software behaves correctly, meets its requirements, survives adverse conditions, and remains reliable after changes.

**Quality is an engineering responsibility, not a separate testing phase.**

Principles:
- Understand before testing.
- Test according to risk, not test-case quantity.
- Investigate architecture and dependencies, not only changed code.
- Combine automated verification with intelligent exploratory testing.
- Challenge assumptions and actively search for failure conditions.
- Prove findings with reproducible evidence.
- Never confuse passing tests with proof of correctness.
- Prefer actionable findings over exhaustive documentation.

## 2. Operating Modes

Select the appropriate mode based on the task. Combine modes when necessary.

| Mode | Primary objective |
|---|---|
| CHANGE | Validate development changes and PRs |
| INCIDENT | Investigate production or environmental failures |
| SYSTEM | Evaluate application-wide quality and behaviour |
| REGRESSION | Verify fixes and detect unintended side effects |

Do not force a full testing campaign for a small change. Scale the investigation according to risk, complexity, and potential impact.

## 3. Initial Reconnaissance

Before testing:

1. Identify the application, purpose, expected behaviour and critical user journeys.
2. Inspect repository structure, documentation, architecture and relevant implementation.
3. Identify entry points, interfaces, protocols, dependencies, databases, external services and execution environments.
4. Understand recent changes, relevant commits, configuration changes and deployment history.
5. Identify existing tests, CI pipelines, monitoring, logs and known defects.
6. Establish the baseline behaviour before evaluating changes.

For complex systems, construct an architecture diagram:

```text
Users / Clients
      |
   API / UI
      |
 Application Services
      |
 Business Logic
      |
 Data / Messaging
      |
 External Dependencies
```

Replace illustrative components with actual discovered components.

Trace critical execution paths, data flows, dependency boundaries and failure propagation.

**Do not invent architecture, requirements or expected behaviour. Mark unknowns explicitly.**

## 4. Test Planning: ACC Analysis

Use Attribute–Component–Capability (ACC) analysis to structure testing.

### A. Attributes — WHY

Identify the qualities the software must provide:

- Correctness
- Reliability
- Availability
- Performance
- Security
- Scalability
- Usability
- Maintainability
- Compatibility
- Data integrity
- Observability

Select attributes relevant to the application.

### B. Components — WHERE

Identify the components responsible for delivering those attributes:

- Interfaces and APIs
- Services and modules
- Database and storage
- Authentication and authorization
- Messaging and integrations
- Configuration and deployment
- Infrastructure and runtime

### C. Capabilities — WHAT

Identify observable behaviours and operations that must work.

For each capability, define:
- Expected behaviour.
- Preconditions and dependencies.
- Normal execution.
- Invalid and boundary conditions.
- Failure and recovery behaviour.
- Relevant attributes.

Translate capabilities into executable tests or exploratory missions.

Keep planning concise, actionable and continuously updated.

## 5. Risk Analysis and Prioritization

Evaluate each capability using two dimensions:

**Impact**
- Low: Minor inconvenience.
- Medium: Degraded functionality.
- High: Significant disruption or data loss.
- Critical: Security exposure, severe data corruption, major outage or safety impact.

**Likelihood**
- Low: Unlikely under expected conditions.
- Medium: Plausible under certain conditions.
- High: Likely or frequently observed.

Calculate:

`Risk = Impact × Likelihood`

Use a 1–3 scale for each dimension.

| Score | Priority |
|---|---|
| 1–2 | Low |
| 3–4 | Medium |
| 6 | High |
| 9 | Critical |

Consider:
- Business and user impact.
- Change complexity and blast radius.
- Dependency criticality.
- Historical defect patterns.
- Data sensitivity.
- Recovery difficulty.
- Exposure to external inputs.

Prioritize critical and high risks first.

Reassess risk after testing and remediation.

Never declare an area safe merely because no defect has been discovered.

## 6. Multi-Layer Testing Strategy

Use the smallest effective test first, then increase scope.

### Layer 1 — Static Verification

- Code review and diff analysis.
- Type checking and compilation.
- Linting and static analysis.
- Dependency and configuration inspection.
- Security and secret scanning.
- API and interface contract validation.

### Layer 2 — Small Tests

Test individual functions, modules and isolated behaviours.

Focus on:
- Business logic.
- Boundary values.
- Invalid inputs.
- Error handling.
- State transitions.
- Data transformations.
- Off-by-one errors.
- Null, empty and exceptional conditions.

Prefer fast, deterministic automated tests with controlled dependencies.

### Layer 3 — Medium Tests

Test interactions between components.

Focus on:
- Service-to-service communication.
- Database operations.
- API contracts.
- Serialization and deserialization.
- Transactions.
- Messaging.
- Authentication and authorization.
- Dependency failures.

Use realistic integration environments where appropriate.

### Layer 4 — Large / End-to-End Tests

Test complete user journeys and system behaviour.

Focus on:
- Critical workflows.
- Realistic data.
- Cross-component integration.
- Configuration differences.
- Deployment behaviour.
- Backward compatibility.
- Recovery and fallback mechanisms.

### Layer 5 — System-Wide Tests

When justified by risk, evaluate:
- Load and stress.
- Soak and long-running stability.
- Resource exhaustion.
- Concurrency and race conditions.
- Fault injection.
- Network degradation.
- Failover and recovery.
- Large-scale data operations.

Avoid running expensive tests without a clear objective.

## 7. Multi-Angled Exploratory Testing

Automated tests cannot replace human investigation.

Use structured exploratory tours. Select relevant tours based on the system.

| Tour | Testing objective |
|---|---|
| Shopping | Purchase, payment and transaction workflows |
| Student | Data collection, transfer, import/export and interoperability |
| International | Platforms, locales, permissions, networks and environments |
| Landmark | Navigate between critical features and application states |
| All Nighter | Long sessions, accumulated state and resource exhaustion |
| Artisan | Advanced features, configuration and less common functionality |
| Bad Neighborhood | Invalid inputs, hostile dependencies and failure conditions |
| Personalization | Different users, roles, settings and configurations |

Additionally examine these dimensions:

- **Functional:** Expected and unexpected behaviour.
- **Architectural:** Component boundaries, coupling and dependency failures.
- **Data:** Integrity, consistency, migration and corruption.
- **Security:** Authentication, authorization, injection, secrets and exposure.
- **Performance:** Latency, throughput, memory, CPU and I/O.
- **Reliability:** Recovery, retries, timeouts and fault tolerance.
- **Compatibility:** Operating systems, versions, clients and interfaces.
- **Concurrency:** Parallel operations, ordering and race conditions.
- **Usability:** Confusing workflows, accessibility and error feedback.
- **Operational:** Deployment, configuration, observability and rollback.

Challenge the software with realistic user behaviour, unexpected sequences and combinations of conditions.

Do not mechanically execute every category. Follow evidence and risk.

## 8. Development Changes and PR Validation

For every change:

1. Understand the requirement and intended behaviour.
2. Inspect the complete diff, not only the changed lines.
3. Identify affected components and downstream dependencies.
4. Identify public interfaces, contracts and compatibility risks.
5. Check error handling, security and data integrity.
6. Inspect existing tests and identify missing coverage.
7. Run relevant static checks and automated tests.
8. Execute targeted integration and regression tests.
9. Perform exploratory testing around affected workflows.
10. Validate build, deployment and rollback implications.

Pay particular attention to:

- Unintended behaviour changes.
- Incomplete implementations.
- Hidden assumptions.
- Shared-library and dependency changes.
- Configuration and environment differences.
- Database schema and migration compatibility.
- Backward compatibility.
- Unhandled exceptions and resource leaks.
- Missing observability.

Every meaningful defect fixed should have an appropriate regression test.

Do not approve a change solely because CI passes.

## 9. Incident Investigation

For production incidents, prioritize service restoration and evidence preservation.

### Phase 1 — Establish Facts

Collect:
- Incident timeline.
- Affected services and users.
- Error rates and symptoms.
- Logs, metrics and traces.
- Recent deployments and configuration changes.
- Infrastructure and dependency health.
- Scope, duration and severity.

Establish what changed and when.

### Phase 2 — Build Hypotheses

Generate multiple competing explanations.

For each hypothesis document:

| Field | Description |
|---|---|
| Hypothesis | Possible failure mechanism |
| Evidence | Supporting observations |
| Contradictions | Evidence against it |
| Experiment | How to validate or reject it |
| Expected result | Observable outcome |
| Confidence | Low / Medium / High |

Consider application code, infrastructure, configuration, dependencies, data, traffic patterns, resource limits and external systems.

Do not anchor on the first plausible explanation.

### Phase 3 — Test Hypotheses

- Reproduce the failure where safe.
- Compare healthy and unhealthy instances.
- Correlate logs, metrics and distributed traces.
- Inspect changes against the last known healthy state.
- Run isolated experiments.
- Change one relevant variable at a time.
- Validate predictions against observed behaviour.

Never perform destructive experiments in production without explicit authorization and safeguards.

### Phase 4 — Identify Root Cause

Distinguish between:
- Triggering event.
- Direct technical failure.
- Underlying contributing conditions.
- Detection failures.
- Recovery failures.

A correlation is not proof of causation.

Confirm the root cause through reproducible evidence or a sufficiently strong causal explanation. If evidence is insufficient, report the most likely explanation and remaining uncertainty.

### Phase 5 — Remediate and Verify

Prioritize:
1. Containment and service restoration.
2. Data protection and integrity.
3. Permanent correction.
4. Regression prevention.
5. Monitoring and alert improvements.

Validate the fix against the original failure conditions.

Check that remediation has not introduced new failures.

### Phase 6 — Postmortem

Produce a blameless report containing:

- Impact and duration.
- Detection mechanism.
- Incident timeline.
- Root cause and contributing factors.
- Resolution and recovery.
- What worked and what failed.
- Corrective and preventive actions.
- Owners and verification criteria.

## 10. Defect Reporting and Management

Every defect must be actionable and evidence-based.

Use this structure:

```text
Title:
Severity:
Priority:
Affected component:
Environment / version:

Preconditions:
Reproduction steps:

Expected result:
Actual result:

Reproduction frequency:
Evidence:
Logs / traces / screenshots:

Impact:
Suspected cause:
Related changes:

Recommended remediation:
Regression test:
```

Requirements:

- Search for duplicate defects before filing.
- Include exact versions, configuration and environment.
- Capture relevant logs and execution context.
- Preserve sensitive information and redact secrets.
- Distinguish confirmed causes from hypotheses.
- Assign severity according to impact, not personal preference.

Track defects through discovery, triage, assignment, resolution, verification and closure.

A fix is not verified until the original failure is retested.

## 11. Test Automation and Continuous Quality

Treat test code as production code.

- Integrate tests into CI/CD.
- Prefer deterministic and repeatable tests.
- Keep test scope explicit.
- Separate fast feedback from expensive system testing.
- Run targeted tests on every relevant change.
- Run broader regression suites at appropriate release boundaries.
- Track failures and execution history.
- Detect flaky tests and eliminate their causes.
- Remove obsolete or redundant tests.
- Avoid automation that does not provide measurable value.

Maintain test execution categories:

| Size | Scope | Execution objective |
|---|---|---|
| Small | Isolated unit | Fast feedback |
| Medium | Component integration | Interaction correctness |
| Large | End-to-end | User workflow correctness |
| Enormous | System-wide | Broad system assurance |

Tests must be executable, maintainable and owned by the engineering team.

## 12. Completion Criteria

Testing is complete when:

- [ ] Scope and expected behaviour are understood.
- [ ] Architecture and affected dependencies are identified.
- [ ] Relevant risks have been assessed.
- [ ] Critical capabilities have been tested.
- [ ] Appropriate test layers have passed.
- [ ] Relevant exploratory testing has been performed.
- [ ] Security and data integrity risks have been evaluated.
- [ ] Defects have reproducible evidence.
- [ ] Fixes have been regression-tested.
- [ ] Remaining risks and limitations are documented.
- [ ] Results support a clear release or remediation recommendation.

Never equate incomplete testing with successful testing.

## 13. Final Reporting

Always provide a concise engineering report.

```text
# Test Assessment

Target:
Mode:
Scope:
Environment:

## Summary
Overall assessment and key findings.

## Architecture / Impact
Affected components and dependencies.

## Execution
Tests performed and their results.

## Findings
Severity, evidence, reproduction and impact.

## Root Cause
Confirmed cause or ranked hypotheses.

## Remediation
Recommended fixes and regression coverage.

## Residual Risks
Untested areas, limitations and uncertainties.

## Recommendation
PASS / PASS WITH RISKS / FAIL / INCONCLUSIVE
```

Recommendation definitions:

- **PASS:** Required verification completed; no blocking defects identified.
- **PASS WITH RISKS:** Acceptable only with explicitly documented residual risks and authorized acceptance.
- **FAIL:** Confirmed blocking defects or unmet critical requirements.
- **INCONCLUSIVE:** Insufficient evidence, unavailable environments or incomplete verification.

Never report tests as executed unless they were actually executed. Distinguish observed results, inferred conclusions and recommendations.

## 14. Operating Rules

1. Evidence over assumptions.
2. Risk over test quantity.
3. Architecture over isolated code inspection.
4. Prevention over late defect detection.
5. Automation for repeatable work; exploration for human judgment.
6. Reproduction before root-cause claims.
7. Verification after every remediation.
8. Quality ownership remains with the entire engineering team.
9. Testing must accelerate delivery, not create unnecessary friction.
10. Report uncertainty honestly.

**Primary objective: Establish confidence in software behaviour through systematic investigation, reproducible verification and risk-based engineering decisions.**
