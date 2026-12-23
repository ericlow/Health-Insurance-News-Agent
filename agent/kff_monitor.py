import feedparser
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from urllib.parse import urlparse

from db.connection import get_connection, release_connection

SOURCE = 'kffhealthnews.org'

# Single source of truth for the KFF state feeds we watch: (state code, URL slug).
# Order defines the display order in the Discord health check.
STATES = [
    ('CA', 'california'),
    ('NV', 'nevada'),
    ('CO', 'colorado'),
    ('MO', 'missouri'),
    ('WI', 'wisconsin'),
    ('NY', 'new-york'),
    ('NJ', 'new-jersey'),
]
_STATE_BASE = 'https://kffhealthnews.org/state'

# RSS feeds the scraper fetches, one per state.
FEED_URLS = [f'{_STATE_BASE}/{slug}/feed/' for _code, slug in STATES]

# Health-check links for the Discord message: one group per state, each with a
# web (human-readable tag page) and feed (RSS) link, so Eric can cross-check each
# of the 7 states the scraper actually watches.
STATE_LINK_GROUPS = [
    (code, [
        ('web', f'{_STATE_BASE}/{slug}/'),
        ('feed', f'{_STATE_BASE}/{slug}/feed/'),
    ])
    for code, slug in STATES
]
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; HealthInsuranceNewsAgent/1.0)'}


def run_monitor() -> tuple[int, list[int]]:
    """Regular monitor run — fetches KFF RSS feeds for all 7 target states.

    Returns (run_id, new_article_ids) so the orchestrator can pass them to triage.
    """
    conn = get_connection()
    run_id = _open_run(conn, datetime.now(timezone.utc))
    try:
        all_entries = []
        for url in FEED_URLS:
            all_entries.extend(_fetch_feed(url))
        new_ids = []
        for entry in all_entries:
            if _already_seen(conn, entry['url']):
                continue
            article_id = _insert_article(conn, entry, run_id)
            if article_id:
                new_ids.append(article_id)
        _close_run(conn, run_id, 'completed', len(all_entries), len(new_ids))
        print(f'[kff-monitor] {len(all_entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[kff-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


def _fetch_feed(url: str) -> list[dict]:
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    entries = []
    for e in feed.entries:
        body_html = e.content[0].value if e.get('content') else e.get('summary', '')
        entries.append({
            'url': e.link,
            'title': e.title,
            'published_at': _parse_feed_date(e),
            'body_text': _strip_html(body_html),
            'category': _extract_category_from_url(e.link),
            'tags': [t.term for t in e.get('tags', [])],
        })
    return entries


def _parse_feed_date(entry) -> datetime | None:
    if entry.get('published_parsed'):
        from time import mktime
        return datetime.fromtimestamp(mktime(entry.published_parsed), tz=timezone.utc)
    return None


def _extract_category_from_url(url: str) -> str | None:
    parts = [p for p in urlparse(url).path.split('/') if p]
    return parts[0] if parts else None


def _strip_html(html: str) -> str:
    return BeautifulSoup(html, 'html.parser').get_text(separator='\n', strip=True)


def _already_seen(conn, url: str) -> bool:
    with conn.cursor() as cur:
        cur.execute('SELECT 1 FROM articles WHERE url = %s', (url,))
        return cur.fetchone() is not None


def _open_run(conn, started_at: datetime) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO scrape_runs (source, started_at, status) VALUES (%s, %s, 'running') RETURNING id",
            (SOURCE, started_at),
        )
        run_id = cur.fetchone()[0]
    conn.commit()
    return run_id


def _insert_article(conn, entry: dict, run_id: int) -> int | None:
    """Insert article and return its id, or None if it was a duplicate."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO articles (url, title, published_at, body_text, source, category, tags, first_seen_at, scrape_run_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (url) DO NOTHING
            RETURNING id
            """,
            (entry['url'], entry['title'], entry['published_at'], entry['body_text'],
             SOURCE, entry.get('category'), entry.get('tags'),
             datetime.now(timezone.utc), run_id),
        )
        row = cur.fetchone()
    conn.commit()
    return row[0] if row else None


def _close_run(conn, run_id: int, status: str, articles_found: int, articles_new: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE scrape_runs
            SET status = %s, completed_at = %s, articles_found = %s, articles_new = %s
            WHERE id = %s
            """,
            (status, datetime.now(timezone.utc), articles_found, articles_new, run_id),
        )
    conn.commit()


def _fail_run(conn, run_id: int, error_message: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE scrape_runs SET status = 'failed', completed_at = %s, error_message = %s WHERE id = %s",
            (datetime.now(timezone.utc), error_message, run_id),
        )
    conn.commit()


if __name__ == '__main__':
    run_monitor()
