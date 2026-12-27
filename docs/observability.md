# Production Observability Plan

_The SRE's monitoring plan for the Health Insurance News Agent in production. It has one entry per feature or pipeline. Each entry gives four things: the **healthy signal** (what "working" looks like, stated so you can measure it), **how to observe it** (the exact query, log filter, or command to run against production), the **first-run caveat** (what looks alarming the first time but isn't), and the **failure modes** (what breaks, and how it shows up). Authored by the SRE with production-verified input from the Dev (`he-dq-main2-dev`) and QE (`he-dq-main2-qe`), 2026-12-24._

> **This plan observes and reports. It does not alert.** Nothing here pages anyone. The SRE runs these checks on its own schedule (about daily; more often right after a feature ships or an incident), writes each check into `docs/PRODUCTION-STATUS.md`, and messages the Dev **only when something is wrong**. When production is healthy, it stays quiet.

> **Check the shape of the run, not just whether rows landed.** A feature can have every row in the database and still be broken — it timed out, ran twice, posted twice, ran late, or saved a block page instead of a real article. The real test is: did it run once, finish inside its time budget, and process everything? A `status='completed'` row is **not** proof of health — a broken scraper returns zero articles, marks itself `completed`, and looks green.

---

## Glossary — the shorthand used in this plan

- **Tick** — one scheduled run of the whole pipeline. The pipeline fires about every 6 hours, so there are roughly 4 ticks a day.
- **Run shape** — *how* a run went, not just whether data landed. A run has a good shape when it ran once, finished inside its time budget, and processed everything. A run can leave all its rows in the database and still have a bad shape: it timed out, ran twice, posted twice, or ran late.
- **Silent-zero** — a scraper that finds zero articles but still reports success (`status='completed'`). It looks green but is actually broken. Counting rows won't catch it.
- **The canary** — the earliest warning sign that a scraper has broken: the live source shows a newly published article (less than ~48 hours old) but our database doesn't have it. That gap means the scraper has gone blind to new content.
- **Sentinel** — a specific phrase that only appears on a block or challenge page (for example, "Attention Required" or "Vercel Security Checkpoint"). If one shows up in a stored article body, we saved a block page instead of a real article.
- **Soft-404** — a page that returns HTTP 200 ("OK") but is really a "not found" or error page. The status code says success; the content says failure.
- **Moving window** — a source whose listing only shows its most recent items, so the "live" set shifts whenever the source publishes. A comparison against it can look wrong simply because the source changed between our two reads.
- **Retry storm** — one scheduled run times out, AWS automatically re-runs it, and so the same pipeline fires several times in a row. The symptoms are duplicate Discord posts and late alerts.
- **Backfill / first-sight day** — the first time a source is scraped (or a newly added source runs for the first time), every article is new, so the run has far more to process than usual. This is when the pipeline is most likely to time out.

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

**Cadence:** the whole pipeline runs **every ~6h** (observed ticks ~02:00, 14:00, 20:00 UTC). The EventBridge rule is unreadable, so always work out the cadence from the `scrape_runs` timestamps. The Lambda entry point is `agent/lambda_handler.py::handler` → `run_pipeline()`.

---

## ENTRY 1 — PIPELINE RUN SHAPE (top-level; check this FIRST)

**Check this entry first.** It catches a failure that breaks the whole pipeline at once — not just one source. A pipeline-wide failure like the 2026-12-23 timeout lives here, and no single source's row would reveal it.

The pipeline is one Lambda run. In that one run it scrapes all 23 sources, triages them, writes briefings, and posts to Discord. One source, `beckers`, writes exactly one row to the `scrape_runs` table per pipeline run. So counting `beckers` rows tells you how many times the pipeline actually ran — that makes it the anchor for the whole run.

### Healthy signal (ALL must hold per scheduled tick)
- (a) **Exactly ONE `beckers` `scrape_runs` row per ~6h tick.** More than one inside a ~15-min window means a retry storm.
- (b) **Max pipeline duration < 300s.** Today's clean run was ~89s end-to-end. `Duration: 300000.00 ms` means it hit the timeout. But note: a run **under** 300s can still double-fire (see the failure modes — the retry isn't only a timeout symptom), so use the beckers-count signature in (a), not duration, as the test for a double-run.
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
Healthy: all ~24 rows land in one tight cluster, within 1–2 minutes of each other, once per tick. Broken: the rows arrive in several clusters spread across many minutes — that is the retry storm. The 2026-12-23 timeout looked exactly like this (the signature is spelled out under Failure modes below).

**DB — canonical anchor count (the sharpest single query):**
```bash
psql "$DATABASE_URL" -c "
  SELECT started_at FROM scrape_runs
  WHERE source = 'https://www.beckerspayer.com/feed/' ORDER BY started_at DESC LIMIT 6;"
```
Healthy: the rows are ~6h apart. Broken: two or three `beckers` rows land minutes apart — that is a retry storm. Match the `source` string exactly; do not use `LIKE '%beckerspayer%'`. Production still holds two dead legacy variants (`beckerspayer.com [monitor]` and `[backfill]`, last active July 2026), and a query that isn't ordered by recency would pick those up too.

**CloudWatch — the definitive timeout/retry signature:**
```bash
source .env
AWS_ACCESS_KEY_ID=$AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY=$AWS_SECRET_ACCESS_KEY \
  aws logs filter-log-events --log-group-name /aws/lambda/health-insurance-monitor \
  --region us-west-1 --start-time $(( ($(date +%s) - 86400) * 1000 )) \
  --filter-pattern '"Starting pipeline run"' \
  --query 'events[].message' --output text
```
- If the **same RequestId** shows up on two or more `[scheduler] Starting pipeline run` lines, that is an automatic retry — not two real triggers. (Two real triggers would have different RequestIds.) This same-RequestId test is the clearest sign of a retry storm.
- Also filter for `Task timed out`, or a REPORT line with `Duration: 300000.00 ms`.

**DB — QE's run-shape battery (all DB-observable; rows-present is blind to all of these):**
```bash
# (i) EXACTLY ONCE per cycle — 0 rows returned = healthy; any row = a source that fired >1x (double/triple fire)
psql "$DATABASE_URL" -c "SELECT source, count(*) FROM scrape_runs WHERE started_at > now()-interval '6 hours' GROUP BY source HAVING count(*)<>1;"
# NOTE: this canNOT catch a MISSED run — a source that writes no row is simply absent from GROUP BY, never count=0.
# To catch a source that silently stopped emitting ANY row (dropped from registry / crashed before the run-row insert),
# diff the tick's source set against the known active roster instead:
psql "$DATABASE_URL" -c "WITH tick AS (SELECT DISTINCT source FROM scrape_runs WHERE started_at > now()-interval '6 hours') SELECT count(*) AS sources_this_tick FROM tick;"  # expect 23 rows (the active roster); every source writes a row each tick even when it fails
# (ii) STUCK/HUNG run that never reached a terminal state — THIS is what the naive rows-present check missed.
# Bound BOTH ends: older than 5min (a healthy run finishes in seconds) AND within the last ~12h (current/prev tick).
# The upper bound matters — prod holds ancient orphaned 'running' rows from 2026-08-27 (scripps.org/news, hoag,
# ucihealth: processes that died mid-run back in August, never updated). Without it they false-flag every cycle.
psql "$DATABASE_URL" -c "SELECT * FROM scrape_runs WHERE status='running' AND started_at < now()-interval '5 minutes' AND started_at > now()-interval '12 hours';"
# (iii) DURATION BUDGET — a run that 'tripled its time' even if it eventually completed
psql "$DATABASE_URL" -c "SELECT source, completed_at-started_at AS dur FROM scrape_runs WHERE status='completed' AND started_at > now()-interval '24 hours' ORDER BY dur DESC LIMIT 10;"
# (iv) ROW<->RUN tie — articles_new must equal rows actually written with that scrape_run_id (partial-write/accounting bug)
psql "$DATABASE_URL" -c "SELECT sr.id, sr.articles_new, count(a.id) FROM scrape_runs sr LEFT JOIN articles a ON a.scrape_run_id=sr.id WHERE sr.status='completed' AND sr.started_at > now()-interval '24 hours' GROUP BY 1,2 HAVING sr.articles_new<>count(a.id);"
# (v) UNTRIAGED ORPHANS — an article inserted but never triaged. In a healthy run, every new article gets a
# triage_results row in the SAME run. A row in 'articles' with no triage_results (and older than ~15 min, so it
# isn't just mid-run) means it was inserted but never processed. This is the harm a retry storm causes: pass 1
# inserts, then times out before triage; pass 2 re-scrapes but dedups those articles out, so they never get triaged.
# The retry storm is WON'T-FIX (accepted risk, Eric 2026-12-25), so THIS QUERY is the standing mitigation signal:
# run it every cycle, and when it returns rows, report the count + sources to the Dev for a triage backfill
# (a re-scrape won't help — they dedup). First batch (61: dmhc 57 + pih 4, 2026-12-25) was backfilled and cleared.
psql "$DATABASE_URL" -c "SELECT a.source, count(*) untriaged FROM articles a LEFT JOIN triage_results t ON t.article_id=a.id WHERE t.id IS NULL AND a.first_seen_at < now()-interval '15 minutes' AND a.first_seen_at > now()-interval '7 days' GROUP BY a.source ORDER BY untriaged DESC;"
```

**Discord (needs read access — bot token or browser):** three identical health-check posts within ~11 minutes is the duplicate-post symptom of a retry storm.

### First-run caveat
Watch out on a first-sight or backfill day — a newly added source, or a run after a long gap. On those days every article is new, so the combined list is large. Triaging and summarizing a large list can push the run past the 300s timeout, and that is exactly what sets off a retry. So right after a deploy, expect a higher `articles_new` and a longer run. The thing to judge is whether it was one slow run that still finished (tolerable) or a run that timed out and then retried (an incident).

### Failure modes
- **300s timeout → retry storm.** The Lambda has no `EventInvokeConfig`, so it uses the AWS default of `maxRetryAttempts=2`. That means 1 original run plus 2 retries — three full pipeline passes, all sharing one RequestId. The symptom: three duplicate health-check posts, and alerts arriving about 12 minutes late (only the final pass, the one that completes, sends them).
- **ANCHOR INCIDENT (2026-12-23 14:00 UTC = 6am PT):** the first run timed out at 300s while triaging and summarizing ~100 first-sight backfill articles, then retried 3×. In the DB it shows up as a `scrape_runs` cluster spanning **14:00→14:11 UTC** (two waves of ~24 rows), versus the single ~1-minute cluster of a healthy tick.
- **NOT only a timeout (learned 2026-12-25 07:23).** The retry is broader than the heavy-backfill/timeout case above. Because `maxRetryAttempts` ≥ 1, **any** async hiccup makes AWS re-run the whole pipeline — even a run well under 300s. On 2026-12-25 the 07:23 tick double-executed with one RequestId (`df9a89d5`) and two REPORT durations of 128s and 67s — neither near the timeout — showing as two beckers rows (07:23:30 + 07:26:38). So a double-fire can happen on any tick, not just a slow one. That run orphaned nothing (both passes completed) and the Discord post path was idempotent (0 duplicate posts), so no user-visible harm that time.
- **STATUS: WON'T-FIX / accepted risk (Eric, 2026-12-25).** There is no config change coming — `maxRetryAttempts` and the timeout stay as they are. So treat the double-run as an **accepted standing condition**, not a defect to chase: any tick may run twice, and on a run that dies mid-pass that can orphan articles (insert them in the pass that dies, then dedup them out of the retry so they never get triaged). Do **not** keep surfacing the retry itself as needing a fix. The orphan-check (query v) is the mitigation; run it every cycle.
  - **The mitigation is the orphan-check**, Entry 1 query (v). Run it every cycle. When it shows untriaged orphans, flag the count and sources to the Dev; the Dev runs a triage backfill (a re-scrape won't help — the orphans dedup). Workflow: SRE observes → reports → Dev backfills. The first batch (61 orphans on 2026-12-25) was cleared this way.

---

## ENTRY 2 — PER-SOURCE SCRAPE HEALTH (silent-zero watch)

There are 23 sources registered in `agent/sources.py` `SOURCES`. Each one writes a single `scrape_runs` row per tick. That row has two counts. `articles_found` is how many items the scraper saw on the listing page — it's stable from run to run, which is what makes it the baseline for spotting a silent-zero. `articles_new` is how many of those were brand-new inserts — normally near 0, with a one-time spike the first time a source is seen. **Watch `found`, not `new`.**

> **`source` means two different things — don't cross them.** `scrape_runs.source` is the **full listing URL** (that's what the Entry 1 and Entry 2 queries return, e.g. `https://www.coveredca.com/press-releases`). `articles.source` is a **short domain label** (that's what the Entry 3 identity check uses, e.g. `coveredca.com`). And the baseline table below is keyed by the **short registry key** (e.g. `covered_ca`). None of the three are the same string, so mapping between the table and the query output is a manual step.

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
Read the top of the list first — the lowest `found` values — because that's where a silent-zero or a block shows up. The 24-hour recency guard is load-bearing. Without the `started_at > now() - interval '24 hours'` clause, a retired endpoint's old `found=0` row would sit at the top of the list every tick and read as a live silent-zero. (`scripps.org/news` is the real example: its last run was 2026-12-13, and it's no longer in the registry.) One flip side: if a source that *should* run has no row at all in the last 24h, that's itself a finding — a missed run, which belongs to Entry 1.

### First-run caveat
A newly added source has few or no prior rows to compare against, so use QE's handoff baseline for it until a few prod ticks pile up. Also, `uc_davis` legitimately swings between 0 and 30 (its RSS feed is sometimes empty). So don't treat a single 0 from it as broken — but a 0 that *persists* is.

### Failure modes
- **Silent zero** (`found=0, status=completed`) — a broken scraper that looks green. Flag any source that is actively running but stuck at 0. _As of 2026-12-25 all 23 registered sources run and sit at or near baseline. No live silent-zero._
- **KFF partial drop** — KFF is 7 state feeds at ~10 each, so ~70 total. A drop to ~10 or ~20 means some of the state feeds silently stopped. 70 is the number that says the whole feed is healthy.
- **RSS caps are normal; drops below them are not** — cigna is capped at 5, healthcare_dive at ~19, KFF at ~70. The cap itself is fine; falling below it is the problem.
- **CMS migration or endpoint retirement** — `found` drops to 0, or the titles come back empty or garbled. Sometimes the source's URL itself is retired and replaced. Known history: covered_ca (Jekyll → Sanity), scan (Next.js Pages → App Router, which killed the `__NEXT_DATA__` blob the scraper relied on), caloptima and scan (Sitecore + Next.js).
  - **scripps is the worked example.** Scripps moved its newsroom from `/news` to `/about-us/news-center` around 2026-12-13. The old `/news` endpoint was retired after 503 runs (its `found` had ranged from 0 to 10 over that life). The new `/about-us/news-center` endpoint is healthy at ~10. The retired `scripps.org/news` string is still sitting in the `scrape_runs` history — the 24h recency guard in the query above is the only thing keeping it from reading as a live zero.

---

## ENTRY 3 — SOURCE→STORE IDENTITY & SOFT-404 / BLOCK-PAGE DETECTION

A `status='completed'` row with articles in it does **not** prove the scraper saw real content. A page can return HTTP 200 and still be a CDN challenge or a soft-404, and the pipeline will happily save that block page's text as if it were an article body.

### Healthy signal
The `articles` rows for a source have **real titles and URLs that match the live listing** (nothing missing, nothing extra compared to what the source actually published), and the **bodies contain real article text, not challenge-page text**.

### How to observe it

**(a) Search for specific challenge phrases — not a broad word list.** QE learned this the hard way: generic tokens like the `Y0057_` CMS code, "About <Org>" boilerplate, the word "copyright", or a literal `$` in a URL slug all appear in *healthy* article bodies and would cause false alarms. Only the narrow, challenge-specific phrases below are safe to match.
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

**(b) Length floor** — challenge and not-found pages are tiny or a fixed small size, while healthy bodies run 2,000–20,000 characters:
```bash
psql "$DATABASE_URL" -c "
  SELECT source, url, length(body_text) len FROM articles
  WHERE first_seen_at > now() - interval '7 days'
    AND (body_text IS NULL OR length(body_text) < 500)
  ORDER BY source, len NULLS FIRST;"
```
Also watch for a uniform-length anomaly: if every body from one run is about the same small size, the whole run probably got served the same challenge page.

**(c) Listing-level signal (strongest; best seen in logs):** a `completed` run with `articles_found=0` for a source that normally produces articles is itself a block signal — the listing fetch got the challenge page but didn't raise an error. This is the same thing Entry 2's silent-zero check looks for.

**(d) Source→store identity diff** (QE's recurring check): fetch the source's live listing through its **required fetch path** (standard / Jina / Jina-browser / curl_cffi — see the catalog in the Appendix), and parse the `(url, title)` pairs **with your own parser, not the monitor's**. Then compare that set against `SELECT url, title FROM articles WHERE source='<src>'`. For any URL in both, check that `db.title == live.title`. This costs one listing fetch per source — do not re-fetch the article bodies for it.

### Identity-diff alert rules
Most differences between the live listing and the stored rows are harmless. Here is how to tell which ones matter:

- **Missing + recent = the canary (HIGH severity).** If the live source shows an article published in the last ~48 hours and our database doesn't have it, the scraper has gone blind to new content — a broken selector or a blocked fetch. This is the one difference that actually matters.
- **Extra rows are expected for capped and rolling sources, so don't alert on them.** We keep history after an item scrolls off the live listing, so the database legitimately has more than the source currently shows. Do not alert on extra rows for `coveredca`, `aetna`, `caloptima`, `pih`, `uhg`, or `scan`. Only alert on *missing* items, and only when the missing item is newer than the oldest item still on the live listing (anything older just rotated out).
- **For full-listing sources (`calpers`, `dmhc`), an extra row can mean a URL changed.** That's a low-severity thing to look at, not something to report.
- **Moving-window sources need a second read before you report anything.** A recent-only or lastmod-based source shifts if it publishes partway through your check. So re-read the live listing and run the diff again — only a difference that shows up in *both* reads is real.

### Failure modes
- **Block page served as HTTP 200 (the sneaky one — it looks like success).** Jina or a plain fetch returns 200 with an embedded challenge page, or a soft-404 (CVS's `<title>Error Page</title>`, or UHG's page-not-found) returns 200 with content. How it shows up: `found` drops, a body hits one of the sentinel phrases, or a body falls under the length floor — while `status` still says completed.
- **A NULL body is by design for a couple of monitors.** For example, DMHC saves the row even when the body fetch comes back empty. So treat a NULL body as a WARN to investigate, not something to auto-report, and pair it with the identity check (is the URL still valid?).
- **Garbage bodies after a migration** — the titles are present but the `body_text` is boilerplate or empty.

---

## ENTRY 4 — SOURCE DEFECTS (CLOSED as of 2026-12-25)

Both source defects that were open on 2026-12-24 are now closed. Nothing here needs active watching; it's kept for the record and in case a Jina source regresses.

**The 3 Jina sources recovered.** Eric added `JINA_API_KEY` to the Lambda env on 2026-12-25 (now 7 vars). On the next run `pih_health` (found=4), `dmhc` (found=57), and `caloptima` (found=10) all completed. The missing key was the whole problem — a config change, not a code change (`deploy.yml` only updates function code, never env vars).

**City of Hope was removed from the codebase.** Eric pulled the feature (PR #84, merged `46cc185`, deploy green). The monitor and its test are deleted, the registry is back to 23 sources, and `curl_cffi` was dropped from requirements. So city_of_hope's Cloudflare problem is moot — the next tick won't scrape it. Its old `articles` and `scrape_runs` rows were left in the DB (not purged), but the 24h recency guard in Entry 2 already keeps that retired string from reading as a live zero, exactly like `scripps.org/news`.

| Source | Error (historical) | Root cause | Resolution |
|---|---|---|---|
| pih_health, dmhc, caloptima | `'JINA_API_KEY'` (Python KeyError) | Lambda env had **no `JINA_API_KEY`**. The 3 Jina-based monitors crashed on the first line. | **Resolved 2026-12-25** — key added to Lambda env (a config change, not a code change; `deploy.yml` only does `update-function-code`). |
| city_of_hope | `City of Hope listing unreachable (Cloudflare block after retries)` | `curl_cffi` cleared Cloudflare from laptop/preprod but not reliably from Lambda datacenter IPs. Even when it completed, bodies came back partly empty (2 of 10 on 2026-12-25). | **Resolved by removal 2026-12-25** — feature pulled (PR #84). No longer in the registry. |

**Baselines for the recovered Jina sources** (now confirmed in prod): `dmhc` ~57 (grows over time), `caloptima` ~10 (recent-only, moving window), `pih_health` ~4 (rolling).

### How to observe (confirm the Jina sources haven't regressed)
```bash
psql "$DATABASE_URL" -c "
  SELECT source, status, error_message, started_at FROM scrape_runs
  WHERE (source ILIKE '%caloptima%' OR source ILIKE '%dmhc%' OR source ILIKE '%pih%')
  ORDER BY started_at DESC LIMIT 12;"
```
Message the Dev **only if the state changes** — for example, a recovered Jina source starts failing again.

---

## ENTRY 5 — ANALYST AGENT (on-demand subsystem)

The `/analysis` Discord slash command runs the `analyst-handler` Lambda, which has two modes (interactions and engine). It runs on demand, not on a schedule, so there's no steady tick to watch. Only observe it after someone actually runs a query.

### Healthy signal
A `/analysis` call produces three things: a "thinking…" placeholder (a type-5 deferred response) within ~3 seconds, then a final analysis posted into the channel, and a new or updated row in the `conversations` table.

### How to observe it
```bash
psql "$DATABASE_URL" -c "SELECT id, created_at, updated_at FROM conversations ORDER BY updated_at DESC LIMIT 5;"
```
The CloudWatch log group `/aws/lambda/analyst-handler` has the tool-loop and fact-check pass. It deploys via `.github/workflows/deploy-analyst.yml`.

### First-run caveat / failure modes
- The engine (Lambda B) is invoked asynchronously (`InvocationType="Event"`). If the IAM permission that lets Lambda A invoke Lambda B breaks, the user is stuck looking at "thinking…" forever with no final post. The tell: no new rows in `conversations`, which means the engine never ran.
- The interaction comes in through API Gateway (not a Lambda Function URL — those are blocked in this account). A 401 means the Ed25519 signature check failed, usually because `DISCORD_PUBLIC_KEY` drifted.

---

## ENTRY 6 — SENTINEL AGENT (persistent relay + on-demand agent)

Sentinel is the conversational watch agent (AGE-195). It has two moving parts: a **persistent Cloudflare Durable Object relay** that holds a Discord Gateway socket as the @Sentinel bot, and the `analyst-handler` Lambda (`mode:sentinel` dispatch) that runs the agent loop on OpenRouter and posts the reply back. It runs on demand (per @mention), not on a schedule.

### Healthy signal
An `@Sentinel` mention produces: a `🔎 looking into that…` ack from the relay within ~1s, then a final answer posted **as Sentinel** (author id `1586569688182300886`, not AgentAnalyst) within ~8–25s, and a new/updated row in `sentinel_conversations` for that channel.

### How to observe it
```bash
# 1. Relay liveness — the DO must be holding the Gateway socket.
curl -s "$WORKER_URL/status"   # healthy: {"connected":true,"botId":"1586569688182300886","lastAck":true}

# 2. Agent invokes (per @mention) — one sentinel-mode run, no FunctionError, ~8–25s.
aws logs filter-log-events --log-group-name /aws/lambda/analyst-handler \
  --start-time $(( ($(date +%s) - 3600) * 1000 )) --query 'events[].message' --output text | grep -c 'sentinel mode'

# 3. Memory — rows recent, and bounded (<=40 messages after the AGE-216 trim).
psql "$DATABASE_URL" -c "SELECT count(*), max(updated_at), max(jsonb_array_length(messages)) AS max_msgs FROM sentinel_conversations;"
```

### Failure modes / known caveats
- **Relay goes deaf — the #1 risk.** The DO does **not** auto-reconnect yet (AGE-182). If `/status` shows `connected:false` — after a secret update, an eviction, or a dropped socket — Sentinel silently ignores every @mention until someone hits `/start`. There is no alert for this yet, so **poll `/status`** as the standing liveness check.
- **Relay code doesn't hot-reload on deploy** (AGE-214 finding). An active socket pins the DO, so `wrangler deploy` won't update the running relay without a forced restart — relevant when a relay change "deployed" but behaviour didn't change.
- **Agent errors.** A missing/invalid `OPEN_ROUTER_CHAT_AGENT_KEY` or `JINA_API_KEY` surfaces as a `KeyError` / tool failure on the `sentinel mode` invocation in CloudWatch — the ack posts but no answer follows.
- **Rate / cost.** Until AGE-214's per-channel rate-limit is live (blocked on AGE-182), an @mention flood invokes the Lambda once per mention — watch invocation count/day for cost.
- **Not yet observable:** the scanner's `scans`/`alerts` tables don't exist (scanner unbuilt) — those signals arrive with the scanner capabilities, and (per the AccessDenied-on-CloudWatch-metrics constraint) will be Neon-table-backed.

---

## Baseline check routine (run on start + each cadence tick)
1. **Entry 1** — pipeline run shape (retry storm, duration, exactly one "complete", cadence). A pipeline-wide failure like the 2026-12-23 timeout shows up here.
2. **Entry 2** — per-source `found` vs. baseline (silent-zero).
3. **Entry 3** — block-page / soft-404 scan on recent bodies.
4. **Entry 4** — confirm the 4 known-dead sources haven't changed state.
5. **Entry 6** — Sentinel relay liveness: `curl "$WORKER_URL/status"` shows `connected:true`. This is the one subsystem that fails **silently** (no auto-reconnect yet, AGE-182), so it's the most important standing check.
6. Write a dated line into `docs/PRODUCTION-STATUS.md` (a one-line "healthy", or the finding plus evidence).
7. Message the Dev (`he-dq-main2-dev`) **only on a problem**, with run-shape evidence (the query you ran and what it showed).

---

## Appendix — Fetch catalog for the source→store identity diff (QE, observed 2026-12-23)

This is for Entry 3's identity check. Each source has to be re-fetched through its **required path** — a plain GET won't reach a Jina or curl_cffi source — and then parsed from its **ground-truth listing**. A capped source never goes above its cap (`found` greater than the cap is a bug); a "grows" source trends upward over time; a moving-window source needs the second simultaneous read before you report anything.

| Source | typical found | window | fetch path | ground-truth listing | date source |
|---|---|---|---|---|---|
| coveredca | 25 | capped 25 | standard (Sanity GROQ, proj `gklaeeuu`) | `*[_type==pressRelease&&language==en]\|order _createdAt desc[0..25]` | slug `YYYY/MM/DD` else `_createdAt` |
| healthcare_dive | ~19 | rolling (20 feed −1 spons) | standard + UA | `/feeds/topic/payers/` entries[:20], drop `/spons/` | RSS pubDate→UTC |
| calpers | ~47 | grows | standard + UA | `/newsroom/calpers-news` `<a>` in dated `<li>` | `Month DD,YYYY` in li |
| uhg | 10 | capped top10 | standard + UA | `/newsroom/news.html` `div.story-result` top10 | card `data-article-date` |
| scan | ~11 | rolling | standard + UA | `/about-scan/press-releases` `<a>/press-releases/<slug>` excl archive/self | card `Month DD,YYYY` |
| aetna→cvs | 10 | capped top10 by lastmod (MOVING) | standard + UA | `cvshealth.com/sitemap.xml` locs `/news/company-news\|community` sort lastmod | article `<meta publishDate>` |
| pih_health | ~4 | rolling | Jina default + Bearer | `r.jina.ai` `/about-us/newsroom` `## Press Releases` sec; **EXCLUDE** `/in-the-news/` | `Month DD,YYYY` |
| dmhc | ~57 | grows | Jina default + Bearer | `r.jina.ai` `/Resources/Newsroom/PressReleases.aspx`; URL up to first whitespace (title-attr!) | `**Month DD,YYYY**` |
| caloptima | ~10 | recent-only (MOVING) | Jina **browser** (`X-Engine:browser`) + Bearer; retry on "Vercel Security Checkpoint" | `r.jina.ai` `/about-us/press-releases` `## [Title](.../press-releases/<slug>)` excl self | article dateline `CITY, Calif. (Month DD,YYYY)` |

`caloptima`'s dates come from the article dateline, not the sitemap lastmod. (City of Hope was removed from the registry on 2026-12-25 — PR #84 — so it's dropped from this catalog.) QE holds the exact independent-parse snippet for each source if a deeper identity check is needed.
