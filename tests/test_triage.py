from unittest.mock import MagicMock, patch
import json

from agent.triage import (
    run_triage, _fetch_article, _call_haiku_article,
    _insert_triage_result, _parse_response, MODEL,
)


# =============================================================================
# _fetch_article
# =============================================================================

def test_fetch_article_returns_dict():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = (
        1, 'Test Title', 'Body text here.'
    )
    result = _fetch_article(conn, 1)
    assert result == {'id': 1, 'title': 'Test Title', 'body_text': 'Body text here.'}


def test_fetch_article_returns_none_when_missing():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = None
    assert _fetch_article(conn, 999) is None


def test_fetch_article_coerces_none_fields():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = (1, None, None)
    result = _fetch_article(conn, 1)
    assert result['title'] == ''
    assert result['body_text'] == ''


# =============================================================================
# _parse_response
# =============================================================================

def test_parse_response_plain_json():
    result = _parse_response('{"flag": "yes"}')
    assert result == {'flag': 'yes'}


def test_parse_response_strips_markdown_fences():
    result = _parse_response('```json\n{"flag": "no"}\n```')
    assert result == {'flag': 'no'}


# =============================================================================
# _call_haiku_article
# =============================================================================

def _make_article_mock(flag='yes', confidence=4, summary='A deal.', scope='national', reason='1. ACA'):
    client = MagicMock()
    client.messages.create.return_value.content = [
        MagicMock(text=json.dumps({
            'flag': flag, 'confidence': confidence, 'summary': summary,
            'scope': scope, 'reason': reason,
        }))
    ]
    return client


def test_call_haiku_article_returns_all_fields():
    client = _make_article_mock(flag='yes', confidence=4, summary='Big deal.', scope='CA', reason='4. Merger')
    article = {'id': 1, 'title': 'Merger', 'body_text': 'Details.'}
    flag, confidence, summary, scope, reason = _call_haiku_article(client, article)
    assert flag == 'yes'
    assert confidence == 4
    assert summary == 'Big deal.'
    assert scope == 'CA'
    assert '4' in reason


def test_call_haiku_article_truncates_body_to_2000_chars():
    client = _make_article_mock()
    article = {'id': 2, 'title': 'Title', 'body_text': 'x' * 5000}
    _call_haiku_article(client, article)
    user_content = client.messages.create.call_args.kwargs['messages'][0]['content']
    assert 'x' * 2001 not in user_content


def test_call_haiku_article_call_failure_is_no_with_marker():
    # The CALL failed (no usable response) → terminal 'no' MARKED with TRIAGE_ERROR_REASON
    # (AGE-208). It still gets a row + posts to -no (visible); the marker keeps it separable
    # from a genuine content 'no'. There is no untriaged/None path (no auto-retry exists).
    from agent.triage import TRIAGE_ERROR_REASON
    client = MagicMock()
    client.messages.create.side_effect = Exception('timeout')
    flag, conf, summary, scope, reason = _call_haiku_article(client, {'id': 3, 'title': 't', 'body_text': 'b'})
    assert flag == 'no'
    assert reason == TRIAGE_ERROR_REASON


def test_call_haiku_article_collapses_non_yes_to_no():
    # A valid response whose flag isn't 'yes' (model 'uncertain', an invalid value, empty, or
    # missing) collapses to a CONTENT 'no' — NOT marked as a triage error (the discriminator).
    from agent.triage import TRIAGE_ERROR_REASON
    for bad in ('uncertain', 'maybe', 'NO', '', None):
        client = _make_article_mock(flag=bad)
        flag, conf, summary, scope, reason = _call_haiku_article(client, {'id': 1, 'title': 't', 'body_text': 'b'})
        assert flag == 'no', f'flag={bad!r} should collapse to no'
        assert reason != TRIAGE_ERROR_REASON


def test_call_haiku_article_unparseable_response_is_no():
    # Got a response, but it isn't valid JSON → terminal content 'no' (not a call failure, so
    # no error marker).
    from agent.triage import TRIAGE_ERROR_REASON
    client = MagicMock()
    client.messages.create.return_value.content = [MagicMock(text='not json at all')]
    flag, conf, summary, scope, reason = _call_haiku_article(client, {'id': 2, 'title': 't', 'body_text': 'b'})
    assert flag == 'no'
    assert reason != TRIAGE_ERROR_REASON


# =============================================================================
# _insert_triage_result
# =============================================================================

def test_insert_triage_result_writes_all_fields():
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    _insert_triage_result(
        conn, article_id=10, run_id=5,
        title_flag='yes', title_confidence=4, title_scope='CA', title_reason='9. Cigna',
        article_flag='yes', article_confidence=4, article_summary='A summary.',
        article_scope='CA', article_reason='9. Cigna',
    )
    sql, params = cursor.execute.call_args.args
    assert 'triage_results' in sql
    assert params == (10, 5, 'yes', 4, 'CA', '9. Cigna', 'yes', 4, 'A summary.', 'CA', '9. Cigna', MODEL)
    conn.commit.assert_called_once()


def test_insert_triage_result_accepts_null_article_fields():
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    _insert_triage_result(
        conn, article_id=10, run_id=5,
        title_flag='no', title_confidence=5, title_scope='', title_reason='',
        article_flag=None, article_confidence=None, article_summary=None,
        article_scope=None, article_reason=None,
    )
    _, params = cursor.execute.call_args.args
    assert params[6] is None   # article_flag
    assert params[8] is None   # article_summary


# =============================================================================
# run_triage (integration-style with mocks)
# =============================================================================

def test_run_triage_returns_empty_for_no_articles():
    with patch('agent.triage.get_connection'), patch('agent.triage.release_connection'):
        result = run_triage([], run_id=1)
    assert result == []


def test_run_triage_calls_article_triage_and_saves_result():
    article = {'id': 1, 'title': 'Cigna exits CA', 'body_text': 'Details.'}

    with patch('agent.triage.get_connection'), \
         patch('agent.triage.release_connection'), \
         patch('agent.triage._fetch_article', return_value=article), \
         patch('agent.triage._call_haiku_article', return_value=('yes', 5, 'Big deal.', 'CA', '9. Cigna')), \
         patch('agent.triage._insert_triage_result') as m_insert, \
         patch('agent.triage.anthropic.Anthropic'), \
         patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'test-key'}):
        result = run_triage([1], run_id=99)

    assert result == [1]
    m_insert.assert_called_once()
    # title_* fields are all None (args 3-6)
    args = m_insert.call_args.args
    assert args[3] is None  # title_flag
    assert args[4] is None  # title_confidence
    assert args[5] is None  # title_scope
    assert args[6] is None  # title_reason


def test_run_triage_returns_flagged_ids_only():
    articles = [
        {'id': 1, 'title': 'Big deal', 'body_text': 'Details.'},
        {'id': 2, 'title': 'Earnings report', 'body_text': 'Numbers.'},
    ]

    with patch('agent.triage.get_connection'), \
         patch('agent.triage.release_connection'), \
         patch('agent.triage._fetch_article', side_effect=articles), \
         patch('agent.triage._call_haiku_article', side_effect=[
             ('yes', 4, 'A deal.', 'CA', '4.'),
             ('no', 5, 'Earnings only.', '', 'A.'),
         ]), \
         patch('agent.triage._insert_triage_result'), \
         patch('agent.triage.anthropic.Anthropic'), \
         patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'test-key'}):
        result = run_triage([1, 2], run_id=99)

    assert result == [1]


def test_run_triage_flags_yes_only():
    # A non-yes result (former 'uncertain', now collapsed to 'no') is still written to
    # triage_results but NOT flagged for briefing (AGE-208).
    article = {'id': 3, 'title': 'Borderline', 'body_text': 'Mixed.'}

    with patch('agent.triage.get_connection'), \
         patch('agent.triage.release_connection'), \
         patch('agent.triage._fetch_article', return_value=article), \
         patch('agent.triage._call_haiku_article', return_value=('no', 3, 'Borderline.', 'national', '1.')), \
         patch('agent.triage._insert_triage_result') as m_insert, \
         patch('agent.triage.anthropic.Anthropic'), \
         patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'test-key'}):
        result = run_triage([3], run_id=1)

    assert result == []
    m_insert.assert_called_once()  # a 'no' still gets a triage row


def test_run_triage_writes_marked_no_on_call_failure():
    # A failed triage call writes a 'no' row MARKED with TRIAGE_ERROR_REASON (AGE-208) — the
    # article is NOT silently dropped; it gets a row (→ posts to -no) and is not flagged.
    from agent.triage import TRIAGE_ERROR_REASON
    article = {'id': 4, 'title': 'Infra blip', 'body_text': 'x'}

    with patch('agent.triage.get_connection'), \
         patch('agent.triage.release_connection'), \
         patch('agent.triage._fetch_article', return_value=article), \
         patch('agent.triage._call_haiku_article', return_value=('no', 3, '', '', TRIAGE_ERROR_REASON)), \
         patch('agent.triage._insert_triage_result') as m_insert, \
         patch('agent.triage.anthropic.Anthropic'), \
         patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'test-key'}):
        result = run_triage([4], run_id=1)

    assert result == []              # not flagged for briefing
    m_insert.assert_called_once()    # a row IS written (not untriaged)
    args = m_insert.call_args.args
    assert args[7] == 'no'                       # article_flag
    assert args[11] == TRIAGE_ERROR_REASON       # article_reason carries the marker
