"""California DMHC (Dept. of Managed Health Care) press-releases monitor.

Enforcement fines against carriers (Anthem $15M, Blue Shield $800K, Cigna $500K, ...) are
a high-signal leading indicator of network relationship strain, so this watches the DMHC
newsroom.

The DMHC site (classic ASP.NET/DNN) sits behind an Akamai edge block that 403s direct and
datacenter requests (including from AWS Lambda, where the pipeline runs). Rather than ship
a TLS-impersonation workaround (curl_cffi) — which also has to be packaged into Lambda — we
fetch through the repo's authenticated Jina Reader (the same JINA_API_KEY path used by
pih_health and analyst/tools/fetch_url.py). Jina reaches the site from its own IPs.

- Listing (PressReleases.aspx): Jina's default markdown renders each release as
  "**Month DD, YYYY** - [Title](url)". Parsed by regex (nav links don't match that shape).
- Body: the article pages embed the DNN press-release sidebar list, so plain extraction
  pulls that list, not the release. We scope Jina to the article's #main-content via
  X-Target-Selector. One anomalous URL (September9,2026PressRelease.aspx) has the full list
  AS its #main-content; a list-leak guard (>=2 press-release links in the "body") drops that
  body to None so the listing never lands as an article's body. That release is still stored
  (title/date/url) — its title alone carries the signal.

Dedup key: the article URL. Body is fetched only for new articles (after the dedup check).
"""
import re
from datetime import datetime, timezone

from agent.analyst.tools.fetch_url import jina_fetch
from db.connection import get_connection, release_connection

SOURCE = 'dmhc.ca.gov'
LISTING_URL = 'https://www.dmhc.ca.gov/Resources/Newsroom/PressReleases.aspx'

# Listing markdown item: "**Month DD, YYYY** - [Title](https://.../PressReleases/<x>.aspx)".
# The URL is captured up to the first whitespace or ")" — some links carry a markdown title
# attribute, [Title](url "the title"), whose quoted part must NOT end up in the URL.
_ITEM_RE = re.compile(
    r'\*\*([A-Z][a-z]+ \d{1,2}, \d{4})\*\*\s*-\s*'
    r'\[([^\]]+)\]\((https://www\.dmhc\.ca\.gov/Resources/Newsroom/PressReleases/[^)\s]+)[^)]*\)'
)
_BODY_SELECTOR = '#main-content'
_BODY_MARKER = 'Markdown Content:'
# A real article body links to 0-1 other press releases; the anomalous listing page links
# to all of them. >=2 press-release links means Jina returned the list, not the article.
_PR_LINK_RE = re.compile(r'\]\([^)]*PressReleases/[^)]+\)')
_LIST_LEAK_THRESHOLD = 2


def run_monitor() -> tuple[int, list[int]]:
    conn = get_connection()
    run_id = _open_run(conn, datetime.now(timezone.utc))
    try:
        entries = _fetch_listing()
        new_ids = []
        for entry in entries:
            if _already_seen(conn, entry['url']):
                continue
            # Insert even when the body is None: DMHC titles ("California fines X $Nm for ...")
            # carry the signal on their own, and one source URL has no clean article body.
            entry['body_text'] = _fetch_article_body(entry['url'])
            article_id = _insert_article(conn, entry, run_id)
            if article_id:
                new_ids.append(article_id)
        _close_run(conn, run_id, 'completed', len(entries), len(new_ids))
        print(f'[dmhc-monitor] {len(entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[dmhc-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


def _fetch_listing() -> list[dict]:
    markdown = jina_fetch(LISTING_URL)
    if not markdown:
        raise RuntimeError('Jina returned no content for the DMHC press-releases listing')
    seen = set()
    entries = []
    for date_str, title, url in _ITEM_RE.findall(markdown):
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


_BODY_FETCH_ATTEMPTS = 3


def _fetch_article_body(url: str) -> str | None:
    """Body from the article's #main-content via Jina; None if Jina returned the list.

    Retries a few times on a failed/empty fetch: we insert the row even when the body is
    None, and dedup means a body-less row is never revisited — so a transient Jina hiccup
    would otherwise stick permanently. (The list-leak case is deterministic, not retried.)
    """
    markdown = None
    for _ in range(_BODY_FETCH_ATTEMPTS):
        markdown = jina_fetch(url, target_selector=_BODY_SELECTOR)
        if markdown:
            break
    if not markdown:
        return None
    marker = markdown.find(_BODY_MARKER)
    body = markdown[marker + len(_BODY_MARKER):] if marker != -1 else markdown
    body = body.strip()
    if len(_PR_LINK_RE.findall(body)) >= _LIST_LEAK_THRESHOLD:
        return None  # Jina returned the press-release list, not an article body
    return body or None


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
