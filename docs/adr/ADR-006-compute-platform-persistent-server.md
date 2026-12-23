# ADR-006: Compute Platform — Persistent Gateway Bot

**Date:** 2026-12-10
**Status:** Accepted (architecture) — hosting reopened, see ADR-008
**Supersedes:** ADR-002 (Compute Platform — AWS Lambda)

> **Note (2026-12-23):** The persistent-relay + Lambda-dispatch *architecture* in this ADR stands. The *hosting* choice below (Oracle Cloud) has since been reopened — a later analysis surfaced a serverless alternative (Cloudflare Durable Object) and a Discord-IPv6 networking constraint. The live, still-open host decision is tracked in **ADR-008**; the "Hosting" section here is superseded by it.

---

## Context

The motivation for this change is **user experience**, not architectural cleanup.

The current system is command-based: the analyst fires a slash command and waits 30–60 seconds for a single response with no feedback. Two problems drove this decision:

1. **No streaming.** Lambda's request/response model cannot push partial output mid-execution. The analyst sees nothing until the full response is assembled.
2. **Cold-start errors.** Lambda A cold-starts at ~2.7s against Discord's 3s deadline, causing visible errors before the agent does anything.

But the deeper problem is the interaction model itself. A slash command bot is a one-shot tool. The desired experience is a **persistent agent**: always present in the channel, aware of the ongoing conversation, capable of responding when referenced and acting proactively on a schedule. That experience requires a persistent process — Lambda cannot do it.

---

## Decision

Replace the Lambda-based interaction model with a **persistent Gateway bot**.

The persistent server maintains a Discord Gateway WebSocket connection, listens to all channel messages, and fires Lambda when the agent should respond. Lambda runs the tool loop and streams progressive edits back to Discord directly.

The news monitor (scraper cron) stays on Lambda — it is a one-shot scheduled job and needs no persistent connection.

_(Where the persistent server runs — Oracle VM vs Cloudflare Durable Object — is reopened in ADR-008.)_

---

## Architecture

```mermaid
flowchart TD
    GW[Discord Gateway\nWebSocket] -->|MESSAGE_CREATE| PS[Persistent server\nrelay]
    PS -->|mention / relevance trigger| LB[Lambda — tool loop]
    PS -->|store message| N[(Neon)]
    LB -->|fetch last N messages| DC[Discord REST API]
    LB -->|load / save conversation| N
    LB -->|progressive PATCH| DC

    EB[EventBridge cron] -->|scheduled tasks| LC[Lambda — cron agent]
    LC -->|fetch last N messages| DC
    LC -->|proactive POST| DC
    LC -->|load / save| N
```

### Persistent server responsibilities

The persistent server is intentionally thin:

1. Maintain Discord Gateway WebSocket connection
2. Receive all `MESSAGE_CREATE` events in the watched channel
3. Decide when to invoke Lambda (on mention, or relevance filter)
4. Optionally: write channel messages to Neon for future richer querying

It does not run the tool loop. It does not stream responses. Its only stateful concern is the Gateway connection.

### Lambda — tool loop

Invoked by the persistent server when the agent should respond:

1. Fetch last N messages from Discord REST API for conversation context (MVP; Neon-backed history is the upgrade path)
2. Run the Claude tool loop (search_web + fetch_url)
3. Stream progressive Discord edits (~1s interval) as tokens arrive
4. Save conversation turn to Neon

### Lambda — cron agent

Invoked by EventBridge on a schedule:

1. Fetch last N channel messages for context
2. Do work (news scan, analysis, follow-up research)
3. POST to Discord proactively if findings warrant it
4. Save to Neon

### Context retrieval (MVP)

On each Lambda invocation, fetch the last N messages from Discord's REST API (`GET /channels/{id}/messages`). No persistent message store required initially. Neon schema will be designed to support full message recording as an upgrade when richer querying is needed (e.g. "what did we discuss about Sutter last week").

### Trigger logic

| Event | Action |
|---|---|
| Agent @mentioned | Always invoke Lambda — tool loop |
| Relevant message (keyword / cheap filter) | Invoke Lambda — tool loop |
| EventBridge cron | Invoke Lambda — cron agent |

---

## Why Lambda for the tool loop

The persistent server must stay connected to Discord's Gateway. Running the heavy tool loop (60–120s, Anthropic API calls, web fetches) in the same process risks blocking the event loop and dropping the Gateway connection. Dispatching to Lambda keeps the persistent server's event loop free and lets the tool loop scale independently.

---

## Options Considered

### Option A: Persistent server runs everything
One process: Gateway connection + tool loop + cron jobs.

Simpler deployment, but the tool loop blocks the Gateway event loop unless carefully threaded. Any crash in the tool loop risks dropping the Gateway connection and going deaf to new messages.

**Not chosen** — separating concerns is worth the extra Lambda invocation.

### Option B: Persistent server as relay (prior design)
Lightweight webhook relay fires Lambda B for each slash command. Lambda B runs the tool loop.

This was the previous version of this ADR. It fixes cold starts and enables streaming but adds no new capabilities — the agent is still command-based only, with no always-listening or proactive behavior.

**Not chosen** — Gateway bot delivers a superset: same streaming/cold-start fixes plus the new interaction model.

### Option C: Persistent server + Gateway + Lambda dispatch ✓
Persistent server handles Gateway only. Lambda handles all agent work. Progressive streaming via Discord REST from Lambda.

**Chosen.**

---

## Hosting

> **Superseded by ADR-008.** The original choice is recorded below for history; the live host decision is in ADR-008.

Oracle Cloud Always Free (ARM Ampere A1): 2 OCPUs, 12GB RAM, free forever. Oracle account is already required for Kafka (ADR-005); no new provider introduced. Persistent server is lightweight — Gateway connection + event dispatch only.

Local dev: docker-compose. Oracle VM: same Dockerfile.

---

## Consequences

- Slash commands and existing Lambda A/B flow remain untouched — no breaking changes for the analyst
- Gateway bot is additive: new capabilities (always-listening, mentions, proactive cron) run alongside the existing command model
- Lambda B (tool loop) is refactored to be invoked by both paths — slash command and Gateway bot share the same underlying agent code
- News monitor stays on Lambda (unchanged)
- Progressive streaming added to Lambda B — slash command users get this improvement automatically
- Context: Discord REST API fetch on each invocation (MVP); Neon message store designed for future upgrade
- Migration: slash commands deprecated only after analyst has moved to the Gateway bot experience; no forced cutover

---

## Open Questions

1. **Trigger filter:** mention-only to start, or add a lightweight relevance filter from day one?
2. **N messages for context:** how many messages to fetch on wake — 20? 50? Tune during implementation.
3. **Neon message schema:** design now even if not writing to it yet, so the upgrade path is clear.
4. **Host:** Oracle VM vs Cloudflare Durable Object — reopened, decided in ADR-008.
