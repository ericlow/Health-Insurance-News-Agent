from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.dmhc_monitor import LISTING_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures — shaped like Jina Reader markdown
# ---------------------------------------------------------------------------

_PR = 'https://www.dmhc.ca.gov/Resources/Newsroom/PressReleases'

_LISTING_MD = f"""
Title: DMHC Press Releases

Markdown Content:
## 2026 Press Releases

**December 3, 2026** - [California fines Anthem Blue Cross $9 million for systemic failures]({_PR}/December3,2026.aspx)
**September 9, 2026** - [California fines Blue Shield of California $800,000 for delaying complaints]({_PR}/September9,2026.aspx)
**December 3, 2026** - [California fines Anthem Blue Cross $9 million for systemic failures]({_PR}/December3,2026.aspx)

[Home](https://www.dmhc.ca.gov/) - [Newsroom](https://www.dmhc.ca.gov/Resources/Newsroom.aspx)
"""

_ARTICLE_MD = f"""Title: DMHC fines Anthem

URL Source: {_PR}/January30,2026.aspx

Markdown Content:
**Friday, January 30, 2026**

## DMHC fines Anthem Blue Cross $15 million for longstanding failures

SACRAMENTO - The DMHC announced today a $15 million fine against Anthem Blue Cross.

The action follows longstanding and widespread failures with member complaints.
"""

# The anomalous page whose #main-content IS the press-release list (>=2 PR links).
_LIST_LEAK_MD = f"""Markdown Content:
## 2026 Press Releases
**December 3, 2026** - [a]({_PR}/December3,2026.aspx)
**September 9, 2026** - [b]({_PR}/September9,2026.aspx)
**February 4, 2026** - [c]({_PR}/February4,2026.aspx)
"""


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_parses_releases():
    from agent.dmhc_monitor import _fetch_listing
    with patch('agent.dmhc_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    # 2 unique releases; the duplicate and the nav links are excluded.
    assert len(entries) == 2
    assert all('/PressReleases/' in e['url'] for e in entries)


def test_fetch_listing_captures_title_url_date():
    from agent.dmhc_monitor import _fetch_listing
    with patch('agent.dmhc_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    first = entries[0]
    assert first['title'] == 'California fines Anthem Blue Cross $9 million for systemic failures'
    assert first['url'] == f'{_PR}/December3,2026.aspx'
    assert (first['published_at'].year, first['published_at'].month, first['published_at'].day) == (2026, 12, 3)
    assert first['published_at'].tzinfo is not None
    assert first['category'] == 'Press Release'


def test_fetch_listing_excludes_nav_links():
    from agent.dmhc_monitor import _fetch_listing
    with patch('agent.dmhc_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    urls = ' '.join(e['url'] for e in entries)
    assert 'Newsroom.aspx' not in urls
    assert all('/PressReleases/' in e['url'] for e in entries)


def test_fetch_listing_strips_markdown_title_attribute_from_url():
    # Some listing links carry a markdown title attr: [Title](url "the title"). The quoted
    # part must not leak into the stored URL (it would 422 at Jina and mismatch QE's parse).
    from agent.dmhc_monitor import _fetch_listing
    md = (
        'Markdown Content:\n'
        f'**January 4, 2024** - [DMHC Fines Anthem $690,000]({_PR}/January4,2024.aspx "anuary4,2024 press relese")\n'
    )
    with patch('agent.dmhc_monitor.jina_fetch', return_value=md):
        entries = _fetch_listing()
    assert len(entries) == 1
    assert entries[0]['url'] == f'{_PR}/January4,2024.aspx'
    assert '"' not in entries[0]['url'] and ' ' not in entries[0]['url']


def test_fetch_listing_raises_when_jina_empty():
    from agent.dmhc_monitor import _fetch_listing
    with patch('agent.dmhc_monitor.jina_fetch', return_value=None):
        try:
            _fetch_listing()
            assert False, 'expected RuntimeError'
        except RuntimeError:
            pass


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_strips_preamble_and_returns_prose():
    from agent.dmhc_monitor import _fetch_article_body
    with patch('agent.dmhc_monitor.jina_fetch', return_value=_ARTICLE_MD):
        body = _fetch_article_body(f'{_PR}/January30,2026.aspx')
    assert '$15 million fine against Anthem Blue Cross' in body
    assert 'longstanding and widespread failures' in body
    assert 'URL Source:' not in body
    assert 'Markdown Content:' not in body


def test_fetch_article_body_passes_target_selector():
    from agent.dmhc_monitor import _fetch_article_body, _BODY_SELECTOR
    with patch('agent.dmhc_monitor.jina_fetch', return_value=_ARTICLE_MD) as m:
        _fetch_article_body(f'{_PR}/January30,2026.aspx')
    # body must be scoped to #main-content, else Jina returns nav + the sidebar list
    assert m.call_args.kwargs.get('target_selector') == _BODY_SELECTOR


def test_fetch_article_body_drops_list_leak():
    from agent.dmhc_monitor import _fetch_article_body
    with patch('agent.dmhc_monitor.jina_fetch', return_value=_LIST_LEAK_MD):
        body = _fetch_article_body(f'{_PR}/September9,2026PressRelease.aspx')
    assert body is None  # >=2 press-release links -> Jina returned the list, not an article


def test_fetch_article_body_none_when_jina_empty():
    from agent.dmhc_monitor import _fetch_article_body
    with patch('agent.dmhc_monitor.jina_fetch', return_value=None):
        assert _fetch_article_body(f'{_PR}/x.aspx') is None


def test_fetch_article_body_retries_transient_failure():
    # A body-less row is inserted and never revisited (dedup), so a transient Jina failure
    # would stick — the fetch retries and recovers when a later attempt succeeds.
    from agent.dmhc_monitor import _fetch_article_body
    with patch('agent.dmhc_monitor.jina_fetch', side_effect=[None, None, _ARTICLE_MD]) as m:
        body = _fetch_article_body(f'{_PR}/January30,2026.aspx')
    assert body is not None and '$15 million fine against Anthem Blue Cross' in body
    assert m.call_count == 3


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_parses_month_day_year():
    from agent.dmhc_monitor import _parse_date
    dt = _parse_date('September 9, 2026')
    assert (dt.year, dt.month, dt.day) == (2026, 9, 9)
    assert dt.tzinfo == timezone.utc


def test_parse_date_none_and_garbage():
    from agent.dmhc_monitor import _parse_date
    assert _parse_date(None) is None
    assert _parse_date('2026-09-09') is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': f'{_PR}/a.aspx', 'title': 'A', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
    {'url': f'{_PR}/b.aspx', 'title': 'B', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.dmhc_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    with patch('agent.dmhc_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.dmhc_monitor._fetch_article_body', return_value='body'), \
         patch('agent.dmhc_monitor.get_connection', return_value=conn), \
         patch('agent.dmhc_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_inserts_even_when_body_is_none():
    # DMHC-specific: a release with no clean article body is still stored (title carries signal).
    from agent.dmhc_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None, (50,)]  # open_run, not-seen, insert returns id
    with patch('agent.dmhc_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.dmhc_monitor._fetch_article_body', return_value=None), \
         patch('agent.dmhc_monitor.get_connection', return_value=conn), \
         patch('agent.dmhc_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == [50]  # inserted despite body None


def test_run_monitor_skips_already_seen():
    from agent.dmhc_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.dmhc_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.dmhc_monitor._fetch_article_body', return_value='body'), \
         patch('agent.dmhc_monitor.get_connection', return_value=conn), \
         patch('agent.dmhc_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_releases_connection_on_error():
    from agent.dmhc_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.dmhc_monitor._fetch_listing', side_effect=RuntimeError('jina down')), \
         patch('agent.dmhc_monitor.get_connection', return_value=conn), \
         patch('agent.dmhc_monitor.release_connection') as mock_release, \
         patch('agent.dmhc_monitor._open_run', return_value=1), \
         patch('agent.dmhc_monitor._fail_run') as mock_fail:
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_fail.assert_called_once()
    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_success():
    from agent.dmhc_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(99,)]
    with patch('agent.dmhc_monitor._fetch_listing', return_value=[]), \
         patch('agent.dmhc_monitor.get_connection', return_value=conn), \
         patch('agent.dmhc_monitor.release_connection') as mock_release:
        run_monitor()
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_listing_url_is_dmhc_press_releases():
    assert 'dmhc.ca.gov' in LISTING_URL
    assert 'PressReleases.aspx' in LISTING_URL


def test_insert_article_writes_source():
    from agent.dmhc_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': f'{_PR}/x.aspx', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'Press Release', 'tags': [],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'dmhc.ca.gov'
