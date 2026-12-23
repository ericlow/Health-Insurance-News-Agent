# QA tools for testing before production

These are the tools for testing the news pipeline in a safe **preprod** environment before
changes reach production.

Preprod is a second copy of the environment. It runs the exact same project code, but against
its own database and its own Discord channels, so a test run never touches production. Every
tool below refuses to run unless the configuration really points at preprod.

Use the project's Python: `/Users/eric/projects/Health-Insurance-News-Agent/.venv/bin/python3`.

## Environment (reference — not commands)

- **Database:** `postgresql://postgres:<password>@localhost:5432/health_insurance_news_preprod`
- **Config:** `.env.preprod` at the repo root (gitignored) — redirects the DB + the 4 Discord webhooks to preprod.
- **Discord channels (PreProduction):**

  | Channel | Shows |
  |---|---|
  | [p-system](https://discord.com/channels/1524595225610289162/1583022852125233204) | per-source health checks (what each scraper found) |
  | [p-alerts](https://discord.com/channels/1524595225610289162/1583014015414575104) | triaged "yes" briefings |
  | [p-alerts-maybe](https://discord.com/channels/1524595225610289162/1583022783762530374) | triaged "uncertain" briefings |
  | [p-alerts-no](https://discord.com/channels/1524595225610289162/1583022816003883038) | triaged "no" / rejected |

One-time setup (already done on this machine): create the DB + load `db/schema.sql`, and create
`.env.preprod` from `.env.preprod.example`.

## Commands

### Database
```bash
python qa/preprod.db.status.py        # show row counts (read-only)
python qa/preprod.db.truncate.py      # empty the pipeline tables (data; schema unchanged)
python qa/preprod.db.rebuild.py       # drop everything and reload db/schema.sql (when the schema changed)
```
- `truncate` after a run so the next scrape sees every article as new (the scraper dedups).
- `rebuild` when `db/schema.sql` changed — a truncate keeps the old schema, only a rebuild updates it.

### Pipeline
```bash
python qa/preprod.pipeline.run.py                 # whole pipeline: all sources + triage + Discord alerts
python qa/preprod.pipeline.sources.list.py        # list the source keys
python qa/preprod.pipeline.sources.run.py kff     # run ONE source: scrape + health check (no triage)
```
These are thin triggers — they point the environment at preprod and call the project's own
pipeline code, so the behavior and the Discord messages are exactly what production produces.

## Inspecting results (standard tools — nothing to install)

- **Database:** `psql "postgresql://postgres:<password>@localhost:5432/health_insurance_news_preprod"`
  ```sql
  SELECT id, source, status, articles_found, articles_new FROM scrape_runs ORDER BY id DESC LIMIT 10;
  SELECT title, url, published_at FROM articles ORDER BY id DESC LIMIT 20;
  ```
- **Discord:** open the PreProduction channels above in a browser and read the posted messages.
- **Live source (independent ground truth):** `curl` the real feed/page to compare what the source
  actually serves against what the scraper captured.
- **Logs:** the pipeline/source run prints to stdout (counts, per-source "N found, M new", errors).
