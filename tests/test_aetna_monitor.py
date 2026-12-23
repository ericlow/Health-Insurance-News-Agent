from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.aetna_monitor import SOURCE, MAX_ENTRIES


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_CVS = 'https://www.cvshealth.com'

# Sitemap: company-news + community under /news/, plus non-news URLs (excluded),
# with out-of-order lastmods to exercise the recency sort.
_SITEMAP_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{_CVS}/news/company-news/board-changes.html</loc><lastmod>2026-08-17</lastmod></url>
  <url><loc>{_CVS}/news/community/hartford-food.html</loc><lastmod>2026-12-22</lastmod></url>
  <url><loc>{_CVS}/about/leadership.html</loc><lastmod>2026-12-30</lastmod></url>
  <url><loc>{_CVS}/news/company-news/q3-results.html</loc><lastmod>2026-11-01</lastmod></url>
</urlset>
""".encode()

# Article page: real body in article-body-copy blocks; brand boilerplate, a newsletter
# sign-up, and a footer copyright elsewhere must be excluded.
_ARTICLE_HTML = b"""
<html><head><meta name="publishDate" content="08/17/2026"></head><body>
  <h1>CVS Health announces board changes</h1>
  <p>Our purpose is simple and clear: To simplify health care.</p>
  <div class="paragraph paragraph--type--article-body-copy">
    <p>WOONSOCKET, R.I., August 17, 2026 - CVS Health today announced board changes.</p>
    <p>Two new directors join the board.</p>
  </div>
  <div class="paragraph paragraph--type--article-body-copy">
    <p>Media contact: press@cvshealth.com</p>
  </div>
  <div class="newsletter"><p>Please enter a valid email</p></div>
  <footer><p>Copyright 1999 - 2026 CVS Health</p></footer>
</body></html>
"""


class _Resp:
    def __init__(self, content):
        self.content = content


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_filters_to_news_and_sorts_by_lastmod():
    from agent.aetna_monitor import _fetch_listing
    with patch('agent.aetna_monitor.http_utils.get', return_value=_Resp(_SITEMAP_XML)):
        entries = _fetch_listing()
    # 3 news URLs (the /about/ one excluded), newest-first by lastmod.
    assert len(entries) == 3
    assert all('/news/' in e['url'] for e in entries)
    assert 'about/leadership' not in ' '.join(e['url'] for e in entries)
    dates = [e['published_at'] for e in entries]
    assert dates == sorted(dates, reverse=True)
    assert entries[0]['url'].endswith('hartford-food.html')  # 2026-12-22 newest


def test_fetch_listing_sets_category():
    from agent.aetna_monitor import _fetch_listing
    with patch('agent.aetna_monitor.http_utils.get', return_value=_Resp(_SITEMAP_XML)):
        entries = _fetch_listing()
    cats = {e['url'].split('/news/')[1].split('/')[0]: e['category'] for e in entries}
    assert cats['company-news'] == 'Company News'
    assert cats['community'] == 'Community'


def test_fetch_listing_entry_has_required_keys():
    from agent.aetna_monitor import _fetch_listing
    with patch('agent.aetna_monitor.http_utils.get', return_value=_Resp(_SITEMAP_XML)):
        entries = _fetch_listing()
    for e in entries:
        assert set(e) >= {'url', 'title', 'published_at', 'body_text', 'category', 'tags'}


def test_fetch_listing_respects_max_entries():
    from agent import aetna_monitor as m
    urls = ''.join(
        f'<url><loc>{_CVS}/news/company-news/a{i}.html</loc><lastmod>2026-01-{i%27+1:02d}</lastmod></url>'
        for i in range(m.MAX_ENTRIES + 8)
    )
    xml = (f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>').encode()
    with patch('agent.aetna_monitor.http_utils.get', return_value=_Resp(xml)):
        entries = m._fetch_listing()
    assert len(entries) == m.MAX_ENTRIES


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_scopes_to_article_body_copy():
    from agent.aetna_monitor import _fetch_article_body
    with patch('agent.aetna_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        title, published_at, body = _fetch_article_body(f'{_CVS}/news/company-news/board-changes.html')
    assert title == 'CVS Health announces board changes'
    assert (published_at.year, published_at.month, published_at.day) == (2026, 8, 17)
    assert published_at.tzinfo is not None
    # body = concatenated article-body-copy blocks
    assert 'WOONSOCKET, R.I., August 17, 2026' in body
    assert 'Two new directors join the board.' in body
    assert 'Media contact: press@cvshealth.com' in body
    # boilerplate / newsletter / footer excluded
    assert 'Our purpose is simple' not in body
    assert 'valid email' not in body
    assert 'Copyright' not in body


def test_fetch_article_body_returns_none_without_body_copy():
    from agent.aetna_monitor import _fetch_article_body
    html = b'<html><body><h1>T</h1><p>Only brand boilerplate, no article-body-copy div.</p></body></html>'
    with patch('agent.aetna_monitor.http_utils.get', return_value=_Resp(html)):
        title, _d, body = _fetch_article_body(f'{_CVS}/news/community/x.html')
    assert title == 'T'
    assert body is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.aetna_monitor import _fetch_article_body
    with patch('agent.aetna_monitor.http_utils.get', side_effect=Exception('timeout')):
        assert _fetch_article_body(f'{_CVS}/news/company-news/x.html') == (None, None, None)


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': f'{_CVS}/news/company-news/a.html', 'title': 'slug a', 'published_at': None,
     'body_text': None, 'category': 'Company News', 'tags': []},
    {'url': f'{_CVS}/news/community/b.html', 'title': 'slug b', 'published_at': None,
     'body_text': None, 'category': 'Community', 'tags': []},
]


def test_run_monitor_overrides_title_date_from_article():
    from agent.aetna_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    dt = datetime(2026, 8, 17, tzinfo=timezone.utc)
    with patch('agent.aetna_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.aetna_monitor._fetch_article_body', return_value=('Canonical Title', dt, 'body')), \
         patch('agent.aetna_monitor.get_connection', return_value=conn), \
         patch('agent.aetna_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}
    # canonical title from the article page should be written, not the slug
    first_insert_params = cur.execute.call_args_list[2][0][1]
    assert first_insert_params[1] == 'Canonical Title'
    assert first_insert_params[2] == dt


def test_run_monitor_skips_articles_with_no_body():
    from agent.aetna_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None]
    with patch('agent.aetna_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.aetna_monitor._fetch_article_body', return_value=(None, None, None)), \
         patch('agent.aetna_monitor.get_connection', return_value=conn), \
         patch('agent.aetna_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_skips_already_seen():
    from agent.aetna_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.aetna_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.aetna_monitor._fetch_article_body', return_value=('T', None, 'body')), \
         patch('agent.aetna_monitor.get_connection', return_value=conn), \
         patch('agent.aetna_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_releases_connection_on_error():
    from agent.aetna_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.aetna_monitor._fetch_listing', side_effect=RuntimeError('sitemap error')), \
         patch('agent.aetna_monitor.get_connection', return_value=conn), \
         patch('agent.aetna_monitor.release_connection') as mock_release, \
         patch('agent.aetna_monitor._open_run', return_value=1), \
         patch('agent.aetna_monitor._fail_run'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Helpers / constants
# =============================================================================

def test_parse_lastmod():
    from agent.aetna_monitor import _parse_lastmod
    dt = _parse_lastmod('2026-08-17')
    assert (dt.year, dt.month, dt.day) == (2026, 8, 17)
    assert dt.tzinfo == timezone.utc
    assert _parse_lastmod('garbage') is None


def test_category_from_url():
    from agent.aetna_monitor import _category_from_url
    assert _category_from_url(f'{_CVS}/news/company-news/x.html') == 'Company News'
    assert _category_from_url(f'{_CVS}/news/community/x.html') == 'Community'
    assert _category_from_url(f'{_CVS}/about/x.html') is None


def test_insert_article_writes_source():
    from agent.aetna_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': f'{_CVS}/news/company-news/x.html', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'Company News', 'tags': [],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'news.aetna.com'
