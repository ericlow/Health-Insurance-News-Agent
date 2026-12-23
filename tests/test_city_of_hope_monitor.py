from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.city_of_hope_monitor import SOURCE, BASE_URL


# Listing: each .card__content is wrapped in <a class="node__content" href>; title/date are
# Drupal field divs inside. Includes a duplicate href and a card with no wrapping anchor.
_LISTING_HTML = """
<html><body>
  <a class="node__content" href="/about-city-of-hope/newsroom/study-abdominal-fluid">
    <div class="card__content">
      <div class="field field--name-field-date field__item">Dec 21, 2026</div>
      <div class="field--name-title">Study suggests abdominal fluid could be a liquid biopsy</div>
    </div>
  </a>
  <a class="node__content" href="/locations/chicago/newsroom/press-releases/hope-line">
    <div class="card__content">
      <div class="field field--name-field-date field__item">Dec 16, 2026</div>
      <div class="field--name-title">City of Hope Chicago to Open Hope Line</div>
    </div>
  </a>
  <a class="node__content" href="/about-city-of-hope/newsroom/study-abdominal-fluid">
    <div class="card__content">
      <div class="field field--name-field-date field__item">Dec 21, 2026</div>
      <div class="field--name-title">Study suggests abdominal fluid could be a liquid biopsy</div>
    </div>
  </a>
  <div class="card__content">
    <div class="field--name-title">Orphan card with no wrapping anchor</div>
  </div>
</body></html>
"""

_ARTICLE_HTML = """
<html><body>
  <header><p>Site nav</p></header>
  <main>
    <p>PHOENIX AND LOS ANGELES - A new study by City of Hope scientists found a biomarker.</p>
    <p>The researchers reported the result in a peer-reviewed journal.</p>
    <div class="block-blog-subscription-form">
      <p>Keep an eye on your inbox for the latest City of Hope news and research breakthroughs.</p>
    </div>
  </main>
</body></html>
"""


class _Resp:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self):
        return None


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_parses_cards():
    from agent.city_of_hope_monitor import _fetch_listing
    with patch('agent.city_of_hope_monitor.cffi_requests.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    # 2 unique articles; the duplicate href and the anchor-less orphan card are excluded.
    assert len(entries) == 2


def test_fetch_listing_url_from_wrapping_anchor_absolutized():
    from agent.city_of_hope_monitor import _fetch_listing
    with patch('agent.city_of_hope_monitor.cffi_requests.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert entries[0]['url'] == BASE_URL + '/about-city-of-hope/newsroom/study-abdominal-fluid'


def test_fetch_listing_title_and_date():
    from agent.city_of_hope_monitor import _fetch_listing
    with patch('agent.city_of_hope_monitor.cffi_requests.get', return_value=_Resp(_LISTING_HTML)):
        entries = _fetch_listing()
    assert entries[0]['title'] == 'Study suggests abdominal fluid could be a liquid biopsy'
    dt = entries[0]['published_at']
    assert (dt.year, dt.month, dt.day) == (2026, 12, 21)
    assert dt.tzinfo is not None
    assert entries[0]['category'] == 'Press Release'


def test_fetch_listing_impersonates_chrome():
    from agent.city_of_hope_monitor import _fetch_listing
    with patch('agent.city_of_hope_monitor.cffi_requests.get', return_value=_Resp(_LISTING_HTML)) as m:
        _fetch_listing()
    assert m.call_args.kwargs.get('impersonate') == 'chrome120'


# =============================================================================
# _fetch_article_body
# =============================================================================

def test_fetch_article_body_scopes_to_main():
    from agent.city_of_hope_monitor import _fetch_article_body
    with patch('agent.city_of_hope_monitor.cffi_requests.get', return_value=_Resp(_ARTICLE_HTML)):
        body = _fetch_article_body(BASE_URL + '/about-city-of-hope/newsroom/x')
    assert 'PHOENIX AND LOS ANGELES' in body
    assert 'peer-reviewed journal' in body
    assert 'Site nav' not in body  # header outside <main> excluded
    assert 'Keep an eye on your inbox' not in body  # blog-subscription widget stripped


def test_fetch_article_body_returns_none_on_error():
    from agent.city_of_hope_monitor import _fetch_article_body
    with patch('agent.city_of_hope_monitor.cffi_requests.get', side_effect=Exception('cloudflare')):
        assert _fetch_article_body(BASE_URL + '/x') is None


def test_get_html_retries_past_transient_403():
    # Cloudflare intermittently 403s a curl_cffi request; the retry rides it out.
    from agent.city_of_hope_monitor import _get_html
    with patch('agent.city_of_hope_monitor.cffi_requests.get',
               side_effect=[_Resp('', 403), _Resp('', 403), _Resp('<html>ok</html>', 200)]) as m:
        html = _get_html(BASE_URL + '/x')
    assert html == '<html>ok</html>'
    assert m.call_count == 3


def test_fetch_listing_raises_when_blocked_after_retries():
    from agent.city_of_hope_monitor import _fetch_listing
    with patch('agent.city_of_hope_monitor.cffi_requests.get', return_value=_Resp('blocked', 403)):
        try:
            _fetch_listing()
            assert False, 'expected RuntimeError'
        except RuntimeError:
            pass


# =============================================================================
# _parse_date
# =============================================================================

def test_parse_date_mon_day_year():
    from agent.city_of_hope_monitor import _parse_date
    dt = _parse_date('Dec 21, 2026')
    assert (dt.year, dt.month, dt.day) == (2026, 12, 21)
    assert dt.tzinfo == timezone.utc


def test_parse_date_none_and_garbage():
    from agent.city_of_hope_monitor import _parse_date
    assert _parse_date(None) is None
    assert _parse_date('') is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': BASE_URL + '/about-city-of-hope/newsroom/a', 'title': 'A', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
    {'url': BASE_URL + '/about-city-of-hope/newsroom/b', 'title': 'B', 'published_at': None,
     'body_text': None, 'category': 'Press Release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.city_of_hope_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(7,), None, (42,), None, (43,)]
    with patch('agent.city_of_hope_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.city_of_hope_monitor._fetch_article_body', return_value='body'), \
         patch('agent.city_of_hope_monitor.get_connection', return_value=conn), \
         patch('agent.city_of_hope_monitor.release_connection'):
        run_id, new_ids = run_monitor()
    assert run_id == 7
    assert set(new_ids) == {42, 43}


def test_run_monitor_skips_already_seen():
    from agent.city_of_hope_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), (1,), (1,)]
    with patch('agent.city_of_hope_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.city_of_hope_monitor._fetch_article_body', return_value='body'), \
         patch('agent.city_of_hope_monitor.get_connection', return_value=conn), \
         patch('agent.city_of_hope_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_skips_articles_with_no_body():
    from agent.city_of_hope_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(1,), None]
    with patch('agent.city_of_hope_monitor._fetch_listing', return_value=[dict(_ENTRIES[0])]), \
         patch('agent.city_of_hope_monitor._fetch_article_body', return_value=None), \
         patch('agent.city_of_hope_monitor.get_connection', return_value=conn), \
         patch('agent.city_of_hope_monitor.release_connection'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []


def test_run_monitor_releases_connection_on_error():
    from agent.city_of_hope_monitor import run_monitor
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    with patch('agent.city_of_hope_monitor._fetch_listing', side_effect=RuntimeError('cloudflare block')), \
         patch('agent.city_of_hope_monitor.get_connection', return_value=conn), \
         patch('agent.city_of_hope_monitor.release_connection') as mock_release, \
         patch('agent.city_of_hope_monitor._open_run', return_value=1), \
         patch('agent.city_of_hope_monitor._fail_run'):
        _run_id, new_ids = run_monitor()
    assert new_ids == []
    mock_release.assert_called_once_with(conn)


# =============================================================================
# Constants / insert
# =============================================================================

def test_source_is_cityofhope():
    assert SOURCE == 'cityofhope.org'


def test_insert_article_writes_source():
    from agent.city_of_hope_monitor import _insert_article
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': BASE_URL + '/about-city-of-hope/newsroom/x', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'Press Release', 'tags': [],
    }, run_id=1)
    params = cur.execute.call_args[0][1]
    assert params[4] == SOURCE
