from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.caloptima_monitor import SOURCE, LISTING_URL


_PR = 'https://www.caloptima.org/en/about-us/press-releases'

_LISTING_MD = f"""
Markdown Content:
## [CalOptima Health to Join Covered California as an Affordable Plan]({_PR}/caloptima-join-covered-california)
## [CalOptima Health Adds Providence as 10th Contracted Health Network]({_PR}/caloptima-adds-providence)
## [CalOptima Health to Join Covered California as an Affordable Plan]({_PR}/caloptima-join-covered-california)
[Press Releases](https://www.caloptima.org/about-us/press-releases)
[Home](https://www.caloptima.org/)
"""

_ARTICLE_MD = f"""Title: CalOptima Health Adds Providence

URL Source: {_PR}/caloptima-adds-providence

Markdown Content:
**ORANGE, Calif. (October 29, 2025) —** CalOptima Health announced today that Providence is its 10th contracted health network.

The partnership expands access for Medi-Cal members in Orange County.
"""

_CHECKPOINT_MD = "Vercel Security Checkpoint\n\npdx1::1798005553-abcdef"


class _Resp:
    def __init__(self, content):
        self.content = content


# =============================================================================
# _fetch_rendered (checkpoint retry)
# =============================================================================

def test_fetch_rendered_retries_past_checkpoint():
    from agent.caloptima_monitor import _fetch_rendered
    with patch('agent.caloptima_monitor.jina_fetch', side_effect=[_CHECKPOINT_MD, _CHECKPOINT_MD, _ARTICLE_MD]) as m:
        md = _fetch_rendered(f'{_PR}/x')
    assert md == _ARTICLE_MD
    assert m.call_count == 3


def test_fetch_rendered_none_when_all_attempts_checkpoint():
    from agent.caloptima_monitor import _fetch_rendered
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_CHECKPOINT_MD):
        assert _fetch_rendered(f'{_PR}/x') is None


def test_fetch_rendered_uses_browser_engine():
    from agent.caloptima_monitor import _fetch_rendered, _ENGINE
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_ARTICLE_MD) as m:
        _fetch_rendered(f'{_PR}/x')
    assert m.call_args.kwargs.get('engine') == _ENGINE == 'browser'


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_parses_unique_articles():
    from agent.caloptima_monitor import _fetch_listing
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    # 2 unique articles; the duplicate, the listing self-link, and Home are excluded.
    assert len(entries) == 2
    assert all('/about-us/press-releases/' in e['url'] for e in entries)
    assert all(not e['url'].rstrip('/').endswith('/press-releases') for e in entries)


def test_fetch_listing_captures_title_and_url():
    from agent.caloptima_monitor import _fetch_listing
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    assert entries[0]['title'] == 'CalOptima Health to Join Covered California as an Affordable Plan'
    assert entries[0]['url'] == f'{_PR}/caloptima-join-covered-california'
    assert entries[0]['category'] == 'Press Release'
    assert entries[0]['published_at'] is None  # date comes from the article page


def test_fetch_listing_raises_when_checkpoint_never_clears():
    from agent.caloptima_monitor import _fetch_listing
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_CHECKPOINT_MD):
        try:
            _fetch_listing()
            assert False, 'expected RuntimeError'
        except RuntimeError:
            pass


# =============================================================================
# _fetch_article
# =============================================================================

def test_fetch_article_returns_body_and_dateline_date():
    from agent.caloptima_monitor import _fetch_article
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_ARTICLE_MD):
        published_at, body = _fetch_article(f'{_PR}/caloptima-adds-providence')
    assert 'Providence is its 10th contracted health network' in body
    assert 'URL Source:' not in body and 'Markdown Content:' not in body
    assert (published_at.year, published_at.month, published_at.day) == (2025, 10, 29)
    assert published_at.tzinfo is not None


def test_fetch_article_none_on_checkpoint():
    from agent.caloptima_monitor import _fetch_article
    with patch('agent.caloptima_monitor.jina_fetch', return_value=_CHECKPOINT_MD):
        assert _fetch_article(f'{_PR}/x') == (None, None)


def test_fetch_article_body_without_date_still_returned():
    from agent.caloptima_monitor import _fetch_article
    md = 'Markdown Content:\nA press release body with no dateline date in it at all.'
    with patch('agent.caloptima_monitor.jina_fetch', return_value=md):
        published_at, body = _fetch_article(f'{_PR}/x')
    assert body and 'no dateline date' in body
    assert published_at is None


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date():
    from agent.caloptima_monitor import _parse_date
    dt = _parse_date('October 29, 2025')
    assert (dt.year, dt.month, dt.day) == (2025, 10, 29)
    assert dt.tzinfo == timezone.utc
    assert _parse_date('2025-10-29') is None
    assert _parse_date(None) is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': f'{_PR}/a', 'title': 'A', 'published_at': None, 'body_text': None, 'category': 'Press Release', 'tags': []},
    {'url': f'{_PR}/b', 'title': 'B', 'published_at': None, 'body_text': None, 'category': 'Press Release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.caloptima_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    dt = datetime(2025, 10, 29, tzinfo=timezone.utc)
    with patch('agent.caloptima_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.caloptima_monitor._fetch_article', return_value=(dt, 'body')), \
         patch('agent.caloptima_monitor.get_connection', return_value=conn), \
         patch('agent.caloptima_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_articles_with_no_body():
    from agent.caloptima_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None]
    with patch('agent.caloptima_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.caloptima_monitor._fetch_article', return_value=(None, None)), \
         patch('agent.caloptima_monitor.get_connection', return_value=conn), \
         patch('agent.caloptima_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_skips_already_seen():
    from agent.caloptima_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.caloptima_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.caloptima_monitor._fetch_article', return_value=(None, 'body')), \
         patch('agent.caloptima_monitor.get_connection', return_value=conn), \
         patch('agent.caloptima_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_releases_connection_on_error():
    from agent.caloptima_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.caloptima_monitor._fetch_listing', side_effect=RuntimeError('checkpoint')), \
         patch('agent.caloptima_monitor.get_connection', return_value=conn), \
         patch('agent.caloptima_monitor.release_connection') as mock_release, \
         patch('agent.caloptima_monitor._open_run', return_value=1), \
         patch('agent.caloptima_monitor._fail_run'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_listing_url_is_caloptima_press_releases():
    assert 'caloptima.org' in LISTING_URL
    assert '/about-us/press-releases' in LISTING_URL


def test_insert_article_writes_source():
    from agent.caloptima_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': f'{_PR}/x', 'title': 'T', 'published_at': None, 'body_text': 'b',
        'category': 'Press Release', 'tags': [],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'caloptima.org'
