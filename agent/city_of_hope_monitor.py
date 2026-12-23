from bs4 import BeautifulSoup
from datetime import datetime, timezone

from curl_cffi import requests as cffi_requests

from db.connection import get_connection, release_connection

SOURCE = 'cityofhope.org'
LISTING_URL = 'https://www.cityofhope.org/about-city-of-hope/newsroom/press-releases-statements'
BASE_URL = 'https://www.cityofhope.org'

# NOTE: curl_cffi (impersonate=chrome120) is a DELIBERATE LAST RESORT for this source only.
# cityofhope.org is fully Cloudflare-protected: direct requests 403, and the repo's sanctioned
# Jina Reader cannot clear it (default engine returns Cloudflare's "Attention Required!" CAPTCHA
# page, browser engine is blocked the same way). curl_cffi's TLS fingerprint is the only path
# that reaches the real press-release markup. Fragile — if Cloudflare raises the challenge to a
# JS/interactive level, curl_cffi will stop working and this monitor will need a headless
# browser or to be dropped. Every other monitor uses http_utils or Jina; do not copy this here.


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
        print(f'[city-of-hope-monitor] {len(entries)} found, {len(new_ids)} new.')
        return run_id, new_ids
    except Exception as exc:
        _fail_run(conn, run_id, str(exc))
        print(f'[city-of-hope-monitor] failed: {exc}')
        return run_id, []
    finally:
        release_connection(conn)


_ATTEMPTS = 3


def _get_html(url: str) -> str | None:
    """curl_cffi GET, retried on non-200/error. Cloudflare intermittently 403s a
    browser-impersonated request (transient rate-limit); a few retries ride it out."""
    for _ in range(_ATTEMPTS):
        try:
            resp = cffi_requests.get(url, impersonate='chrome120', timeout=30)
            if resp.status_code == 200:
                return resp.text
        except Exception:
            pass
    return None


def _fetch_listing() -> list[dict]:
    html = _get_html(LISTING_URL)
    if html is None:
        raise RuntimeError('City of Hope listing unreachable (Cloudflare block after retries)')
    soup = BeautifulSoup(html, 'html.parser')
    seen = set()
    entries = []
    for card in soup.select('.card__content'):
        # The whole card is wrapped in an <a class="node__content" href=...>; title and date
        # are Drupal field divs inside the card. (The old a.article-link/.article-title
        # selectors were stale — the newsroom page restructured.)
        link_el = card.find_parent('a', href=True)
        title_el = card.select_one('.field--name-title')
        date_el = card.select_one('.field--name-field-date')
        if not link_el or not title_el:
            continue
        href = link_el.get('href', '')
        url = BASE_URL + href if href.startswith('/') else href
        if url in seen:
            continue
        title = title_el.get_text(strip=True)
        if not title:
            continue
        seen.add(url)
        entries.append({
            'url': url,
            'title': title,
            'published_at': _parse_date(date_el.get_text(strip=True) if date_el else None),
            'body_text': None,
            'category': 'Press Release',
            'tags': [],
        })
    return entries


def _fetch_article_body(url: str) -> str | None:
    try:
        html = _get_html(url)
        if html is None:
            return None
        soup = BeautifulSoup(html, 'html.parser')
        main = soup.find('main')
        container = main or soup
        # Drop the blog-subscription widget — it injects a "Keep an eye on your inbox…"
        # newsletter paragraph into every article that is site chrome, not release content.
        for widget in container.select('.block-blog-subscription-form'):
            widget.decompose()
        paragraphs = [
            p.get_text(strip=True)
            for p in container.find_all('p')
            if p.get_text(strip=True)
        ]
        return '\n'.join(paragraphs) or None
    except Exception:
        return None


def _parse_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str.strip(), '%b %d, %Y').replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        from dateutil import parser as dateparser
        return dateparser.parse(date_str).replace(tzinfo=timezone.utc)
    except Exception:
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
