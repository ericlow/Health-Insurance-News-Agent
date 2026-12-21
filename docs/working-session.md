# Working Session — 2026-12-19

Focus: fixed the KFF Discord health-check, then built a preprod validation environment + QE tooling around it (so pipeline/scraper changes can be verified before production).

---

## Outstanding work — pick up here next session

> **Note (2026-12-21, Eric):** Restarting this session to **retest** before any merge. On resume, re-run the preprod verification (QE pass over AGE-200 scraper health + AGE-202 7-state header) against the current branch — don't merge PR #75 until the retest passes clean. Branch `he/dq` is now current with `main`.

1. **Merge PR #75 — KFF 7-state Discord fix (branch `he/opus-1`).** QE-passed (AGE-200 scraper health + AGE-202 header format), status MERGEABLE/CLEAN. Merging → GitHub Actions deploy → the KFF header fix goes to **production**. This is the main pending decision; Eric had not yet given the merge go-ahead.
2. **Merge PR #79 — `/project-source-verify` command.** Open, docs-only. Reusable monitor-verification command; its RSS step is skip-if-absent (most sources are HTML/sitemap, no feed).
3. **Merge this session-log PR** (the one carrying this update) into `main`.
4. **Open design question (from Eric):** `scheduler.run_source()` / `list_sources()` are QA-motivated functions living in the production `scheduler.py`. Decide: keep them (orchestration helpers) or move to a separate business helper so `scheduler.py` is production-path only.
5. **Watch-items (lower priority):**
   - `_CANONICAL_SOURCE = 'beckers'` in `scheduler.py` anchors triage/briefing `run_id`; `run_pipeline` KeyErrors if `'beckers'` is ever removed from `SOURCES`.
   - `.env.example` had real `OPEN_ROUTER_*` keys in the working tree earlier; Eric added an "ignore all env files" commit — confirm the keys never entered git history, scrub if so.
   - `agent-team/roles/qe.md` QE-template pointer to `qa/README.md` is committed **locally on that repo's `master` but not pushed** — push if you want it shared across machines.
   - Pre-existing unrelated test failure: `tests/test_discord.py::test_format_briefing_contains_all_fields` (`🔗 <url>` angle brackets) — fails on base too, not introduced here.
6. **Prior carry-overs (AnalystAgent, 2026-08-26)** — still open; see bottom of this file.

---

## What shipped this session (2026-12-19)

### Original task — KFF Discord health-check fix (PR #75, branch `he/opus-1`)
- Bug: the KFF health-check header linked `[web]` to the KFF **home page** and surfaced only the CA feed.
- Fix: header now shows all 7 target states (CA, NV, CO, MO, WI, NY, NJ), each with its own web + feed link.
- Implemented via the registry (below): `SOURCES['kff'].health_check = {link_groups: STATE_LINK_GROUPS}`; `discord.post_health_check` gained `link_groups` rendering; `agent/kff_monitor.py` gained `STATE_LINK_GROUPS`.

### Preprod validation environment + QE tooling (AGE-199 → PR #76, AGE-201 → PR #78; both MERGED to main)
- **Model:** the Lambda handler is just `run_pipeline()`, so a local run against isolated config is a faithful sim of production.
- **Isolated DB:** local Postgres `health_insurance_news_preprod` (schema from `db/schema.sql`).
- **Isolated Discord:** PreProduction channel category — p-system / p-alerts / p-alerts-maybe / p-alerts-no (webhooks in gitignored `.env.preprod` at repo root).
- **Single source of truth:** `agent/sources.py` `SOURCES` registry — per source: `label`, `run` fn, `health_check` kwargs. Both `scheduler.run_pipeline()` and the preprod trigger read it → prod and preprod produce **identical** Discord headers.
- **Six capability-named QE commands in `qa/`** (thin triggers over `scheduler`; the guard in `qa/lib/preprod_env.py` refuses to run unless the config is really preprod):
  - `preprod.db.rebuild.py` — drop everything + reload `db/schema.sql` (when the schema changes)
  - `preprod.db.truncate.py` — empty pipeline tables (data)
  - `preprod.db.status.py` — row counts
  - `preprod.pipeline.run.py` — whole pipeline (all sources + triage + alerts)
  - `preprod.pipeline.sources.list.py` — list source keys
  - `preprod.pipeline.sources.run.py <source>` — one source: scrape + health check (no triage)
- **QE runbook:** `qa/README.md` (plain language; environment reference + commands + inspect via psql/curl/browser).
- Deleted a throwaway KFF-specific verify script; a cold Opus agent independently agreed it should go (project-context test passed).

### QE verifications (both PASS, via the new tools)
- **AGE-200** — KFF scraper health in preprod (70 found / 49 new; DB + p-system). PASS.
- **AGE-202** — KFF 7-state header regression (7 states, web+feed each, CA→tag page not home, all 14 URLs HTTP 200). PASS → #75 cleared to merge.

### Also
- `/project-source-verify` command (PR #79) — codifies monitor verification over the preprod tools; RSS step skips if the source has no feed.

---

## Preprod quick reference
From repo root with the project venv (`/Users/eric/projects/Health-Insurance-News-Agent/.venv/bin/python3`):
- Reset: `python qa/preprod.db.truncate.py` (data) / `preprod.db.rebuild.py` (schema).
- Run one source: `python qa/preprod.pipeline.sources.run.py kff`.
- Inspect: `psql "$DATABASE_URL"`, the PreProduction Discord channels (browser), the run's stdout.
- Needs `.env.preprod` at repo root (gitignored; present on this machine). Full details: `qa/README.md`.
- QE (`he-qe`) verifies from the issue contract (AGE-200 / AGE-202 are good templates) and is pointed at `qa/README.md` by the QE role template.

## PR / Linear state at end of session
- MERGED to main: PR #76 (AGE-199 preprod env), #77 (interim note), #78 (AGE-201 registry + commands).
- Open: **PR #75** (KFF 7-state fix, QE-passed, MERGEABLE, not merged); **PR #79** (`/project-source-verify`); the session-log PR.
- Linear: AGE-199 / AGE-200 / AGE-201 Done; AGE-202 QE-passed.

## Where things are
- Dev worktree: `/Users/eric/.herdr/worktrees/Health-Insurance-News-Agent/he-opus-1`.
- Main checkout / QE workdir: `/Users/eric/projects/Health-Insurance-News-Agent` (QE works in `qa/`).

---
---

# Earlier — AnalystAgent (2026-08-26)

_Kept for reference; items below under "Outstanding" are still open unless superseded above._

## How to resume this later (where everything lives)

Coming back cold? Read in this order:

1. **This file** — current status and outstanding work.
2. **`docs/specs/2026-08-25-analysis-agent-a2.md`** — AnalystAgent spec.
3. **`infra/analyst/README.md`** — deploy steps, env vars, Terraform import instructions.
4. **Code:** `agent/analyst/interactions.py` (Lambda A), `agent/analyst/engine.py` (Lambda B), `agent/analyst/tools/` (fetch_url + search_web), `agent/analyst/persistence.py`, `agent/analyst/discord.py`.
5. **`docs/a2/sequence-diagrams.md`** — network and function-level sequence diagrams.

## Outstanding work (AnalystAgent)

1. **GitHub Actions deploy workflow** — analyst Lambda is deployed manually via CLI; needs a CI/CD workflow like the news monitor has.
2. **Terraform for analyst Lambda** — IAM policy and env vars are currently manual; move to Terraform so infra is reproducible. Files drafted in `infra/analyst/terraform/` (worktree branch `worktree-agent-a9c54340449002e4a`) — needs import + apply.
3. **Lambda A cold-start time** — ~2.7s on cold start (close to Discord's 3s limit). Split into two Lambda functions (A and B) to reduce cold-start risk.
4. **Add logging** to `interactions.py` and `engine.py` — no application-level log statements.
5. **Rotate Jina API key** — key has appeared in chat logs; rotate at jina.ai and update Lambda env var.
6. **PR for AGE-95/96** — branch `ericlow/age-95-analystagent-real-engine-deferred-response-claude-tool-loop`. Ready to PR against main.
7. **Prior carry-overs:** A1 spec review, update TDD/PRD, merge AGE-70 PR.

## What shipped (2026-08-26) — AnalystAgent end-to-end

**Architecture refactor:** `engine.py` (orchestration), `persistence.py` (Neon CRUD), `discord.py` (Discord I/O), `agent/analyst/tools/` (fetch_url + search_web).

**Key fixes:** `conversations` table (from `a2_conversations`); Jina Reader fallback in `fetch_url` (403/PDF → `r.jina.ai`); `search_web` wired into engine; research-protocol system prompt; `json.dumps` for list tool results; Lambda A sends type 5 directly then invokes Lambda B synchronously; 600s timeout; `dist-info` kept in zip; Lambda env vars set; IAM self-invocation policy; EventBridge 1am rule deleted; Neon schema applied.

**Validated live:** Costco/SCAN Medicare Advantage analysis ran end-to-end.

```
Discord → API Gateway → Lambda A (interactions.py)
                          ├─ POST /interactions/{id}/{token}/callback (type 5, direct HTTP)
                          └─ boto3 invoke Event → Lambda B (engine.py)
                                                    ├─ Claude tool loop (search_web + fetch_url)
                                                    ├─ Neon (persistence.py)
                                                    └─ Discord PATCH (discord.py)
```

_Last updated: 2026-12-19 — KFF 7-state fix (PR #75, QE-passed) + preprod validation environment & QE tooling (AGE-199/201 merged)._
