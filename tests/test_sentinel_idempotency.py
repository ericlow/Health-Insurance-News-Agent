"""Unit tests for AGE-229 per-message_id idempotent writes (memory + watch)."""
import datetime
from unittest.mock import MagicMock, patch

import pytest


def _assistant(text):
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


def test_last_assistant_text():
    from agent.sentinel.agent import _last_assistant_text
    msgs = [{"role": "user", "content": "q"}, _assistant("hello"),
            {"role": "user", "content": [{"type": "tool_result"}]}]
    assert _last_assistant_text(msgs) == "hello"
    assert _last_assistant_text([]) == ""


def test_redelivery_skips_loop_and_reposts():
    # Turn already committed -> do NOT re-run the loop (no double turn / double
    # watch); re-post the stored reply instead.
    from agent.sentinel import agent
    post = MagicMock()
    with patch("agent.sentinel.memory.has_turn", return_value=True), \
         patch("agent.sentinel.memory.load",
               return_value=[{"role": "user", "content": "q"}, _assistant("prior")]), \
         patch("agent.sentinel.agent._loop") as loop:
        out = agent.run_in_conversation("c1", "q", message_id="m1", post_fn=post)
    loop.assert_not_called()
    post.assert_called_once_with("prior")
    assert out == "prior"


def test_first_run_posts_then_saves_with_message_id():
    from agent.sentinel import agent
    post = MagicMock()
    with patch("agent.sentinel.memory.has_turn", return_value=False), \
         patch("agent.sentinel.discord.fetch_recent", return_value=""), \
         patch("agent.sentinel.memory.load", return_value=[]), \
         patch("agent.sentinel.agent._loop", return_value="answer"), \
         patch("agent.sentinel.memory.save") as save:
        out = agent.run_in_conversation("c1", "q", message_id="m1", post_fn=post)
    post.assert_called_once_with("answer")
    save.assert_called_once()
    assert save.call_args.kwargs.get("message_id") == "m1"
    assert out == "answer"


def test_post_failure_does_not_save():
    # Post before save: a post failure records nothing -> redelivery re-processes.
    from agent.sentinel import agent

    def boom(_):
        raise RuntimeError("discord down")

    with patch("agent.sentinel.memory.has_turn", return_value=False), \
         patch("agent.sentinel.discord.fetch_recent", return_value=""), \
         patch("agent.sentinel.memory.load", return_value=[]), \
         patch("agent.sentinel.agent._loop", return_value="answer"), \
         patch("agent.sentinel.memory.save") as save:
        with pytest.raises(RuntimeError):
            agent.run_in_conversation("c1", "q", message_id="m1", post_fn=boom)
    save.assert_not_called()


def test_memory_save_records_turn_in_one_transaction():
    from agent.sentinel import memory
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    with patch("agent.sentinel.memory.psycopg2.connect", return_value=conn):
        memory.save("c1", [{"role": "user", "content": "x"}], message_id="m1")
    sqls = [str(c.args[0]) for c in cur.execute.call_args_list]
    assert any("sentinel_conversations" in s for s in sqls)
    assert any("sentinel_turns" in s for s in sqls)
    conn.commit.assert_called_once()  # memory UPDATE + turn record together


def test_watch_create_returns_existing_on_conflict():
    from agent.sentinel import watches
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    # INSERT no-ops (conflict) -> None; the follow-up SELECT returns the existing row.
    cur.fetchone.side_effect = [None, (7, "subj", datetime.datetime(2027, 2, 25))]
    with patch("agent.sentinel.watches.psycopg2.connect", return_value=conn):
        out = watches.create("c1", "subj", message_id="m1")
    assert out["id"] == 7
    assert out["expires_at"] == "2027-02-25"
