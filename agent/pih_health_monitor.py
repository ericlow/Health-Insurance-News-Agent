"""PIH Health newsroom monitor.

PIH Health's newsroom (Geonetric CMS) sits behind an Akamai edge block that returns
403 "Access Denied" to direct/datacenter requests — including from AWS Lambda, where
the pipeline runs — on both www and non-www hosts. The browser-UA workaround the issue
originally documented no longer gets through.

So we fetch through the repo's authenticated Jina Reader (the same 403-fallback used by
agent/analyst/tools/fetch_url.py). Jina fetches from its own IPs with JINA_API_KEY, which
reaches the site from anywhere the key is set, and its default engine returns the real
page as markdown. (Jina's browser engine hits the same Akamai 403 — default only.)

Scope: PIH Health's own press releases, under the "## Press Releases" section of the
newsroom page (canonical path /about-us/newsroom/<slug>). The separate "## In The News"
section is third-party media coverage and is intentionally excluded, matching the other
newsroom monitors (each watches an org's own press releases). Note those in-the-news items
are on PIH's own domain too — under /about-us/newsroom/in-the-news/<slug> — so a plain
"is it on pihhealth.org" check does NOT separate them; the section slice below does, and
`_EXCLUDE_PATH` guards it as defense-in-depth in case Jina's markdown headings ever shift.

- Dedup key: the article URL.
- Publish date: the "Month DD, YYYY" text that follows each listing link.
- Body: the article page fetched through Jina (markdown).
"""
import re
from datetime import datetime, timezone

from agent.analyst.tools.fetch_url import jina_fetch
from db.connection import get_connection, release_connection

SOURCE = 'pihhealth.org'
LISTING_URL = 'https://www.pihhealth.org/about-us/newsroom/'

# Markdown list item under "## Press Releases": "* [Title](url)Month DD, YYYY".
_PRESS_RELEASE_PREFIX = '/about-us/newsroom/'
_ITEM_RE = re.compile(
    r'\[([^\]]+)\]\((https://www\.pihhealth\.org/about-us/newsroom/[^)#]+)\)'
    r'\s*([A-Z][a-z]+ \d{1,2}, \d{4})'
)
# Jina prepends a "Title / URL Source: / Markdown Content:" preamble to article fetches.
_BODY_MARKER = 'Markdown Content:'
# Listing links that are navigation, not articles.
_NON_ARTICLE_SLUGS = {'newsroom-archive'}
# In-the-news items live on-domain under this path; exclude them even if a heading shift
# ever pulled them into the Press Releases section slice (they are third-party coverage,
# not PIH's own press releases).
_EXCLUDE_PATH = '/about-us/newsroom/in-the-news/'


def run_monitor() -> tuple[int, list[int]]:
    conn = get_connection()
    run_id = _open_run(conn, datetime.now(timezone.utc))
    try:
        entries = _fetch_listing()
        new_ids = []
        for entry in entries:
            if _already_seen(conn, entry['url']):
                continue
            body_text = _fetch_article_body(entry['url'])
            if body_text is None:
                continue
            entry['body_text'] = body_text
            article_id = _insert_article(conn, entry, run_id)
            if article_id:
                new_ids.append(article_id)
        _close_run(conn, run_id, 'completed', len(entries), len(new_ids))
        print(f'[pih-health-monitor] {len(entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[pih-health-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


def _fetch_listing() -> list[dict]:
    """Fetch the newsroom page via Jina and parse the Press Releases section."""
    markdown = jina_fetch(LISTING_URL)
    if not markdown:
        raise RuntimeError('Jina returned no content for the PIH newsroom listing')
    section = _press_releases_section(markdown)
    seen = set()
    entries = []
    for title, url, date_str in _ITEM_RE.findall(section):
        url = url.rstrip('/') + '/'
        if _EXCLUDE_PATH in url:
            continue
        if url.rstrip('/').rsplit('/', 1)[-1] in _NON_ARTICLE_SLUGS:
            continue
        if url in seen:
            continue
        seen.add(url)
        entries.append({
            'url': url,
            'title': title.strip(),
            'published_at': _parse_date(date_str),
            'body_text': None,
            'category': 'Press Release',
            'tags': [],
        })
    return entries


def _press_releases_section(markdown: str) -> str:
    """Isolate the '## Press Releases' section (up to the next '## ' heading).

    Scopes parsing so the separate '## In The News' third-party links are never picked up.
    """
    marker = '## Press Releases'
    start = markdown.find(marker)
    if start == -1:
        return ''
    rest = markdown[start + len(marker):]
    nxt = rest.find('\n## ')
    return rest if nxt == -1 else rest[:nxt]


def _fetch_article_body(url: str) -> str | None:
    """Fetch an article page via Jina and return its body text (markdown)."""
    markdown = jina_fetch(url)
    if not markdown:
        return None
    marker = markdown.find(_BODY_MARKER)
    body = markdown[marker + len(_BODY_MARKER):] if marker != -1 else markdown
    body = body.strip()
    return body or None


def _parse_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str, '%B %d, %Y').replace(tzinfo=timezone.utc)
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
