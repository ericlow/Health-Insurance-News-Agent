from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from agent.covered_ca_monitor import LISTING_URL, SOURCE


# ---------------------------------------------------------------------------
# Fixtures — shaped like the Sanity GROQ API response
# ---------------------------------------------------------------------------

def _block(text):
    return {'_type': 'block', 'children': [{'_type': 'span', 'text': text}]}


# Sanity GROQ returns {"result": [ ...docs... ]}
_SANITY_RESULT = {
    'result': [
        {
            'title': 'Covered California Rates and Plans for 2027 ',
            'slug': '2026/07/21/rates-and-plans-for-2027',
            '_createdAt': '2026-08-26T18:51:23Z',
            'body': [
                _block('SACRAMENTO, Calif. — First paragraph.'),
                {'_type': 'richTableBlock', 'rows': []},  # non-prose node, skipped
                _block('Second paragraph with detail.'),
            ],
        },
        {
            'title': 'Covered California Names New Director',
            'slug': 'covered-california-names-new-director',  # bare slug (no date prefix)
            '_createdAt': '2026-10-14T20:00:00Z',
            'body': [_block('Body of the bare-slug release.')],
        },
    ]
}


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


# =============================================================================
# _fetch_listing
# =============================================================================

def test_fetch_listing_returns_entries_from_sanity():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_SANITY_RESULT)):
        entries = _fetch_listing()
    assert len(entries) == 2


def test_fetch_listing_entry_has_required_keys():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_SANITY_RESULT)):
        entries = _fetch_listing()
    for e in entries:
        assert 'url' in e
        assert 'title' in e
        assert 'published_at' in e
        assert 'body_text' in e


def test_fetch_listing_builds_url_from_slug():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_SANITY_RESULT)):
        entries = _fetch_listing()
    assert entries[0]['url'] == f'{LISTING_URL}/2026/07/21/rates-and-plans-for-2027'
    assert entries[1]['url'] == f'{LISTING_URL}/covered-california-names-new-director'


def test_fetch_listing_strips_title_whitespace():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_SANITY_RESULT)):
        entries = _fetch_listing()
    assert entries[0]['title'] == 'Covered California Rates and Plans for 2027'


def test_fetch_listing_flattens_body_and_skips_non_prose():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(_SANITY_RESULT)):
        entries = _fetch_listing()
    body = entries[0]['body_text']
    assert 'SACRAMENTO, Calif. — First paragraph.' in body
    assert 'Second paragraph with detail.' in body
    # the richTableBlock must not introduce a blank line
    assert body.count('\n') == 1


def test_fetch_listing_skips_docs_without_slug():
    from agent.covered_ca_monitor import _fetch_listing
    payload = {'result': [{'title': 'No slug', 'slug': None, 'body': [_block('x')]}]}
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(payload)):
        entries = _fetch_listing()
    assert entries == []


def test_fetch_listing_handles_empty_result():
    from agent.covered_ca_monitor import _fetch_listing
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp({'result': []})):
        entries = _fetch_listing()
    assert entries == []


def test_fetch_listing_skips_non_english_docs():
    # Defense-in-depth with the GROQ language=="en" filter: a non-en doc that slips
    # through server-side must still be dropped client-side.
    from agent.covered_ca_monitor import _fetch_listing
    payload = {'result': [
        {'title': 'English', 'slug': 'en-one', 'language': 'en', 'body': [_block('x')]},
        {'title': 'Español', 'slug': 'es-one', 'language': 'es', 'body': [_block('y')]},
        {'title': 'No language field', 'slug': 'bare', 'body': [_block('z')]},
    ]}
    with patch('agent.covered_ca_monitor.http_utils.get', return_value=_Resp(payload)):
        entries = _fetch_listing()
    slugs = [e['url'].rsplit('/', 1)[-1] for e in entries]
    assert 'es-one' not in slugs
    assert slugs == ['en-one', 'bare']


# =============================================================================
# _published_date
# =============================================================================

def test_published_date_parses_slug_prefix():
    from agent.covered_ca_monitor import _published_date
    dt = _published_date('2026/07/21/rates-and-plans', '2026-08-26T18:51:23Z')
    assert (dt.year, dt.month, dt.day) == (2026, 7, 21)
    assert dt.tzinfo is not None


def test_published_date_falls_back_to_created_at_for_bare_slug():
    from agent.covered_ca_monitor import _published_date
    dt = _published_date('covered-california-names-new-director', '2026-10-14T20:00:00Z')
    assert (dt.year, dt.month, dt.day) == (2026, 10, 14)
    assert dt.tzinfo is not None


def test_published_date_returns_none_when_nothing_available():
    from agent.covered_ca_monitor import _published_date
    assert _published_date('bare-slug', None) is None


# =============================================================================
# _portable_text_to_plain
# =============================================================================

def test_portable_text_returns_none_for_empty():
    from agent.covered_ca_monitor import _portable_text_to_plain
    assert _portable_text_to_plain(None) is None
    assert _portable_text_to_plain([]) is None


def test_portable_text_returns_none_when_only_non_prose():
    from agent.covered_ca_monitor import _portable_text_to_plain
    assert _portable_text_to_plain([{'_type': 'richTableBlock'}]) is None


# =============================================================================
# run_monitor
# =============================================================================

_ENTRIES = [
    {'url': f'{LISTING_URL}/a', 'title': 'A', 'published_at': None,
     'body_text': 'body a', 'category': 'press-release', 'tags': []},
    {'url': f'{LISTING_URL}/b', 'title': 'B', 'published_at': None,
     'body_text': 'body b', 'category': 'press-release', 'tags': []},
]


def test_run_monitor_returns_run_id_and_new_ids():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    # _open_run -> (7,); per article: _already_seen None, _insert_article (id,)
    cursor_ctx.fetchone.side_effect = [(7,), None, (42,), None, (43,)]

    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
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

    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[dict(e) for e in _ENTRIES]), \
         patch('agent.covered_ca_monitor.get_connection', return_value=conn), \
         patch('agent.covered_ca_monitor.release_connection'):
        run_id, new_ids = run_monitor()

    assert new_ids == []


def test_run_monitor_skips_entries_with_no_body():
    from agent.covered_ca_monitor import run_monitor
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.side_effect = [(1,), None]  # open_run, first not seen

    entry = dict(_ENTRIES[0])
    entry['body_text'] = None
    with patch('agent.covered_ca_monitor._fetch_listing', return_value=[entry]), \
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

    with patch('agent.covered_ca_monitor._fetch_listing', side_effect=RuntimeError('api error')), \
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

def test_listing_url_points_to_press_releases():
    assert LISTING_URL == 'https://www.coveredca.com/press-releases'


def test_insert_article_writes_covered_ca_source():
    from agent.covered_ca_monitor import _insert_article
    conn = MagicMock()
    cursor_ctx = conn.cursor.return_value.__enter__.return_value
    cursor_ctx.fetchone.return_value = (1,)
    _insert_article(conn, {
        'url': f'{LISTING_URL}/x', 'title': 'T', 'published_at': None,
        'body_text': 'b', 'category': 'press-release', 'tags': [],
    }, run_id=1)
    params = cursor_ctx.execute.call_args[0][1]
    assert params[4] == SOURCE  # source column
    assert SOURCE == 'coveredca.com'
