"""SCAN Health Plan newsroom monitor.

SCAN's newsroom (Sitecore + Next.js) used to embed article data in a `__NEXT_DATA__`
JSON blob. That is gone — the site moved to Next.js App Router (RSC streaming), so there
is no `__NEXT_DATA__` and no clean Title/Date/Content JSON. But the press-releases listing
page is server-rendered: it carries each article's link, title, and date in the HTML, and
each article page carries its body in a single RichText component. So we scrape:

- Listing (https://www.scanhealthplan.com/about-scan/press-releases): one <a> per press
  release (/about-scan/press-releases/<slug>), with the title as link text and the date
  ("Month DD, YYYY") in the surrounding card. The press-release-archive link is skipped.
- Article page: body text from the div whose class contains "rich-text" (the Sitecore
  RichText component; its module hash varies, the "rich-text" substring is stable). Scoped
  there because the raw page's <p> tags also include nav/CTA/legal boilerplate.

Dedup key: the article URL. Body is fetched only for new articles (after the dedup check).
"""
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from agent import http_utils
from db.connection import get_connection, release_connection

SOURCE = 'scanhealthplan.com'
LISTING_URL = 'https://www.scanhealthplan.com/about-scan/press-releases'
BASE_URL = 'https://www.scanhealthplan.com'
MAX_ENTRIES = 15

_ARTICLE_PATH = '/about-scan/press-releases/'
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
            body_text = _fetch_article_body(entry['url'])
            if body_text is None:
                continue
            entry['body_text'] = body_text
            article_id = _insert_article(conn, entry, run_id)
            if article_id:
                new_ids.append(article_id)
        _close_run(conn, run_id, 'completed', len(entries), len(new_ids))
        print(f'[scan-monitor] {len(entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[scan-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


def _fetch_listing() -> list[dict]:
    resp = http_utils.get(LISTING_URL)
    soup = BeautifulSoup(resp.content, 'html.parser')
    seen = set()
    entries = []
    for a in soup.find_all('a', href=True):
        href = a['href']
        if _ARTICLE_PATH not in href or 'archive' in href:
            continue
        slug = href.split(_ARTICLE_PATH, 1)[1].strip('/')
        if not slug:  # the listing page link itself
            continue
        url = BASE_URL + href if href.startswith('/') else href
        if url in seen:
            continue
        title = a.get_text(strip=True)
        if not title:
            continue
        seen.add(url)
        entries.append({
            'url': url,
            'title': title,
            'published_at': _card_date(a),
            'body_text': None,
            'category': 'Press Release',
            'tags': [],
        })
        if len(entries) >= MAX_ENTRIES:
            break
    return entries


def _card_date(link) -> datetime | None:
    """Find the 'Month DD, YYYY' date in the card around a listing link."""
    node = link
    for _ in range(3):
        node = node.parent
        if node is None:
            break
        match = _DATE_RE.search(node.get_text(' ', strip=True))
        if match:
            return _parse_date(match.group(0))
    return None


def _fetch_article_body(url: str) -> str | None:
    """Return the article body from the page's RichText component (largest rich-text div)."""
    try:
        resp = http_utils.get(url)
        soup = BeautifulSoup(resp.content, 'html.parser')
        blocks = [d for d in soup.find_all('div')
                  if any('rich-text' in c for c in (d.get('class') or []))]
        if not blocks:
            return None
        best = max(blocks, key=lambda d: sum(len(p.get_text(strip=True)) for p in d.find_all('p')))
        text = '\n'.join(p.get_text(strip=True) for p in best.find_all('p') if p.get_text(strip=True))
        return text or None
    except Exception:
        return None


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
