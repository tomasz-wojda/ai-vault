# Worklog and Incident Integration Playbooks

## 1. Active-Outage Circuit Breaker (Incident Safety Invariant)

Safety overrides pedagogy unconditionally (`CROSS_SKILL_INTEGRATION.md` R-23 and R-30). Before running any scan, explanation gate, or sparring move involving an incident or production alert, check the incident state with `scripts/scan_context.py --incident <key>` or by reading `incidents/<key>/report.md` Section 1.

| Incident Signal | Allowed? | Mandatory Action |
|---|---|---|
| `Status: investigating`, `mitigating`, or `recurring` | **BLOCKED** | Abort `learning-intent-scanner`. Defer immediately to `sre-incident-investigation` (L6). Never withhold answers. |
| Active `PIPELINE: <incident>` running (R-32) | **BLOCKED** | Do not interrupt phase gates. Defer unconditionally to L6. |
| Live unmitigated production alert or customer impact | **BLOCKED** | Prioritize triage and stabilization under L6. Queue topic for post-recovery learning. |
| `Status: recovered`, `monitoring`, or `resolved` | **ALLOWED** | Safe for Path I1 (Gap-to-Mastery Scan) and Path I3 (Preventive Ticket Bridge). |
| `Report state: VERIFIED` (with `report.md` / `postmortem.md`) | **ALLOWED** | Safe for Path I1, Path I2 (`LEARN-REPLAY:` Flight Simulator), and Path I3. |

---

## 2. Worklog Playbooks (`worklog/`, `worklog/done/`, `worklog-chat-memory`)

### Playbook W1 — Active Ticket Competence Split (`worklog/YYYY-MM-DD_<KEY>.log`)

Use when an engineer working an active ticket triggers `LEARN: <KEY> <mechanism>` to master an unfamiliar subsystem instead of black-boxing delivery.

1. **Preload Context (R-03 Read):** Run `python3 repos/ai-vault/skills/learning-intent-scanner/scripts/scan_context.py --workspace-root <workspace> --worklog <KEY> --json` (or read the worklog directly). Extract `TICKET` summary, `REFERENCED REPOSITORIES`, `FINDINGS`, and `PROPOSED ACTIONS`.
2. **Delta Scan (1–3 Moves in `RESEARCH` or `INNOVATE`):** State the preloaded baseline in two 80% STE100 sentences. Ask one `<= 20`-word probe at a time to lock `Required Depth` and `AI Boundaries`.
3. **R-29 Ticket Sync Hygiene:**
   - Avoid repeating the literal `<KEY>` token on intermediate conceptual turns when ticket state has not changed, preventing unnecessary R-29 hook churn in Cursor.
   - On turns that bind to or name `<KEY>`, update `OPEN DECISIONS` (while scanning) or append one line to `ACTION LOG` (when the Learning Contract locks or competence verification finishes) and end the reply with `Ticket sync: <sections updated>`.
4. **Checklist Ownership Tagging (Optional `PLAN` -> `EXECUTE` Fusion):**
   - When the engineer wants deliberate practice embedded into ticket execution, tag `PROPOSED ACTIONS` items during `MODE: PLAN`:
     - `[ ] 1.1 [AI: delegation] Scaffold test container and mock fixtures`
     - `[ ] 1.2 [LEARNER: sparring] Implement retry backoff and idempotency guard`
   - During `MODE: EXECUTE`, execute `[AI: delegation]` items normally through the Write Gate, but stop auto-generation on `[LEARNER: consultation|sparring]` items and coach the engineer through their own implementation and verification oracle.
5. **Persistence Choice:**
   - **Default (Zero Write Gate):** Emit `# LEARNING CONTRACT [<KEY>]` in chat; `record_turn.py` journals it into `journal.db` / `convo.db` automatically.
   - **Optional Scratch File:** Only when requested by the user, persist `tmp/tickets/<KEY>/learning-contract.md` through the L2 Write Gate (`PLAN` -> `MODE: EXECUTE`).

### Playbook W2 — Post-Closeout Mastery Extraction (`worklog/done/*_<KEY>.log`)

Use after urgent ticket delivery when AI wrote complex changes under time pressure and the engineer wants retrospective mastery.

1. Run `scan_context.py --worklog <KEY>` — resolves `worklog/done/*_<KEY>.log` with `active_r29: false`.
2. Because archived worklogs in `done/` are exempt from R-29 active ticket sync, run multi-turn Delta Scan, Sparring, Fault-Localization, or Perturbation drills freely in `RESEARCH` without mutating archived worklogs.
3. Persist optional notes only to `tmp/research/<KEY>-mastery/learning-contract.md` if explicitly requested via Write Gate.

### Playbook W3 — Cross-Ticket Synthesis and Spaced Retention (`worklog-chat-memory`)

Use to revisit past contracts after the `Review After` interval (Dimension 9) or synthesize recurring technical gaps across tickets.

1. Query indexed contracts and turns via `worklog-chat-memory`:
   ```bash
   cd "${MEMORY_WORKSPACE_ROOT}/repos/ai-memory-ingester"
   ./ai-memory-ingester query "LEARNING CONTRACT" --dataset worklog-chat --limit 10
   ```
2. Run a **Cold Solo Attempt** or **Perturbation Oracle** on the retrieved contract's `Target` without re-teaching the material first, testing true delayed retention.

---

## 3. Incident Playbooks (`incidents/<key>/`, `SRE.log`)

### R-31 Stop-Hook Invariant for All Incident Learning

- Treat `SRE.log`, `incidents/<key>/report.md`, and `incidents/<key>/postmortem.md` as **100% read-only** during learning scans and flight-simulator replays. Never mutate `report.md` or append synthetic learning entries to `SRE.log`.
- Whenever a turn reads `sre-incident-investigation` skill files without conducting a live incident investigation, end the response with `No SRE log entry needed.` per R-31.

### Playbook I1 — Postmortem Gap-to-Mastery Scan

Use on a stabilized (`recovered` / `monitoring` / `resolved`) or `VERIFIED` incident via `LEARN: <incident-key>`.

1. Run `scan_context.py --incident <key> --mode scan --json`. Verify `allowed: true`.
2. Pre-seed Dimensions 1, 2, 4, 8, and 9 from `report.md` (§2 Architecture, §6 Causal chain and `Detection/response gaps`, §7.2 Preventive plan) and `postmortem.md` (`Why it happened`, `Lessons learned`, `Where we got lucky`).
3. Focus the Learning Contract directly on the diagnostic or architectural blind spot that prolonged detection or mitigation.

### Playbook I2 — Historical Incident Flight Simulator (`LEARN-REPLAY: <incident-key>`)

Use on any `VERIFIED` incident directory containing `incidents/<key>/evidence/` (discoverable via `sre-incident-investigation/scripts/incident_index.py`) to train live diagnostic judgment safely offline.

1. **Masked Intake:** Run `scan_context.py --incident <key> --mode replay --json`. Do **not** read or reveal `report.md` Sections 5 (`Hypotheses and tests`), 6 (`Root-cause assessment`), 7 (`Remediation`), or `postmortem.md` to the learner.
2. **Initial Prompt:** Present only the UTC symptom onset, initial alert/SLI degradation, and affected service architecture in 80% STE100, then ask one `<= 20`-word probe requesting the learner's ranked initial hypotheses and first read-only diagnostic check.
3. **Evidence-Driven Sparring Loop:**
   - When the learner proposes a read-only command or telemetry query (`kubectl`, `NRQL`, Prometheus, log filter), serve the matching captured output from `incidents/<key>/evidence/` (or state `Not captured in incident evidence — choose an alternative signal`).
   - Challenge premature root-cause claims (`correlation != causation`), demand discriminating predictions before revealing evidence, and perturb one condition once the learner isolates the causal chain.
4. **Debrief:** Once the learner proves both trigger and root cause, compare their path against the unmasked `report.md` §§5–6 and emit a `Summary (STE)` debrief.

### Playbook I3 — Preventive Remediation Ticket Bridge

When an engineer picks up a follow-up Jira ticket listed in `incidents/<key>/report.md` Section 7.2 (`Ticket` column, `Reach: one-off | platform`), preload both the incident causal chain (`--incident <incident-key>`) and the active ticket worklog (`--worklog <ticket-key>`), then execute Playbook W1 so the engineer masters the resilience pattern while shipping the permanent fix.

---

## 4. Canonical Templates (Validated by `scripts/check_contract.py`)

### Machine-Searchable Learning Contract Template

```markdown
# LEARNING CONTRACT [<target-or-key>]

- Target: <specific mechanism, subsystem, or failure class>
- Source: <TICKET-KEY | INCIDENT-KEY | repo/path | standalone>
- Depth: <Orientation | Understanding | Application | Independence | Transfer>
- Mastery Proof: <observable unassisted action using an Engineering Mastery Oracle, <= 20 words>
- AI May Perform: <mechanical toil delegated to AI>
- AI May Support: <prerequisite explanations, evidence lookups, or feedback allowed>
- Learner Must Perform: <protected cognitive or coding activity the learner executes personally, <= 20 words>
- Collaboration Role: <Delegation | Consultation | Sparring>
- Information Verification: <authoritative source, R-03 command, or test suite>
- Competence Verification: <unassisted oracle check and pass criterion>
- Review After: <YYYY-MM-DD or interval for worklog-chat-memory retention check>

Remaining 20% (not STE100): <comma-separated domain identifiers, commands, rule IDs, and file paths>
```

### Post-Session Summary (STE) Template

```markdown
## Summary (STE)

<3–6 active-voice single-idea sentences (<= 25 words each) stating what mechanism the learner practiced, which Mastery Oracle ran, what passed independently, and what gap remains.>

Remaining 20% (not STE100): <comma-separated domain identifiers, commands, rule IDs, and file paths>
```
