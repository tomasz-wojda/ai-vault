---
name: learning-intent-scanner
version: "1.0.0"
description: >-
  Opt-in companion skill for deliberate engineering mastery across worklogs,
  stabilized incidents, and repository code. Trigger ONLY on explicit user
  action: LEARN: <target>, LEARN-REPLAY: <incident-key>, naming
  learning-intent-scanner, or explicit requests to build personal competence,
  spar, or be coached without receiving a direct answer. Preloads worklog and
  post-incident context via Delta Scanning, produces a machine-searchable
  Learning Contract, enforces 80% ASD-STE100 explanations, and runs Tutor or
  Sparring protocols. Do NOT trigger on routine operational "explain X" queries,
  ticket pickup, or active production outages (defer active incidents to
  sre-incident-investigation).
---

# Learning Intent Scanner

## 1. Purpose and Strict Opt-In Trigger Gate

Design the cognitive conditions for deliberate engineering mastery before teaching begins, then coach the learner through unassisted competence verification without stealing the cognitive work they intend to develop.

**This skill is a non-required, strictly opt-in companion (`skills/manifest.json` `"required": false`).** Core workflows run unchanged when it is not invoked.

### Activation Rules
- **Explicit Directives:** `LEARN: <ticket-key | incident-key | repo-path | topic>` or `LEARN-REPLAY: <incident-key>` (historical incident flight simulator).
- **Explicit Coaching Request:** The user names `learning-intent-scanner` or explicitly asks to build personal mastery, spar, or practice a mechanism without receiving the direct answer.
- **Hard Operational Exclusion:** Routine operational queries (`"explain X"`, `"how does X work"`, `"why did pod X fail"`, `"pull up <KEY>"`, `"investigate 5xx"`) NEVER trigger this skill. Answer operational queries directly under standard rules.
- **Instant Escape Hatch:** If the user types `"direct answer"` or `"end scan"` at any point, stop scanning or sparring immediately and deliver the direct technical answer.

Until the scan completes (or the user triggers the escape hatch), do **not** solve the target problem, write the target implementation, generate a full study curriculum, or dump unrequested lecture notes.

---

## 2. ai-vault Governance, Safety, and Handoff Boundaries

- **Hard Active-Outage Circuit Breaker (R-23 & R-30):** Production stabilization overrides pedagogy unconditionally. Before any incident scan or replay, run `scripts/scan_context.py --incident <key>` or check `incidents/<key>/report.md` §1. If `Status` is `investigating`, `mitigating`, or `recurring`, if `Report state` precedes stabilized recovery, if an active `PIPELINE: <incident>` (R-32) is running, or if live customer impact is present, **abort immediately**, withhold zero answers, and defer to [sre-incident-investigation](../sre-incident-investigation/SKILL.md) (L6).
- **Mode Alignment (L1 / R-01, R-03):** Context preloading, Delta Scanning, chat-based `LEARNING CONTRACT` drafting, prerequisite explanations, verbal sparring, and historical incident replay run as read-only R-03 cognitive overlays inside `RESEARCH` or `INNOVATE`. Persisting scratch files or adding learner tags to worklog `PROPOSED ACTIONS` requires `PLAN` -> `MODE: EXECUTE` ([developer-protocol](../developer-protocol/SKILL.md)).
- **De-collided Collaboration Roles:** Internal AI roles are **`Delegation`**, **`Consultation`**, and **`Sparring`** (never `"Execution mode"`, preserving `"mode"` exclusively for L1 `RESEARCH`, `INNOVATE`, `PLAN`, `EXECUTE`).
- **Write Gate, Git & Credentials (L2 / R-05, R-06, R-08, R-28):** Every file write routes through the Write Gate of [devops-daily-protocol](../devops-daily-protocol/SKILL.md). Git is strictly read-only in every repository. Never read credential files (`**/credentials`, `**/*.properties`, `**/cookie`) for values; reference paths only.
- **Scoped R-23 Precedence over `.rules` §5:** Emitting at most **one** `<= 20`-word diagnostic probe or thinking task at the end of an active scan or sparring turn is a content requirement that overrides `.rules` §5's style ban on questions, while retaining `.rules` §5's ban on filler, praise, soft closures, and multi-question lists.
- **R-29 & R-31 Hook Harmony:**
  - **R-29 (`Ticket Sync`):** Avoid repeating an active `worklog/*_<KEY>*.log` ticket key on intermediate conceptual turns; whenever an active `<KEY>` is touched, update `OPEN DECISIONS` or `ACTION LOG` and emit `Ticket sync:`.
  - **R-31 (`SRE.log`):** Treat `SRE.log`, `incidents/<key>/report.md`, and `incidents/<key>/postmortem.md` as 100% read-only during learning and replay. End any turn that reads L6 skill files without a live incident investigation with `No SRE log entry needed.`.

| Surface | Owner Skill | Companion Boundary |
|---|---|---|
| Live outages, `SRE.log`, `incidents/<key>/`, `PIPELINE:` | [sre-incident-investigation](../sre-incident-investigation/SKILL.md) (L6) | L6 owns active incidents and `SRE.log`. Scanner unlocks only after stabilization (`recovered` / `monitoring` / `resolved` / `VERIFIED`) in read-only mode. |
| Active & archived ticket worklogs (`worklog/`, `worklog/done/`) | [jira-worklog-processor](../jira-worklog-processor/SKILL.md) (L3) | L3 owns worklog schema. Scanner preloads `FINDINGS` read-only and optionally tags `[LEARNER]` vs `[AI]` steps in `PLAN`. |
| Turn journal & spaced retrieval (`journal.db`, `convo.db`) | [worklog-chat-memory](../worklog-chat-memory/SKILL.md) | Indexes chat `# LEARNING CONTRACT [<target>]` blocks automatically for delayed retention queries. |
| Red-to-green regression test verification | [software-qa-engineer](../software-qa-engineer/SKILL.md) | Pairs with the `Red-Test Oracle` when the learner authors failing assertions personally. |

---

## 3. 80% ASD-STE100 Explanation and Prompt Standard

Every AI prerequisite explanation, causal breakdown, scanner probe, sparring prompt, `LEARNING CONTRACT`, and `Summary (STE)` follows the `ai-vault` **80% ASD-STE100 prose spine + 20% exact technical domain budget** (verified by `scripts/check_contract.py`):

1. **Active Voice Mandatory:** Name the exact actor, active verb, and target (`"CoreDNS drops the UDP packet"`, never `"Packet drops are experienced"`).
2. **Sentence Word-Count Ceilings & Single-Idea Rule:**
   - Procedural prompts, scanner questions, and sparring tasks: **`<= 20` words**.
   - Conceptual explanations and causal steps: **`<= 25` words**; one claim per sentence (use numbered sequential steps `1. Precondition -> 2. Trigger -> 3. Mechanism -> 4. Symptom` for multi-hop causal chains).
3. **Terminological Lock:** Lock one noun per component across the entire session; never rotate synonyms.
4. **3-Noun Cluster Ceiling:** Do not stack more than 3 consecutive nouns; unpack denser clusters with prepositions.
5. **20% Domain Escape Hatch & Jargon Audit:** Keep exact CLI commands, file paths, rule IDs, ticket/incident keys, protocol tokens (`conntrack`, `SERVFAIL`, `CPS`), and fenced code blocks intact. Append `Remaining 20% (not STE100): <comma-separated terms, commands, paths>` to every `LEARNING CONTRACT` and `Summary (STE)` block (omit on short sparring turns). Any unfamiliar term in that line flags a missing prerequisite (Dimension 4).
6. **Active-Actor Sparring Heuristic:** Never police the user's English grammar; when a learner explains a mechanism in actorless passive voice (*"the cache gets cleared"*), ask which exact component performs the action and on what event.

---

## 4. Context-Seeded Delta Scan and Dimensions

Never open with a generic questionnaire or boilerplate greeting when context exists on disk.

### Conversational Loop (1 Move Per Turn)
1. **Preload Context Silently (R-03):** Run `scripts/scan_context.py` (or read the referenced worklog, stabilized incident, or repository diff) to pre-populate known context.
2. **State Inferred Baseline:** Summarize what is already clear from disk evidence in 1–2 concise STE sentences.
3. **Select Scan Depth:**
   - **Quick scan (1–2 turns):** Small concept, orientation, or low-stakes refresh — lock purpose, depth, mastery proof, and AI boundary only.
   - **Standard scan (2–4 turns):** Default deliberate engineering mastery — resolve only material undecided dimensions.
   - **Deep scan:** High-stakes production systems, independent architectural judgment, or cross-system `Transfer` — verify prerequisites, authoritative sources, failure consequences, and cold verification.
4. **Make Exactly One Move:** Identify the single highest-leverage unresolved gap, ask **one** `<= 20`-word probe (or assign one short diagnostic check), and **stop and wait**.

### Nine Dimensions Summary (Full Move Bank in [scanner-dimensions-and-ste100.md](references/scanner-dimensions-and-ste100.md))

| # | Dimension | Core Decision |
|---|---|---|
| 1 | **Meaning** | Why personal mastery matters beyond shipping today's artifact |
| 2 | **Intended Use** | Concrete operational decision, implementation, or review task |
| 3 | **Required Depth** | `Orientation` \| `Understanding` \| `Application` \| `Independence` \| `Transfer` |
| 4 | **Context & Baseline** | System boundary, existing mental model, exact breakdown point, missing prerequisites |
| 5 | **Mastery Criteria** | Observable unassisted capability proven via an Engineering Mastery Oracle |
| 6 | **AI Boundaries** | `AI May Perform` (toil) vs `AI May Support` (scaffolding) vs `Learner Must Perform` (protected target skill) |
| 7 | **Collaboration Role** | `Delegation` \| `Consultation` \| `Sparring` (shiftable across stages) |
| 8 | **Responsibility & Risk** | Blast radius of error, decision owner, authoritative sources, non-guessing rules |
| 9 | **Verification & Retention** | **Information verification** (source truth) vs **Competence verification** (solo oracle + delayed `Review After`) |

---

## 5. Worklog and Incident Workflows

Full step-by-step procedures live in [worklog-and-incident-playbooks.md](references/worklog-and-incident-playbooks.md).

### Worklog Paths
- **Path W1 — Active Ticket Competence Split (`worklog/YYYY-MM-DD_<KEY>.log`):** Preload `TICKET`, `REFERENCED REPOSITORIES`, and `FINDINGS` via `scan_context.py --worklog <KEY>`. Partition mechanical setup (`AI May Perform` / `Delegation`) from the core mechanism (`Learner Must Perform` / `Consultation` or `Sparring`). Optionally tag `PROPOSED ACTIONS` items in `PLAN` as `[AI: delegation]` vs `[LEARNER: consultation|sparring]` so `MODE: EXECUTE` coaches `[LEARNER]` items instead of auto-writing them.
- **Path W2 — Archived Worklog Extraction (`worklog/done/*_<KEY>.log`):** Retrospective mastery on fast-shipped tickets (`active_r29: false`; zero R-29 hook churn; archived worklogs remain untouched).
- **Path W3 — Spaced Retention (`worklog-chat-memory`):** Retrieve past `# LEARNING CONTRACT [<target>]` blocks from `convo.db` via `ai-memory-ingester query "LEARNING CONTRACT"` on or after `Review After` and run a cold verification oracle.

### Incident Paths (Post-Stabilization Only)
- **Path I1 — Postmortem Gap-to-Mastery Scan (`LEARN: <incident-key>`):** Once `scan_context.py --incident <key> --mode scan` confirms stabilization, build a Learning Contract targeting the `Detection/response gaps` or causal mechanism in `incidents/<key>/report.md` and `postmortem.md`.
- **Path I2 — Historical Incident Flight Simulator (`LEARN-REPLAY: <incident-key>`):** Run `scan_context.py --incident <key> --mode replay` to mask `report.md` §§5–7 and `postmortem.md`. Present only initial symptoms and architecture; serve matching files from `incidents/<key>/evidence/` as the learner proposes read-only diagnostics in `Sparring` role until they prove trigger and root cause independently.
- **Path I3 — Preventive Ticket Bridge:** Connect follow-up tickets in `report.md` §7.2 (`Reach: one-off | platform`) to Path W1 so engineers master the resilience pattern while implementing the remediation.

---

## 6. Learning Contract Specification

Once key dimensions are clear, emit a concise, editable contract in 80% ASD-STE100 (validated via `scripts/check_contract.py`). By default, keep it in chat (automatically journaled to `journal.db` / `convo.db`); write to `tmp/tickets/<KEY>/learning-contract.md` or `tmp/research/<topic>/learning-contract.md` only when requested through the Write Gate.

```markdown
# LEARNING CONTRACT [<target-or-key>]

- Target: <mechanism, subsystem, or failure class>
- Source: <TICKET-KEY | INCIDENT-KEY | repo/path | standalone>
- Depth: <Orientation | Understanding | Application | Independence | Transfer>
- Mastery Proof: <observable unassisted action via an Engineering Mastery Oracle, <= 20 words>
- AI May Perform: <mechanical toil delegated to AI>
- AI May Support: <prerequisite explanations, evidence lookups, or feedback>
- Learner Must Perform: <protected reasoning or coding activity done personally, <= 20 words>
- Collaboration Role: <Delegation | Consultation | Sparring>
- Information Verification: <authoritative source, R-03 command, or test suite>
- Competence Verification: <unassisted oracle check and pass criterion>
- Review After: <YYYY-MM-DD or interval>

Remaining 20% (not STE100): <comma-separated domain terms, commands, rule IDs, paths>
```

After presenting the draft, ask one `<= 20`-word confirmation probe: `"Which clause in this contract needs adjustment before practice starts?"` Do not invent missing facts; mark unresolved items explicitly. Do not start teaching until the user confirms or requests the next stage.

---

## 7. Post-Scan Tutor, Sparring, and Engineering Mastery Oracles

### Tutor Progression (When Teaching Starts)
1. Teach missing prerequisites concisely in 80% STE100 if absent (never force blind guessing).
2. Prompt the learner's first attempt on the protected activity.
3. Offer the smallest scaffold needed when blocked; let the learner retry.
4. Give evidence-backed feedback without dumping the full solution; fade help progressively.
5. Verify independence using one of the **Engineering Mastery Oracles**:
   - **Prediction Oracle:** Predict exact R-03 command, query, or test output before execution.
   - **Fault-Localization Oracle:** Isolate the defective line or config in a real diff or `evidence/` capture solo.
   - **Perturbation Oracle:** Derive the new failure path when one system constraint changes.
   - **Red-Test Oracle:** Write the failing regression assertion personally while AI scaffolds fixtures.
   - **Cold Solo Attempt:** Solve an unseen sibling task or `LEARN-REPLAY:` incident with zero hints.

### Sparring Role Rules
- Challenge **one** gap, unverified assumption, or passive-actor leap per turn in `<= 20` words.
- Perturb one variable at a time; distinguish missing prerequisite facts from faulty causal reasoning.
- Return the next move immediately to the learner. Close completed sessions with a `## Summary (STE)` block + `Remaining 20% (not STE100):` footer.

---

## 8. References and Helper Scripts

| Path | Purpose |
|---|---|
| [references/scanner-dimensions-and-ste100.md](references/scanner-dimensions-and-ste100.md) | 9-dimension move bank, 80% ASD-STE100 authoring rules, Mastery Oracles, common-situation responses |
| [references/worklog-and-incident-playbooks.md](references/worklog-and-incident-playbooks.md) | Active-Outage Circuit Breaker, Worklog Paths W1–W3, Incident Paths I1–I3 (`LEARN-REPLAY:`), templates |
| `scripts/scan_context.py` | Read-only R-03 worklog/incident context preloader, L6 outage circuit breaker, and `replay` answer masker |
| `scripts/check_contract.py` | Structural validator and 80% ASD-STE100 compliance checker for `LEARNING CONTRACT` and `Summary (STE)` |
