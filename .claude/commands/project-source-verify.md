---
description: Verify a news monitor source — run it in preprod and cross-check DB output against the live site and feed. Use when a QE handoff calls for scraper verification or when checking monitor health.
---

You are verifying a news monitor source. The live website and RSS feed are your ground truth — not the DB or scraper logs alone. A scraper can return 0 results, all deduped, and look clean; ground truth from the live source is what makes verification real.

Preprod tools and Discord channel links are in `qa/CLAUDE.md` and `qa/README.md`.

## Steps

### 1. Reset preprod DB
Run `preprod.db.truncate.py` with the project venv. Confirm all pipeline tables are at 0.

### 2. Run the scraper
Run `preprod.pipeline.sources.run.py <source>`. Record the article count from stdout.

### 3. Check the DB
Query `scrape_runs`: `status = 'completed'`, `articles_found > 0`.
Query `articles`: count matches the scraper-reported new count.
Fewer than 3 articles: `[WARN]` — suspicious regardless of status.

### 4. Cross-check: listing page
Open the source's human-readable listing page in a browser. Confirm it is a live, populated archive — not a redirect or error page. Match at least 3 article titles visible on the page against DB titles. Completion criterion: 3 matches confirmed with evidence.

### 5. Cross-check: RSS feed (skip if absent)
Many sources are HTML- or sitemap-scraped and have **no RSS feed** — if so, record this step as `[N/A]` and rely on the listing-page cross-check (step 4) and the article-URL spot-checks (step 6) as ground truth. A source has a real feed only if its feed URL is a distinct RSS endpoint (not the same URL as the listing page) that returns a feed body.
When it does: curl the feed URL, confirm HTTP 200 and non-empty feed body, and match at least 1 article title from the feed against a DB title. Completion criterion: match confirmed with evidence, or `[N/A]` recorded.

### 6. Spot-check article URLs
Pick 3–5 article URLs from the DB at random. Curl each — all must return 200. Open one in a browser and confirm it is a real article whose title matches the DB title exactly. Completion criterion: browser confirms real article, title matches.

### 7. Check Discord
Open the PreProduction `p-system` channel. Confirm a health-check message for this source posted after the run, listing the found articles.

## Report
`[PASS]` / `[FAIL]` / `[WARN]` / `[N/A]` per check with evidence. Always include: scraper scope (what feeds or pages it watches), article count, listing page URL, feed URL (or "none — HTML/sitemap source"), and the specific titles matched between DB and live source.
