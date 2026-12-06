# Cross-Skill Integration Guide

This document establishes the interaction model, handoff protocols, and unified architecture for the six skills in `ai-vault`:

1. `developer-protocol` (Mode Discipline & Execution Safety)
2. `devops-daily-protocol` (Operational Lifecycle Shell & Tool Contracts)
3. `jira-worklog-processor` (Worklog Content Generation & Structuring)
4. `jenkins-pipeline-architect` (CI/CD Pipeline & Scripted Jenkinsfile Patterns)
5. `pr-review-comments` (PR Comment Authoring & Local Remediation)
6. `sre-incident-investigation` (Incident Investigation & SRE.log)

---

## 1. The Skill Stack

Three governing layers, then three specialists invoked by surface rather than
stacked on each other:

```
┌───────────────────────────────────────────────────────────────────┐
│ Layer 1: developer-protocol                                      │
│ Governance & Mode Discipline (RESEARCH → INNOVATE → PLAN → EXECUTE)│
├───────────────────────────────────────────────────────────────────┤
│ Layer 2: devops-daily-protocol                                    │
│ Operational Shell (Day Start → Pickup → Investigation → Done)     │
├───────────────────────────────────────────────────────────────────┤
│ Layer 3: jira-worklog-processor                                   │
│ Content Engine (Header, FINDINGS, SOLUTIONS, ACTIONS, ACTION LOG)  │
├─────────────────────────────────┬─────────────────────────────────┤
│ Layer 4:                        │ Layer 5:                        │
│ jenkins-pipeline-architect      │ pr-review-comments              │
│ CI/CD Specialist                │ PR Comment Specialist           │
│ (Jenkinsfile, CPS, syntax check)│ (comments, suggestions, fixes)  │
├─────────────────────────────────┴─────────────────────────────────┤
│ Layer 6: sre-incident-investigation                               │
│ Incident Specialist                                               │
│ (triage, hypotheses, RCA, SRE.log)                                │
└───────────────────────────────────────────────────────────────────┘
```

L4, L5 and L6 are peers. None constrains another, and a session may activate
any combination of them or none.

### Layer Responsibilities

| Layer | Skill | Owns | Governs |
|-------|-------|------|---------|
| **L1** | `developer-protocol` | Mode state machine (RESEARCH/INNOVATE/PLAN/EXECUTE) | What actions are allowed at any given time |
| **L2** | `devops-daily-protocol` | Tool contracts (JIRA CLI, New Relic operator, kubectl), Write Gate Protocol, prompt.log | When and how tools are invoked, safety enforcement |
| **L3** | `jira-worklog-processor` | Worklog content patterns, worklog.template, PR.log, SRE.log entry format, ticket-pickup.prompt | What goes inside worklog files, content quality |
| **L4** | `jenkins-pipeline-architect` | Jenkinsfile patterns, CPS rules, syntax_check.groovy, postJiraComment | How CI/CD pipelines are structured and validated |
| **L5** | `pr-review-comments` | Evidence bars, concise comment structure, severity calibration, suggested changes, the gated `APPROVE`/`REQUEST_CHANGES` review submission, local remediation, the `POSTED COMMENTS`, `NOT POSTED` and `SUBMITTED REVIEW` blocks of PR.log | How a review finding is proven, worded and anchored on GitHub, which review state follows from it, and how an explicitly requested fix is prepared in the corresponding clone |
| **L6** | `sre-incident-investigation` | Incident triage and impact, architecture-aware hypothesis testing, root-cause assessment, remediation recommendations, the content of each SRE.log entry | How a production incident is investigated from symptom to evidence-backed cause and what each invocation records |

### Inter-Layer Communication Rules

1. **Higher layers constrain lower layers** — L1 mode rules override L2/L3/L4/L5 actions
2. **Lower layers never override higher layers** — L4 and L5 cannot bypass L1 mode restrictions
3. **Sibling layers coordinate via handoffs** — L2↔L3, L2↔L4, L3↔L4, L3↔L5, L2↔L6 and L3↔L6 compose through the rules in section 2, not through direct calls
4. **All write operations route through L2** — L4 pipeline edits and L5 PR.log appends both use L2's Write Gate Protocol; L6 SRE.log appends are the R-31 exception
5. **Specialists do not call each other** — L4, L5 and L6 are peers; where a PR touches pipeline code, L3 sequences them (see 2.12)

---

## 2. Inter-Layer Rules

Thirty-one rules, grouped by the concern they govern. Each states a constraint
that binds at decision time. The skill named as owner holds the canonical
statement of the rule; this document fixes how the layers compose and which rule
wins when two of them collide.

### 2.1 Mode Governance — owner `developer-protocol`

- **R-01** Every action is bound by the current mode. A session starts in RESEARCH, transitions only on the exact phrase `MODE: <name>` except inside an incident pipeline (R-32), and declares the active mode at the start of every response. A lower layer cannot bypass an L1 restriction.
- **R-02** Any deviation from an approved plan reverts to PLAN immediately — a failed syntax check, an unexpected API error, or an executed step that was not in the plan.
- **R-03** Read operations need no mode change and no gate: Jira and New Relic reads, file reads, `kubectl get`, and syntax validation of an unmodified file.
- **R-04** `MODE: EXECUTE` declared without a preceding PLAN is permitted, but the absence of a plan must be stated before acting on it.

### 2.2 Write Routing — owner `devops-daily-protocol`

- **R-05** Every write routes through the Write Gate: file creation and edits, HTTP POST/PUT/DELETE, git operations, Tempo submission, and `--apply` on any framework command. L3 worklog edits, L4 pipeline edits and L5 PR.log appends are not exempt. Ticket sync under R-29 and the SRE.log append and incident directory writes under R-31 are the only exceptions.
- **R-06** The gate's five steps map onto modes — ANNOUNCE, PREVIEW and WAIT belong to PLAN; EXECUTE and VERIFY belong to EXECUTE. User approval does not substitute for `MODE: EXECUTE`. Ticket sync under R-29 skips PREVIEW and WAIT and runs in any mode. So do the SRE.log append and incident directory writes under R-31.
- **R-07** One gate is active at a time. A mode switch mid-gate cancels it, and the operation is re-evaluated in the new mode.
- **R-08** Credential files are referenced by path and never read for their values, in any mode.

### 2.3 Worklog Content — owner `jira-worklog-processor`

- **R-09** Mode gates the analytical sections only: FINDINGS in RESEARCH, PROPOSED SOLUTIONS in INNOVATE, PROPOSED ACTIONS in PLAN, ACTION LOG in EXECUTE. Structural sections — TICKET header, RELATED TICKET, REFERENCED REPOSITORIES, STATUS, TIME LOGGED, DELIVERY STATE — carry no mode restriction and are governed by R-05 alone. Ticket pickup therefore writes the header while in RESEARCH, and closeout writes TIME LOGGED and STATUS while in EXECUTE. Ticket sync (R-29) may also append ACTION LOG entries in any mode. PROPOSED ACTIONS checkbox markers are progress state and may change in EXECUTE and under R-29; item wording, phases and new items remain PLAN.
- **R-10** FINDINGS hold observations only. A fix identified during RESEARCH is held for INNOVATE rather than recorded as a finding.
- **R-11** Output too large for the worklog goes to `worklog/YYYY-MM-DD_<KEY>_<suffix>_raw.log` and is referenced from FINDINGS by path. `_raw.log` files are excluded from `verify` scanning and Tempo correlation.
- **R-12** A plan that modifies an existing script or tool must carry regression test steps for every existing command or feature it touches. Skipping is permitted only with a documented reason, such as execution exceeding 60 seconds.
- **R-13** PR review marks covered checklist items `[~]`, never `[x]`; `[x]` is applied only once the PR merges. Changes outside the plan are flagged, not corrected — correcting them requires INNOVATE. Items that land without a PR are marked `[x]` in EXECUTE with evidence on the line.
- **R-14** One worklog per ticket. Related tickets are linked through RELATED TICKET sections rather than merged. A ticket reopened from `done/` is either copied back or started fresh under a new date prefix, never both.

### 2.4 Pipeline Work — owner `jenkins-pipeline-architect`

- **R-15** Pipeline code is written only in EXECUTE. Creation and modification both pass through PLAN first, including single-line changes and CPS refactoring.
- **R-16** `skills/jenkins-pipeline-architect/scripts/syntax_check.sh` runs after every pipeline edit and is mandatory; failure reverts to PLAN per R-02. `ai-worklog service jenkins syntax-check` is a front end to that same script, not a second implementation, so either entry point discharges this rule. It validates Groovy grammar only, so a pass does not mean the pipeline works — that limitation belongs in the ACTION LOG. The wrapper resolves a JDK at or below the `MAX_JDK` ceiling set in that script; invoking `syntax_check.groovy` directly under a newer JDK fails with `Unsupported class file major version <N>`.
- **R-17** A `vars/*.groovy` change affects every consumer of the shared library and requires regression coverage for all of them within the same change.

### 2.5 Framework Integration — owner `ai-worklog-framework`

- **R-18** `ai-worklog preflight` runs at session start and `preflight --ticket <KEY>` at pickup. BLOCKED halts dependent operations; DEGRADED is reported and work continues.
- **R-19** `ticket prepare` is the source of the worklog history, repositories, delivery paths and preparation gaps handed to L3.
- **R-20** State mutations are previewed in PLAN, applied with `--apply` in EXECUTE, and verified read-only through `delivery status`. `.ai-worklog/state/*.json` is never hand-edited. Ticket sync (R-29) applies its state commands directly in any mode.
- **R-21** Structured JSON leads automation and the worklog leads narrative. Where the two contradict, the contradiction is surfaced rather than silently overwritten. Jira remains the authority on board state.
- **R-22** `closeout report` precedes the Tempo and archival Write Gates. Evidence produced by `diag run` is redacted and referenced by bundle path from FINDINGS or ACTION LOG.

### 2.6 Precedence

- **R-23** Where rules conflict, precedence runs safety, then mode, then content, then style. Concretely: the Write Gate's WAIT step is a safety requirement and is outside the scope of the `.rules` §5 prohibition on questions. A confirmation prompt before a write is mandatory regardless of response-style directives, except for ticket sync under R-29 and the SRE.log append and incident directory writes under R-31.

### 2.7 Runtime Precondition

- **R-24** The `ai-worklog service` operators — `jira`, `jenkins`, `newrelic`, `automox`, `artifactory` — exist only in the Groovy runtime. Under the Python runtime the command is rejected before reaching an operator, with `invalid choice: 'service'`, which removes every L2 tool contract at once. Every other framework command (R-18 to R-22) works under both runtimes. The runtime resolves from `--runtime`, then `AI_WORKLOG_RUNTIME`, then the `runtime` key in `~/.ai-worklog/config.json`, defaulting to `groovy` when no config file exists. Verify with `ai-worklog config runtime` before relying on any tool contract.

### 2.8 PR Comment Authoring — owner `pr-review-comments`

- **R-25** A finding reaches the pull request only once it is proven by a read-only execution, bounded by a statement of what it cannot affect, and measured for how often it fires. A finding failing any of the three goes to chat, never to the PR. Evidence is never produced by mutating the target system; if a proof would require a write, say so and stop.
- **R-26** One concise inline comment per defect, anchored to its line or contiguous line range at the pinned head SHA — re-fetched, since the author may have pushed. Use an applicable one-click suggested change when the complete replacement is addressable in the diff; use a plain replacement and name the limitation when required lines are outside the hunk. A defect recurring across non-contiguous regions is still one comment, not several. Top-level comments listing multiple findings are not used.
- **R-27** L5 contributes the `POSTED COMMENTS`, `NOT POSTED` and `SUBMITTED REVIEW` blocks to `PR.log`; L3 owns the entry format and L2 gates the append, so L5 never redefines the entry. L5's only remote writes to the pull request are proven inline comments and one review per head SHA, submitted through its own Write Gate after every inline comment is verified: `APPROVE` when no Blocker or Regression is unresolved, `REQUEST_CHANGES` otherwise, and nothing — recorded as `WITHHELD` — when the review is incomplete, the head moved, prior evidence is unknown, a comment failed, permission is insufficient, or the reviewer authored the PR. Suspicions never affect the event. L5 never merges, dismisses reviews, or updates the branch. Local remediation is opt-in, resolves and verifies the matching `<workspace>/repos/<owner>-<repository>` clone, and runs only through INNOVATE or PLAN followed by EXECUTE; it stages validated changes but never commits or pushes.

### 2.9 Repository Commit Handoff — owner `developer-protocol`

- **R-28** After EXECUTE file changes, generate one commit handoff per Git repository changed during the current agent generation. Each handoff contains only attributed paths and exactly one `git -C ... add -- ...` command plus one `git -C ... commit` command with a semantic title and one continuous description. Unrelated pre-existing dirt is excluded. Read-only turns, clean repositories, and external-only operations produce no handoff.

### 2.10 Ticket Sync — owner `devops-daily-protocol`

- **R-29** After a turn that touches a ticket with an active worklog — `worklog/*_<KEY>*.log` at the top level, not in `done/` — the agent updates that ticket's worklog and its existing structured state in any mode, without the Write Gate's PREVIEW and WAIT steps. Analytical sections keep the R-09 mode mapping; structural sections, OPEN DECISIONS, BLOCKERS, NEXT ACTION, PROPOSED ACTIONS checkbox markers, the DELIVERY STATE Checklist line and one ACTION LOG entry may be written in any mode. State changes use `ai-worklog state ... --apply` only where `.ai-worklog/state/<KEY>.json` exists. The response ends with a `Ticket sync:` line naming each written section and applied state command, and VERIFY still applies. Worklog creation, `state init`, `closeout.*` state paths, TIME LOGGED, archival to `done/`, Tempo, `PR.log`, repository files and every external write stay fully gated. In Cursor the harness `stop` hook enforces the rule with one follow-up turn per generation for each touched key whose worklog was not edited; a key counts as touched when the user names it in the prompt, when the turn edits its worklog, or when the reply names a key the conversation is already bound to through an earlier prompt or worklog edit.

### 2.11 SRE Incident Investigation — owner `sre-incident-investigation`

- **R-30** A production incident activates L6 alongside L2 and L3; that covers the symptoms listed under L2's Production incidents routine. L6 drives triage, architecture reconstruction, ranked falsifiable hypotheses and the root-cause assessment. L2 supplies every diagnostic through its read-only contracts (R-03), and L3 formats the incident worklog FINDINGS when a worklog exists. Diagnostics never change production state. Remediation follows INNOVATE, PLAN and EXECUTE through L2's Write Gate, and approval from a user or incident commander does not replace `MODE: EXECUTE` (R-06). "Confirmed" requires direct evidence for the mechanism.
- **R-31** Every L6 invocation ends with one entry appended to the workspace-root `SRE.log`, in any mode and without PREVIEW or WAIT. L3 owns the format, L6 the content, and L2 the lifecycle. The entry is written to `incidents/<key>/` and appended only through `append_sre_log.py`, which validates it and never rewrites the file. The same exception covers every write under `incidents/<key>/`: `report.md`, `evidence/`, `artifacts/` and the entry files. Entries carry no secrets, tokens or customer data. A turn that only reads or edits the skill files ends with `No SRE log entry needed.` In Cursor the harness `stop` hook sends one follow-up per generation when the skill was invoked — its `SKILL.md` was read, or the prompt named it — and `SRE.log` did not grow. When `SRE.log` did grow, the same hook runs `check_report.py` on `incidents/<key>/report.md` for every key appended in that generation and sends one follow-up listing the violations.
- **R-32** An incident pipeline starts with `PIPELINE: <ticket, alert or incident key>` and is bound to that one incident key. L6 then advances RESEARCH, INNOVATE and PLAN without `MODE:` phrases, each when its phase gate passes (`check_report.py` for structure, the agent for content), and declares the mode in every response. New evidence that contradicts the root cause returns the pipeline to RESEARCH. It stops at report state PLAN-READY or PLAN-READY-WITH-CONDITIONS, at any user `MODE:` phrase, or when blocked, with the blocker written into report section 9. It never enters EXECUTE; remediation still requires `MODE: EXECUTE` (R-06). The pipeline authorises only R-03 reads and R-31 writes under `incidents/<key>/`; worklog analytical sections keep the R-09 mapping to the current mode, and the SRE.log `Mode:` is the mode at the end of the turn.

### 2.12 Composite Sequences

The rules above compose into three recurring sequences. Each step names the
owning layer.

**Full ticket lifecycle.** L2 preflight (R-18) → L2 fetches the ticket → L3
creates the worklog from `worklog.template` and fills the header (R-09) → L2
investigation tools run, L4 joins for any Jenkins surface → L3 formats FINDINGS
(R-10, R-11) → `MODE: INNOVATE`, L3 writes PROPOSED SOLUTIONS → `MODE: PLAN`,
L3 writes PROPOSED ACTIONS including regression steps (R-12) and any syntax-check
gate (R-16) → `MODE: EXECUTE`, L2 gates each write (R-05) while L3 appends to the
ACTION LOG → L2 runs `closeout report` (R-22), submits Tempo, and archives to
`worklog/done/`.

**PR review.** RESEARCH throughout the analysis. L3 reads PR metadata and diff,
locates the worklog for the ticket key, and compares the diff against PROPOSED
ACTIONS. If the diff touches a Jenkinsfile or `vars/*.groovy`, L4 checks CPS
rules and flags shared-library impact (R-17). L3 then takes two gated writes: the
`PR.log` entry, and the checklist transition to `[~]` (R-13). Where the user asks
for a finding to be raised on GitHub, L5 takes over: it proves the finding against
the live system, anchors one comment per defect at the pinned head SHA (R-25,
R-26), verifies each comment, then submits one gated review whose event follows
the most severe unresolved finding, and contributes its `POSTED COMMENTS`,
`NOT POSTED` and `SUBMITTED REVIEW` blocks to the same `PR.log` entry (R-27).
The analysis itself remains read-only. When the user explicitly asks
for a local fix, L5 carries the proven finding through INNOVATE or PLAN and then
EXECUTE, verifies the corresponding clone and remote, prepares a focused branch
from the pinned PR head, validates and stages only the intended files, and
returns semantic commit metadata without committing or pushing (R-27).

**Incident response.** RESEARCH throughout triage. L6 activates (R-30) and
loads prior `SRE.log` entries for the incident key. L2 runs New Relic, `kubectl`
and catalog-matched `diag` packs on the questions L6's hypotheses pose. Where a
deployment correlates with the alert, L4 inspects the deploying pipeline —
correlation is recorded with its uncertainty, not as cause. L3 opens an incident
worklog with FINDINGS and `_raw.log` companions (R-11) and links the SRE.log
entry. Mitigation then follows the mode sequence from INNOVATE onward. Each L6
invocation ends with its SRE.log entry (R-31).

---

## 3. Data Flow & Workspace Artifact Ownership

```
[User Request]
      │
      ▼
┌───────────────────────────┐
│ developer-protocol        │  <-- Enforces Mode (e.g. RESEARCH)
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐     Reads/Writes     ┌───────────────────────────┐
│ devops-daily-protocol     │ ──────────────────> │ integrations/             │ (JIRA CLI, New Relic operator)
└─────────────┬─────────────┘                      └───────────────────────────┘
              │ Hand-off
              ▼
┌───────────────────────────┐     Reads Template   ┌───────────────────────────┐
│ jira-worklog-processor    │ ──────────────────> │ skills/.../worklog.template│
└─────────────┬─────────────┘                      └───────────────────────────┘
              │ Formats & Saves
              ▼
┌───────────────────────────┐     Appends Audit    ┌───────────────────────────┐
│ worklog/YYYY-MM-DD_*.log  │ ──────────────────> │ prompt.log                │
└───────────────────────────┘                      └───────────────────────────┘
```

### Artifact Ownership Table

| Artifact | Owner (Content) | Owner (Lifecycle) | Read By |
|----------|----------------|-------------------|---------|
| `worklog/YYYY-MM-DD_<KEY>.log` | `jira-worklog-processor` | `devops-daily-protocol` | All skills |
| `worklog/YYYY-MM-DD_<KEY>_raw.log` | `jira-worklog-processor` | `devops-daily-protocol` | `jira-worklog-processor` |
| `worklog/done/*` | (archived) | `devops-daily-protocol` | `jira-worklog-processor` (reopened check) |
| `worklog/tickets.log` | `devops-daily-protocol` | `devops-daily-protocol` | All skills |
| `prompt.log` | All skills (append-only) | `devops-daily-protocol` | All skills |
| `PR.log` | `jira-worklog-processor` (entry format); `pr-review-comments` (`POSTED COMMENTS`, `NOT POSTED`, `SUBMITTED REVIEW`, follow-up blocks) | `devops-daily-protocol` through Write Gates | All skills |
| `SRE.log` | `jira-worklog-processor` (entry format); `sre-incident-investigation` (entry content) | `devops-daily-protocol`, appended under R-31 without PREVIEW or WAIT | All skills |
| GitHub PR review comments | `pr-review-comments` | GitHub | `pr-review-comments` (re-read rather than recalled) |
| GitHub PR review state (`APPROVED`, `CHANGES_REQUESTED`) | `pr-review-comments` | GitHub, through a dedicated Write Gate | `pr-review-comments` (re-read rather than recalled) |
| `worklog.template` | `jira-worklog-processor` | User-maintained | `jira-worklog-processor` |
| `ticket-pickup.prompt` | `jira-worklog-processor` | User-maintained | `jira-worklog-processor` |
| `.ai-worklog/state/<KEY>.json` | `ai-worklog-framework` schema | `devops-daily-protocol` through Write Gates | Daily, delivery, and closeout reports |
| `.ai-worklog/evidence/*` | `ai-worklog-framework` | Runtime workspace | Investigation and delivery routines |
| `.ai-worklog/config.json` | User/workspace | `ai-worklog workspace apply` | Framework commands |
| `syntax_check.groovy` | `jenkins-pipeline-architect` | `jenkins-pipeline-architect` | `jenkins-pipeline-architect` |
| `tmp/tickets/<KEY>/` | `jira-worklog-processor` | `jira-worklog-processor` | All skills |
| `incidents/<key>/` | `sre-incident-investigation` | `sre-incident-investigation`, written under R-31 without PREVIEW or WAIT | `sre-incident-investigation`, `jira-worklog-processor` |
| Jenkinsfiles | `jenkins-pipeline-architect` | Workspace/SCM | `jenkins-pipeline-architect` |
| `vars/*.groovy` | `jenkins-pipeline-architect` | Workspace/SCM | `jenkins-pipeline-architect` |

### Shared Artifact Conflict Rules

1. **`prompt.log`** is append-only — no skill may edit or delete existing entries
2. **Worklog files** — only one skill writes at a time; `devops-daily-protocol` manages file locks via Write Gate sequencing
3. **Template files** (`worklog.template`, `ticket-pickup.prompt`) — agent reads only, user maintains
4. **`_raw.log` files** — excluded from `verify` scanning and Tempo correlation
5. **`SRE.log`** is append-only — entries are added only through `append_sre_log.py`; no skill edits or deletes existing entries

---

## 4. Decision Tree for Skill Activation

When a user prompt is received, evaluate in sequence:

```
                            ┌──────────────────────┐
                            │   User Prompt        │
                            └──────────┬───────────┘
                                       │
                         ┌─────────────▼──────────────┐
                    ┌────┤ Contains Jenkins/CI/CD/     │────┐
                    │YES │ Groovy pipeline keywords?   │ NO │
                    │    └────────────────────────────┘    │
                    ▼                                       ▼
          Activate L4:                          ┌──────────────────────┐
          jenkins-pipeline-architect       ┌────┤ Contains ticket key, │────┐
          + L1 if code mods planned        │YES │ "pick up", "log time",│ NO │
                                           │    │ "work status"?       │    │
                                           ▼    └──────────────────────┘    ▼
                                 Activate L2:                    ┌─────────────────┐
                                 devops-daily-protocol      ┌───┤ Contains MODE:  │───┐
                                 + L3 for worklog content   │YES│ constraint?     │NO │
                                 + L1 for mode governance   │   └─────────────────┘   │
                                                            ▼                          ▼
                                                  Enforce L1:            Activate L1:
                                                  developer-protocol     developer-protocol
                                                  on top of all          lifecycle discipline
                                                  active skills          on target workspace
```

### Activation Matrix Quick Reference

| User Says | L1 | L2 | L3 | L4 | L5 | L6 |
|-----------|----|----|----|----|----|----|
| "what should I work on?" | ✅ RESEARCH | ✅ Day Start | ○ | ○ | ○ | ○ |
| "pick up DEVOPS-123" | ✅ RESEARCH→PLAN | ✅ Ticket Pickup | ✅ Create worklog | ○ | ○ | ○ |
| "investigate the OOM issue" | ✅ RESEARCH | ✅ Investigation | ✅ Format FINDINGS | ○ | ○ | ✅ Triage, hypotheses, SRE.log |
| "PROD 5xx alert on <service>" | ✅ RESEARCH | ✅ Investigation | ✅ Incident worklog FINDINGS | ✅ If a deployment correlates | ○ | ✅ Triage, hypotheses, RCA, SRE.log |
| "the Jenkins build failed" | ✅ RESEARCH | ✅ Investigation | ✅ Format FINDINGS | ✅ Pipeline analysis | ○ | ○ |
| "create a Jenkinsfile for deploy" | ✅ Full cycle | ○ | ○ | ✅ Pipeline creation | ○ | ○ |
| "review PR #45" | ✅ RESEARCH | ○ | ✅ PR Review | ✅ If PR has Jenkinsfile | ○ | ○ |
| "comment finding 2 in <PR URL>" | ✅ RESEARCH | ✅ Gates the PR.log append | ✅ Owns the PR.log entry | ○ | ✅ Prove, author, post | ○ |
| "log 2 hours on DEVOPS-123" | ✅ EXECUTE | ✅ Ticket Done | ✅ Time logging | ○ | ○ | ○ |
| "end of day summary" | ✅ RESEARCH | ✅ Day End | ○ | ○ | ○ | ○ |
| "MODE: PLAN" | ✅ Transition | ○ | ○ | ○ | ○ | ○ |
| "refactor this function" | ✅ Full cycle | ○ | ○ | ○ | ○ | ○ |
| "PR #45 merged" | ✅ EXECUTE | ○ | ✅ Merge follow-up | ○ | ✅ Follow-up outcomes | ○ |

---

## 5. Edge Cases & Conflict Resolution

### 5.1 Conflicting Modes

| Conflict | Resolution |
|----------|------------|
| User requests Write Gate in RESEARCH mode | Deny. Require `MODE: PLAN` before proposing, `MODE: EXECUTE` before performing. |
| User says "just do it" without PLAN | Agent must still propose in PLAN format. "I need to plan this first — switching to PLAN mode." |
| Two skills want to write to same worklog section | Sequenced by Write Gate — only one Write Gate active at a time. |
| User switches mode mid-Write Gate | Cancel current Write Gate. Re-evaluate in new mode. |

### 5.2 Duplicate Worklogs

| Scenario | Resolution |
|----------|------------|
| `worklog/2026-07-28_DEVOPS-123.log` already exists, user picks up same ticket | Warn: "Worklog already exists for today. Continue updating existing file, or create `_v2` suffix?" |
| Worklog in `done/` and `worklog/` for same ticket | `done/` file is stale. Active file in `worklog/` takes precedence. |
| Two worklogs for same ticket, different dates | Both are valid (multi-day work). Cross-reference them in RELATED TICKET section. |

### 5.3 API Limits & Failures

| Failure | Skill | Recovery |
|---------|-------|----------|
| JIRA CLI returns empty/error | `devops-daily-protocol` | Retry once. If still failing, log error in worklog FINDINGS and continue with manual data. |
| Tempo API 401 Unauthorized | `devops-daily-protocol` | Check `integrations/jira/jira.properties`. Surface to user. Do not retry with same token. |
| Tempo API 429 Rate Limited | `devops-daily-protocol` | Wait 60 seconds, retry with exponential backoff (max 3 attempts). |
| New Relic operator returns no data | `devops-daily-protocol` | Log "No NR data available" in FINDINGS. Suggest manual NR UI check. |
| `gh` CLI not authenticated | `jira-worklog-processor` | PR review workflow fails gracefully. Log error, suggest `gh auth login`. |
| `syntax_check` JDK error | `jenkins-pipeline-architect` | JDK newer than the script's `MAX_JDK` ceiling. Suggest running `skills/jenkins-pipeline-architect/scripts/syntax_check.sh`, or setting `JAVA_HOME` to an install at or below it. |
| Artifactory Storage API timeout | `jenkins-pipeline-architect` | Active Choice parameter returns fallback: `["ERROR: timeout", "1.0.0"]`. |
| `append_sre_log.py` rejects the entry | `sre-incident-investigation` | Fix the reported violation in the entry file and rerun; the log is unchanged on failure. |

### 5.4 Prompt.log Conflicts

| Scenario | Resolution |
|----------|------------|
| Long session with 20+ interactions | Each interaction appends independently. Use TAB sub-sections for multi-topic sessions. |
| Session crashes mid-write | `prompt.log` may have incomplete entry. Next session should detect and close the dangling entry. |
| Multiple agent instances write simultaneously | Supported with the memory lock. `record_turn.py` and the sweep take an exclusive lock on `.ai-worklog/locks/_journal.sqlite` while they write; a busy lock fails with exit code 75 and nothing is recorded. Each ticket has its own resume in `worklog-chat/ticket-resume/<KEY>.md`. See `docs/ai-worklog-scaleup-addendum.md` for the per-ticket rules. |

---

## 6. Troubleshooting Guide

### Symptom: Skill Not Activating

```
CHECK 1: Does the user prompt contain trigger keywords?
         └── See Activation Matrix (Section 4)
         
CHECK 2: Is the skill directory mounted or placed in the IDE agent skills path?
         └── E.g., .cursor/skills/<skill-name>/, .agents/skills/<skill-name>/, or global agent configuration
         
CHECK 3: Does SKILL.md have valid YAML frontmatter?
         └── Must start with --- and end with ---
         └── Must have name: and description: fields
```

### Symptom: Write Gate Not Triggering

```
CHECK 1: Is developer-protocol in PLAN or EXECUTE mode?
         └── Write Gates require PLAN to propose, EXECUTE to perform
         
CHECK 2: Is the operation actually a write?
         └── Read operations (JIRA CLI, New Relic operator reads, file reads, kubectl get) bypass Write Gate
         
CHECK 3: Is the agent following the 5-step protocol?
         └── ANNOUNCE → PREVIEW → WAIT → EXECUTE → VERIFY
         └── Missing any step = protocol violation
```

### Symptom: Worklog Sections Not Populating

```
CHECK 1: Is the correct mode active for the target section? (R-09)
         └── Analytical sections are mode-gated:
             FINDINGS → RESEARCH, PROPOSED SOLUTIONS → INNOVATE,
             PROPOSED ACTIONS → PLAN, ACTION LOG → EXECUTE
         └── Structural sections are NOT mode-gated:
             TICKET header, RELATED TICKET, REFERENCED REPOSITORIES,
             STATUS, TIME LOGGED, DELIVERY STATE
             If one of these is not populating, the cause is a missing
             Write Gate (R-05), not the mode
         
CHECK 2: Is worklog.template accessible?
         └── Path: skills/jira-worklog-processor/worklog.template
         
CHECK 3: Is the worklog file path correct?
         └── Pattern: worklog/YYYY-MM-DD_<KEY>.log
         └── Date must be today's date
```

### Symptom: Jenkins Syntax Check Fails

```
CHECK 1: Is an installed JDK at or below the ceiling?
         └── Ceiling is MAX_JDK in scripts/syntax_check.sh; read it there
         └── Groovy cannot read class files from JDKs newer than it supports
         └── macOS: /usr/libexec/java_home -v <ceiling>
         └── Linux: $JVM_SEARCH_PATH (default /usr/lib/jvm)
         └── Any platform: export JAVA_HOME_17 (legacy name, any
             version at or below the ceiling is accepted)

CHECK 2: Is the syntax check accessible?
         └── Wrapper: skills/jenkins-pipeline-architect/scripts/syntax_check.sh
         └── Script:  skills/jenkins-pipeline-architect/scripts/syntax_check.groovy
         
CHECK 3: Is the Jenkinsfile a valid Groovy file?
         └── Check brace matching, string literals, closure syntax
         └── Jenkins DSL methods (node, stage) won't validate locally
```

---

## 7. Version History

| Version | Date | Change |
|---------|------|--------|
| 1.0 | Initial | Basic interaction matrix, data flow, decision tree |
| 2.0 | IMP-03.1 | Full 45-pattern handoff contracts, edge cases, troubleshooting, composite workflows |
| 2.1 | 2026-08-10 | Added ai-worklog preflight, state, diagnostics, daily, and closeout contracts |
| 3.0 | 2026-09-11 | Replaced the 53-pattern matrix with 23 inter-layer rules (R-01..R-23). Corrected the mode/section mapping: structural worklog sections are not mode-gated. Added R-23, fixing the unresolved conflict between the Write Gate's confirmation step and the `.rules` §5 style directive. |
| 3.1 | 2026-09-11 | Removed the hardcoded JDK 17 requirement. The ceiling is `MAX_JDK` in `syntax_check.sh`, which had already moved to 26 while every document still named 17. |
| 3.2 | 2026-09-11 | Added R-24: the `ai-worklog service` operators require the Groovy runtime. Previously undocumented anywhere, so switching to the Python runtime silently removed every L2 tool contract. |
| 3.3 | 2026-09-11 | Documented the Automox operator, implemented in the framework on 2026-09-10 and until now absent from every skill. Added it to R-24's operator list. |
| 3.4 | 2026-09-11 | Documented the Jenkins operator's 15 actions, of which only `credentials` had been described. Noted in R-16 that its `syntax-check` is a front end to this repo's `syntax_check.sh`, not a rival implementation. |
| 3.5 | 2026-09-11 | Added `pr-review-comments` as L5, a peer specialist to L4. New §2.8 with R-25..R-27, PR.log co-ownership in the artifact table, and an activation row. The skill had existed since 2026-09-11 with no layer, no rules and no mention here. |
| 3.6 | 2026-09-21 | Extended L5 with concise production-ready comments, verified one-click suggested changes, and opt-in local remediation in corresponding repos clones without commits or pushes. |
| 3.7 | 2026-09-23 | Added R-28: commit handoffs are generated once per repository and only for paths changed during the current agent generation. Clean and external-only work produces no Git commands. |
| 3.8 | 2026-10-14 | Added R-29: ticket sync updates the active worklog and existing structured state after each turn without PREVIEW or WAIT, in any mode, enforced in Cursor by a harness stop hook. Amended R-05, R-06, R-09, R-20 and R-23 accordingly. |
| 3.9 | 2026-11-26 | Added `sre-incident-investigation` as L6, a peer specialist to L4 and L5. New §2.11 with R-30 and R-31, SRE.log in the artifact table and conflict rules, an L6 activation column, and the incident response sequence routed through L6. Amended R-05, R-06 and R-23 for the R-31 exception. |
| 3.10 | 2026-11-26 | `sre-incident-investigation` 2.0.0: incident files move to `incidents/<key>/` at the workspace root, and R-31 with R-05, R-06 and R-23 extends to every write there. Migration: SRE.log entries gain `Ticket:` on the INCIDENT line, a separate trigger label and evidence type on ROOT CAUSE, the `recovered` status and `none — <reason>` for empty ACTIONS; `append_sre_log.py` rejects the old format and entry files outside `incidents/<key>/`. Existing SRE.log entries are not migrated. |
| 3.11 | 2026-12-04 | `worklog.template` PROPOSED ACTIONS gains the APPROACH plus PHASE 0..n plus CLOSE checklist skeleton and DELIVERY STATE a `Checklist:` progress line. R-09 treats checkbox markers as progress state that may change in EXECUTE and under R-29; R-13 lets items that land without a PR be marked `[x]` in EXECUTE with evidence; R-29 adds checkbox markers and the Checklist line to its any-mode list. |
| 3.11 | 2026-11-27 | `sre-incident-investigation` 2.1.0: added R-32, the incident pipeline that advances RESEARCH, INNOVATE and PLAN on phase gates and never enters EXECUTE; R-01 notes the exception. New `check_report.py` enforces report state, go/no-go and sections 7.1–7.3 per state. `append_sre_log.py` rejects headers more than 15 minutes old and new keys that differ from `Ticket:`, and accepts the `recurring` status. Shared `prom_range.py` and `build_ca_bundle.py` replace per-incident copies. Existing reports and SRE.log entries are not migrated. |
| 3.12 | 2026-11-28 | `sre-incident-investigation` 2.2.0, from the Google SRE book and *Enterprise Roadmap to SRE*: report section 1 gains five lifecycle markers and exit criteria, 7.2 gains Reach and Ticket columns, and `check_report.py` enforces them per state. At VERIFIED the RCA summary becomes `postmortem.md` with a trigger check, SLO impact and lessons learned. New `incident_index.py`, `change_inventory.py`, `error_budget.py` and `lifecycle_metrics.py`, and a new `references/incident-management.md`. R-31: the stop hook also runs `check_report.py` on every report whose key was appended. Existing reports are not migrated. |
