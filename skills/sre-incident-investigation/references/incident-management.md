# Incident Management

Practices from Google's *Site Reliability Engineering* (chapters 12–16, Appendices C and D) and *Enterprise Roadmap to SRE*, adapted to an agent that investigates and plans but never changes production on its own.

## Declare and escalate

Recommend declaring an incident, or escalating an existing one, when any of these holds:
- A second team is needed to diagnose or mitigate.
- The impact is visible to customers.
- The cause is still unresolved after one hour of focused analysis.
- Any escalation condition in `SKILL.md` § "Scope and safety boundary" applies.

Write the recommendation in report section 9 and in chat. Declaring is the operator's or incident commander's decision.

## Roles

| Role | Holder | Agent behaviour |
|---|---|---|
| Incident command | Operator or incident commander | Receives the report state, go/no-go and decisions needed |
| Operations | Operator | The only role that changes production; the agent proposes exact commands |
| Communications | Operator or a named person | The agent drafts updates from the active incident update template |
| Planning and analysis | Agent | Keeps `report.md`, evidence, hypotheses and the plan current |

## Live incident state

`incidents/<key>/report.md` is the incident state document. Section 1 always shows the current report state, go/no-go, status, lifecycle markers and exit criteria. Section 9 holds the TODO list. The timeline stays oldest first.

## Lifecycle markers

| Marker | Meaning |
|---|---|
| Outage start | First user-visible impact, from the SLI or the earliest failing request |
| Detected | First alert, ticket or report that reached a human |
| Mitigated | Impact stopped growing because of an action or a change in conditions |
| Outage end | User-visible impact ended |
| Incident end | Exit criteria met for the full stable window |

Write `unknown` when evidence is missing and `pending` before the event happens. `lifecycle_metrics.py` turns the markers into time to detect, time to mitigate, outage duration and incident duration. These durations describe one incident; they are never targets, and mean time to recovery across incidents is not a goal to optimise.

## Exit criteria

Set exit criteria before PLAN-READY. State one or more SLI conditions on the original impact signal and a stable window of at least 30 minutes or one full traffic cycle, whichever is longer, for example `5xx below 0.1% on /checkout for 60 minutes covering the evening peak`. The incident ends, and Incident end is recorded, only when the criteria hold for the full window.

## Error budget

When the service has an SLO, express impact as budget consumed with `error_budget.py`. Use the request-based form when good and bad event counts exist, and the time-based form for full outages. When no SLO exists, write `none defined`; do not invent one.

## Consider alternatives

From the second RESEARCH turn on, before updating the leading hypothesis, check:
- Does the leading hypothesis explain every symptom in section 4, including the healthy controls?
- Is a symptom irrelevant? Not every anomaly belongs to this incident.
- Is a rare cause being chosen over a common one without evidence?
- Is a cause from a similar past incident being assumed? `incident_index.py` matches are inputs to hypotheses, never conclusions.
- Is a correlation being read as causation?

Record negative results. A rejected hypothesis stays in the matrix with its test and result; it tells the next reader what not to repeat.

## Session handoff

A new chat or agent resumes from section 1, section 9 and the latest SRE.log entry for the key. Nothing needed to continue may live only in chat.

## Postmortem

At VERIFIED, write `incidents/<key>/postmortem.md` from the RCA summary template. A postmortem is required when any trigger holds:
- User-visible downtime or degradation beyond the organisation's threshold.
- Data loss of any kind.
- On-call intervention such as a rollback, restart, traffic reroute or manual scaling.
- Resolution time above the organisation's threshold.
- Detection by a person or ticket instead of monitoring.

When none holds, the sections after the trigger check read `n/a — not required`.

Blameless rules:
- Name systems, conditions and missing safeguards as causes. "Human error" is never a root cause; ask why the system allowed the action.
- Describe actions with their context at the time, not with hindsight.

Review before sharing:
- Is the key data, including lifecycle markers and evidence links, collected?
- Is the impact assessment complete?
- Does the root cause go deep enough to explain the latent condition, not only the trigger?
- Does every action have a Reach, an owner or `unassigned`, a Ticket and a priority?
- Are knee-jerk actions, which address only the last trigger, re-scoped?
- Has it been shared with the stakeholders named in the ticket?
