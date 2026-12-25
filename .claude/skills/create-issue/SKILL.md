---
name: create-issue
description: >-
  Create a Linear issue (team AGE, project Health Insurance News Agent) for any
  codebase change or reported defect — feature, improvement, task, or bug.
  Infers which from context. Use when the user wants to track a change, file a
  feature or improvement, report a bug or defect, or says "create an issue /
  open a ticket / file a bug / log a defect" for this project.
---

# Create a Linear issue — Health Insurance News Agent

Turn a reported defect or proposed change into a clear, actionable Linear ticket.

## Fixed Linear coordinates (bake these in — do not look them up)

- **Team:** `Agents` — id `645d8b6e-4aca-47e5-be00-db20af7458f9` (key `AGE`)
- **Project:** `Health Insurance News Agent` — id `b25b279f-470e-470a-9f83-42ffb572995f`
- **Labels:** `Bug` `c7d78920-208f-4e64-87eb-fd524e5a6cc0` · `Feature` `84b03220-0080-474b-8e85-7ef7bfac5638` · `Improvement` `a02ae9cd-b7c7-4a37-a418-5bfe62baa3af`

Milestones (pick the one that fits; confirm with the user if unclear):

| Milestone | id |
|-----------|----|
| Phase 1 — Ingestion | `aedaa34a-706a-45b4-9c44-5e1811e8aed3` |
| Phase 2 — Prompt Development | `ecc9e890-c4d7-426b-9d95-8c6e88b1c575` |
| Phase 3 — Analysis Pipeline | `98f2564e-d7e7-4852-a64f-174b54c0671e` |
| Phase 4 — Alerting & Delivery | `f3439413-cf2f-46b9-aa28-53c49bb001eb` |
| Phase 5 — Event Tracking Agent (A1) | `aab591d5-fafc-48ba-aec0-15d754ff3fb8` |
| Phase 6 — Analysis Agent (A2) | `c06cd2c8-ffc4-4d3e-b31f-f13e593bb419` |
| Infrastructure — AWS Migration | `2d167435-af01-49da-aa79-2eecc8381329` |
| Kubernetes | `e47539e6-b15e-4dcb-90ce-f2611b638c83` |

If this table looks stale, re-fetch with
`SearchEntities(entityType=Project, queries=["Health Insurance News Agent"], selectByType={"Project":{"milestones":{"select":{"id":true,"name":true}}}})`
and update this file.

## Step 0 — Determine the type

Infer from context before asking:

- **Bug** — something broken, unexpected behaviour, or language like "broken",
  "bug", "not working", "error", "crashes", "wrong output", "0 results", "monitor
  went green but found nothing".
- **Feature / Improvement** — a new capability (Feature) or a refinement to
  something that already works (Improvement).

If genuinely ambiguous after reading the full message, ask once, then proceed.

## Step 1 — Search for duplicates

- Call `SearchEntities(entityType=Issue, queries=[<key terms>], teamIds=["645d8b6e-4aca-47e5-be00-db20af7458f9"])`.
  Build terms from the feature area + the change/symptom (e.g. "DMHC scraper 0 results").
  Run twice with different term sets if the first is thin.
- Read the top ~5 open results. Search is keyword-based — judge by reading whether
  any is the **same change** (not just the same area).
- If a plausible match exists, **stop and ask** whether to comment on it instead
  of opening a new one. Never silently merge or discard.

## Step 2 — Is it ready to be an issue?

An issue needs a clear problem and a user-visible outcome. If the request is still
fuzzy, ask the user to sharpen it first — don't file a vague ticket. If the work
is non-trivial and the spec-driven flow applies, the spec in `docs/specs/` comes
first and the issue references it (see CLAUDE.md → Spec-Driven Development).

Do **not** invent acceptance criteria, repro steps, or QE cases the user didn't
give you. Ask one specific question for the missing piece. One question at a time.

Then take the **Bug path** or the **Feature / Improvement path** below.

---

## Bug path

### 1. Gather the facts
Need at minimum: what's broken, where (environment), and how to reproduce
(repro steps, expected, actual). Ask for any missing piece rather than guessing.

### 2. Show the draft and wait
Output the full draft — title, label, priority, body — in a fenced block. Wait for
"looks good" or corrections. Do **not** create the issue until the user approves.

### 3. Create, then confirm
Create the issue (mapping below), then reply with the identifier and URL in one line.

### Bug body template
```markdown
## Description
<1–3 sentences, plain English; state the user/analyst impact.>

## Environment
- Where: prod Lambda `health-insurance-monitor` (us-west-1) / local / other
- Build/commit: <deploy SHA or run time, if known>
- Source(s) affected: <e.g. dmhc, caloptima, or "pipeline-wide">

## Repro steps
1. <starting state / invocation>
2. <...>

## Expected result
<what should have happened>

## Actual result
<what actually happened — include CloudWatch / DB evidence if available>

## Severity
S<n> (<Urgent|High|Medium|Low>) — <one-line justification against the rubric>
```

Per our Monitor Verification Standard, a scraper returning **0 or <3 results is
suspicious even if DB-green** — note that in Actual result when relevant.

### Severity rubric
- **S1 — Urgent.** Core pipeline down or silently wrong: no run completes, articles
  inserted but never triaged (orphans), or alerts post wrong/for the wrong user.
- **S2 — High.** A key source or stage broken with the rest working: one monitor
  returns 0/stale, triage skips a class of articles, retries storm the channel.
- **S3 — Medium.** Limited scope / edge case: one source flaky, a dedup quirk,
  wrong field in a non-critical path.
- **S4 — Low.** Cosmetic or polish: log noise, copy, minor formatting.

When unsure between two levels, pick the higher and say why.

### Mapping to CreateIssue (bug)
```
CreateIssue(
  title:   "<symptom-named one-liner>",
  team:    { id: "645d8b6e-4aca-47e5-be00-db20af7458f9" },
  project: { id: "b25b279f-470e-470a-9f83-42ffb572995f" },
  milestone: { id: "<from table>" },
  labels:  [{ id: "c7d78920-208f-4e64-87eb-fd524e5a6cc0" }],   // Bug
  priority: <S1→1 Urgent, S2→2 High, S3→3 Medium, S4→4 Low>,
  description: "<filled template, literal newlines>"
)
```
Title names the symptom, not "X is broken." Leave assignee unset unless named.

---

## Feature / Improvement path

### 1. Gather the facts
What the change is and why (goal), rough scope, and the acceptance criteria.
As PM you also supply the **known product cases for QE** — the input→expected-result
cases you already know. Ask for the goal or acceptance criteria if missing.

### 2. Choose the label
**Feature** = new capability; **Improvement** = refine something that works.
If ambiguous, ask; otherwise pick and move on.

### 3. Show the draft and wait
Output the full draft in a fenced block and wait for approval before creating.

### 4. Create, then confirm
Create the issue (mapping below), then reply with the identifier and URL in one line.

### Feature / Improvement body template
```markdown
## Problem
<1–3 sentences: the gap this fills and why now.>

## Acceptance criteria
- [ ] <concrete, observable outcome>
- [ ] <...>

## User-visible outcome
<what the analyst actually gets.>

## Known cases for QE (floor, not the full plan)
- `<input>` → `<expected result>`
- `<input>` → `<expected result>`

## Out of scope
<optional — what this deliberately excludes.>
```

- **Acceptance criteria are the heart of the issue** — concrete and checkable, not
  restated intentions. If you can't write one, the change isn't defined enough; ask.
- **Known cases for QE** are the PM's floor for QE's test plan — the understood
  input→result cases. The Dev adds interface/risk/how-to-check; don't try to write
  the whole plan. Per our Pipeline Change Verification Standard, verifying a
  pipeline change means unit tests → deploy → live Lambda invoke → CloudWatch →
  DB outputs, not unit tests alone — reflect that in criteria that touch scraping,
  triage, or analysis.

### Mapping to CreateIssue (feature / improvement)
```
CreateIssue(
  title:   "<imperative one-liner>",
  team:    { id: "645d8b6e-4aca-47e5-be00-db20af7458f9" },
  project: { id: "b25b279f-470e-470a-9f83-42ffb572995f" },
  milestone: { id: "<from table>" },
  labels:  [{ id: "<Feature 84b03220… or Improvement a02ae9cd…>" }],
  priority: <default 3 Medium; 1/2/4 as the user directs>,
  description: "<filled template, literal newlines>"
)
```

---

## After creating

State the next step per CLAUDE.md: the issue is the source of truth. Implementation
goes to the **Dev** (`he-dq-main2-dev`), who creates the worktree/branch
(`ericlow/AGE-NNN-…`) and does the work there. The PM does not write code, merge,
or deploy.

## Done when
- [ ] Type determined from context (or asked once if genuinely ambiguous)
- [ ] Searched AGE for duplicates; confirmed none or asked about a match
- [ ] Draft shown and approved before CreateIssue was called
- [ ] Team, project, milestone, and exactly one label set from the tables above
- [ ] **Bug:** title names the symptom; Environment, Repro, Expected, Actual filled;
      severity from rubric → priority; <3-results flagged if relevant
- [ ] **Feature/Improvement:** concrete acceptance criteria; user-visible outcome;
      known QE cases as `input → expected`
- [ ] Replied with the issue identifier and URL, and the PM→Dev handoff note
