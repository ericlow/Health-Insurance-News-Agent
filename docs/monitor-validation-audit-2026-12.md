# Monitor Validation Audit — Dec 2026

*2026-12-04 · Claude audit following Sutter + Scripps fix (AGE-187)*

---

## What this covers

This doc records how each of the 14 news monitors fetches articles, how the system decides whether an article is already in the database, and what the newest article in the database is for each source as of Dec 2 2026. It also flags three sources where the newest DB record is suspiciously old.

This audit was written by Claude after fixing two broken monitors (Sutter and Scripps) during the Dec 2 session. Eric asked for this doc specifically because he was not confident in the verification steps described in chat.

---

## How dedup works

Every monitor runs the same two-step logic before writing an article:

**Step 1 — URL lookup before insert**

```sql
SELECT 1 FROM articles WHERE url = %s
```

If a row is returned, the article is skipped entirely. No further processing.

**Step 2 — Conflict-safe insert**

```sql
INSERT INTO articles (url, title, published_at, body_text, source, ...)
VALUES (...)
ON CONFLICT (url) DO NOTHING
RETURNING id
```

If two runs somehow hit a URL at the same time, the `ON CONFLICT` clause prevents a duplicate. If `id` is not returned, the article was already there.

**What "0 new" actually proves**

When a monitor logs `10 found, 0 new`, it means: the monitor fetched 10 URLs from the source page, ran the SELECT check on each, and every one already existed in the `articles` table. It does NOT prove those articles were previously processed by triage or summarizer — only that their URLs are already stored.

**What it does NOT prove**

- It does not confirm the article body was fetched correctly on first ingest.
- It does not confirm the article passed or failed triage.
- It does not confirm the source page is returning its newest content. If the scraper selector is broken and returning stale or repeated articles, those will all show as "already seen" and the log will look healthy when it is not.

**How the Dec 2 fix was verified**

1. Ran both fixed monitors locally: `python3 -m agent.sutter_monitor` → `5 found, 5 new`; `python3 -m agent.scripps_monitor` → `10 found, 6 new`.
2. Queried the database directly and confirmed the new rows exist with correct titles, published dates, and `first_seen_at = 2026-12-02`.
3. Ran both monitors a second time immediately after: `5 found, 0 new` and `10 found, 0 new` — confirming the URLs inserted in step 1 are now blocking re-insertion.

---

## Per-source detail

| Source | Fetch method | URL the monitor scrapes | URL to verify manually | Newest article in DB | Published |
| --- | --- | --- | --- | --- | --- |
| Becker's Payer | RSS feed | https://www.beckerspayer.com/feed/ | https://www.beckerspayer.com/payer/ | BCBS Michigan restructures commercial markets division | 2026-12-01 |
| KFF Health News | RSS feed (CA filter) | https://kffhealthnews.org/state/california/feed/ | https://kffhealthnews.org/health-industry/ | Gavin Newsom Took On Homelessness. As He Exits, California's Crisis Remains. | 2026-12-02 |
| Cigna Newsroom | RSS feed | https://newsroom.cigna.com/latest-press-releases?pagetemplate=rss | https://newsroom.cigna.com/latest-press-releases | Cigna Healthcare introduces Health Sense | 2026-10-06 ⚠️ |
| Sutter Health *(fixed Dec 2)* | HTML scraping | https://vitals.sutterhealth.org/media-resources/press-releases | https://vitals.sutterhealth.org/media-resources/press-releases | Record number of Sutter hospitals achieve 'A' grades for patient safety | 2026-11-18 |
| UC Davis Health | RSS feed | https://health.ucdavis.edu/health-news/rss/newsroom | https://health.ucdavis.edu/news/ | Can AI help family caregivers? UC Davis Health experts weigh the promise and risks | 2026-12-01 |
| UCSD Health | HTML scraping | https://health.ucsd.edu/news/press-releases/ | https://health.ucsd.edu/news/press-releases/ | UC San Diego Health First Hospital with Radioactive Skin Cancer Bandage | *(none stored)* ⚠️ |
| UCI Health | HTML scraping | https://www.ucihealth.org/about-us/news | https://www.ucihealth.org/about-us/news | UCI Health — Fountain Valley earns A grade for patient safety | 2026-11-18 |
| UCLA Health | HTML scraping | https://www.uclahealth.org/news | https://www.uclahealth.org/news | FDA approval offers a new endocrine therapy option for people with early-stage breast cancer | 2026-11-30 |
| UCSF | HTML scraping | https://www.ucsf.edu/news | https://www.ucsf.edu/news | Teens With Autism Might Be More at Risk for Problematic Video Gaming | 2026-12-01 |
| Sharp Health | HTML scraping | https://www.sharp.com/media-center/press-releases | https://www.sharp.com/media-center/press-releases | Sharp, Tri-City mark new era for North County care with medical center dedication | 2026-07-01 ⚠️ |
| Scripps Health *(fixed Dec 2)* | HTML scraping | https://www.scripps.org/about-us/news-center | https://www.scripps.org/about-us/news-center | When Can Babies Eat Solid Food? | 2026-12-01 |
| Providence CA | HTML scraping | https://www.providence.org/business/press-room/press-releases/california | https://www.providence.org/business/press-room/press-releases/california | Nate Mabry Named Chief Executive of Providence Little Company of Mary Medical Centers | 2026-12-01 |
| Hoag Health | Sitemap XML | https://www.hoag.org/sitemap.xml (filters /articles/ paths) | https://www.hoag.org/news/ | Hoag Researchers Identify New Potential Cancer Risks Associated with Inherited BARD1 Gene Mutations | 2026-12-01 |
| John Muir Health | HTML scraping | https://www.johnmuirhealth.com/about-john-muir-health/press-room.html | https://www.johnmuirhealth.com/about-john-muir-health/press-room.html | John Muir Health Nationally Recognized for Providing High-Quality Cardiovascular and Stroke Care | 2026-09-28 ⚠️ |

---

## Three sources that look suspicious

These three logged `0 new` on every recent run, which looks healthy but may not be. The concern is that the scraper could be stuck returning the same stale set of articles — all already seen — while newer articles on the site go undetected.

**UCSD Health** — `health.ucsd.edu/news/press-releases/`

- Newest article in DB has no `published_at` date stored. The article is from Sep 23 2026.
- Logs show `10 found, 0 new` consistently.
- Risk: the HTML selector may be grabbing a fixed set of articles that never changes, while the site has published newer content.
- To verify: open https://health.ucsd.edu/news/press-releases/ and check whether there are press releases newer than Sep 23 2026. If yes, the scraper is broken.

**Sharp Health** — `sharp.com/media-center/press-releases`

- Newest article in DB is from Jul 1 2026, over 5 months ago.
- Logs show `8 found, 0 new` on every run. Only 8 articles total are being found each run.
- Risk: Sharp may publish infrequently (they are a regional San Diego system), but 5 months with nothing is long. More likely the scraper is hitting a page that only shows older content, or the selector is broken.
- To verify: open https://www.sharp.com/media-center/press-releases and check whether there are press releases newer than Jul 1 2026.

**John Muir Health** — `johnmuirhealth.com/about-john-muir-health/press-room.html`

- Newest article in DB is from Sep 28 2026, over 2 months ago.
- Logs show `10 found, 0 new` consistently.
- Risk: same as Sharp — may be a small publisher, or the scraper may be stuck on a fixed page of older results.
- To verify: open https://www.johnmuirhealth.com/about-john-muir-health/press-room.html and check for press releases newer than Sep 28 2026.

**Also note — Cigna** — newest article in DB is Oct 6 2026, nearly 2 months ago. Logs show `5 found, 0 new`. Cigna is a large national insurer and it is unlikely they have published nothing in 2 months. This may also warrant a check.

---

## What was not verified in this session

- **Article body quality**: the dedup check only confirms a URL is stored. It does not confirm the body text was fetched correctly. For HTML scrapers, a changed page layout could store a blank or nav-only body. This was not checked for any source.
- **Triage pass-through**: articles being ingested does not mean they are reaching triage correctly. The triage step runs on `combined_ids` passed from each monitor. If a monitor silently returns an empty list, those articles are ingested but never triaged or sent to Discord. The fix for Sutter and Scripps was confirmed to ingest articles; whether those articles will now flow through triage on the next production run was not independently tested.
- **UCSD, Sharp, John Muir, Cigna**: the scraper logs looked healthy (`N found, 0 new`) but the newest articles in the DB are old. Whether the sites actually have newer content was not checked during this session. Manual verification at the URLs in the table above is needed.
- **Production deploy**: the fix (PR #72) was opened but not yet merged or deployed to Lambda as of Dec 2 2026. The next production run will use the old broken code until the PR is merged.
- **Sutter article backfill**: 5 articles were ingested on Dec 2 covering Nov 11–18 2026. Any Sutter press releases published between the original monitor break date and Nov 11 were not recovered, since the listing page only shows the most recent articles.
