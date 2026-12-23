from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.covered_ca_monitor import FEED_URL, SOURCE


# ---------------------------------------------------------------------------
# Sample fixtures
# ---------------------------------------------------------------------------

# A minimal valid Atom feed (what feedparser actually parses in _fetch_listing).
_FEED_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Covered California Newsroom</title>
  <entry>
    <title>Covered California Rates and Plans for 2027</title>
    <link href="https://www.coveredca.com/newsroom/news-releases/2026/07/21/rates-2027/"/>
    <published>2026-07-21T09:00:00+00:00</published>
    <updated>2026-07-21T09:00:00+00:00</updated>
  </entry>
  <entry>
    <title>Open Enrollment Ends</title>
    <link href="https://www.coveredca.com/newsroom/news-releases/2026/02/26/oe-ends/"/>
    <published>2026-02-26T12:30:00+00:00</published>
    <updated>2026-02-26T12:30:00+00:00</updated>
  </entry>
</feed>
"""

_ARTICLE_HTML = b"""
<html><body>
  <div class="post__content">
    <p>First paragraph of the release.</p>
    <p>Second paragraph with detail.</p>
    <p></p>
  </div>
</body></html>
"""


class _Resp:
    def __init__(self, content):
        self.content = content


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_entries_from_feed():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_listing()
    assert len(entries) == 2


def test_fetch_listing_entry_has_required_keys():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_listing()
    for e in entries:
        assert 'url' in e
        assert 'title' in e
        assert 'published_at' in e
        assert 'body_text' in e


def test_fetch_listing_captures_url_and_title():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_listing()
    assert entries[0]['url'] == 'https://www.coveredca.com/newsroom/news-releases/2026/07/21/rates-2027/'
    assert entries[0]['title'] == 'Covered California Rates and Plans for 2027'


def test_fetch_listing_parses_published_date():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_listing()
    dt = entries[0]['published_at']
    assert isinstance(dt, datetime)
    assert (dt.year, dt.month, dt.day) == (2026, 7, 21)
    assert dt.tzinfo is not None


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_extracts_post_content_paragraphs():
    from agent.covered_ca_monitor import _fetch_article_body
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body('https://www.coveredca.com/newsroom/news-releases/x/')
    assert 'First paragraph of the release.' in body
    assert 'Second paragraph with detail.' in body


def test_fetch_article_body_skips_empty_paragraphs():
    from agent.covered_ca_monitor import _fetch_article_body
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body('https://www.coveredca.com/newsroom/news-releases/x/')
    # the empty <p></p> must not add a blank line
    assert body.count('\n') == 1


def test_fetch_article_body_returns_none_when_no_post_content():
    from agent.covered_ca_monitor import _fetch_article_body
    html = b'<html><body><p>No post content wrapper.</p></body></html>'
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(html)):
        body = _fetch_article_body('https://www.coveredca.com/newsroom/news-releases/x/')
    assert body is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.covered_ca_monitor import _fetch_article_body
    with patch('agent.covered_ca_monitor.http_utils.get', side_effect=Exception('timeout')):
        body = _fetch_article_body('https://www.coveredca.com/newsroom/news-releases/x/')
    assert body is None


# =============================================================================
# _parse_feed_date
# =============================================================================

def test_parse_feed_date_returns_none_without_published():
    from agent.covered_ca_monitor import _parse_feed_date
    entry = {}  # .get('published_parsed') -> None
    assert _parse_feed_date(entry) is None


# =============================================================================
# run_monitor
# =============================================================================

_LISTING = [
    {'url': 'https://www.coveredca.com/newsroom/news-releases/a/', 'title': 'A',
     'published_at': None, 'body_text': None, 'category': 'news-release', 'tags': []},
    {'url': 'https://www.coveredca.com/newsroom/news-releases/b/', 'title': 'B',
     'published_at': None, 'body_text': None, 'category': 'news-release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    # _open_run -> (7,); then per article: _already_seen None, _insert_article (id,)
    cursor_ctx.fetchone.side_effect = [(7,), None, (42,), None, (43,)]

    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[dict(e) for e in _LISTING]), \
         patch('agent.covered_ca_monitor._fetch_article_body', return_value='body text'), \
         patch('agent.covered_ca_monitor.get_connection', return_value=conn), \
         patch('agent.covered_ca_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), (1,), (1,)]  # open_run, then both seen

    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[dict(e) for e in _LISTING]), \
         patch('agent.covered_ca_monitor._fetch_article_body', return_value='body'), \
         patch('agent.covered_ca_monitor.get_connection', return_value=conn), \
         patch('agent.covered_ca_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), None]  # open_run, first not seen

    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[dict(_LISTING[0])]), \
         patch('agent.covered_ca_monitor._fetch_article_body', return_value=None), \
         patch('agent.covered_ca_monitor.get_connection', return_value=conn), \
         patch('agent.covered_ca_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_releases_connection_on_success():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(99,)]

    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[]), \
         patch('agent.covered_ca_monitor.get_connection', return_value=conn), \
         patch('agent.covered_ca_monitor.release_connection') as mock_release:
        run_monitor()

    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_error():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)

    with patch('agent.covered_ca_monitor._fetch_listing', side_effect=RuntimeError('fetch error')), \
         patch('agent.covered_ca_monitor.get_connection', return_value=conn), \
         patch('agent.covered_ca_monitor.release_connection') as mock_release, \
         patch('agent.covered_ca_monitor._open_run', return_value=1), \
         patch('agent.covered_ca_monitor._fail_run'):
        run_id, new_ids = run_monitor()

    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_feed_url_points_to_covered_ca_feed():
    assert 'coveredca.com' in FEED_URL
    assert FEED_URL.endswith('feed.xml')


def test_insert_article_writes_covered_ca_source():
    from agent.covered_ca_monitor import _insert_article
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': 'https://www.coveredca.com/newsroom/news-releases/x/',
        'title': 'T', 'published_at': None, 'body_text': 'b',
        'category': 'news-release', 'tags': [],
    }, run_id=1)
    params = cursor_ctx.execute.call_args[0][1]
    assert params[4] == SOURCE  # source column
    assert SOURCE == 'coveredca.com'
