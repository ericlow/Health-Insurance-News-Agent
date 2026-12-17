# QE Runbook — Preprod scraping verification (AGE-199)

Preprod is a **local functional simulation** of the production Lambda. The Lambda handler is
just `run_pipeline()`, so running the pipeline locally against preprod config exercises the same
code against the same live sources — it only skips Lambda packaging/cold-start (deferred).

Preprod is isolated from production on two axes:
- **DB**: local Postgres `health_insurance_news_preprod` (not the prod Neon DB). This matters —
  the scraper dedups against `articles`, so pointed at a DB that already has everything it reports
  "0 new" and looks broken. A separate DB is what makes a scrape test real.
- **Discord**: the **PreProduction** channel category (p-alerts / p-alerts-maybe / p-alerts-no /
  p-system), never the real alert channels.

`qa/preprod_scrape.py` **refuses to run** unless the resolved DB and health-check webhook are the
preprod ones, so a misconfig can't hit production.

## One-time setup

```bash
# 1. Create the preprod DB and apply the schema
createdb health_insurance_news_preprod            # or: psql -c "CREATE DATABASE health_insurance_news_preprod"
psql "postgresql://postgres:<pw>@localhost:5432/health_insurance_news_preprod" -f db/schema.sql

# 2. Create .env.preprod from the template and fill in the preprod webhooks
cp .env.preprod.example .env.preprod
$EDITOR .env.preprod
```

Use the project venv: `/Users/eric/projects/Health-Insurance-News-Agent/.venv/bin/python3`.

## The four QE tools

### 1. Start the scrape — `qa/preprod_scrape.py`
```bash
python qa/preprod_scrape.py --list            # show source names
python qa/preprod_scrape.py --source kff      # one source: scrape + health check to p-system (NO triage) — cheap, fast
python qa/preprod_scrape.py --full            # full pipeline: all 14 sources + triage + alerts (needs API keys; slow/costs money)
```
`--source` is the scrape-focused mode: it prints the titles+URLs it saved and posts the per-source
health check. Prefer it for verifying a single scraper. `--full` exercises triage + the yes/no/maybe
alert channels too.

> **Note:** `--source` posts a *simplified* health-check header (label + articles, no per-source
> web/feed links). It's for verifying *scraping*, not the Discord header format. To check the real
> production header, use `--full`. Making `--source` header-faithful is tracked in AGE-201.

### 2. Inspect logs — stdout (Claude Code / terminal)
The script prints `run_id`, new-article count, and the newest saved titles+URLs. For a real Lambda
run (not preprod) use CloudWatch per the AWS section of the root `CLAUDE.md`.

### 3. Inspect the database — `psql`
```bash
export PP="postgresql://postgres:<pw>@localhost:5432/health_insurance_news_preprod"
psql "$PP" -c "SELECT id, source, status, articles_found, articles_new, started_at FROM scrape_runs ORDER BY id DESC LIMIT 10;"
psql "$PP" -c "SELECT title, url, published_at FROM articles ORDER BY id DESC LIMIT 20;"
psql "$PP" -c "SELECT article_id, title_flag, article_flag FROM triage_results ORDER BY id DESC LIMIT 20;"
```

### 4. Inspect Discord — browser (claude-in-chrome)
Open the **PreProduction** channels and confirm the message rendered as expected:

| Channel | Shows | Direct link |
|---|---|---|
| `p-system` | per-source health checks (what each scraper found) | https://discord.com/channels/1524595225610289162/1583022852125233204 |
| `p-alerts` | triaged "yes" briefings (`--full` only) | https://discord.com/channels/1524595225610289162/1583014015414575104 |
| `p-alerts-maybe` | triaged "uncertain" briefings (`--full` only) | https://discord.com/channels/1524595225610289162/1583022783762530374 |
| `p-alerts-no` | triaged "no" / rejected (`--full` only) | https://discord.com/channels/1524595225610289162/1583022816003883038 |

## Resetting between runs — `qa/reset_preprod_db.py`
The scraper dedups, so a second run finds "0 new". To re-see full scraper output, clear the
pipeline tables:
```bash
python qa/reset_preprod_db.py          # dry run: show row counts, change nothing
python qa/reset_preprod_db.py --yes    # actually truncate
```
Same preprod guard as the scrape tool — it refuses to run unless DATABASE_URL is the preprod DB,
so it can never truncate production. Clears `articles`, `triage_results`, `briefings`,
`scrape_runs`; leaves `conversations` (the analyst table) untouched.
