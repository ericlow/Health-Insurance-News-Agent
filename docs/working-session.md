# Working Session — AGE-195 Phase-2 Design (2026-12-26)

_Branch: `he/dq-main2-pm` (pushed to origin). This is the CURRENT session — start here._
_The 2026-12-19 and 2026-08-26 sections below are prior sessions on other branches; verify before assuming their items are still open._

Focus: designed [AGE-195 — Watchlist event monitor: proactive interrupt agents](https://linear.app/eric-projects/issue/AGE-195/watchlist-event-monitor-proactive-interrupt-agent) with the dev/sre/review agent team. Design only — no implementation. Full design in `docs/specs/2026-12-26-age-195-watchlist-event-monitor.md`.

## Decisions locked this session (all confirmed by Eric)

1. **Build all three agents** as three distinct, selectable Discord bot identities: **@Sentinel** (eager, per-hit alerts), **@Brief** (one daily digest), **@Analyst** (one-line heads-up then asks). Approved as mocks; shared backbone, differ only in a thin notification-policy layer.
2. **Phase-2 scope = passive context only** — read recent channel history when tagged; NO unprompted interjection from chatter (deferred).
3. **Persistent runtime required**, justified by the agent experience: natural `@mention` is delivered only over the Discord Gateway socket (no HTTP push). Slash/button = command bot, rejected.
4. **Host = Cloudflare Durable Objects** (Oracle rejected — idle-reclaim).
5. **Memory:** persist the agent's own memory (`watches`, `watch_articles`, `conversations`); fetch-at-wake and DISCARD raw ambient third-party chatter.

## Artifacts committed + pushed

- `docs/specs/2026-12-26-age-195-watchlist-event-monitor.md` — full design spec
- `docs/adr/ADR-009-watchlist-agent-topology-and-memory.md` — topology, scope, @mention rationale, memory split
- `docs/adr/ADR-008-persistent-gateway-relay-host.md` — amended with the DO spike result
- `docs/spikes/AGE-195-cloudflare-do-gateway-spike.md` — **on branch `he/dq-main2-sre`** (pushed)

## Key team findings

- **SRE Cloudflare spike (docs-research done):** outbound WebSockets can't hibernate on a DO → a socket-holding DO bills a flat ~10,800 GB-s/day regardless of socket count (free = 13,000/day). One DO holding all sockets fits free; three separate DOs ≈ $12–13/mo. Live ≥24h confirmation test blocked on Eric (Cloudflare account + Discord test bot token; wizard checklist in the spike doc).
- **Dev:** natural `@mention` is Gateway-only; Message Content Intent required to read channel history (REST is intent-gated too). ADR-006 "Option C" (thin relay + Lambda tool loop) is the build.
- **Review:** each agent must visibly handle five failure modes — over-alerting, unexplained alerts, channel etiquette (snooze/tune), a correction loop, a silent-death liveness signal.

## Outstanding work — pick up here next session

1. **Single-shared-socket design (NEW — resolve first; supersedes the 3-socket plan).** Eric asked whether all three agents could share ONE Cloudflare socket. Answer developed: yes — one listener connection receives every channel message (including mentions of the *other* personas) with Message Content Intent; replies post via REST per persona (or webhooks with custom name/avatar). That's 1 socket / 1 intent app instead of 3. **Still needs Dev confirmation** of the load-bearing assumption: that a single listener with Message Content Intent reliably receives AND reads the text of messages mentioning the *other* personas (not itself). If it holds → rewrite ADR-008/009 + spec to the single-shared-socket model.
2. **Create the Linear sub-issue breakdown under AGE-195** (proposed, not yet created — awaiting Eric's go):
   - Phase 1 (serverless): (1) watch store + data model; (2) scheduled scanner backbone w/ idempotent alerts; (3) three notification personas; (4) per-watch article recall + follow-up Q&A; (5) observability (`scans`/`alerts` + `observability.md`).
   - Phase 2 (persistent): (6) Cloudflare DO live confirmation test [blocked on Eric]; (7) consolidated DO relay (shared socket, mention trigger, liveness pinger); (8) Message Content Intent + passive fetch-at-wake; (9) persona-aware conversational Lambda + streaming.
3. **Unblock the Cloudflare live spike.** SRE needs from Eric: a free Cloudflare account + Workers token (or approve `wrangler login`), one Discord test bot token (3 for the consolidated design), and a throwaway test guild. Then SRE runs the ≥24h billing/eviction + IPv4-egress test.

## Notes for the next session

- The live herdr agent team (dev/qe/review/sre) runs on Eric's other machine (local herdr socket there) — it does not travel with this branch. This doc + git are the durable handoff; the agents' context is also recoverable from their commits + the Linear thread.
- This is a PM/design branch — no code. Implementation goes on per-issue worktrees once the Linear breakdown exists.

---
---

# Working Session — 2026-12-19 (prior session, other branch)

Focus: fixed the KFF Discord health-check, then built a preprod validation environment + QE tooling around it (so pipeline/scraper changes can be verified before production).

---

## Outstanding work (2026-12-19 session — likely resolved, verify before acting)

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
