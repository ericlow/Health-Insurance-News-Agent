"""Unit tests for Sentinel bounded-memory trimming (AGE-216)."""
from agent.sentinel.memory import _is_user_prompt, _trim


def _u(text):
    return {"role": "user", "content": text}


def _a(text):
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


def _tool_use():
    return {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "search_web", "input": {}}]}


def _tool_result():
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "..."}]}


def test_short_history_unchanged():
    msgs = [_u("hi"), _a("hello")]
    assert _trim(msgs, cap=40) == msgs


def test_trims_to_cap_and_starts_at_user_prompt():
    msgs = []
    for i in range(30):  # 60 messages
        msgs += [_u(f"q{i}"), _a(f"a{i}")]
    out = _trim(msgs, cap=10)
    assert len(out) <= 10
    assert _is_user_prompt(out[0])
    # window is the tail
    assert out[-1] == msgs[-1]


def test_never_starts_on_a_tool_result():
    msgs = []
    for i in range(10):  # 40 messages, each turn has a tool exchange
        msgs += [_u(f"q{i}"), _tool_use(), _tool_result(), _a(f"a{i}")]
    out = _trim(msgs, cap=6)
    assert len(out) <= 6
    # must begin at a real user prompt, never a tool_result carrier
    assert _is_user_prompt(out[0])
    assert not isinstance(out[0]["content"], list)


def test_is_user_prompt_discriminates():
    assert _is_user_prompt(_u("hi")) is True
    assert _is_user_prompt(_tool_result()) is False
    assert _is_user_prompt(_a("x")) is False
