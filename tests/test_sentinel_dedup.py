"""Unit tests for Sentinel redelivery dedup (AGE-226).

Covers the dedup store and the dispatch ordering that implements QE's three
cases: happy redelivery = no-op, post-success redelivery = no-op,
post-FAILURE redelivery = still processes (no claim-then-fail silent drop).
"""
from unittest.mock import MagicMock, patch

import pytest


def _mock_conn(fetch_result):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = fetch_result
    return conn, cur


# --- dedup store ---

def test_is_done_true_when_row_present():
    from agent.sentinel import dedup
    conn, _ = _mock_conn((1,))
    with patch("agent.sentinel.dedup.psycopg2.connect", return_value=conn):
        assert dedup.is_done("m1") is True


def test_is_done_false_when_absent():
    from agent.sentinel import dedup
    conn, _ = _mock_conn(None)
    with patch("agent.sentinel.dedup.psycopg2.connect", return_value=conn):
        assert dedup.is_done("m1") is False


def test_mark_done_inserts_and_commits():
    from agent.sentinel import dedup
    conn, cur = _mock_conn(None)
    with patch("agent.sentinel.dedup.psycopg2.connect", return_value=conn):
        dedup.mark_done("m1", "chan")
    assert any("sentinel_processed_events" in str(c.args[0]) for c in cur.execute.call_args_list)
    conn.commit.assert_called_once()


# --- dispatch behaviour (QE's three cases) ---

def _event(mid="m1"):
    return {"mode": "sentinel", "channel_id": "c1", "message": "hi", "message_id": mid}


def test_happy_processes_and_marks_done():
    from agent.analyst import interactions
    with patch("agent.sentinel.dedup.is_done", return_value=False), \
         patch("agent.sentinel.dedup.mark_done") as mark_done, \
         patch("agent.sentinel.agent.run_in_conversation", return_value="answer") as run:
        out = interactions.handler(_event(), None)
    run.assert_called_once()
    # Post is delegated to run_in_conversation (post_fn, AGE-229).
    assert run.call_args.kwargs.get("post_fn") is not None
    mark_done.assert_called_once()  # done marked AFTER the side-effects
    assert out == {"reply": "answer"}


def test_duplicate_of_completed_is_noop():
    from agent.analyst import interactions
    with patch("agent.sentinel.dedup.is_done", return_value=True), \
         patch("agent.sentinel.dedup.mark_done") as mark_done, \
         patch("agent.sentinel.agent.run_in_conversation") as run, \
         patch("agent.sentinel.discord.post") as post:
        out = interactions.handler(_event(), None)
    run.assert_not_called()
    post.assert_not_called()
    mark_done.assert_not_called()
    assert out["skipped"] == "duplicate"


def test_post_failure_does_not_mark_done_so_redelivery_reprocesses():
    # QE case (3): first attempt FAILS -> NOT marked done -> a redelivery will
    # re-process (is_done stays False). The anti-silent-drop guarantee.
    from agent.analyst import interactions
    with patch("agent.sentinel.dedup.is_done", return_value=False), \
         patch("agent.sentinel.dedup.mark_done") as mark_done, \
         patch("agent.sentinel.agent.run_in_conversation", side_effect=RuntimeError("LLM down")), \
         patch("agent.sentinel.discord.post"):
        with pytest.raises(RuntimeError):
            interactions.handler(_event(), None)
    mark_done.assert_not_called()
