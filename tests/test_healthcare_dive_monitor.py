from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.healthcare_dive_monitor import FEED_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# A minimal RSS 2.0 feed with one sponsored entry that must be filtered out.
_FEED_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>Healthcare Dive - Payers</title>
  <item>
    <title>UnitedHealth hit with $2M fine for overcharging MA patients</title>
    <link>https://www.healthcaredive.com/news/unitedhealth-2m-fine/886435/</link>
    <pubDate>Mon, 21 Dec 2026 10:51:48 -0500</pubDate>
  </item>
  <item>
    <title>Sponsored: why payers love our widget</title>
    <link>https://www.healthcaredive.com/spons/sponsored-widget/999999/</link>
    <pubDate>Mon, 21 Dec 2026 09:00:00 -0500</pubDate>
  </item>
  <item>
    <title>Trump administration revives association health plans proposal</title>
    <link>https://www.healthcaredive.com/news/association-health-plans/886448/</link>
    <pubDate>Mon, 21 Dec 2026 11:19:32 -0500</pubDate>
  </item>
</channel></rss>
"""

# Article page: a clean article-body container alongside sidebar boilerplate.
_ARTICLE_HTML = b"""
<html><body>
  <p>Let Healthcare Dive's free newsletter keep you informed.</p>
  <div class="article-body">
    <p>The CMS fined UnitedHealth for overcharging Medicare Advantage members.</p>
    <p>The insurer said it would refund the affected patients.</p>
  </div>
  <aside><p>Unrelated teaser: Grassley eyes PBM overhaul.</p></aside>
</body></html>
"""

_ARTICLE_FALLBACK_HTML = b"""
<html><body>
  <p>Newsletter sign-up boilerplate.</p>
  <article>
    <p>Fallback body paragraph one.</p>
    <p>Fallback body paragraph two.</p>
  </article>
</body></html>
"""


class _Resp:
    def __init__(self, content):
        self.content = content


# =============================================================================
# _fetch_feed
# =============================================================================

def test_fetch_feed_filters_sponsored_entries():
    from agent.healthcare_dive_monitor import _fetch_feed
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_feed()
    assert len(entries) == 2  # 3 items, 1 sponsored dropped
    assert all('/spons/' not in e['url'] for e in entries)


def test_fetch_feed_entry_has_required_keys():
    from agent.healthcare_dive_monitor import _fetch_feed
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_feed()
    for e in entries:
        assert 'url' in e
        assert 'title' in e
        assert 'published_at' in e
        assert 'body_text' in e


def test_fetch_feed_sets_payers_category():
    from agent.healthcare_dive_monitor import _fetch_feed
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_feed()
    assert all(e['category'] == 'payers' for e in entries)


def test_fetch_feed_parses_published_date_utc():
    from agent.healthcare_dive_monitor import _fetch_feed
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(_FEED_XML)):
        entries = _fetch_feed()
    dt = entries[0]['published_at']
    assert isinstance(dt, datetime)
    assert dt.tzinfo is not None
    # 10:51:48 -0500 == 15:51:48 UTC
    assert dt.utcoffset().total_seconds() == 0
    assert (dt.year, dt.month, dt.day, dt.hour) == (2026, 12, 21, 15)


def test_fetch_feed_respects_max_entries():
    from agent import healthcare_dive_monitor as m
    # Build a feed with more than MAX_ENTRIES non-sponsored items.
    items = ''.join(
        f'<item><title>t{i}</title>'
        f'<link>https://www.healthcaredive.com/news/a{i}/{i}/</link>'
        f'<pubDate>Mon, 21 Dec 2026 10:00:00 -0500</pubDate></item>'
        for i in range(m.MAX_ENTRIES + 10)
    )
    xml = (f'<?xml version="1.0"?><rss version="2.0"><channel>{items}</channel></rss>').encode()
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(xml)):
        entries = m._fetch_feed()
    assert len(entries) == m.MAX_ENTRIES


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_scopes_to_article_body_container():
    from agent.healthcare_dive_monitor import _fetch_article_body
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body('https://www.healthcaredive.com/news/x/1/')
    assert 'CMS fined UnitedHealth' in body
    assert 'refund the affected patients' in body
    # boilerplate / unrelated teasers must NOT leak in
    assert 'newsletter' not in body.lower()
    assert 'Grassley' not in body


def test_fetch_article_body_falls_back_to_article_tag():
    from agent.healthcare_dive_monitor import _fetch_article_body
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(_ARTICLE_FALLBACK_HTML)):
        body = _fetch_article_body('https://www.healthcaredive.com/news/x/1/')
    assert 'Fallback body paragraph one.' in body
    assert 'Fallback body paragraph two.' in body
    assert 'boilerplate' not in body.lower()


def test_fetch_article_body_returns_none_when_no_container():
    from agent.healthcare_dive_monitor import _fetch_article_body
    html = b'<html><body><p>Only stray paragraphs, no article container.</p></body></html>'
    with patch('agent.healthcare_dive_monitor.http_utils.get', return_value=_Resp(html)):
        body = _fetch_article_body('https://www.healthcaredive.com/news/x/1/')
    assert body is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.healthcare_dive_monitor import _fetch_article_body
    with patch('agent.healthcare_dive_monitor.http_utils.get', side_effect=Exception('timeout')):
        body = _fetch_article_body('https://www.healthcaredive.com/news/x/1/')
    assert body is None


# =============================================================================
# _parse_feed_date
# =============================================================================

def test_parse_feed_date_returns_none_without_published():
    from agent.healthcare_dive_monitor import _parse_feed_date
    assert _parse_feed_date({}) is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': 'https://www.healthcaredive.com/news/a/1/', 'title': 'A', 'published_at': None,
     'body_text': None, 'category': 'payers', 'tags': []},
    {'url': 'https://www.healthcaredive.com/news/b/2/', 'title': 'B', 'published_at': None,
     'body_text': None, 'category': 'payers', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.healthcare_dive_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(7,), None, (42,), None, (43,)]

    with patch('agent.healthcare_dive_monitor._fetch_feed', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.healthcare_dive_monitor._fetch_article_body', return_value='body text'), \
         patch('agent.healthcare_dive_monitor.get_connection', return_value=conn), \
         patch('agent.healthcare_dive_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.healthcare_dive_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), (1,), (1,)]

    with patch('agent.healthcare_dive_monitor._fetch_feed', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.healthcare_dive_monitor._fetch_article_body', return_value='body'), \
         patch('agent.healthcare_dive_monitor.get_connection', return_value=conn), \
         patch('agent.healthcare_dive_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.healthcare_dive_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), None]

    with patch('agent.healthcare_dive_monitor._fetch_feed', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.healthcare_dive_monitor._fetch_article_body', return_value=None), \
         patch('agent.healthcare_dive_monitor.get_connection', return_value=conn), \
         patch('agent.healthcare_dive_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_releases_connection_on_success():
    from agent.healthcare_dive_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(99,)]

    with patch('agent.healthcare_dive_monitor._fetch_feed', return_value=[]), \
         patch('agent.healthcare_dive_monitor.get_connection', return_value=conn), \
         patch('agent.healthcare_dive_monitor.release_connection') as mock_release:
        run_monitor()

    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_error():
    from agent.healthcare_dive_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)

    with patch('agent.healthcare_dive_monitor._fetch_feed', side_effect=RuntimeError('feed error')), \
         patch('agent.healthcare_dive_monitor.get_connection', return_value=conn), \
         patch('agent.healthcare_dive_monitor.release_connection') as mock_release, \
         patch('agent.healthcare_dive_monitor._open_run', return_value=1), \
         patch('agent.healthcare_dive_monitor._fail_run'):
        run_id, new_ids = run_monitor()

    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_feed_url_points_to_healthcare_dive_payers():
    assert 'healthcaredive.com' in FEED_URL
    assert 'payers' in FEED_URL


def test_insert_article_writes_source_and_category():
    from agent.healthcare_dive_monitor import _insert_article
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': 'https://www.healthcaredive.com/news/x/1/', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'payers', 'tags': [],
    }, run_id=1)
    params = cursor_ctx.execute.call_args[0][1]
    assert params[4] == SOURCE  # source column
    assert SOURCE == 'healthcaredive.com'
    assert params[5] == 'payers'  # category column
