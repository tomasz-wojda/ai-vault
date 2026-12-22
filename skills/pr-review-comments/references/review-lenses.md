# Review Lenses

Step 2b of [pr-review-comments](../SKILL.md). Apply every lens on every review,
first pass or revisit. A lens produces candidate findings; each candidate still
clears the Proven, Bounded and Measured bars before it reaches the PR. A lens
that does not apply is recorded as `n/a`, never skipped silently.

## Ledger

Every review report and every `PR.log` entry ends `OBSERVATIONS` with one line:

```
LENSES: full-surface=<done|n/a> shared-surface=<done (<k> consumers)|n/a> threads=<t> (<c> unverified claims) approval=<current|stale <n>|none>
```

A missing or partial ledger is an `incomplete review` under
[review-submission.md](review-submission.md) and blocks the review event.

## Lens 1 — Full surface

On a revisited PR, review the complete base-to-head diff of every changed file
at the pinned head, not only the commits since the last review. The delta since
the last review sets the order of reading, not its extent.

- Re-read each earlier `OBSERVATIONS` item line by line at the new head.
- Re-read unchanged hunks when a new commit, a reviewer thread or a changed
  consumer set alters their context.
- A re-approval covers the whole PR at the new head. A delta review alone never
  supports one.

## Lens 2 — Shared surface

Applies when a changed file is consumed outside its own repository or pipeline:

| Surface | Signal |
|---------|--------|
| Reusable workflow | `on: workflow_call` |
| Composite or JavaScript action | `action.yml` / `action.yaml` |
| Jenkins shared library | `vars/*.groovy`, `src/**` in a library repo |
| Helm library or umbrella chart | `type: library`, chart consumed by other charts |
| Terraform module | consumed through `source =` |
| Base image | referenced by other `FROM` lines |

Checks, each recorded in `OBSERVATIONS`:

1. **Consumers.** Enumerate them with organisation code search on the
   reference form consumers use, for example `<file>@<ref>`, through
   `gh api "search/code?q=org:<org>+<query>&per_page=100"`. Save the list to
   `callers.txt` in the artifact directory. Record the count and the search
   limits: default branches only, capped results, unindexed repositories.
2. **Defaults.** For every new or changed input default, ask whether it is
   tied to one team or environment: runner labels or groups, registries,
   accounts, hostnames, namespaces, credentials. A team-specific default in a
   shared surface is a finding even when every current consumer is that team.
3. **Input pass-through.** When the way an input reaches a shell, script or
   tool changes (interpolation to environment variable, word splitting,
   quoting, `read -ra`, JSON parsing), fetch the values consumers actually pass
   and test them against the new semantics. Quotes, spaces, `$(`, globs and
   newlines are the usual breakers.
4. **Outputs and side effects.** Compare output names, artifact names, pushed
   tags, created resources and permissions before and after.
5. **Default path.** State what happens to a consumer that sets none of the
   new inputs.

## Lens 3 — Reviewer threads

Run `scripts/pr_threads.py` in step 2a and again in step 11a. From
`threads.md`:

- Cite each thread by its own original commit, from the `Threads by original
  commit` grouping. Never fold two threads into one row because they share a
  line or a reviewer.
- Give every point raised by another reviewer an assessment: valid,
  pre-existing, or disagreed with a stated reason.
- Verify every row in `Fix claims to verify` against the head code, for
  example with a grep of the file at the head SHA. `postdates-head` means the
  reply is newer than the head commit's committer date. Committer time is not
  push time, so the fix may sit in the head commit or in a later push.
  Re-collect (step 11a) and verify the claimed change in the code at the
  current head; never infer fixed or unfixed from timestamps. Report a claim
  the code does not support as `unverified`, quoting the claim and the line
  still present.
- New threads that appear between steps 2a and 11a are assessed before the
  report.

## Lens 4 — Approval staleness

Report the `Own approval` line from `threads.md` in every response about the
PR, including analyze-only reports: `current`, `stale <n>` with the approved
commit, or `none`. Also state when the analysis snapshot predates the latest
push.

## Worked failure

A shared image-build workflow added an arm64 runner input whose default named
one team's runner pool. Reviews judged it only for reachability and for
breakage of the current consumers, all from that team, so it was never raised.
The re-approval read only the new commits. Later pushes switched build options
to `read -ra` splitting, which broke a consumer passing quoted values, and an
author reply claimed a fix that the head commit did not contain. Lenses 1–4
each catch one of these.
