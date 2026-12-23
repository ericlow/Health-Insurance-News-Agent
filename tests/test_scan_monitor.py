from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.scan_monitor import BASE_URL, LISTING_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# Listing: two real press-release cards (link text = title, date in the card), a
# duplicate href, the archive link, and the listing-page self link (all excluded).
_LISTING_HTML = b"""
<html><body>
  <div class="card">
    <a href="/about-scan/press-releases/scan-walmart-plans">SCAN and Walmart Launch Plans</a>
    <span class="date">December 10, 2026</span>
  </div>
  <div class="card">
    <a href="/about-scan/press-releases/sutter-health">SCAN and Sutter Health Expand Network</a>
    <span class="date">November 30, 2026</span>
  </div>
  <div class="card">
    <a href="/about-scan/press-releases/scan-walmart-plans">Duplicate link</a>
    <span class="date">December 10, 2026</span>
  </div>
  <a href="/about-scan/press-release-archive">Press Release Archive</a>
  <a href="/about-scan/press-releases">Press Releases</a>
</body></html>
"""

# Article: real body in a RichText component; nav/CTA/footer <p> outside it, and a
# smaller rich-text block — the largest rich-text block must win, boilerplate excluded.
_ARTICLE_HTML = b"""
<html><body>
  <nav><p>Need help selecting a plan?</p><p>(888) SCAN-TTY</p></nav>
  <div class="RichText_rich-text__Cyffe">
    <p>LONG BEACH, Calif. and BENTONVILLE, Ark., Oct. 7, 2026 - SCAN Health Plan and Walmart announced a partnership.</p>
    <p>The collaboration expands access to care for older adults.</p>
  </div>
  <div class="Promo_rich-text__xyz"><p>Short promo CTA.</p></div>
  <footer><p>Copyright 2026 SCAN Health Plan. All rights reserved.</p></footer>
</body></html>
"""


class _Resp:
    def __init__(self, content):
        self.content = content


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_unique_press_releases():
    from agent.scan_monitor import _fetch_listing
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    # 2 unique press releases; dup href, archive, and listing self-link excluded.
    assert len(entries) == 2
    assert all('/about-scan/press-releases/' in e['url'] for e in entries)


def test_fetch_listing_excludes_archive_and_self_link():
    from agent.scan_monitor import _fetch_listing
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert all('archive' not in e['url'] for e in entries)
    assert all(e['url'].rstrip('/') != LISTING_URL.rstrip('/') for e in entries)


def test_fetch_listing_entry_has_required_keys_and_abs_url():
    from agent.scan_monitor import _fetch_listing
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    for e in entries:
        assert set(e) >= {'url', 'title', 'published_at', 'body_text', 'category', 'tags'}
    assert entries[0]['url'] == BASE_URL + '/about-scan/press-releases/scan-walmart-plans'
    assert entries[0]['title'] == 'SCAN and Walmart Launch Plans'
    assert entries[0]['category'] == 'Press Release'


def test_fetch_listing_parses_card_date():
    from agent.scan_monitor import _fetch_listing
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    dt = entries[0]['published_at']
    assert (dt.year, dt.month, dt.day) == (2026, 12, 10)
    assert dt.tzinfo is not None


def test_fetch_listing_does_not_fetch_bodies():
    # Body is fetched later, only for new articles — listing leaves it None.
    from agent.scan_monitor import _fetch_listing
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert all(e['body_text'] is None for e in entries)


def test_fetch_listing_respects_max_entries():
    from agent import scan_monitor as m
    cards = ''.join(
        f'<div><a href="/about-scan/press-releases/a{i}">t{i}</a><span>December {i%27+1}, 2026</span></div>'
        for i in range(m.MAX_ENTRIES + 6)
    )
    html = (f'<html><body>{cards}</body></html>').encode()
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(html)):
        entries = m._fetch_listing()
    assert len(entries) == m.MAX_ENTRIES


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_picks_largest_rich_text_block():
    from agent.scan_monitor import _fetch_article_body
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body('https://www.scanhealthplan.com/about-scan/press-releases/x')
    assert 'SCAN Health Plan and Walmart announced a partnership' in body
    assert 'expands access to care' in body
    # nav/footer chrome and the smaller rich-text block excluded
    assert 'Need help selecting a plan' not in body  # nav
    assert 'Short promo CTA' not in body             # a different, smaller rich-text block
    assert 'All rights reserved' not in body         # footer
    # NOTE: SCAN appends a CMS material id (e.g. "Y0057_SCAN_..._2027") INSIDE the article's
    # own rich-text, after the press release's "###" end marker — that is legitimate source
    # content, not chrome, so the body is not expected to exclude it.


def test_fetch_article_body_returns_none_without_rich_text():
    from agent.scan_monitor import _fetch_article_body
    html = b'<html><body><p>Only stray paragraphs, no rich-text component.</p></body></html>'
    with patch('agent.scan_monitor.http_utils.get', return_value=_Resp(html)):
        assert _fetch_article_body('https://www.scanhealthplan.com/x') is None


def test_fetch_article_body_returns_none_on_http_error():
    from agent.scan_monitor import _fetch_article_body
    with patch('agent.scan_monitor.http_utils.get', side_effect=Exception('timeout')):
        assert _fetch_article_body('https://www.scanhealthplan.com/x') is None


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_parses_month_day_year():
    from agent.scan_monitor import _parse_date
    dt = _parse_date('December 10, 2026')
    assert (dt.year, dt.month, dt.day) == (2026, 12, 10)
    assert dt.tzinfo == timezone.utc


def test_parse_date_none_and_garbage():
    from agent.scan_monitor import _parse_date
    assert _parse_date(None) is None
    assert _parse_date('2026-12-10') is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': BASE_URL + '/about-scan/press-releases/a', 'title': 'A', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
    {'url': BASE_URL + '/about-scan/press-releases/b', 'title': 'B', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.scan_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    with patch('agent.scan_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.scan_monitor._fetch_article_body', return_value='body'), \
         patch('agent.scan_monitor.get_connection', return_value=conn), \
         patch('agent.scan_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.scan_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.scan_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.scan_monitor._fetch_article_body', return_value='body'), \
         patch('agent.scan_monitor.get_connection', return_value=conn), \
         patch('agent.scan_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.scan_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None]
    with patch('agent.scan_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.scan_monitor._fetch_article_body', return_value=None), \
         patch('agent.scan_monitor.get_connection', return_value=conn), \
         patch('agent.scan_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_releases_connection_on_error():
    from agent.scan_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.scan_monitor._fetch_listing', side_effect=RuntimeError('scrape error')), \
         patch('agent.scan_monitor.get_connection', return_value=conn), \
         patch('agent.scan_monitor.release_connection') as mock_release, \
         patch('agent.scan_monitor._open_run', return_value=1), \
         patch('agent.scan_monitor._fail_run'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_success():
    from agent.scan_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(99,)]
    with patch('agent.scan_monitor._fetch_listing', return_value=[]), \
         patch('agent.scan_monitor.get_connection', return_value=conn), \
         patch('agent.scan_monitor.release_connection') as mock_release:
        run_monitor()
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_listing_url_points_to_scan_press_releases():
    assert 'scanhealthplan.com' in LISTING_URL
    assert '/about-scan/press-releases' in LISTING_URL


def test_insert_article_writes_source_and_category():
    from agent.scan_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': BASE_URL + '/about-scan/press-releases/x', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'Press Release', 'tags': [],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'scanhealthplan.com'
    assert params[5] == 'Press Release'
