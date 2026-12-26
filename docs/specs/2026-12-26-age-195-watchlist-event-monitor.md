# Watchlist Event Monitor — Proactive Interrupt Agents (Design Spec)

_Status: design — pending ADR-008 host spike and Linear breakdown approval_
_Last updated: 2026-12-26_
_Linear: [AGE-195](https://linear.app/eric-projects/issue/AGE-195/watchlist-event-monitor-proactive-interrupt-agent)_
_Related ADRs: [ADR-006](../adr/ADR-006-compute-platform-persistent-server.md) (architecture), [ADR-007](../adr/ADR-007-agentic-framework.md) (framework), [ADR-008](../adr/ADR-008-persistent-gateway-relay-host.md) (host), [ADR-009](../adr/ADR-009-watchlist-agent-topology-and-memory.md) (topology + memory)_

---

## Background

Matt needs agents that proactively monitor specific business events and alert him when something material happens — without being asked. The target experience is a modern long-running agent (Muse, Dot, Instinct, ChatGPT), **not** the project's original Discord slash-command bot. He creates a watch for an event, an agent surfaces material developments over a ~60-day window, and he can then ask follow-ups that the agent answers using the articles it found.

This spec captures the product + architecture decisions reached with Eric on 2026-12-26 and the team grounding from Dev, SRE, and Review.

---

## What we're building

**Three distinct, selectable monitoring agents**, each a separate Discord bot identity with its own personality, sharing one backbone:

| Agent | Personality | Alerting behavior |
|---|---|---|
| **@Sentinel** | Eager analyst | Posts each material hit the moment it clears the bar |
| **@Brief** | Curated digest | Holds hits, posts one batched digest per day; silence is stated |
| **@Analyst** | Ask-first colleague | One-line heads-up on a find, then asks before the deep dig |

All three share: a watch store, a scheduled scanner, a per-watch relevance bar, unprompted Discord posting, and a conversational follow-up surface with per-watch article recall. They differ only in a thin **notification-policy layer** (when/how to post) — not in architecture.

---

## User Story

As an industry analyst (Matt), I want to tell a chosen agent to watch a specific business event, so that it proactively alerts me to material developments over the next ~60 days and can answer my follow-up questions using the news it found — without me having to go looking.

---

## The three experiences (mocks)

Reference mocks approved as the target UX. Full transcripts live in the AGE-195 Linear thread; the behavioral contract each must satisfy:

1. **@Sentinel (eager-interrupt):** per-hit alerts; each alert states *why it cleared the bar* + confidence; `snooze`/`raise the bar` controls; per-outlet correction; a quiet liveness ping when a watch goes silent.
2. **@Brief (curated-digest):** one daily brief across all of Matt's watches; watches that didn't move are listed as silent (liveness built in); per-watch `urgent` flag escalates to same-day.
3. **@Analyst (ask-first-escalate):** one-line heads-up, then asks before spending tokens on a full read; most conservative with attention; natural correction loop ("ignore press-release reprints").

**Five failure modes every agent must visibly handle** (from Review): over-alerting, unexplained alerts, shared-channel etiquette (snooze/tune), a correction loop, and a silent-death liveness signal (no news over 60 days ≠ broken).

---

## Architecture

Phase split: the **conversational surface** needs a persistent Gateway runtime (the reason it feels like an agent, not a command bot); the **scheduled alert path** stays serverless, as today.

```mermaid
flowchart TD
    U[Matt @mentions an agent in the channel] -->|Gateway WebSocket MESSAGE_CREATE| R

    subgraph persistent[Persistent runtime — Cloudflare Durable Objects, 3 sockets 24/7]
        R1[Relay: @Sentinel socket]
        R2[Relay: @Brief socket]
        R3[Relay: @Analyst socket]
    end
    R1 & R2 & R3 --> R[thin relay: mention-only trigger, no heavy work on event loop]

    R -->|invoke| L1[Lambda: agent tool loop — persona-aware]
    L1 -->|fetch last N messages| DREST[(Discord REST)]
    L1 <-->|watch + recalled articles + conversation turns| N[(Neon)]
    L1 -->|Claude tool loop| A[Anthropic API]
    L1 -->|progressive reply| DREST

    subgraph serverless[Serverless — unchanged from today]
        EB[EventBridge cron: 1-4x/day per watch] --> L2[Lambda: scanner — per-watch relevance + idempotent alert]
    end
    L2 <-->|watches, scans, alerts| N
    L2 -->|unprompted POST| DREST
```

### Components

- **Persistent relay (Cloudflare Durable Objects):** per ADR-006 Option C, intentionally thin — holds the Gateway socket, mention-only trigger (no relevance filter, since active interjection is out of scope), hands the tool loop to Lambda so the 60–120s loop never blocks the event loop and drops the connection. **Three sockets**, one per bot identity.
- **Lambda — tool loop:** persona-aware; on invocation fetches last N channel messages (REST) for situational context, loads the watch's recalled articles + prior conversation from Neon, runs the Claude loop, streams the reply back, saves the turn.
- **Lambda + EventBridge — scanner:** per-watch scheduled scan (1–4×/day, anchored per watch), relevance bar, idempotent alert. The existing monitor model — never needed the Gateway.
- **Neon:** new `watches`, `watch_articles`, plus `scans` + `alerts` observability tables; existing `conversations` reused.

---

## Memory model

Two distinct kinds of memory, deliberately separated (this resolves the "fetch-at-wake vs long-running context" tension):

| Memory | Contents | Persisted? | Why |
|---|---|---|---|
| **Agent's own memory** | the watch, articles it found over 60 days, Matt↔agent conversation | **Yes** (`watches`, `watch_articles`, `conversations`) | This *is* the long-running context; it's the agent's own work + its direct dialogue with the invoking user — no third-party compliance exposure |
| **Ambient channel chatter** | recent messages from other people in the channel | **No** — fetch-at-wake, use for the turn, discard | Keeps passive context working without becoming a data custodian over non-participants' messages |

**Data-handling default (SRE recommendation, adopted):** do not persist raw ambient channel content. If durable full-channel history is later wanted, it requires a retention policy, deletion-on-request, and explicit customer consent — out of scope here.

---

## Data model (new)

```
watches
  id, agent_type (sentinel|brief|analyst), channel_id, created_by,
  subject, instructions (natural-language watch definition),
  relevance_bar, status (active|expired|snoozed), created_at, expires_at (created_at + 60d)

watch_articles          -- the per-watch recall primitive
  id, watch_id, article_id (FK articles), event_key, found_at, posted (bool)

scans                   -- observability
  id, watch_id, agent_type, scheduled_slot, started_at, completed_at,
  status, hits, alerts_posted, error

alerts                  -- idempotency + observability
  id, watch_id, event_key, posted_at    -- UNIQUE(watch_id, event_key)
```

---

## Acceptance Criteria

1. A user can create a watch by @mentioning an agent in natural language ("@Sentinel watch the UC / UHC renewal"); the agent confirms scope and sets a 60-day expiry.
2. The scanner runs each active watch 1–4×/day, applies the relevance bar, and records exactly one `scans` row per scheduled slot.
3. A material hit produces exactly one alert per `(watch_id, event_key)` — a retry/double-fire does not double-post (enforced by the `alerts` unique key).
4. Each alert states *why it cleared the bar* and a confidence signal.
5. Each agent's posting cadence matches its personality (Sentinel per-hit, Brief daily digest, Analyst heads-up-then-ask).
6. After an alert, a user can @mention the agent with a follow-up; the agent answers using the articles recorded in `watch_articles` for that watch and the prior conversation turns.
7. A watch with no material news still shows a liveness signal (per agent's style) and auto-expires at 60 days.
8. A user can correct an agent ("ignore that outlet" / "not relevant") and the watch adjusts.

---

## Decisions

| Question | Decision | Source |
|---|---|---|
| Phase-2 ambient scope | **Passive context only** — read recent history when tagged; never interject unprompted | Eric, 2026-12-26 |
| Why a persistent runtime | **Agent experience** — natural @mention replies are delivered only over the Gateway socket (no HTTP push); slash/button would be a command bot | Eric; confirmed by Dev + SRE |
| Bot topology | **Three distinct bot identities** (3 sockets/tokens/intent apps) | Eric, 2026-12-26 |
| Host | **Cloudflare Durable Objects** (Oracle rejected — idle-reclaim) | Eric, 2026-12-26 |
| Agent memory | Persist watch/articles/conversation; fetch-at-wake + discard ambient chatter | Eric + SRE |
| Relay trigger | Mention-only (no relevance filter — interjection descoped) | ADR-006 OQ#1 resolved |

---

## Open / Blocking

- **ADR-008 host spike (docs-research DONE):** three sockets consolidated in **one** Cloudflare Durable Object fits the free tier (~17% headroom) — outbound WS can't hibernate, so a DO bills a flat ~10,800 GB-s/day regardless of socket count. Recommended host design. **Remaining blocker:** a live ≥24h confirmation test (real billing/eviction + IPv4 egress), which needs Eric to provide a Cloudflare account + a Discord test bot token — wizard checklist in `docs/spikes/AGE-195-cloudflare-do-gateway-spike.md`.
- **Message Content Intent:** required to read channel history (REST is intent-gated too). Free toggle under 100 servers; a Discord verification gate beyond — a product risk once distributed to many customer servers.
- **Cost watch:** 3 agents × N watches × up to 4 scans/day × LLM relevance calls — track per-day invocations + token spend as watch count grows.

---

## Out of Scope

- Active interjection (agent speaking unprompted from overheard chatter) — explicitly deferred.
- Durable storage of raw third-party channel history.
- Buttons / interactive components for watch management (natural language is the surface).
- Multi-server distribution and the 100-server intent verification (future product phase).
