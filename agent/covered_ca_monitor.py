"""Covered California newsroom monitor.

Covered California migrated its newsroom from a Jekyll site (Atom feed at
/newsroom/feed.xml) to a Next.js app backed by a Sanity CMS. The old feed and the
/newsroom/news-releases/ URLs are gone (feed 404s; article URLs 301 to /press-releases/).
The listing page is client-rendered, so there is nothing to scrape from its HTML.

Instead we read the press releases straight from Sanity's public GROQ query API — the
same datastore the site renders from. One request returns structured title/slug/body for
the most recent releases, so there is no per-article page fetch and no HTML parsing.

- Sanity project `gklaeeuu`, dataset `production`, document type `pressRelease`.
- Canonical article URL = LISTING_URL + '/' + slug.current. Slugs come in two shapes:
  a date-prefixed path ("2026/07/21/<slug>") and a bare slug with no date — both common
  (roughly 40% of a recent page are bare), so the date fallback below is load-bearing.
- Publish date: parsed from the slug's leading YYYY/MM/DD when present, else `_createdAt`.
- Only English releases: filtered server-side (language=="en") and re-checked client-side.
- Dedup key: the article URL.
"""
import re
from datetime import datetime, timezone
from urllib.parse import quote

from agent import http_utils
from db.connection import get_connection, release_connection

SOURCE = 'coveredca.com'
LISTING_URL = 'https://www.coveredca.com/press-releases'

# Public Sanity GROQ query endpoint (apicdn = cached edge, good for polling).
_SANITY_QUERY_URL = 'https://gklaeeuu.apicdn.sanity.io/v2022-03-07/data/query/production'
# Most recent English press releases, newest first (matches the site's "Most Recent" order).
_FETCH_LIMIT = 25
_GROQ = (
    '*[_type=="pressRelease" && language=="en"] | order(_createdAt desc)[0...%d]'
    '{title, "slug": slug.current, _createdAt, body, language}' % _FETCH_LIMIT
)

_SLUG_DATE_RE = re.compile(r'^(\d{4})/(\d{2})/(\d{2})/')


def run_monitor() -> tuple[int, list[int]]:
    """Regular monitor run — reads press releases from Covered California's Sanity API.

    Returns (run_id, new_article_ids) so the orchestrator can pass them to triage.
    """
    conn = get_connection()
    run_id = _open_run(conn, datetime.now(timezone.utc))
    try:
        entries = _fetch_listing()
        new_ids = []
        for entry in entries:
            if _already_seen(conn, entry['url']):
                continue
            if not entry['body_text']:
                continue
            article_id = _insert_article(conn, entry, run_id)
            if article_id:
                new_ids.append(article_id)
        _close_run(conn, run_id, 'completed', len(entries), len(new_ids))
        print(f'[covered-ca-monitor] {len(entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[covered-ca-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


def _fetch_listing() -> list[dict]:
    """Fetch recent press releases from the Sanity GROQ API as normalized entries."""
    resp = http_utils.get(f'{_SANITY_QUERY_URL}?query={quote(_GROQ)}')
    docs = resp.json().get('result') or []
    entries = []
    for doc in docs:
        slug = doc.get('slug')
        if not slug:
            continue
        # Belt-and-suspenders with the GROQ language=="en" filter: if Covered California
        # ever adds non-English releases and the server filter changes, still skip them.
        language = doc.get('language')
        if language and language != 'en':
            continue
        entries.append({
            'url': f'{LISTING_URL}/{slug}',
            'title': (doc.get('title') or '').strip(),
            'published_at': _published_date(slug, doc.get('_createdAt')),
            'body_text': _portable_text_to_plain(doc.get('body')),
            'category': 'press-release',
            'tags': [],
        })
    return entries


def _portable_text_to_plain(blocks) -> str | None:
    """Flatten Sanity Portable Text into paragraph-per-line plain text.

    Only `block` nodes carry prose; other node types (tables, embeds, html snippets)
    are skipped. Returns None when there is no usable text.
    """
    if not blocks:
        return None
    paragraphs = []
    for block in blocks:
        if block.get('_type') != 'block':
            continue
        text = ''.join(
            child.get('text', '')
            for child in block.get('children', [])
            if child.get('_type') == 'span'
        ).strip()
        if text:
            paragraphs.append(text)
    return '\n'.join(paragraphs) or None


def _published_date(slug: str, created_at: str | None) -> datetime | None:
    """Publish date from the slug's YYYY/MM/DD prefix, falling back to _createdAt."""
    match = _SLUG_DATE_RE.match(slug or '')
    if match:
        year, month, day = (int(g) for g in match.groups())
        try:
            return datetime(year, month, day, tzinfo=timezone.utc)
        except ValueError:
            pass
    if created_at:
        try:
            return datetime.fromisoformat(created_at.replace('Z', '+00:00'))
        except ValueError:
            pass
    return None


def _already_seen(conn, url: str) -> bool:
    with conn.cursor() as cur:
        cur.execute('SELECT 1 FROM articles WHERE url = %s', (url,))
        return cur.fetchone() is not None


def _open_run(conn, started_at: datetime) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO scrape_runs (source, started_at, status) VALUES (%s, %s, 'running') RETURNING id",
            (LISTING_URL, started_at),
        )
        run_id = cur.fetchone()[0]
    conn.commit()
    return run_id


def _insert_article(conn, entry: dict, run_id: int) -> int | None:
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
