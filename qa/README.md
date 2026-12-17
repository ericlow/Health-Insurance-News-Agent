# QA tools for testing before production

These are the tools for testing the news pipeline in a safe "preprod" environment before
changes reach production.

**Preprod** is a second copy of the environment. It runs the exact same project code, but
against its own database and its own Discord channels, so a test run never touches production:

- Database: a local Postgres database named `health_insurance_news_preprod`.
- Discord: the **PreProduction** channels (`p-alerts`, `p-alerts-maybe`, `p-alerts-no`, `p-system`).

Every tool below refuses to run unless the configuration really points at preprod, so it can
never write to production by mistake.

Use the project's Python: `/Users/eric/projects/Health-Insurance-News-Agent/.venv/bin/python3`.

## One-time setup

```bash
# 1. Create the preprod database and load the schema
createdb health_insurance_news_preprod
psql "postgresql://postgres:<password>@localhost:5432/health_insurance_news_preprod" -f db/schema.sql

# 2. Create .env.preprod from the template and fill in the preprod webhooks
cp .env.preprod.example .env.preprod
$EDITOR .env.preprod
```

## The tools

### 1. Run the pipeline — `qa/preprod_scrape.py`
Runs the project's own pipeline against preprod. It is only a trigger: it sets the environment
to preprod and then calls the project's pipeline code. It has three modes:

```bash
python qa/preprod_scrape.py --list          # list the source keys (e.g. kff, beckers, cigna, ...)
python qa/preprod_scrape.py --source kff     # run ONE source: scrape it and post its health check (no triage)
python qa/preprod_scrape.py --full           # run the WHOLE pipeline: all sources + triage + Discord alerts
```

- Use `--source` to check a single scraper quickly and cheaply.
- Use `--full` to exercise everything, including triage and the alert channels (this makes AI calls).
- The health-check message is built by the project, so it looks exactly like it does in production.

### 2. Reset or rebuild the preprod database — `qa/reset_preprod_db.py`
A scrape skips articles it has already saved, so a second run finds nothing new. Empty the tables
to start fresh:

```bash
python qa/reset_preprod_db.py          # show the current row counts, change nothing
python qa/reset_preprod_db.py --yes    # empty the pipeline tables (data)
python qa/reset_preprod_db.py --rebuild  # drop everything and reload db/schema.sql (schema)
```

- `--yes` clears data (`articles`, `triage_results`, `briefings`, `scrape_runs`; leaves the
  analyst `conversations` table alone). The schema is unchanged.
- `--rebuild` when **`db/schema.sql` has changed**: a reset won't pick up new/changed columns, so
  rebuild to make preprod match the schema again. Preprod has no data worth keeping, so this is safe.

### 3. Look at the database — `psql`
```bash
export PP="postgresql://postgres:<password>@localhost:5432/health_insurance_news_preprod"
psql "$PP" -c "SELECT id, source, status, articles_found, articles_new FROM scrape_runs ORDER BY id DESC LIMIT 10;"
psql "$PP" -c "SELECT title, url, published_at FROM articles ORDER BY id DESC LIMIT 20;"
psql "$PP" -c "SELECT article_id, title_flag, article_flag FROM triage_results ORDER BY id DESC LIMIT 20;"
```

### 4. Look at Discord — the PreProduction channels
Open these in a browser and read the posted messages:

| Channel | What it shows |
|---|---|
| [p-system](https://discord.com/channels/1524595225610289162/1583022852125233204) | per-source health checks (what each scraper found) |
| [p-alerts](https://discord.com/channels/1524595225610289162/1583014015414575104) | triaged "yes" briefings (`--full` only) |
| [p-alerts-maybe](https://discord.com/channels/1524595225610289162/1583022783762530374) | triaged "uncertain" briefings (`--full` only) |
| [p-alerts-no](https://discord.com/channels/1524595225610289162/1583022816003883038) | triaged "no" / rejected (`--full` only) |
