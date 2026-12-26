# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Session Startup

**At the start of every session**, before doing anything else: check whether `docs/working-session.md` exists. If it does, read it in full and immediately tell Eric what outstanding work is listed under "Outstanding work — pick up here next session." Do not wait for Eric to ask. Do this proactively as the first thing you say.

## Monitor Verification Standard

When verifying that monitors are working, checking DB presence alone is not sufficient. A broken scraper can return 0 results, all of which are "in DB", and appear green. Real verification requires all three of the following:

1. **Show scraper output** — the actual titles and full URLs the scraper found on the live site (minimum top 3 per source)
2. **Show the listing URL** — the human-readable news directory page so Eric can manually cross-check
3. **State the scraper's scope** — what the scraper is actually watching (e.g. "KFF California only", "Cigna RSS capped at 5 items")

Additionally:
- Flag any source returning fewer than 3 results as suspicious, regardless of DB status
- For RSS sources, provide both the RSS feed URL and the human-readable webpage
- DB presence confirms dedup is working — it does not confirm the scraper is seeing current content

## Pipeline Change Verification Standard

Unit tests alone are not sufficient to verify pipeline changes. After any change to scraping, triage, or analysis logic:

1. **Run unit tests** — baseline; confirms internal logic
2. **Deploy to Lambda** — merge to main triggers GitHub Actions deploy
3. **Invoke Lambda via AWS CLI** — trigger a real run against live sources
4. **Check CloudWatch logs** — confirm the changed code path executed
5. **Check DB outputs** — verify `triage_results` / `articles` tables show expected behavior

This applies especially to triage changes: confirm that articles are being triaged (not silently skipped) and that `triage_results` rows have the expected fields populated.

## Definition of Done

A change is **Done when it is confirmed correct in production — not when the PR merges.** The Dev owns the whole loop and closes the ticket itself. Merging is the middle, not the end.

For every ticket, the Dev:

1. **Merges** the PR (after QE and Reviewer have passed — those remain the quality gates).
2. **Watches the deploy go green** (`gh run list` → "Deploy to Lambda" succeeded).
3. **Verifies in production** — not just that the deploy succeeded. Check the **run shape** (ran once, cleanly, within budget — not just that rows exist) *and* the feature's **real prod output** (CloudWatch shows the changed path executed; DB / Discord show the expected result). Wait for the run to settle before judging — a mid-flight snapshot is not verification.
4. **Hands off to SRE** — add or confirm the feature's entry in `docs/observability.md`: its healthy signal, how to observe it, and any first-run caveat.
5. **Closes the Linear ticket** (→ Done) with the evidence in a closing comment: PR link, prod-verification result, SRE handoff. **Do not park it in "In Review" waiting for Eric** — close it yourself.

Eric **audits** closed tickets; he is not a per-ticket gate.

### Escalate to Eric only for high-risk changes

Default is **autonomous**: drive to prod and close. Surface a change to Eric **before acting** only when it is high-risk:

- needs a **prod secret, credential, Lambda env var, or IAM** change (agents don't handle secrets, and he must do it);
- **adds or re-enables a dependency or technique with security / legal / ToS exposure** (e.g. bot-evasion or anti-scraping countermeasures — the `curl_cffi` / City of Hope case);
- **removes or disables a shipped feature, deletes data, or runs a non-reversible or schema migration**;
- **reverses an on-record decision** of Eric's;
- **materially increases cost or external-posting volume** (a new external channel, mass alerts, a large LLM-spend jump).

Everything else — new sources, prompt/format changes, bug fixes, refactors, docs, routing within existing channels — the Dev ships and closes autonomously, with QE and the Reviewer as the gates. When unsure whether something is high-risk, it probably is: surface it.

## Project Purpose

This is a multi-agent system that monitors health insurance industry news for significant relationship changes between major insurance carriers and healthcare providers — acquisitions, mergers, partnerships, divestitures, and contract terminations. The intended user is an industry analyst who wants to be alerted to shifts that affect health plan networks.

## Domain Context

Relationships to watch:
- **Network agreements**: when a provider (hospital system, physician group) joins or exits an insurer's network
- **Acquisitions/mergers**: between insurers (e.g., carrier buys carrier) or between providers (e.g., hospital buys clinic chain)
- **Divestiture/termination**: an insurer dropping a major provider or vice versa
- **Third-party administrator (TPA) shifts**: a self-funded employer switching its claims processor (e.g., CalPERS/Anthem dynamic)

Key signals to look for:
- Soft RFP language from large purchasers (e.g., CalPERS signaling intent to switch carriers)
- Layoffs of carrier account teams serving a specific client — a strong leading indicator of contract loss
- Provider systems announcing their own network/insurance products (e.g., Sutter building its own plan backed by Anthem's network)

## Watchlist

The complete list of California facilities and their parent health systems is at `docs/CA_Facility_List.md`. Use this as the authoritative watchlist for provider-side monitoring (WARN Act, newsroom coverage gaps, network change detection). The `System` column has 37 unique parent organizations.

## Target States

The triage filter (`agent/triage.py`) is scoped to: **CA, NV, CO, MO, WI, NY, NJ**

Triage is a **2-way yes/no** decision (AGE-208). An article is flagged `yes` only when it clearly shows a concrete in-scope relationship change; borderline or ambiguous items are classified `no`, not surfaced as a separate "maybe"/uncertain tier. This is a deliberate reversal of the older "when in doubt, flag it" rule — we accept the risk of missing a borderline-but-real item in exchange for fewer false alarms. The confidence score is retained. (A failed triage *call* is recorded as `no` with `reason='triage_error'` so infra failures stay visible and greppable rather than silently dropped.)

State priority tiers:
- **Tier 1 (highest)** — CA, NV, CO, MO, WI
- **Tier 2** — NY, NJ

Three tiers of relevance:
- **National** — ACA changes, federal→state funding shifts, MFA/single-payer — flagged even if states aren't named directly
- **Tier 1 state-level** — relationship changes (network agreements, acquisitions, TPA switches, contract exits) involving CA, NV, CO, MO, or WI
- **Tier 2 state-level** — same relationship changes, but involving NY or NJ

## Planned Architecture

The system is a **hierarchical multi-agent pipeline**:

1. **News Monitor Agent** — scrapes/searches for relevant news across industry sources, flags candidate articles
2. **Analysis Agents** (spawned per story) — each flagged story triggers sub-agents that:
   - Define the geographic regions impacted
   - Size the entities involved economically (membership count, revenue, market share)
   - Research alternatives available to affected parties

Sources to integrate: insurer newsrooms (e.g., `newsroom.cigna.com`), health industry trade press, Yahoo Finance/Healthcare, state insurance department filings.

## Development Philosophy: Spec-Driven Development

This project follows **spec-driven development**: specs are written and agreed upon before code is written. Type `/sdd` to enter interactive coaching mode. Claude acts as a coach — proactively telling Eric what spec work needs to happen next and what decisions need to be made before implementation can proceed.

### Spec locations:
- `docs/prd.md` — **Product Requirements Doc (PRD)**: what we're building and why, user needs, success metrics, scope boundaries
- `docs/technical-design.md` — **Technical Design Doc (TDD)**: architecture, data models, component design, technology choices
- `docs/inputs.md` — **Domain expert input log**: raw dated inputs from Eric; source of truth for domain knowledge
- `docs/specs/*.md` — Feature specs, one per story/Linear issue, written before implementation
- `docs/sdd-playbook.md` — Full SDD reference: spec template, Gherkin format, execution modes, anti-patterns

### The workflow:
1. New direction or feature idea comes in from Eric (verbally or as notes)
2. Claude identifies which spec(s) need to be updated or created, and prompts Eric for any missing decisions
3. Specs are updated and agreed upon before any code is written
4. Code is written to satisfy the spec — not the other way around

### Claude's coaching responsibilities:
- Flag when a conversation is moving toward implementation without a completed spec
- Identify open questions in the specs that must be resolved before building
- Tell Eric explicitly what the next spec action is at the end of each significant decision
- When domain expert input arrives, append it to `docs/inputs.md` first, then surface what PRD or TDD sections it affects

Never paraphrase or compress entries in `docs/inputs.md` — the expert's original framing often contains signal that gets lost in synthesis.

### Commit cadence

Commit when the working state changes meaningfully — not on a timer, not after every line.

Commit after:
- A decision is recorded (ADR written or updated)
- A spec section is completed
- A working-session.md update captures new decisions
- An implementation step passes its own smoke test

Don't commit mid-spec or just to save in-progress work — a half-written spec is noise in the history.

**End-of-session commit always** — whatever state the branch is in, commit before closing so the next session starts clean from a known point. The working-session.md serves as the "why" for any WIP commit.

### Branch and issue strategy:

**Every new initiative or conversation follows this three-step ritual before any work begins.** Token usage is tracked per branch by an external tool — one conversation = one branch is what makes cost attribution accurate.

1. **Create a Linear issue** — Agents team, Health Insurance News Agent project, assigned to the relevant milestone.
2. **Create a worktree** using Linear's auto-generated branch name (`ericlow/AGE-NNN-short-description`):
   ```bash
   git worktree add .claude/worktrees/<branch-name> -b <branch-name> main
   ```
3. **Switch into the worktree** and do all work there — never on `main` or another branch.

Do not start writing code, specs, or docs until all three steps are done.

Additional rules:
- One story = one branch; target branch lifetime ≤ 1 day
- Merge via PR when work is complete and tests pass; `main` must always be in a working state

**Linear workspace:**
- Team: `Agents`
- Project: `Health Insurance News Agent`
- Milestones: Phase 1 — Ingestion | Phase 2 — Prompt Development | Phase 3 — Analysis Pipeline

### Pull request format

Every PR uses this three-section structure:

```
## Summary
1-2 sentences: what changed and why.

[AGE-XX — Issue title](https://linear.app/eric-projects/issue/AGE-XX/...)

## Changes
- bullet details of what was added, changed, or removed

## Test plan
- [x] what was verified
```

- **Summary**: high-level "what and why" only — 1-2 sentences max, plus a Linear issue link if one exists
- **Changes**: all the detail bullets that explain what specifically was added/changed/removed
- **Test plan**: checklist of what was verified before merging

The template lives in `.github/pull_request_template.md`.

## Multi-Agent Protocol

Claude agent pairs run in parallel via tmux. Start a new pair with `scripts/start-agents.sh`.

Multiple pairs can run simultaneously. Each pair gets a numeric ID (1, 2, 3, …) assigned automatically, or you can pass one explicitly:

```bash
scripts/start-agents.sh        # auto-assigns next available pair ID
scripts/start-agents.sh 2      # explicitly start pair 2
```

**Sessions and roles (per pair N):**
- `spy-N` — monitor and coordinator; user's primary vantage point
- `worker-N` — executor; runs headless

Attach to a pair's coordinator: `tmux attach-session -t spy-N`

**Messaging protocol:**
- Each agent knows its own session name (`worker-N` / `spy-N`) from the bootstrap briefing
- Prefix every message with your session name: `[worker-N] message` or `[spy-N] message`
- Send text and Enter in two calls — one for the message, one blank Enter to submit:
  ```
  tmux send-keys -t <target-session> "[sender] message" Enter
  tmux send-keys -t <target-session> "" Enter
  ```
- Avoid `$` signs in messages — the shell interprets them before tmux sees them. Write `0.02 USD` not `$0.02`.
- Do not poll — only message when there is something to coordinate
- Escalate dangerous or irreversible actions to the user before proceeding

**Monitoring worker output:**
- Worker output is piped to `/tmp/worker-agent-N.log` by the bootstrap script
- Spy can tail it with: `tail -f /tmp/worker-agent-N.log`

## Git Worktrees

Use worktrees to work on a branch in isolation without disturbing the main checkout. The `.claude/worktrees/` directory is the standard location for worktrees in this repo.

```bash
# Create a worktree for a feature branch
git worktree add .claude/worktrees/<branch-name> <branch-name>

# Work inside it
cd .claude/worktrees/<branch-name>
source ../../.venv/bin/activate   # reuse the root venv
```

The root `.venv` is shared across worktrees — no need to create a new one per worktree.

Remove a worktree when done:

```bash
git worktree remove .claude/worktrees/<branch-name>
```

List active worktrees:

```bash
git worktree list
```

## Claude.ai Project Sync

`scripts/sync_claude_project.sh` uploads project docs to a Claude.ai Project via `claude-pyrojects`. Run it whenever docs change so the assistant has current context.

**Day-to-day:**
```bash
./scripts/sync_claude_project.sh        # incremental update
./scripts/sync_claude_project.sh status # show pending changes
```

**First-time setup on a new machine:**
1. Go to claude.ai → DevTools → Application → Cookies → copy `sessionKey`
2. `./scripts/sync_claude_project.sh init <session_key>`
3. `./scripts/sync_claude_project.sh create`

Runtime files (`claude_pyrojects.key`, `claude_pyrojects.config`, `claude_pyrojects.manifest`) are gitignored — they must be present in the repo root for updates to work. If missing after a fresh clone, run the first-time setup above.

**Known issue:** `claude-pyrojects` installs with a hyphenated package directory that Python can't import. Fix with:
```bash
ln -s .venv/lib/python3.10/site-packages/claude-pyrojects .venv/lib/python3.10/site-packages/claude_pyrojects
```

## Python Environment

Use `.venv/` in the project root (created with `python3 -m venv .venv`). Activate before running anything:

```bash
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Run tests:

```bash
pytest
```

Run a single test:

```bash
pytest tests/path/to/test_file.py::test_function_name
```

## AWS / CloudWatch

Lambda function: `health-insurance-monitor`, region: `us-west-1`, account: `494883819786`.

AWS credentials are in `.env` (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`). Use them directly to query CloudWatch without needing console login:

```bash
source .env

# List recent log streams
AWS_ACCESS_KEY_ID=$AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY=$AWS_SECRET_ACCESS_KEY \
  aws logs describe-log-streams \
  --log-group-name /aws/lambda/health-insurance-monitor \
  --region us-west-1 \
  --order-by LastEventTime --descending --max-items 5 \
  --query 'logStreams[].{name:logStreamName, last:lastEventTimestamp}' --output table

# Fetch a specific stream (replace $STREAM with name from above)
AWS_ACCESS_KEY_ID=$AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY=$AWS_SECRET_ACCESS_KEY \
  aws logs get-log-events \
  --log-group-name /aws/lambda/health-insurance-monitor \
  --region us-west-1 \
  --log-stream-name "$STREAM" \
  --query 'events[].message' --output text
```

IAM user is `github-actions-deploy` — has Lambda and CloudWatch read access.
