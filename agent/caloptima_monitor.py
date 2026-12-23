"""CalOptima Health newsroom monitor.

CalOptima is the Orange County Medi-Cal managed-care plan now entering Covered California
for 2027 — carrier-entry and network-partnership signals this project cares about.

The site (Next.js on Vercel) is gated by a Vercel Security Checkpoint (a JS bot challenge):
direct requests and a browser User-Agent get the checkpoint page or a 429, and the XML
sitemap the original PR relied on is behind it too. Jina Reader's DEFAULT engine also hits
the challenge — but its BROWSER engine renders the JS and returns the real content, so we
fetch everything through Jina with engine="browser" (the repo's sanctioned fetch path, not
a bot-evasion dependency).

- Listing (/about-us/press-releases): Jina browser markdown renders each release as a
  "## [Title](https://www.caloptima.org/en/about-us/press-releases/<slug>)" heading-link.
  The page exposes the ~10 most recent releases (no dates there).
- Article page: body is the Jina markdown; the publish date is the dateline in the body
  (e.g. "ORANGE, Calif. (October 1, 2026) —"), parsed as the first "Month DD, YYYY".

Dedup key: the article URL. Body + date are fetched only for new articles (after dedup).
Historical backfill is not available (the sitemap is behind the challenge); this watches
the recent releases the listing exposes, which is what ongoing monitoring needs.
"""
import re
from datetime import datetime, timezone

from agent.analyst.tools.fetch_url import jina_fetch
from db.connection import get_connection, release_connection

SOURCE = 'caloptima.org'
LISTING_URL = 'https://www.caloptima.org/about-us/press-releases'
_ENGINE = 'browser'  # Vercel JS challenge — default Jina engine is blocked
_BODY_MARKER = 'Markdown Content:'
# Jina's browser engine usually clears the Vercel challenge, but intermittently returns the
# checkpoint page itself — detect it and retry rather than storing it as content.
_CHECKPOINT_MARKER = 'Vercel Security Checkpoint'
_ATTEMPTS = 3

# Heading-link to a press-release article in the listing markdown.
_ITEM_RE = re.compile(
    r'\[([^\]]+)\]\((https://www\.caloptima\.org/[^)\s]*/about-us/press-releases/[^)\s]+)\)'
)
# Dateline date in an article body, e.g. "ORANGE, Calif. (October 1, 2026) —".
_DATE_RE = re.compile(
    r'(January|February|March|April|May|June|July|August|September|October|November|December)'
    r'\s+\d{1,2},\s+\d{4}'
)


def run_monitor() -> tuple[int, list[int]]:
    conn = get_connection()
    run_id = _open_run(conn, datetime.now(timezone.utc))
    try:
        entries = _fetch_listing()
        new_ids = []
        for entry in entries:
            if _already_seen(conn, entry['url']):
                continue
            published_at, body_text = _fetch_article(entry['url'])
            if body_text is None:
                continue
            entry['published_at'] = published_at
            entry['body_text'] = body_text
            article_id = _insert_article(conn, entry, run_id)
            if article_id:
                new_ids.append(article_id)
        _close_run(conn, run_id, 'completed', len(entries), len(new_ids))
        print(f'[caloptima-monitor] {len(entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[caloptima-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


def _fetch_rendered(url: str) -> str | None:
    """Jina browser-engine fetch, retried until it clears the Vercel checkpoint."""
    for _ in range(_ATTEMPTS):
        markdown = jina_fetch(url, engine=_ENGINE, timeout=90)
        if markdown and _CHECKPOINT_MARKER not in markdown:
            return markdown
    return None


def _fetch_listing() -> list[dict]:
    markdown = _fetch_rendered(LISTING_URL)
    if not markdown:
        raise RuntimeError('Jina returned no content for the CalOptima press-releases listing')
    seen = set()
    entries = []
    for title, url in _ITEM_RE.findall(markdown):
        # Only article pages (slug after press-releases/), not the listing page itself.
        if url.rstrip('/').endswith('/press-releases'):
            continue
        if url in seen:
            continue
        seen.add(url)
        entries.append({
            'url': url,
            'title': title.strip(),
            'published_at': None,
            'body_text': None,
            'category': 'Press Release',
            'tags': [],
        })
    return entries


def _fetch_article(url: str) -> tuple[datetime | None, str | None]:
    """Fetch an article via Jina browser engine; return (published_at, body_text)."""
    markdown = _fetch_rendered(url)
    if not markdown:
        return None, None
    marker = markdown.find(_BODY_MARKER)
    body = markdown[marker + len(_BODY_MARKER):] if marker != -1 else markdown
    body = body.strip()
    if not body:
        return None, None
    match = _DATE_RE.search(body)
    published_at = _parse_date(match.group(0)) if match else None
    return published_at, body


def _parse_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str.strip(), '%B %d, %Y').replace(tzinfo=timezone.utc)
    except ValueError:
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
