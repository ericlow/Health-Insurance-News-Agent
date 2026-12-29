"""Sentinel agent — v1: home-grown tool loop (NO framework).

The agentic core for AGE-195. Given a user message, run a Claude tool-use loop
over the project's existing tools and return a reply.

Deliberately minimal and readable: this is the BASELINE the two framework
branches (Claude Agent SDK, LangGraph) are measured against. The system prompt,
the tool set, and the behavior are identical across all three — only the loop
itself changes. Diff this file against a framework branch to see exactly what
the framework adds or removes.

Spec: docs/specs/2026-12-26-age-195-watchlist-event-monitor.md
"""
import json
import logging
import os

import anthropic

from agent.analyst.tools import fetch_url, search_web
from agent.sentinel import articles_query

log = logging.getLogger()
log.setLevel(logging.INFO)

# Sentinel routes through OpenRouter (Eric, 2026-12-26). OpenRouter's
# Anthropic-format endpoint keeps the native Messages/tool-use shape, so only
# base_url, auth, and the model slug change. Scope: Sentinel only — the other
# agents still call Anthropic directly (PM owns the broader migration).
OPENROUTER_BASE_URL = "https://openrouter.ai/api"
MODEL = "anthropic/claude-opus-4.8"
MAX_TOOL_CALLS = 10

SYSTEM_PROMPT = (
    "You are Sentinel, a health-insurance industry watch agent. Answer the "
    "user's question about market events (carriers, providers, networks, "
    "mergers, contracts). Use search_web to find sources and fetch_url to read "
    "them; read at least one source before you answer. "
    "You also have search_articles, which queries our OWN stored database of "
    "already-scraped provider and carrier news. Prefer it over search_web when "
    "the user asks what we have already captured, collected, or seen in the "
    "database (e.g. 'recent articles from UC Davis', 'what do we have on Sutter'). "
    "When search_articles returns a `note` (an unmatched provider, zero matches, "
    "or truncated results), relay it to the user — don't hide why the result is "
    "empty or partial, and name the `sources` it actually searched. "
    "If the user asks you to watch, track, or monitor an event (e.g. 'watch the "
    "UC / UHC renewal'), call create_watch with a concise subject and the "
    "natural-language instructions, then confirm the scope and the 60-day expiry. "
    "Keep the reply under 150 words."
)

# Tool schemas Claude sees. These are the ONLY tools the agent can call.
TOOLS = [
    {
        "name": "search_web",
        "description": "Search the web; returns top results with titles, URLs, and snippets.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The search query"}},
            "required": ["query"],
        },
    },
    {
        "name": "fetch_url",
        "description": "Fetch the readable text of a web page.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "The URL to fetch"}},
            "required": ["url"],
        },
    },
    {
        "name": "search_articles",
        "description": (
            "Query our OWN database of already-scraped health-insurance / provider news "
            "(not the live web). Use this when the user asks what articles, news, or "
            "coverage we have captured or stored — e.g. 'recent articles from UC Davis', "
            "'what have we collected on Sutter'. Scope by `provider` (a hospital system, "
            "carrier, or news source like 'UC Davis', 'Sutter Health', 'Cigna', 'KFF') "
            "and/or a topical `keyword`. Returns stored articles newest-first."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "provider": {
                    "type": "string",
                    "description": "Provider / system / source to scope to, e.g. 'UC Davis', 'Sutter Health', 'Cigna'.",
                },
                "keyword": {
                    "type": "string",
                    "description": "Optional topical keyword matched in the article title or body.",
                },
                "days": {
                    "type": "integer",
                    "description": "Optional recency window: only articles first seen in the last N days.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max rows to return (default 10, max 25).",
                },
            },
        },
    },
]

# Maps a tool name to the real project function that runs it.
DISPATCH = {
    "search_web": lambda inp: search_web(inp["query"]),
    "fetch_url": lambda inp: fetch_url(inp["url"]),
    "search_articles": lambda inp: articles_query.search(
        provider=inp.get("provider", ""),
        keyword=inp.get("keyword", ""),
        days=inp.get("days"),
        limit=inp.get("limit", articles_query.DEFAULT_LIMIT),
    ),
}

# Added per-conversation (bound to the channel) by run_in_conversation — not in
# the base TOOLS, since the stateless run() baseline doesn't create watches.
CREATE_WATCH_TOOL = {
    "name": "create_watch",
    "description": (
        "Create a standing watch to monitor an event for ~60 days. Call this when "
        "the user asks you to watch, track, or monitor something."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "subject": {"type": "string", "description": "A concise subject line for the watch"},
            "instructions": {"type": "string", "description": "What to watch for, in the user's words"},
        },
        "required": ["subject"],
    },
}


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(
        base_url=OPENROUTER_BASE_URL,
        auth_token=os.environ["OPEN_ROUTER_CHAT_AGENT_KEY"],
    )


def _loop(messages: list, extra_system: str = "", tools: list = TOOLS, dispatch: dict = DISPATCH) -> str:
    """The home-grown tool loop, run over an existing message list (mutated in
    place so the caller can persist it). Ask Claude; if it wants tools, run them,
    feed the results back, and ask again; stop when it answers without a tool.
    This hand-rolled control flow is exactly what a framework would otherwise own.

    `extra_system` is appended to the system prompt for this invocation only
    (e.g. ambient channel context) — it is never added to `messages`, so it is
    not persisted.
    """
    client = _client()
    system = SYSTEM_PROMPT + extra_system
    for _ in range(MAX_TOOL_CALLS):
        resp = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=system,
            tools=tools,
            messages=messages,
        )
        messages.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})

        # No tool requested -> this turn is the final answer.
        if resp.stop_reason != "tool_use":
            return next((b.text for b in resp.content if b.type == "text"), "")

        # Run every tool Claude asked for, collect the results for the next turn.
        tool_results = []
        for block in resp.content:
            if block.type == "tool_use":
                log.info("[sentinel] tool %s %s", block.name, block.input)
                out = dispatch[block.name](block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": out if isinstance(out, str) else json.dumps(out),
                })
        messages.append({"role": "user", "content": tool_results})

    return f"Reached the tool-call limit ({MAX_TOOL_CALLS}) before finishing."


def run(message: str) -> str:
    """Stateless single-shot. The baseline the framework branches reimplement."""
    return _loop([{"role": "user", "content": message}])


def _last_assistant_text(messages: list) -> str:
    """The text of the most recent assistant turn (used to re-post on redelivery)."""
    for m in reversed(messages):
        if m.get("role") == "assistant":
            for b in m.get("content", []):
                if isinstance(b, dict) and b.get("type") == "text":
                    return b.get("text", "")
    return ""


def run_in_conversation(channel_id: str, message: str, message_id: str = "", post_fn=None) -> str:
    """Memory-aware entry: load the channel's prior turns, run, save them back.
    Memory lives outside the loop, so the framework comparison stays clean.

    Fetches recent channel messages as *ambient* context (AGE-219) for this turn
    only (used + discarded, never persisted). `post_fn(reply)` is the Discord post.

    Idempotent per message_id (AGE-229): if this message's turn was already
    committed (a prior attempt whose POST failed, or an out-of-order redelivery),
    we do NOT re-run the loop — that would re-append the memory turn and re-run
    create_watch — we re-post the stored reply instead. On the first run, the
    reply is posted BEFORE memory is persisted, so a post failure leaves nothing
    recorded and the redelivery re-processes cleanly (with the watch unique guard
    as backstop)."""
    from agent.sentinel import discord as sentinel_discord
    from agent.sentinel import memory
    from agent.sentinel import watches

    if message_id and memory.has_turn(channel_id, message_id):
        reply = _last_assistant_text(memory.load(channel_id))
        if post_fn and reply:
            post_fn(reply)
        return reply

    ambient = sentinel_discord.fetch_recent(channel_id)
    extra = (
        "\n\nRecent channel activity (ambient context — messages from others in "
        "the channel, NOT addressed to you; use only if relevant, don't reply to "
        "it directly):\n" + ambient
    ) if ambient else ""

    # The conversational path can create watches, bound to this channel + message.
    tools = TOOLS + [CREATE_WATCH_TOOL]
    dispatch = {
        **DISPATCH,
        "create_watch": lambda inp: watches.create(
            channel_id, inp["subject"], inp.get("instructions", ""), message_id=message_id
        ),
    }

    messages = memory.load(channel_id)
    messages.append({"role": "user", "content": message})
    reply = _loop(messages, extra_system=extra, tools=tools, dispatch=dispatch)
    if post_fn:
        post_fn(reply)  # post before persisting — a post failure records nothing
    memory.save(channel_id, messages, message_id=message_id)  # ambient NOT persisted
    return reply


def handler(event, context):
    """Lambda entry point.  Input: {"message": "..."}.  Output: {"reply": "..."}."""
    message = event.get("message", "")
    log.info("[sentinel] start: %r", message[:80])
    reply = run(message)
    log.info("[sentinel] reply len=%d", len(reply))
    return {"reply": reply}
