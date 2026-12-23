from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.uhg_monitor import BASE_URL, LISTING_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures — shaped like the AEM newsroom listing + article pages
# ---------------------------------------------------------------------------

def _card(href, title, date=None, tags=''):
    date_div = f'<div class="eyebrow" data-article-date="{date}"></div>' if date else '<div class="eyebrow"></div>'
    return f"""
    <div class="story-result">
      <div class="wide-content-box__title"><a href="{href}">{title}</a></div>
      {date_div}
      <div class="tags">{tags}</div>
    </div>"""


_LISTING_HTML = ("""
<html><body>
""" + _card('/newsroom/2026/2026-12-21-uhg-q4.html', 'UHG Announces Q4 Earnings Date', '2026-12-21', 'Earnings, Financial')
    + _card('/newsroom/posts/2026/goodwill-partnership.html', 'UHG and Goodwill Partnership', '2026-12-17')
    + _card('/newsroom/2026/2026-12-21-uhg-q4.html', 'Duplicate card', '2026-12-21')  # dup href
    + '<div class="story-result"><div class="wide-content-box__title">No link</div>'
      '<div class="eyebrow" data-article-date="2026-12-10"></div></div>'  # no <a> -> skipped
    + """
</body></html>""").encode()

_ARTICLE_HTML = b"""
<html><body>
  <nav><p>Short nav.</p></nav>
  <div class="uhg-storybody">
    <p>MINNETONKA, Minn. - UnitedHealth Group reported strong quarterly results.</p>
    <p>The company raised its full-year outlook.</p>
  </div>
</body></html>
"""

_ARTICLE_FALLBACK_HTML = b"""
<html><body>
  <p>Short.</p>
  <p>This is a sufficiently long article paragraph that exceeds the eighty character fallback threshold used when no story container is present on the page.</p>
</body></html>
"""


class _Resp:
    def __init__(self, content, url='https://www.unitedhealthgroup.com/newsroom/2026/x.html'):
        self.content = content
        self.url = url
        self.status_code = 200


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_cards():
    from agent.uhg_monitor import _fetch_listing
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    # 2 unique linked cards; duplicate href and the no-link card are excluded.
    assert len(entries) == 2


def test_fetch_listing_entry_has_required_keys():
    from agent.uhg_monitor import _fetch_listing
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    for e in entries:
        assert set(e) >= {'url', 'title', 'published_at', 'body_text', 'category', 'tags'}


def test_fetch_listing_builds_absolute_url():
    from agent.uhg_monitor import _fetch_listing
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert entries[0]['url'] == BASE_URL + '/newsroom/2026/2026-12-21-uhg-q4.html'


def test_fetch_listing_parses_iso_date():
    from agent.uhg_monitor import _fetch_listing
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    dt = entries[0]['published_at']
    assert (dt.year, dt.month, dt.day) == (2026, 12, 21)
    assert dt.tzinfo is not None


def test_fetch_listing_parses_tags():
    from agent.uhg_monitor import _fetch_listing
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert entries[0]['tags'] == ['Earnings', 'Financial']


def test_fetch_listing_respects_max_entries():
    from agent import uhg_monitor as m
    cards = ''.join(_card(f'/newsroom/2026/a{i}.html', f't{i}', '2026-12-21') for i in range(m.MAX_ENTRIES + 5))
    html = (f'<html><body>{cards}</body></html>').encode()
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(html)):
        entries = m._fetch_listing()
    assert len(entries) == m.MAX_ENTRIES


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_scopes_to_storybody():
    from agent.uhg_monitor import _fetch_article_body
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body('https://www.unitedhealthgroup.com/newsroom/2026/x.html')
    assert 'UnitedHealth Group reported strong quarterly results' in body
    assert 'raised its full-year outlook' in body
    assert 'Short nav.' not in body  # chrome outside storybody excluded


def test_fetch_article_body_fallback_long_paragraphs():
    from agent.uhg_monitor import _fetch_article_body
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(_ARTICLE_FALLBACK_HTML)):
        body = _fetch_article_body('https://www.unitedhealthgroup.com/newsroom/2026/x.html')
    assert 'eighty character fallback threshold' in body
    assert 'Short.' not in body  # <80 char paragraph skipped


def test_fetch_article_body_returns_none_on_redirect_to_page_not_found():
    # A dead/stale listing link 301s to page-not-found.html (HTTP 200 with copy).
    # Must be treated as no body, not stored as a garbage row.
    from agent.uhg_monitor import _fetch_article_body
    resp = _Resp(b'<html><body><p>The page you are looking for could not be found and this text is long.</p></body></html>',
                 url='https://www.unitedhealthgroup.com/page-not-found.html')
    with patch('agent.uhg_monitor.http_utils.get', return_value=resp):
        body = _fetch_article_body('https://www.unitedhealthgroup.com/newsroom/2026/stale.html')
    assert body is None


def test_fetch_article_body_returns_none_when_empty():
    from agent.uhg_monitor import _fetch_article_body
    with patch('agent.uhg_monitor.http_utils.get', return_value=_Resp(b'<html><body></body></html>')):
        body = _fetch_article_body('https://www.unitedhealthgroup.com/newsroom/2026/x.html')
    assert body is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.uhg_monitor import _fetch_article_body
    with patch('agent.uhg_monitor.http_utils.get', side_effect=Exception('timeout')):
        body = _fetch_article_body('https://www.unitedhealthgroup.com/newsroom/2026/x.html')
    assert body is None


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_parses_iso():
    from agent.uhg_monitor import _parse_date
    dt = _parse_date('2026-12-21')
    assert (dt.year, dt.month, dt.day) == (2026, 12, 21)
    assert dt.tzinfo == timezone.utc


def test_parse_date_returns_none_for_none():
    from agent.uhg_monitor import _parse_date
    assert _parse_date(None) is None


def test_parse_date_returns_none_for_bad_format():
    from agent.uhg_monitor import _parse_date
    assert _parse_date('December 21, 2026') is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': BASE_URL + '/newsroom/2026/a.html', 'title': 'A', 'published_at': None,
     'body_text': None, 'category': None, 'tags': []},
    {'url': BASE_URL + '/newsroom/2026/b.html', 'title': 'B', 'published_at': None,
     'body_text': None, 'category': None, 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.uhg_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    with patch('agent.uhg_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.uhg_monitor._fetch_article_body', return_value='body'), \
         patch('agent.uhg_monitor.get_connection', return_value=conn), \
         patch('agent.uhg_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.uhg_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.uhg_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.uhg_monitor._fetch_article_body', return_value='body'), \
         patch('agent.uhg_monitor.get_connection', return_value=conn), \
         patch('agent.uhg_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.uhg_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None]
    with patch('agent.uhg_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.uhg_monitor._fetch_article_body', return_value=None), \
         patch('agent.uhg_monitor.get_connection', return_value=conn), \
         patch('agent.uhg_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_releases_connection_on_success():
    from agent.uhg_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(99,)]
    with patch('agent.uhg_monitor._fetch_listing', return_value=[]), \
         patch('agent.uhg_monitor.get_connection', return_value=conn), \
         patch('agent.uhg_monitor.release_connection') as mock_release:
        run_monitor()
    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_error():
    from agent.uhg_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.uhg_monitor._fetch_listing', side_effect=RuntimeError('scrape error')), \
         patch('agent.uhg_monitor.get_connection', return_value=conn), \
         patch('agent.uhg_monitor.release_connection') as mock_release, \
         patch('agent.uhg_monitor._open_run', return_value=1), \
         patch('agent.uhg_monitor._fail_run'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_listing_url_points_to_uhg_newsroom():
    assert 'unitedhealthgroup.com' in LISTING_URL
    assert '/newsroom/news.html' in LISTING_URL


def test_insert_article_writes_source():
    from agent.uhg_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': BASE_URL + '/newsroom/2026/x.html', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': None, 'tags': ['Earnings'],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'unitedhealthgroup.com'
