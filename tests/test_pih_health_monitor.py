from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.pih_health_monitor import LISTING_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures — shaped like Jina Reader markdown output
# ---------------------------------------------------------------------------

# Newsroom page: an "In The News" section (must be ignored) + a "Press Releases"
# section with real article items, a newsroom-archive nav link, and a duplicate.
_LISTING_MD = """
Title: Newsroom | PIH Health

Markdown Content:
## In The News

*   [PIH Health featured by the LA Times](https://www.pihhealth.org/about-us/newsroom/in-the-news/pih-featured-la-times/)November 1, 2026
*   [Local TV covers PIH](https://www.pihhealth.org/about-us/newsroom/in-the-news/local-tv-covers-pih/)October 1, 2026

## Press Releases

Read the latest news from PIH Health.

*   [PIH Health Physicians Recognized for Excellence](https://www.pihhealth.org/about-us/newsroom/pih-health-physicians-recognized/)December 21, 2026
*   [PIH Health Announces FY 2026-2027 Board of Directors](https://www.pihhealth.org/about-us/newsroom/pih-health-announces-board/)November 11, 2026
*   [PIH Health Physicians Recognized for Excellence](https://www.pihhealth.org/about-us/newsroom/pih-health-physicians-recognized/)December 21, 2026
*   [Newsroom Archive](https://www.pihhealth.org/about-us/newsroom/newsroom-archive/)

## Fact Sheets

*   [Some fact sheet](https://www.pihhealth.org/about-us/newsroom/fact-sheet/)January 1, 2026
"""

_ARTICLE_MD = """Title: PIH Health Physicians Recognized for Excellence

URL Source: https://www.pihhealth.org/about-us/newsroom/pih-health-physicians-recognized/

Markdown Content:
**Whittier, Calif. (December 21, 2026)** - PIH Health Physicians was one of 23 provider organizations honored.

The award recognizes outstanding performance in quality and cost of care.
"""


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_only_press_releases():
    from agent.pih_health_monitor import _fetch_listing
    with patch('agent.pih_health_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    # 2 unique press releases; In The News, Fact Sheets, archive nav, and dup excluded.
    assert len(entries) == 2
    assert all('/about-us/newsroom/' in e['url'] for e in entries)
    assert all(e['category'] == 'Press Release' for e in entries)


def test_fetch_listing_excludes_in_the_news():
    # In-the-news items live on-domain under /about-us/newsroom/in-the-news/ — excluded
    # because they are third-party coverage, not PIH's own press releases.
    from agent.pih_health_monitor import _fetch_listing
    with patch('agent.pih_health_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    assert all('/in-the-news/' not in e['url'] for e in entries)


def test_fetch_listing_in_the_news_guard_survives_heading_drift():
    # Defense-in-depth: even if an in-the-news item were pulled into the Press Releases
    # section (e.g. Jina's markdown headings shift), the /in-the-news/ path guard drops it.
    from agent.pih_health_monitor import _fetch_listing
    md = (
        "Markdown Content:\n## Press Releases\n"
        "*   [Real release](https://www.pihhealth.org/about-us/newsroom/real-release/)December 1, 2026\n"
        "*   [Coverage piece](https://www.pihhealth.org/about-us/newsroom/in-the-news/coverage/)November 1, 2026\n"
    )
    with patch('agent.pih_health_monitor.jina_fetch', return_value=md):
        entries = _fetch_listing()
    urls = [e['url'] for e in entries]
    assert urls == ['https://www.pihhealth.org/about-us/newsroom/real-release/']


def test_fetch_listing_excludes_newsroom_archive_nav():
    from agent.pih_health_monitor import _fetch_listing
    with patch('agent.pih_health_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    assert all('newsroom-archive' not in e['url'] for e in entries)


def test_fetch_listing_parses_title_and_date():
    from agent.pih_health_monitor import _fetch_listing
    with patch('agent.pih_health_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    assert entries[0]['title'] == 'PIH Health Physicians Recognized for Excellence'
    dt = entries[0]['published_at']
    assert (dt.year, dt.month, dt.day) == (2026, 12, 21)
    assert dt.tzinfo is not None


def test_fetch_listing_deduplicates():
    from agent.pih_health_monitor import _fetch_listing
    with patch('agent.pih_health_monitor.jina_fetch', return_value=_LISTING_MD):
        entries = _fetch_listing()
    urls = [e['url'] for e in entries]
    assert len(urls) == len(set(urls))


def test_fetch_listing_raises_when_jina_returns_nothing():
    from agent.pih_health_monitor import _fetch_listing
    with patch('agent.pih_health_monitor.jina_fetch', return_value=None):
        try:
            _fetch_listing()
            assert False, 'expected RuntimeError'
        except RuntimeError:
            pass


def test_fetch_listing_empty_when_no_press_releases_section():
    from agent.pih_health_monitor import _fetch_listing
    md = "Markdown Content:\n## In The News\n*   [x](https://www.latimes.com/a/)May 1, 2026\n"
    with patch('agent.pih_health_monitor.jina_fetch', return_value=md):
        entries = _fetch_listing()
    assert entries == []


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_strips_jina_preamble():
    from agent.pih_health_monitor import _fetch_article_body
    with patch('agent.pih_health_monitor.jina_fetch', return_value=_ARTICLE_MD):
        body = _fetch_article_body('https://www.pihhealth.org/about-us/newsroom/x/')
    assert 'Whittier, Calif.' in body
    assert 'URL Source:' not in body
    assert 'Markdown Content:' not in body
    assert not body.startswith('Title:')


def test_fetch_article_body_returns_none_when_jina_empty():
    from agent.pih_health_monitor import _fetch_article_body
    with patch('agent.pih_health_monitor.jina_fetch', return_value=None):
        assert _fetch_article_body('https://www.pihhealth.org/about-us/newsroom/x/') is None


def test_fetch_article_body_uses_whole_text_without_marker():
    from agent.pih_health_monitor import _fetch_article_body
    with patch('agent.pih_health_monitor.jina_fetch', return_value='Just body, no preamble marker.'):
        body = _fetch_article_body('https://www.pihhealth.org/about-us/newsroom/x/')
    assert body == 'Just body, no preamble marker.'


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_parses_month_day_year():
    from agent.pih_health_monitor import _parse_date
    dt = _parse_date('December 21, 2026')
    assert (dt.year, dt.month, dt.day) == (2026, 12, 21)
    assert dt.tzinfo == timezone.utc


def test_parse_date_none_and_garbage():
    from agent.pih_health_monitor import _parse_date
    assert _parse_date(None) is None
    assert _parse_date('2026-12-21') is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': 'https://www.pihhealth.org/about-us/newsroom/a/', 'title': 'A', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
    {'url': 'https://www.pihhealth.org/about-us/newsroom/b/', 'title': 'B', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.pih_health_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    with patch('agent.pih_health_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.pih_health_monitor._fetch_article_body', return_value='body'), \
         patch('agent.pih_health_monitor.get_connection', return_value=conn), \
         patch('agent.pih_health_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.pih_health_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.pih_health_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.pih_health_monitor._fetch_article_body', return_value='body'), \
         patch('agent.pih_health_monitor.get_connection', return_value=conn), \
         patch('agent.pih_health_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.pih_health_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None]
    with patch('agent.pih_health_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.pih_health_monitor._fetch_article_body', return_value=None), \
         patch('agent.pih_health_monitor.get_connection', return_value=conn), \
         patch('agent.pih_health_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_marks_failed_and_releases_on_error():
    from agent.pih_health_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.pih_health_monitor._fetch_listing', side_effect=RuntimeError('jina down')), \
         patch('agent.pih_health_monitor.get_connection', return_value=conn), \
         patch('agent.pih_health_monitor.release_connection') as mock_release, \
         patch('agent.pih_health_monitor._open_run', return_value=1), \
         patch('agent.pih_health_monitor._fail_run') as mock_fail:
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_fail.assert_called_once()
    mock_release.assert_called_once_with(conn)


def test_run_monitor_releases_connection_on_success():
    from agent.pih_health_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(99,)]
    with patch('agent.pih_health_monitor._fetch_listing', return_value=[]), \
         patch('agent.pih_health_monitor.get_connection', return_value=conn), \
         patch('agent.pih_health_monitor.release_connection') as mock_release:
        run_monitor()
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_listing_url_is_canonical_pih_newsroom():
    assert LISTING_URL == 'https://www.pihhealth.org/about-us/newsroom/'


def test_insert_article_writes_source_and_category():
    from agent.pih_health_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': 'https://www.pihhealth.org/about-us/newsroom/x/', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'Press Release', 'tags': [],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
    assert SOURCE == 'pihhealth.org'
    assert params[5] == 'Press Release'
