# Technical Design Document — Health Insurance News Agent

_Last updated: 2026-12-22. Reflects `main` as deployed. Supersedes the 2026-07 Phase-1/2 plan._

---

## 1. System Overview

Two independent subsystems share one codebase, one Postgres database, and one Discord server:

- **A. News Monitor pipeline** — a scheduled AWS Lambda that scrapes ~18 health-insurance news sources, triages each new article with Claude, writes a short briefing for the relevant ones, and posts to Discord. Fully automated; runs on a timer.
- **B. Analyst Agent** — an on-demand Claude agent you invoke with a Discord slash command. It researches a question across the web (with a fact-checking pass) and replies in the channel. Interactive; runs when asked.

```mermaid
flowchart LR
    subgraph A[A. News Monitor — scheduled]
        CRON([AWS timer]) --> PIPE[run_pipeline]
        PIPE --> SRC[23 source monitors<br/>SOURCES registry]
        SRC --> TRI[Triage · Haiku]
        TRI --> SUM[Summarizer · Sonnet]
        SUM --> DISC1[(Discord alert channels)]
    end
    subgraph B[B. Analyst Agent — on demand]
        SLASH([/analysis slash command]) --> GW[API Gateway]
        GW --> LA[Lambda A · interactions]
        LA --> LB[Lambda B · engine<br/>Claude tool loop · Opus]
        LB --> DISC2[(Discord thread)]
    end
    PIPE --- DB[(PostgreSQL)]
    LB --- DB
```

Both subsystems deploy to AWS Lambda (`us-west-1`, account `494883819786`) via GitHub Actions on merge to `main`.

---

## 2. Technology Stack

| Concern | Choice | Notes |
|---------|--------|-------|
| Language | Python 3.11+ | type hints, f-strings |
| LLM | Anthropic Claude | Haiku 4.5 (triage), Sonnet 4.6 (briefing summaries), Opus 4.8 (Analyst Agent) |
| Scraping | `requests` + `beautifulsoup4` + `lxml` + `feedparser` | RSS, HTML listings, and XML sitemaps depending on the source |
| Bot-wall bypass | `curl_cffi` (Chrome impersonation) | needed by some sources behind Akamai/Cloudflare |
| Database | PostgreSQL | prod on Neon; local Docker for dev; a separate local DB for preprod |
| DB access | `psycopg2` | no ORM |
| Compute | AWS Lambda (`us-west-1`) | monitor + analyst, both deployed from this repo |
| CI/CD | GitHub Actions | deploy on merge to `main` |
| Discord out | Incoming webhooks | monitor alerts + health checks |
| Discord in | Bot + API Gateway | Analyst Agent slash command (signed interactions) |
| Web tools (Analyst) | Jina Reader/Search (`r.jina.ai` / `s.jina.ai`) | fallback for fetch/search |

---

## 3. Subsystem A — News Monitor Pipeline

### 3.1 Source registry is the single source of truth

`agent/sources.py` defines `SOURCES`, a dict mapping a source key → `{label, run, health_check}`:

- `label` — display name in the Discord health check
- `run` — the monitor's run function, returning `(run_id, new_article_ids)`
- `health_check` — kwargs for `discord.post_health_check` (`web_url`+`feed_url`, or `link_groups`)

Both the production scheduler and the preprod QE tools read this one registry, so every environment runs the same sources, the same way, with identical Discord headers. Registry order defines scrape order.

**23 sources currently registered** (mix of RSS, HTML listing scraping, and sitemap):

| Key | Source | Approach |
|---|---|---|
| `beckers` | Becker's Payer | RSS |
| `kff` | KFF Health News | RSS × 7 state feeds (CA, NV, CO, MO, WI, NY, NJ) |
| `cigna` | Cigna Newsroom | RSS |
| `sutter` | Sutter Health | HTML |
| `uc_davis` | UC Davis Health | RSS |
| `ucsd` | UCSD Health | HTML listing |
| `uci` | UCI Health | HTML listing |
| `ucla` | UCLA Health | HTML listing |
| `ucsf` | UCSF | HTML listing |
| `sharp` | Sharp Health | HTML listing |
| `scripps` | Scripps Health | HTML listing |
| `providence` | Providence CA | HTML listing |
| `hoag` | Hoag Health | XML sitemap |
| `john_muir` | John Muir Health | HTML listing |
| `covered_ca` | Covered California | HTML listing (Next.js/Sanity) |
| `healthcare_dive` | Healthcare Dive (Payers) | RSS |
| `calpers` | CalPERS Newsroom | HTML listing |
| `uhg` | UnitedHealth Group | HTML listing |
| `pih_health` | PIH Health | HTML listing |
| `scan` | SCAN Health Plan | HTML listing |
| `dmhc` | DMHC Newsroom | HTML listing |
| `aetna` | Aetna (CVS Health) | HTML listing |
| `caloptima` | CalOptima Health | HTML listing |

All source monitors written for the project are now merged; City of Hope was added then pulled back (AGE-84).

### 3.2 The pipeline: scrape → triage → brief → alert

`scheduler.py` (repo root) is registry-driven. `run_pipeline()`:

1. **Scrape every source** in registry order: `{key: SOURCES[key]['run']() for key in SOURCES}`. Each returns `(run_id, new_ids)`.
2. **Combine** all `new_ids` into one list.
3. **Triage** the combined list via `run_triage(combined_ids, canonical_run_id)`. The run_id of the canonical source (`_CANONICAL_SOURCE = 'beckers'`) anchors triage/briefing records for the whole run. _(Known fragility: removing `beckers` from the registry would break this anchor.)_
4. **Post a per-source health check** to Discord (`_post_health_check` for each key), showing the triage verdict breakdown + source links.
5. **Summarize** flagged articles via `run_summarizer(flagged_ids, canonical_run_id)`.
6. **Send Discord alerts**: `send_alerts()` (yes-flagged briefings) and `send_no_alerts()` (rejected articles). Both **bot-post** (AGE-207) so headlines are clickable links.

Two helpers support single-source operations (used by preprod QE): `list_sources()` returns the keys in order; `run_source(key)` runs one source + its health check, no triage. _(Open design question: these QE-motivated helpers live in production `scheduler.py` — keep or move to a separate helper.)_

**Lambda entry point:** `agent/lambda_handler.py::handler` simply calls `run_pipeline()`.

### 3.3 Triage (Claude Haiku) — article content only

`agent/triage.py`, model `claude-haiku-4-5-20251001`.

- **Single stage on article content.** The old title-screen stage was removed (AGE-196); triage now evaluates `title + body_text[:N]` directly. The `title_*` columns remain in the schema but are left NULL (legacy).
- **Output per article:** `article_flag ∈ {yes, no}`, confidence (1–5), scope (a target state or `national`), and a reason. Writes a `triage_results` row. _(AGE-208 made this a 2-way yes/no call; the earlier `uncertain` tier and the "when in doubt, flag it" rule were dropped.)_
- **Returns** the article_ids flagged `yes`.
- **Geographic scope** — see §6.

### 3.4 Summarizer (Claude Sonnet) — the briefing

`agent/summarizer.py`, model `claude-sonnet-4-6`. For each flagged article it writes a four-field briefing to the `briefings` table:

- `what_happened` — 2–3 sentences
- `who` — entities + roles (· separated)
- `impact` — members/revenue at stake, key numbers
- `why_it_matters` — strategic significance

### 3.5 Discord output — three channels

`agent/discord.py` writes to three channels:

| Env var | Channel purpose | Transport |
|---|---|---|
| `DISCORD_WEBHOOK_URL` | `yes`-flagged briefings | bot-post (AGE-207) |
| `DISCORD_NO_WEBHOOK_URL` | rejected (`no`) articles | bot-post (AGE-207) |
| `DISCORD_HEALTH_CHECK_WEBHOOK_URL` | per-source health checks + pipeline errors | webhook |

The `yes`/`no` alert channels **bot-post** via `_bot_post` (AGE-207) using `DISCORD_BOT_TOKEN`, so headlines render as clickable links. The channel id is derived from the webhook URL (`_channel_id_for_webhook`) — deliberately no channel ids live in env. Health checks and errors still use the plain webhook. The `uncertain` tier was deprecated (AGE-208), so `DISCORD_UNCERTAIN_WEBHOOK_URL` is never read and may be absent from env.

Message builders: `send_alerts()`, `send_no_alerts()`, `post_health_check(label, articles, web_url=…, feed_url=…  / link_groups=…)` (retries 3×; content is truncated to stay under Discord's 2000-char limit), and `post_error()`.

```mermaid
flowchart TD
    A([Lambda timer fires]) --> B[run_pipeline]
    B --> C[Scrape all 23 sources<br/>each returns run_id + new_ids]
    C --> D[Combine new article ids]
    D --> E[Triage · Haiku<br/>per article: yes / no]
    E --> F[Post per-source health checks]
    E --> G[Summarize flagged · Sonnet<br/>write briefings]
    G --> H[send_alerts → yes channel · bot]
    E --> I[send_no_alerts → no channel · bot]
```

---

## 4. Subsystem B — Analyst Agent

An on-demand research agent, triggered by the `/analysis <query>` Discord slash command. Deployed as the `analyst-handler` Lambda, which runs in two modes.

### 4.1 Two-mode Lambda, deferred-response pattern

Discord requires an interaction response within ~3 seconds, but analysis takes minutes. So:

- **Lambda A (interactions mode, `agent/analyst/interactions.py`)** — receives the signed Discord interaction via API Gateway, verifies the Ed25519 signature, answers `PING`, and for `/analysis` posts a **type-5 deferred response** straight to the Discord API (so the user sees "thinking…"), then invokes **Lambda B asynchronously** (`boto3 … InvocationType="Event"`) and returns. No threads, no timeout race.
- **Lambda B (engine mode, `agent/analyst/engine.py`)** — runs the Claude tool loop, posts progress + the final analysis back to the channel, and persists the conversation.

Public endpoint is an API Gateway HTTP API (Lambda Function URLs are blocked by account policy in this account).

### 4.2 Claude tool loop + fact-check pass

`engine.py`, model `claude-opus-4-8`:

- **Tools** (`agent/analyst/tools/`): `lookup_regulatory_rules`, `search_web`, `fetch_url`. Up to 20 tool calls per loop.
- **Research protocol** (system prompt): framed as an analyst for Elevance Health (Anthem Blue Cross CA); call `lookup_regulatory_rules` first, then search/read ≥3 sources, then emit a structured analysis (verdict + 3–5 findings + bottom line + "ask me about").
- **`fetch_url` fallback:** standard HTTP + BeautifulSoup → Jina Reader (`r.jina.ai`) on 403/PDF/error. `search_web` uses Jina Search (`s.jina.ai`).
- **Fact-check loop:** a second Opus pass re-verifies the claims with the same tools and posts findings to a Discord thread, returning a corrected analysis with merged citations.

### 4.3 Persistence

`agent/analyst/persistence.py` stores conversation state in the `conversations` table (Neon Postgres): `id`, `messages` (JSONB), `created_at`, `updated_at`. CRUD: `create/load/update_conversation`. A `/analysis` call may reference a prior `conversation_id` to continue a thread.

```mermaid
sequenceDiagram
    participant U as User (Discord)
    participant GW as API Gateway
    participant A as Lambda A (interactions)
    participant B as Lambda B (engine)
    participant DB as Neon (conversations)
    U->>GW: /analysis <query>
    GW->>A: signed interaction
    A->>U: type 5 deferred ("thinking…")
    A-->>B: async invoke (Event)
    B->>DB: load/create conversation
    B->>B: Claude tool loop (search_web, fetch_url, rules)
    B->>B: fact-check pass
    B->>DB: update conversation
    B->>U: final analysis + citations
```

Fuller diagrams: `docs/a2/sequence-diagrams.md`.

---

## 5. Data Models

Authoritative schema: `db/schema.sql`. Five tables, shared by both subsystems.

### 5.1 `scrape_runs` — one row per source run
`id`, `source`, `started_at`, `completed_at`, `status` (`running`/`completed`/`failed`), `articles_found`, `articles_new`, `error_message`.

### 5.2 `articles` — one row per discovered URL (URL is the dedup key)
`id`, `url` (UNIQUE), `title`, `published_at`, `body_text`, `source`, `category` (first URL path segment), `tags` (TEXT[]), `first_seen_at`, `scrape_run_id` → `scrape_runs`.

### 5.3 `triage_results` — the triage decision per article
`id`, `article_id` → `articles`, `scrape_run_id`, the **legacy** `title_flag/title_confidence/title_scope/title_reason` (now always NULL — title stage removed, AGE-196), the live `article_flag/article_confidence/article_summary/article_scope/article_reason`, `model`, `triaged_at`, `discord_no_sent_at`. `article_flag` now carries only `yes`/`no` (AGE-208 dropped the `uncertain` tier; the column's CHECK still permits the legacy value but it's no longer written).

### 5.4 `briefings` — the published briefing
`id`, `article_id`, `triage_result_id`, `scrape_run_id`, `what_happened`, `who`, `impact`, `why_it_matters`, `model`, `created_at`, `discord_sent_at`.

### 5.5 `conversations` — Analyst Agent state
`id`, `messages` (JSONB), `created_at`, `updated_at`.

---

## 6. Geographic Scope (Triage Targets)

Triage is scoped to seven states (kept in sync with `CLAUDE.md`):

- **Tier 1:** CA, NV, CO, MO, WI
- **Tier 2:** NY, NJ

Three relevance tiers: **National** (ACA/federal→state funding/single-payer — flagged even without a named state), **Tier 1 state-level**, **Tier 2 state-level**. The authoritative California provider watchlist is `docs/CA_Facility_List.md` (37 parent health systems).

---

## 7. Deployment & Infrastructure

Two GitHub Actions workflows, both on push to `main`:

| Workflow | Deploys | Trigger | Build |
|---|---|---|---|
| `.github/workflows/deploy.yml` | Lambda `health-insurance-monitor` | any push to `main` | deps → `./package`, add `agent/` `db/` `config.py` `scheduler.py`, zip → S3 (`health-insurance-monitor-deploy`) → `update-function-code` |
| `.github/workflows/deploy-analyst.yml` | Lambda `analyst-handler` | push to `main` touching `agent/analyst/**` etc., or manual | vendored manylinux wheels (PyNaCl, anthropic, psycopg2, bs4…) + `agent/analyst/` + `docs/regulatory-rules.md`, direct `update-function-code` |

- **Region / account:** `us-west-1` / `494883819786`. **Deploy IAM user:** `github-actions-deploy` (Actions secrets `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`).
- **Monitor scheduling:** the `health-insurance-monitor` Lambda runs on a recurring AWS trigger (EventBridge). The schedule rule is configured in AWS, not in this repo — confirm cadence in the console.
- **Analyst infra:** API Gateway (managed by Terraform under `infra/analyst/`); the Lambda itself and its env/IAM were set up manually (a reproducibility gap — see `docs/working-session.md`). The IAM role grants `analyst-handler` permission to self-invoke (Lambda A → Lambda B).
- **Logs:** CloudWatch `/aws/lambda/health-insurance-monitor` and `/aws/lambda/analyst-handler`.

> **Verification standard (from `CLAUDE.md`):** after any pipeline change, don't trust unit tests alone — deploy, invoke the Lambda against live sources, check CloudWatch for the changed code path, and check the `triage_results`/`articles` tables.

---

## 8. Preprod Environment & QE Tooling

A local sandbox that runs the exact pipeline code against isolated config, so scraper/pipeline changes can be verified before production. (The Lambda handler is just `run_pipeline()`, so a local run is a faithful sim.)

- **Isolated DB:** local Postgres `health_insurance_news_preprod` (schema from `db/schema.sql`).
- **Isolated Discord:** a PreProduction channel category — `p-system` (health checks), `p-alerts`, `p-alerts-maybe`, `p-alerts-no` — with webhooks in a gitignored `.env.preprod` at the repo root.
- **Safety guard:** `qa/lib/preprod_env.py` refuses to run unless the config really is preprod (DB name + the `p-system` webhook id must match) — prevents an accidental prod run.
- **QE commands (`qa/`):** `preprod.pipeline.run.py` (whole pipeline), `preprod.pipeline.sources.list.py` / `preprod.pipeline.sources.run.py <source>` (one source, scrape + health check, no triage), `preprod.db.rebuild.py` / `preprod.db.truncate.py` / `preprod.db.status.py`. Runbook: `qa/README.md`.
- **How QE works:** the Quality Engineer tests from the issue contract (black-box), inspects via psql, the PreProduction Discord channels, and the run's stdout — never by reading implementation source.

---

## 9. Source Roster

**Live on `main`:** the 23 sources in §3.1. The source backlog is cleared — every monitor written for the project has been merged and re-wired to the `SOURCES` registry. City of Hope (AGE-84) was merged then deliberately pulled back. New sources are added via the `new-source` skill (adds a monitor module + a `SOURCES` entry + tests, then a QE pass).

---

## 10. Configuration (Environment Variables)

| Variable | Used by |
|---|---|
| `DATABASE_URL` | both — Postgres connection (prod Neon / local / preprod) |
| `ANTHROPIC_API_KEY` | both — Claude API |
| `DISCORD_WEBHOOK_URL`, `DISCORD_NO_WEBHOOK_URL`, `DISCORD_HEALTH_CHECK_WEBHOOK_URL` | monitor — alert + health-check channels (`DISCORD_UNCERTAIN_WEBHOOK_URL` deprecated, AGE-208, no longer read) |
| `DISCORD_BOT_TOKEN` | monitor — bot-posts the `yes`/`no` alerts (AGE-207); also Analyst Agent bot posting |
| `DISCORD_APPLICATION_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_GUILD_ID` | Analyst Agent — signed interactions |
| `JINA_API_KEY` | Analyst Agent — Jina Reader/Search |
| `AWS_REGION`, `AWS_LAMBDA_FUNCTION_NAME` | Analyst Agent — self-invocation |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | CI/CD deploy (GitHub Actions secrets) |
| `BECKERS_PAYER_FEED_URL` | monitor — Becker's feed (via `config.py`) |

`.env.preprod` overrides `DATABASE_URL` and the Discord webhook URLs; `ANTHROPIC_API_KEY`/`JINA_API_KEY`/`DISCORD_BOT_TOKEN` fall through from `.env`.

---

## 11. Testing

Unit tests cover scraper, triage, summarizer, and Discord logic. No unit test hits a live HTTP endpoint or live DB — HTTP is mocked with fixtures + the `responses` library; the DB layer with `unittest.mock`. Run with `pytest`.

**Test names are behavioral specs** — `test_<function>_<expected outcome>_<when condition>` (e.g. `test_already_seen_returns_true_when_url_exists_in_db`). Reading the suite by name should read like a specification. **Assert on outcomes** (what was written/returned), not on call counts.

Unit tests are necessary but not sufficient for pipeline changes — see the verification standard in §7 and the monitor-verification standard in `CLAUDE.md`.

---

## Appendix A — beckerspayer.com Technical Reference

Reference for the original Becker's Payer source (`beckers`). Still accurate; retained for maintenance.

### A.1 Site Structure
Becker's Payer is part of the Becker's Healthcare network, focused on payers: contracting, network changes, M&A, reimbursement, policy.

- **Sections → categories:** Strategy (Financial, Legal, M&A, Payer Issues, Rankings & Ratings, Virtual Care); Leadership & Workforce (Executive Moves, Leadership, Workforce); Policy (Contracting, Policy Updates, Research & Analysis).
- **URL patterns:** category article `/category/article-slug/`; tagged article `/category/tag/article-slug/`.
- **Tags** (WordPress tags under Payer Issues): `medicare-advantage`, `medicaid`, `aca`. Publish rate ~5 articles/day.

### A.2 RSS Feed
`https://www.beckerspayer.com/feed/` — 10 items (fixed), full article HTML in `content:encoded` (no second request needed), not Cloudflare-blocked, ~2-day window. Category/tag feeds (`/payer/feed/`) and any query string (`?posts_per_page=50`) return **403**.

### A.3 Article Pages
Direct HTTP fetch is **403** (Cloudflare); headed Chrome passes. Body selector `.entry-content`, title `article h1`, date `<time datetime>`, tags from the `NewsArticle` JSON-LD `keywords` field (lowercase, vs mixed case in RSS).

### A.4 Sitemap
Index `https://www.beckerspayer.com/sitemap_index.xml` — not blocked; 16 post sitemaps (`post-sitemap1..16.xml`), 2013→present, `<loc>` + `<lastmod>` per entry. Sufficient for date-filtered backfill without fetching article pages.

### A.5 Backfill
RSS pagination is blocked (A.2), so backfill uses category listing pages via Chrome CDP (Cloudflare blocks plain `requests` to listing pages). Parse `.entry-main__posts article` only (excludes "most read" sidebar), skip URLs already in `articles` and articles older than the cutoff, paginate `/page/N/` until the cutoff is hit. CDP setup:

```
'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' --remote-debugging-port=9222 --user-data-dir=/tmp/chrome-debug
```

Connect via `playwright.chromium.connect_over_cdp("http://localhost:9222")`. Backfill is a laptop-only, manual operation — it is not part of the Lambda pipeline.
