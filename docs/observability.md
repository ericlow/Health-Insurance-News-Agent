# Production Observability Plan

_The SRE's run-on-start monitoring plan for the Health Insurance News Agent production system. One entry per feature/pipeline: the **healthy signal** (specific, measurable), **how to observe it** (the exact prod query / log filter / command), the **first-run caveat**, and the **failure modes** to watch. Authored by the SRE with prod-verified input from the Dev (`he-dq-main2-dev`) and QE (`he-dq-main2-qe`), 2026-12-24._

> **This is an observe-and-report plan, not an alerting plan.** Nothing here pages. The SRE runs these checks on a self-paced cadence (~daily; tighter after a feature lands or an incident), records each check in `docs/PRODUCTION-STATUS.md`, and reports to the Dev **only on a problem**. Silent when healthy.

> **Run SHAPE, not rows-present.** A feature can have every row present and still be broken — it timed out, retried, double-posted, ran late, or stored a block page. "Ran once, cleanly, within its time budget, fully processed" is the real check. `status='completed'` is **not** health (a broken scraper returns `found=0, status=completed` and looks green).

---

## 0. What's reachable in prod (verified 2026-12-24)

| Channel | Reachable? | How |
|---|---|---|
| **Prod Neon Postgres** | ✅ YES | `.env` `DATABASE_URL` → host `ep-spring-darkness-a6ypj12q-pooler.us-west-2.aws.neon.tech`, db `neondb` (**this is prod** — holds live rows). Query with `psql "$DATABASE_URL"` (PATH `/opt/homebrew/opt/libpq/bin`). |
| **CloudWatch LOGS** | ✅ YES | AWS creds in `.env` (IAM `github-actions-deploy`). Log group `/aws/lambda/health-insurance-monitor`, region `us-west-1`. `filter-log-events` + `get-function-configuration` (read) work. |
| **gh deploy status** | ✅ YES | `gh run list` — workflow "Deploy to Lambda", triggers on push to `main`. |
| **CloudWatch METRICS** | ❌ NO | `GetMetricStatistics` = AccessDenied. No Invocations/Errors/Duration metrics. Use logs + DB instead. |
| **EventBridge schedule rule** | ❌ NO | AccessDenied. Can't read the cadence — **infer it from `scrape_runs` timestamps**. |
| **Lambda config WRITE** (timeout/retry/env) | ❌ NO (assume) | IAM is read-oriented. Any infra change is a **finding for the Dev**, never an SRE action. |
| **Discord — write** | webhook only | Webhook URLs in `.env` are **write-only** — cannot read channel history through them. |
| **Discord — read** (to see duplicate posts) | ✅ via bot token / browser | `DISCORD_BOT_TOKEN` + `DISCORD_GUILD_ID` in `.env` via the Discord API, or a browser. Not via the webhook. |

**`.env` gotcha:** `source .env` fails to export `DATABASE_URL` (special char in the value). It works for `psql "$DATABASE_URL"` after `source .env` in this worktree today, but if a value comes back empty, load with python-dotenv `load_dotenv()` instead.

**Cadence:** whole pipeline runs **every ~6h** (observed ticks ~02:00, 14:00, 20:00 UTC). EventBridge rule is unreadable — always infer cadence from `scrape_runs` timestamps. Lambda entry point is `agent/lambda_handler.py::handler` → `run_pipeline()`.

---

## ENTRY 1 — PIPELINE RUN SHAPE (top-level; check this FIRST)

**This is the entry that catches the 6am-incident class of failure — a pipeline-level fault no single source row reveals.** The pipeline is one Lambda invocation that scrapes all 24 sources, triages, briefs, and posts. The canonical source `beckers` writes exactly one `scrape_runs` row per pipeline run, so it is the per-run anchor.

### Healthy signal (ALL must hold per scheduled tick)
- (a) **Exactly ONE `beckers` `scrape_runs` row per ~6h tick.** More than one inside a ~15-min window = **retry storm**.
- (b) **Max pipeline duration < 300s.** Today's clean run was ~89s end-to-end. `Duration: 300000.00 ms` = timeout.
- (c) **Exactly one `[scheduler] Pipeline run complete` per tick** in CloudWatch logs.
- (d) **Every source that ran has `status='completed'` with `found` ≥ its baseline** (Entry 2).

### How to observe it

**DB — retry-storm check (cleanest, no AWS needed):**
```bash
source .env   # loads DATABASE_URL; PATH="/opt/homebrew/opt/libpq/bin:$PATH"
psql "$DATABASE_URL" -c "
  SELECT date_trunc('minute', started_at) AS batch_min, count(*) sources, count(DISTINCT source) distinct_src
  FROM scrape_runs WHERE started_at > now() - interval '48 hours'
  GROUP BY 1 ORDER BY 1 DESC;"
```
Healthy = one tight cluster of ~24 rows within ~1–2 min per tick. Incident = **multiple clusters spanning many minutes** (the 6am signature below).

**DB — canonical anchor count (the sharpest single query):**
```bash
psql "$DATABASE_URL" -c "
  SELECT started_at FROM scrape_runs
  WHERE source = 'https://www.beckerspayer.com/feed/' ORDER BY started_at DESC LIMIT 6;"
```
Healthy = rows ~6h apart. Incident = **2–3 `beckers` rows minutes apart** = retry storm. _Pin the anchor to the **exact** current string, not `LIKE '%beckerspayer%'` — prod still holds two dead legacy variants (`beckerspayer.com [monitor]`, `[backfill]`, last active July 2026) that a non-recency-ordered query would otherwise pick up._

**CloudWatch — the definitive timeout/retry signature:**
```bash
source .env
AWS_ACCESS_KEY_ID=$AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY=$AWS_SECRET_ACCESS_KEY \
  aws logs filter-log-events --log-group-name /aws/lambda/health-insurance-monitor \
  --region us-west-1 --start-time $(( ($(date +%s) - 86400) * 1000 )) \
  --filter-pattern '"Starting pipeline run"' \
  --query 'events[].message' --output text
```
- If the **same RequestId** appears on 2+ `[scheduler] Starting pipeline run` lines → **async retry** (NOT two real triggers; real triggers have distinct RequestIds). **This same-RequestId test is THE signature.**
- Also filter for `Task timed out` / a REPORT line with `Duration: 300000.00 ms`.

**DB — QE's run-shape battery (all DB-observable; rows-present is blind to all of these):**
```bash
# (i) EXACTLY ONCE per cycle — 0 rows returned = healthy; any row = a source that fired >1x (double/triple fire)
psql "$DATABASE_URL" -c "SELECT source, count(*) FROM scrape_runs WHERE started_at > now()-interval '6 hours' GROUP BY source HAVING count(*)<>1;"
# NOTE: this canNOT catch a MISSED run — a source that writes no row is simply absent from GROUP BY, never count=0.
# To catch a source that silently stopped emitting ANY row (dropped from registry / crashed before the run-row insert),
# diff the tick's source set against the known active roster instead:
psql "$DATABASE_URL" -c "WITH tick AS (SELECT DISTINCT source FROM scrape_runs WHERE started_at > now()-interval '6 hours') SELECT count(*) AS sources_this_tick FROM tick;"  # expect = active roster size (20 working today; 24 incl the 4 dead that still write a failed row)
# (ii) STUCK/HUNG run that never reached a terminal state — THIS is what the naive rows-present check missed.
# Bound BOTH ends: older than 5min (a healthy run finishes in seconds) AND within the last ~12h (current/prev tick).
# The upper bound matters — prod holds ancient orphaned 'running' rows from 2026-08-27 (scripps.org/news, hoag,
# ucihealth: processes that died mid-run back in August, never updated). Without it they false-flag every cycle.
psql "$DATABASE_URL" -c "SELECT * FROM scrape_runs WHERE status='running' AND started_at < now()-interval '5 minutes' AND started_at > now()-interval '12 hours';"
# (iii) DURATION BUDGET — a run that 'tripled its time' even if it eventually completed
psql "$DATABASE_URL" -c "SELECT source, completed_at-started_at AS dur FROM scrape_runs WHERE status='completed' AND started_at > now()-interval '24 hours' ORDER BY dur DESC LIMIT 10;"
# (iv) ROW<->RUN tie — articles_new must equal rows actually written with that scrape_run_id (partial-write/accounting bug)
psql "$DATABASE_URL" -c "SELECT sr.id, sr.articles_new, count(a.id) FROM scrape_runs sr LEFT JOIN articles a ON a.scrape_run_id=sr.id WHERE sr.status='completed' AND sr.started_at > now()-interval '24 hours' GROUP BY 1,2 HAVING sr.articles_new<>count(a.id);"
```

**Discord (needs read — bot token/browser):** 3 identical health-check posts within ~11 min = the triple-post symptom.

### First-run caveat
On a **first-sight / backfill day** (a newly merged source, or a long gap), the combined article list is large and triage/summarization can push past 300s → this is exactly what trips the retry. Expect elevated `articles_new` and longer duration right after a deploy; distinguish "one slow-but-single run" (tolerable) from "timed out and retried" (incident).

### Failure modes
- **300s timeout → async retry storm.** Lambda has no `EventInvokeConfig`, so AWS default `maxRetryAttempts=2` → 1 original + 2 retries = **3 full pipeline passes sharing one RequestId**. Symptom: triple health-check posts, alerts sent ~12 min late (only the final completing pass sends them).
- **ANCHOR INCIDENT (2026-12-23 14:00 UTC = 6am PT):** first invocation timed out at 300s during triage/summarization of ~100 first-sight backfill articles; retried 3×. Verified in DB as a `scrape_runs` cluster spanning **14:00→14:11 UTC** (two waves of ~24) vs. the single ~1-min cluster of a healthy tick.
- **STATUS: OPEN / NOT FIXED.** Dev's recommended fix (not yet applied, needs Eric + prod infra write): (a) set `maxRetryAttempts=0`, (b) raise timeout 300s→900s. **Will recur on any heavy-backfill day until fixed.** This is a standing finding, not a new one each time it recurs.

---

## ENTRY 2 — PER-SOURCE SCRAPE HEALTH (silent-zero watch)

24 sources registered in `agent/sources.py` `SOURCES`. Each writes one `scrape_runs` row per tick with `articles_found` (listing size the scraper SEES — the stable silent-zero baseline) and `articles_new` (net-new inserts — near 0 in steady state, spikes once on first sight). **Watch `found`, not `new`.**

> **`source` means two different things — don't cross them.** `scrape_runs.source` = the **full listing URL** (what the Entry 1/2 queries return, e.g. `https://www.coveredca.com/press-releases`). `articles.source` = a **short domain label** (what the Entry 3 identity check uses, e.g. `coveredca.com`). The baseline table below is keyed by the **short registry key** (`covered_ca`) — none of the three are string-equal, so mapping between the table and query output is manual.

### Healthy signal
`status='completed'` AND `articles_found` within ~30% of the per-source baseline below.

### Baselines (`articles_found`, prod-verified over 14 days + today's clean pass)
| Source key | ~found | | Source key | ~found |
|---|---|---|---|---|
| kff (7 state feeds) | 70 | | providence | 15 |
| calpers | 47 | | ucla | 12/13 |
| uc_davis | 30 | | john_muir | 10/11 |
| covered_ca | 25 | | beckers | 10 |
| healthcare_dive | 19 | | ucsd | 10 |
| ucsf | 14 | | scripps | 10 |
| scan | 11 | | uhg | 10 |
| aetna/cvs | 10 | | hoag | 8 |
| sharp | 8 | | uci | 6 |
| sutter | 5 | | cigna | 5 (RSS cap) |

### How to observe it
```bash
psql "$DATABASE_URL" -c "
  SELECT source, status, articles_found, articles_new, started_at
  FROM scrape_runs
  WHERE started_at = (SELECT max(started_at) FROM scrape_runs s2 WHERE s2.source = scrape_runs.source)
    AND started_at > now() - interval '24 hours'   -- recency guard: skip dead/retired endpoints
  ORDER BY articles_found ASC NULLS FIRST;"
```
Look at the **top of the list** (lowest found) first — that's where silent-zero and blocks surface. **The recency guard is load-bearing:** without `started_at > now() - interval '24 hours'`, a retired endpoint's stale `found=0` row (e.g. `scripps.org/news`, last run 2026-12-13, no longer in the registry) sits at the top of the list every tick and reads as a live silent-zero. Any source that *should* run but has no row in the last 24h is itself a finding (missed run — Entry 1).

### First-run caveat
A newly merged source has few/no prior rows to baseline against — use QE's handoff baseline for that source until a few prod ticks accumulate. `uc_davis` legitimately swings 0↔30 (intermittent empty RSS); don't treat a single 0 as broken, but a **persistent** 0 is.

### Failure modes
- **Silent zero** (`found=0, status=completed`) — a broken scraper looks green. Flag any *actively-running* source stuck at 0. _As of 2026-12-24 there is **no current live silent-zero** among the 20 active sources — all are at/near baseline._
- **KFF partial drop** — KFF is 7 states × ~10 = ~70. A drop to ~10/~20 means some state feeds silently dropped; 70 is the whole-feed health number.
- **RSS caps are normal, drops below them are not** — cigna capped at 5, healthcare_dive ~19, KFF ~70.
- **CMS migration / endpoint retirement** — `found` drops to 0 or titles come back empty/garbage; sometimes the source URL string itself is retired and replaced. History: covered_ca (Jekyll→Sanity), scan (Next Pages→App Router killed `__NEXT_DATA__`), caloptima/scan (Sitecore+Next), **scripps (migrated `/news` → `/about-us/news-center` ~2026-12-13 — old string retired after 503 runs with found ranging 0..10, new string healthy @10)**. The retired `scripps.org/news` string still sits in `scrape_runs` history; the 24h recency guard in the query above is what keeps it from reading as a live zero.

---

## ENTRY 3 — SOURCE→STORE IDENTITY & SOFT-404 / BLOCK-PAGE DETECTION

`status='completed'` with rows present does **not** prove the scraper saw real content. A 200 response can be a CDN challenge or soft-404, and the pipeline may store the block page's text as article bodies.

### Healthy signal
Stored `articles` rows for a source have **real titles/URLs matching the live listing** (0 missing / 0 extra vs. what the source actually published), and **bodies contain article prose, not challenge text**.

### How to observe it

**(a) Narrow challenge sentinels — NOT a broad blocklist** (QE learned this the hard way: generic tokens like `Y0057_` CMS codes, "About <Org>" boilerplate, "copyright", literal `$` in slugs appear in *healthy* bodies and would false-positive):
```bash
psql "$DATABASE_URL" -c "
  SELECT source, url FROM articles
  WHERE first_seen_at > now() - interval '7 days' AND (
        body_text ILIKE '%vercel security checkpoint%'
     OR body_text ILIKE '%attention required%'
     OR body_text ILIKE '%just a moment%'
     OR body_text ILIKE '%enable javascript%'
     OR body_text ILIKE '%cf-chl%'
     OR body_text ILIKE '%could not be found%'
     OR body_text ILIKE '%<title>error page</title>%'   -- CVS serves this at HTTP 200: a true soft-404
  ) ORDER BY source;"
```

**(b) Length floor** — challenge/not-found pages are tiny or fixed-size; healthy bodies run 2k–20k chars:
```bash
psql "$DATABASE_URL" -c "
  SELECT source, url, length(body_text) len FROM articles
  WHERE first_seen_at > now() - interval '7 days'
    AND (body_text IS NULL OR length(body_text) < 500)
  ORDER BY source, len NULLS FIRST;"
```
Also watch for a **uniform-length anomaly**: all of one run's bodies ~the same small size = the whole run got the challenge page.

**(c) Listing-level (strongest signal, best in logs):** a `completed` run with `articles_found=0` for a normally-productive source IS a block signal — the listing fetch got the challenge page but didn't raise. This overlaps Entry 2's silent-zero check.

**(d) Source→store identity diff** (QE's recurring check): fetch the authoritative listing via that source's **required fetch path** (standard / Jina / Jina-browser / curl_cffi — see catalog below), parse `(url, title)` **independently of the monitor's own parser**, then diff as sets against `SELECT url, title FROM articles WHERE source='<src>'`. For URLs in both, assert `db.title == live.title`. Identity costs **1 listing fetch per source** — do NOT re-fetch bodies for it.

### Identity-diff alert rules (the nuance — most "extra"/"missing" is benign)
- **MISSING where the live item is RECENT (published < ~48h) = HIGH sev, the canary.** The scraper is blind to new content (selector broke / fetch blocked). This is the one that matters.
- **EXTRA is EXPECTED** for capped/rolling sources (we keep history after items leave the live window) — do **not** alert on extra for `coveredca, aetna, caloptima, cityofhope, pih, uhg, scan`. Only alert missing, and only for items newer than the OLDEST live item (older "missing" just rotated out).
- **Full-listing sources (`calpers`, `dmhc`)** — extra can mean a URL changed; low-sev look, not a page.
- **MOVING WINDOW:** recent-only / lastmod sources shift if the source publishes mid-check. **Re-read the live listing and re-diff before reporting — only a diff that PERSISTS across two simultaneous reads counts.**

### Failure modes
- **Block-page-served-as-HTTP-200** (the insidious one — looks like success): Jina/fetch returns 200 with an embedded challenge page; soft-404 (CVS `<title>Error Page</title>`, UHG page-not-found) returns 200 with content. Signal: `found` drops / bodies hit a sentinel / bodies under the length floor, `status` still completed.
- **NULL body is by-design for a couple of monitors** (e.g. DMHC stores the row even when the body fetch yields none) → treat NULL as **WARN + investigate**, not an auto-report; pair with identity (is the URL still valid?).
- **Garbage bodies after a migration** — titles present but body_text boilerplate/empty.

---

## ENTRY 4 — LIVE PROD DEFECTS (standing findings as of 2026-12-24)

**4 of 24 sources have NEVER succeeded in prod** — 0 completed runs ever, failed every run. 20/24 actually work in prod today, not 24. These are open findings already relayed to the Dev; do not re-report as new each tick, but track that they remain dead.

| Source | Error | Root cause | Fix |
|---|---|---|---|
| pih_health, dmhc, caloptima | `'JINA_API_KEY'` (Python KeyError) | Lambda env has **no `JINA_API_KEY`**. Env = ANTHROPIC_API_KEY, DATABASE_URL, 4× DISCORD_*. The 3 Jina-based monitors crash on first line. | Add `JINA_API_KEY` to Lambda env. **Not a code change** — `deploy.yml` only does `update-function-code`, never touches env. |
| city_of_hope | `City of Hope listing unreachable (Cloudflare block after retries)` | `curl_cffi` TLS impersonation clears Cloudflare from laptop/preprod but **not from Lambda datacenter IPs** (Cloudflare challenges datacenter IP reputation regardless of TLS fingerprint). | Likely **unfixable on Lambda** without residential/proxy egress. Open question for Eric. |

**Preprod baselines for the dead sources** (QE, 2026-12-23 — use as the "normal" volume once/if they recover in prod): `dmhc` ~57 (grows), `caloptima` ~10 (recent-only, moving), `pih_health` ~4 (rolling), `city_of_hope` ~10 (recent-only).

### How to observe (confirm still-dead or newly-recovered)
```bash
psql "$DATABASE_URL" -c "
  SELECT source, status, error_message, started_at FROM scrape_runs
  WHERE (source ILIKE '%caloptima%' OR source ILIKE '%dmhc%' OR source ILIKE '%pih%' OR source ILIKE '%cityofhope%')
  ORDER BY started_at DESC LIMIT 12;"
```
Report to Dev **only if state changes** — e.g. a Jina source starts succeeding (key was added) or a working source newly fails.

---

## ENTRY 5 — ANALYST AGENT (on-demand subsystem)

`/analysis` Discord slash command → `analyst-handler` Lambda (two modes: interactions + engine). On-demand, not scheduled — so there is no steady-state tick to watch. Observe only after a user runs a query.

### Healthy signal
A `/analysis` invocation produces: a type-5 deferred ("thinking…") within ~3s, then a final analysis posted to the channel, and a new/updated row in the `conversations` table.

### How to observe it
```bash
psql "$DATABASE_URL" -c "SELECT id, created_at, updated_at FROM conversations ORDER BY updated_at DESC LIMIT 5;"
```
CloudWatch log group `/aws/lambda/analyst-handler` for the tool-loop + fact-check pass. Deploy via `.github/workflows/deploy-analyst.yml`.

### First-run caveat / failure modes
- Lambda B is invoked async (`InvocationType="Event"`) — if Lambda A's self-invoke IAM breaks, the user sees "thinking…" forever with no final post. No `conversations` row updates = engine never ran.
- API Gateway (not Function URL — blocked in this account) fronts the interaction; a 401 means Ed25519 signature verification / `DISCORD_PUBLIC_KEY` drift.

---

## Baseline check routine (run on start + each cadence tick)
1. **Entry 1** — pipeline run shape (retry storm, duration, one "complete", cadence). *The 6am class lives here.*
2. **Entry 2** — per-source `found` vs. baseline (silent-zero).
3. **Entry 3** — block-page / soft-404 scan on recent bodies.
4. **Entry 4** — confirm the 4 known-dead sources' state hasn't changed.
5. Record a dated line in `docs/PRODUCTION-STATUS.md` (healthy one-liner, or the finding + evidence).
6. Report to the Dev (`he-dq-main2-dev`) **only on a problem**, with run-shape evidence (the query + what it showed).

---

## Appendix — Fetch catalog for the source→store identity diff (QE, observed 2026-12-23)

For Entry 3's identity check: each source must be re-fetched via its **required path** (a standard GET won't reach a Jina/curl_cffi source), then parsed from its **ground-truth listing**. Capped sources never exceed their cap (`found` > cap = bug); "grows" sources trend up; MOVING sources need the simultaneous re-read before reporting.

| Source | typical found | window | fetch path | ground-truth listing | date source |
|---|---|---|---|---|---|
| coveredca | 25 | capped 25 | standard (Sanity GROQ, proj `gklaeeuu`) | `*[_type==pressRelease&&language==en]\|order _createdAt desc[0..25]` | slug `YYYY/MM/DD` else `_createdAt` |
| healthcare_dive | ~19 | rolling (20 feed −1 spons) | standard + UA | `/feeds/topic/payers/` entries[:20], drop `/spons/` | RSS pubDate→UTC |
| calpers | ~47 | grows | standard + UA | `/newsroom/calpers-news` `<a>` in dated `<li>` | `Month DD,YYYY` in li |
| uhg | 10 | capped top10 | standard + UA | `/newsroom/news.html` `div.story-result` top10 | card `data-article-date` |
| scan | ~11 | rolling | standard + UA | `/about-scan/press-releases` `<a>/press-releases/<slug>` excl archive/self | card `Month DD,YYYY` |
| aetna→cvs | 10 | capped top10 by lastmod (MOVING) | standard + UA | `cvshealth.com/sitemap.xml` locs `/news/company-news\|community` sort lastmod | article `<meta publishDate>` |
| pih_health* | ~4 | rolling | Jina default + Bearer | `r.jina.ai` `/about-us/newsroom` `## Press Releases` sec; **EXCLUDE** `/in-the-news/` | `Month DD,YYYY` |
| dmhc* | ~57 | grows | Jina default + Bearer | `r.jina.ai` `/Resources/Newsroom/PressReleases.aspx`; URL up to first whitespace (title-attr!) | `**Month DD,YYYY**` |
| caloptima* | ~10 | recent-only (MOVING) | Jina **browser** (`X-Engine:browser`) + Bearer; retry on "Vercel Security Checkpoint" | `r.jina.ai` `/about-us/press-releases` `## [Title](.../press-releases/<slug>)` excl self | article dateline `CITY, Calif. (Month DD,YYYY)` |
| city_of_hope* | ~10 | recent-only | `curl_cffi impersonate=chrome120` (ONLY path; Jina blocked); retry 3× | `/about-city-of-hope/newsroom/press-releases-statements` `.card__content` | `.field--name-field-date 'Mon DD,YYYY'` |

\* Currently **dead in prod** (Entry 4) — catalog applies once recovered. `caloptima` dates are the article DATELINE, not sitemap lastmod. `city_of_hope` is curl_cffi-only and fragile (intermittent 403→retry→fail). QE holds the exact independent-parse snippet for each source if a deeper identity check is needed.
