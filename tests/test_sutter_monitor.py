from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.sutter_monitor import FEED_URL


# ---------------------------------------------------------------------------
# Sample HTML fixtures
# ---------------------------------------------------------------------------

_LISTING_HTML = b"""
<html><body>
  <article>
    <div class="YvZDya_content">
      <h2 class="YvZDya_headline">
        <a class="YvZDya_link" href="/media-resources/press-releases/sutter-partners-acme">
          Sutter Health Partners with Acme
        </a>
      </h2>
      <p class="YvZDya_date">June 15, 2026</p>
    </div>
  </article>
  <article>
    <div class="YvZDya_content">
      <h2 class="YvZDya_headline">
        <a class="YvZDya_link" href="/media-resources/press-releases/sutter-opens-clinic">
          Sutter Opens New Clinic
        </a>
      </h2>
      <p class="YvZDya_date">May 20, 2026</p>
    </div>
  </article>
</body></html>
"""

_ARTICLE_HTML = b"""
<html><body>
  <div class="component ck-content _7pK3Ja_vitalsArticleContent">
    <p>First paragraph.</p>
    <p>Second paragraph.</p>
  </div>
</body></html>
"""


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_list_of_entries():
    from agent.sutter_monitor import _fetch_listing
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = _LISTING_HTML
        entries = _fetch_listing()
    assert len(entries) == 2


def test_fetch_listing_entry_has_required_keys():
    from agent.sutter_monitor import _fetch_listing
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = _LISTING_HTML
        entries = _fetch_listing()
    for e in entries:
        assert 'url' in e
        assert 'title' in e
        assert 'published_at' in e


def test_fetch_listing_builds_absolute_url():
    from agent.sutter_monitor import _fetch_listing
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = _LISTING_HTML
        entries = _fetch_listing()
    assert entries[0]['url'].startswith('https://vitals.sutterhealth.org')
    assert '/media-resources/press-releases/' in entries[0]['url']


def test_fetch_listing_parses_date():
    from agent.sutter_monitor import _fetch_listing
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = _LISTING_HTML
        entries = _fetch_listing()
    dt = entries[0]['published_at']
    assert isinstance(dt, datetime)
    assert dt.year == 2026
    assert dt.month == 6
    assert dt.day == 15
    assert dt.tzinfo is not None


def test_fetch_listing_deduplicates_urls():
    from agent.sutter_monitor import _fetch_listing
    # Duplicate link in HTML
    html = b"""
    <html><body>
      <a href="/media-resources/press-releases/article-a">Article A</a>
      <a href="/media-resources/press-releases/article-a">Article A again</a>
    </body></html>
    """
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = html
        entries = _fetch_listing()
    assert len(entries) == 1


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_extracts_ck_content():
    from agent.sutter_monitor import _fetch_article_body
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = _ARTICLE_HTML
        body = _fetch_article_body('https://vitals.sutterhealth.org/media-resources/press-releases/sutter-partners-acme')
    assert 'First paragraph.' in body
    assert 'Second paragraph.' in body


def test_fetch_article_body_returns_none_when_no_ck_content():
    from agent.sutter_monitor import _fetch_article_body
    with patch('agent.sutter_monitor.requests.get') as mock_get:
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.content = b'<html><body><p>No ck-content here.</p></body></html>'
        body = _fetch_article_body('https://vitals.sutterhealth.org/x')
    assert body is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.sutter_monitor import _fetch_article_body
    with patch('agent.sutter_monitor.requests.get', side_effect=Exception('timeout')):
        body = _fetch_article_body('https://vitals.sutterhealth.org/x')
    assert body is None


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_parses_month_day_year():
    from agent.sutter_monitor import _parse_date
    result = _parse_date('June 15, 2026')
    assert isinstance(result, datetime)
    assert result.year == 2026
    assert result.month == 6
    assert result.day == 15
    assert result.tzinfo == timezone.utc


def test_parse_date_returns_none_for_none():
    from agent.sutter_monitor import _parse_date
    assert _parse_date(None) is None


def test_parse_date_returns_none_for_garbage():
    from agent.sutter_monitor import _parse_date
    assert _parse_date('not-a-date') is None


# =============================================================================
# run_monitor
# =============================================================================

def test_run_monitor_returns_run_id_and_new_ids():
    from agent.sutter_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(7,), None, (42,), None, (43,)]

    with patch('agent.sutter_monitor._fetch_listing', return_value=[
            {'url': 'https://vitals.sutterhealth.org/media-resources/press-releases/a', 'title': 'A', 'published_at': None},
            {'url': 'https://vitals.sutterhealth.org/media-resources/press-releases/b', 'title': 'B', 'published_at': None},
        ]), \
         patch('agent.sutter_monitor._fetch_article_body', return_value='body text'), \
         patch('agent.sutter_monitor.get_connection', return_value=conn), \
         patch('agent.sutter_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen_articles():
    from agent.sutter_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), (1,), (1,)]

    with patch('agent.sutter_monitor._fetch_listing', return_value=[
            {'url': 'https://vitals.sutterhealth.org/media-resources/press-releases/a', 'title': 'A', 'published_at': None},
            {'url': 'https://vitals.sutterhealth.org/media-resources/press-releases/b', 'title': 'B', 'published_at': None},
        ]), \
         patch('agent.sutter_monitor._fetch_article_body', return_value='body'), \
         patch('agent.sutter_monitor.get_connection', return_value=conn), \
         patch('agent.sutter_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.sutter_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), None]

    with patch('agent.sutter_monitor._fetch_listing', return_value=[
            {'url': 'https://vitals.sutterhealth.org/media-resources/press-releases/a', 'title': 'A', 'published_at': None},
        ]), \
         patch('agent.sutter_monitor._fetch_article_body', return_value=None), \
         patch('agent.sutter_monitor.get_connection', return_value=conn), \
         patch('agent.sutter_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_releases_connection_on_success():
    from agent.sutter_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(99,)]

    with patch('agent.sutter_monitor._fetch_listing', return_value=[]), \
         patch('agent.sutter_monitor.get_connection', return_value=conn), \
         patch('agent.sutter_monitor.release_connection') as mock_release:
        run_monitor()

    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_error():
    from agent.sutter_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)

    with patch('agent.sutter_monitor._fetch_listing', side_effect=RuntimeError('fetch error')), \
         patch('agent.sutter_monitor.get_connection', return_value=conn), \
         patch('agent.sutter_monitor.release_connection') as mock_release, \
         patch('agent.sutter_monitor._open_run', return_value=1), \
         patch('agent.sutter_monitor._fail_run'):
        # run_monitor catches exceptions internally; does not re-raise
        run_id, new_ids = run_monitor()

    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants
# =============================================================================

def test_feed_url_points_to_sutter_press_releases():
    assert 'sutterhealth.org' in FEED_URL
    assert 'press-releases' in FEED_URL


def test_source_label_is_feed_url():
    from agent.sutter_monitor import FEED_URL, _insert_article
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)
    _insert_article(conn, {'url': 'https://vitals.sutterhealth.org/media-resources/press-releases/x', 'title': 'T', 'published_at': None, 'body_text': 'b'}, run_id=1)
    call_args = cursor_ctx.execute.call_args
    params = call_args[0][1]
    assert params[4] == FEED_URL
