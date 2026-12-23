from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.calpers_monitor import BASE_URL, LISTING_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# Listing page: two real article <li>s (relative + absolute href), a non-newsroom
# <li> that must be ignored, and a duplicate link that must be deduped.
_LISTING_HTML = b"""
<html><body>
<ul>
  <li><a href="/newsroom/calpers-news/2026/calpers-holds-health-premium-increase">
      CalPERS Holds Health Premium Increase to 4.97% for 2027</a> July 14, 2026</li>
  <li><a href="https://www.calpers.ca.gov/newsroom/calpers-news/2025/calpers-pharmacy-cvs-caremark">
      CalPERS Announces New Pharmacy Benefits Contract With CVS Caremark</a> July 15, 2025</li>
  <li><a href="/about/organization">About CalPERS</a> Not an article</li>
  <li><a href="/newsroom/calpers-news/2026/calpers-holds-health-premium-increase">
      CalPERS Holds Health Premium Increase to 4.97% for 2027</a> July 14, 2026</li>
</ul>
</body></html>
"""

# Article page: real body lives in <main>; a stray <p> outside it must be excluded.
_ARTICLE_HTML = b"""
<html><body>
  <nav><p>Site navigation link.</p></nav>
  <main>
    <p>SACRAMENTO, Calif. - The CalPERS Board approved the 2027 premiums.</p>
    <p>The decision adds Sutter Health Plan and drops UnitedHealthcare Basic.</p>
  </main>
  <footer><p>Copyright CalPERS.</p></footer>
</body></html>
"""

_ARTICLE_FALLBACK_HTML = b"""
<html><body>
  <article>
    <p>Fallback body via article tag.</p>
  </article>
</body></html>
"""


class _Resp:
    def __init__(self, content):
        self.content = content


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_only_newsroom_articles():
    from agent.calpers_monitor import _fetch_listing
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    # 2 unique newsroom articles; the /about/ li and the duplicate are excluded.
    assert len(entries) == 2
    assert all('/newsroom/calpers-news/' in e['url'] for e in entries)


def test_fetch_listing_entry_has_required_keys():
    from agent.calpers_monitor import _fetch_listing
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    for e in entries:
        assert 'url' in e and 'title' in e and 'published_at' in e and 'body_text' in e


def test_fetch_listing_builds_absolute_url_from_relative_href():
    from agent.calpers_monitor import _fetch_listing
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert entries[0]['url'].startswith(BASE_URL + '/newsroom/calpers-news/')


def test_fetch_listing_keeps_absolute_url_as_is():
    from agent.calpers_monitor import _fetch_listing
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert entries[1]['url'] == 'https://www.calpers.ca.gov/newsroom/calpers-news/2025/calpers-pharmacy-cvs-caremark'


def test_fetch_listing_parses_trailing_date():
    from agent.calpers_monitor import _fetch_listing
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    dt = entries[0]['published_at']
    assert isinstance(dt, datetime)
    assert (dt.year, dt.month, dt.day) == (2026, 7, 14)
    assert dt.tzinfo is not None


def test_fetch_listing_deduplicates():
    from agent.calpers_monitor import _fetch_listing
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    urls = [e['url'] for e in entries]
    assert len(urls) == len(set(urls))


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_scopes_to_main():
    from agent.calpers_monitor import _fetch_article_body
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body('https://www.calpers.ca.gov/newsroom/calpers-news/2026/x')
    assert 'CalPERS Board approved the 2027 premiums' in body
    assert 'Sutter Health Plan' in body
    # chrome outside <main> must be excluded
    assert 'Site navigation link.' not in body
    assert 'Copyright CalPERS.' not in body


def test_fetch_article_body_falls_back_to_article():
    from agent.calpers_monitor import _fetch_article_body
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(_ARTICLE_FALLBACK_HTML)):
        body = _fetch_article_body('https://www.calpers.ca.gov/newsroom/calpers-news/2026/x')
    assert body == 'Fallback body via article tag.'


def test_fetch_article_body_returns_none_when_no_paragraphs():
    from agent.calpers_monitor import _fetch_article_body
    html = b'<html><body><main></main></body></html>'
    with patch('agent.calpers_monitor.http_utils.get', return_value=_Resp(html)):
        body = _fetch_article_body('https://www.calpers.ca.gov/x')
    assert body is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.calpers_monitor import _fetch_article_body
    with patch('agent.calpers_monitor.http_utils.get', side_effect=Exception('timeout')):
        body = _fetch_article_body('https://www.calpers.ca.gov/x')
    assert body is None


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_parses_month_day_year():
    from agent.calpers_monitor import _parse_date
    dt = _parse_date('July 14, 2026')
    assert (dt.year, dt.month, dt.day) == (2026, 7, 14)
    assert dt.tzinfo == timezone.utc


def test_parse_date_returns_none_for_none():
    from agent.calpers_monitor import _parse_date
    assert _parse_date(None) is None


def test_parse_date_returns_none_for_garbage():
    from agent.calpers_monitor import _parse_date
    assert _parse_date('2026-07-14') is None  # wrong format, graceful fallback


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': 'https://www.calpers.ca.gov/newsroom/calpers-news/2026/a', 'title': 'A',
     'published_at': None, 'body_text': None, 'category': 'CalPERS News', 'tags': []},
    {'url': 'https://www.calpers.ca.gov/newsroom/calpers-news/2026/b', 'title': 'B',
     'published_at': None, 'body_text': None, 'category': 'CalPERS News', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.calpers_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(7,), None, (42,), None, (43,)]

    with patch('agent.calpers_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.calpers_monitor._fetch_article_body', return_value='body text'), \
         patch('agent.calpers_monitor.get_connection', return_value=conn), \
         patch('agent.calpers_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.calpers_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), (1,), (1,)]

    with patch('agent.calpers_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.calpers_monitor._fetch_article_body', return_value='body'), \
         patch('agent.calpers_monitor.get_connection', return_value=conn), \
         patch('agent.calpers_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.calpers_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), None]

    with patch('agent.calpers_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.calpers_monitor._fetch_article_body', return_value=None), \
         patch('agent.calpers_monitor.get_connection', return_value=conn), \
         patch('agent.calpers_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_releases_connection_on_success():
    from agent.calpers_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(99,)]

    with patch('agent.calpers_monitor._fetch_listing', return_value=[]), \
         patch('agent.calpers_monitor.get_connection', return_value=conn), \
         patch('agent.calpers_monitor.release_connection') as mock_release:
        run_monitor()

    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_error():
    from agent.calpers_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)

    with patch('agent.calpers_monitor._fetch_listing', side_effect=RuntimeError('scrape error')), \
         patch('agent.calpers_monitor.get_connection', return_value=conn), \
         patch('agent.calpers_monitor.release_connection') as mock_release, \
         patch('agent.calpers_monitor._open_run', return_value=1), \
         patch('agent.calpers_monitor._fail_run'):
        run_id, new_ids = run_monitor()

    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_listing_url_points_to_calpers_newsroom():
    assert 'calpers.ca.gov' in LISTING_URL
    assert '/newsroom/calpers-news' in LISTING_URL


def test_insert_article_writes_source():
    from agent.calpers_monitor import _insert_article
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': 'https://www.calpers.ca.gov/newsroom/calpers-news/2026/x', 'title': 'T',
        'published_at': None, 'body_text': 'b', 'category': 'CalPERS News', 'tags': [],
    }, run_id=1)
    params = cursor_ctx.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'calpers.ca.gov'
