# ADR-009: Watchlist Agent — Topology, Interaction Scope, and Memory

**Date:** 2026-12-26
**Status:** Accepted (product + architecture direction) — host feasibility pending ADR-008 spike
**Builds on:** ADR-006 (persistent Gateway architecture), ADR-007 (agentic framework), ADR-008 (relay host)
**Feature:** [AGE-195](https://linear.app/eric-projects/issue/AGE-195/watchlist-event-monitor-proactive-interrupt-agent) — see `docs/specs/2026-12-26-age-195-watchlist-event-monitor.md`

---

## Context

AGE-195 asks for proactive monitoring agents that alert a user (Matt) to material developments on a watched business event over ~60 days, then answer follow-ups using the news they found. The ticket flags a persistent, modern-agent experience as a KEY requirement. ADR-006 already decided the persistent-relay + Lambda-dispatch architecture; this ADR records the three product/architecture decisions specific to AGE-195 that ADR-006 left open or did not address.

---

## Decisions

### 1. Three distinct bot identities, not one bot with a persona selector

We ship **three separate Discord bots** — @Sentinel (eager per-hit alerts), @Brief (daily digest), @Analyst (ask-first) — each its own identity, token, and Message Content Intent app.

- **For:** strongest "team of distinct colleagues" feel; cleanest `@mention` UX (the user names the agent they want); each personality is a real, selectable product.
- **Against:** **three** concurrent 24/7 Gateway sockets instead of one, and 3× the Message Content Intent apps/tokens.
- **Cost is NOT 3× (spike result, ADR-008):** because outbound WebSockets can't hibernate, a socket-holding Durable Object bills a flat ~10,800 GB-s/day regardless of socket count. Hosting all three sockets in **one** DO stays within the free tier (~17% headroom); only three *separate* DOs would cost ~$12–13/mo. So three bot identities do not force a cost penalty — they share one DO process. The trade is shared fate (one DO down → all three deaf), mitigated by a liveness pinger.
- **Backbone is shared:** all three run one scanner, one watch store, one tool-loop codebase, and one DO process; they differ only in a thin notification-policy layer and their Discord identity (per-connection). Three identities ≠ three systems.

### 2. Interaction scope: passive context only

Agents read recent channel history **when tagged**, to answer in context. They do **not** listen continuously or interject unprompted from overheard chatter (active interjection is deferred).

- This resolves ADR-006 Open Question #1: the relay trigger is **mention-only**; no relevance filter on the socket.
- It does **not** remove the need for the persistent runtime — see Decision 3's rationale.

### 3. The persistent runtime is justified by interaction mechanism, not by listening

Even with active interjection descoped, the persistent Gateway runtime is **required**, because the chosen interaction is a **natural `@mention` in conversation** — and Discord delivers a plain message's mention *only* as a Gateway `MESSAGE_CREATE` event. There is no HTTP push for it (that exists only for slash commands / buttons / components). So:

- Natural `@mention` surface → persistent Gateway socket required (this is the agent experience).
- Slash-command / button surface → Lambda-only, no persistent runtime (this is the command-bot experience we are explicitly moving away from).

Eric chose the agent experience; therefore the persistent runtime (ADR-006 / ADR-008) is on the critical path, not deferrable.

### 4. Memory: persist the agent's own memory; discard ambient chatter

Two kinds of memory, handled differently:

| Memory | Persisted? | Rationale |
|---|---|---|
| Agent's own: the watch, articles it found over 60 days, Matt↔agent conversation | **Yes** (`watches`, `watch_articles`, `conversations`) | This *is* the long-running context; it is the agent's own work product plus its direct dialogue with the invoking user — no third-party exposure |
| Ambient channel chatter (other people's messages) | **No** — fetch-at-wake, use for the turn, discard | Avoids becoming a data custodian over the messages of people who never invoked the agent |

This resolves the apparent "fetch-at-wake means no long-running context" tension: long-running context lives in the agent's own persisted memory; fetch-at-wake governs only the ambient third-party chatter.

**Data-handling default:** do not persist raw ambient channel content. Durable full-channel history would require a retention policy, deletion-on-request, and explicit customer consent — out of scope for AGE-195.

---

## Consequences

- **ADR-008 spike (done, docs-research):** three sockets in **one** consolidated Durable Object fits the free tier; this is the recommended host design. A live ≥24h test to confirm real billing/eviction + IPv4 egress is blocked on Eric providing a Cloudflare account + Discord test bot token. The three-separate-DOs option (~$12–13/mo) remains available if blast-radius isolation is later wanted.
- **Message Content Intent** must be enabled per bot (three apps). Free under 100 servers; a Discord verification gate beyond — a product risk once distributed to customer servers.
- The three-bot topology is the one decision here that is reversible at material cost later (collapsing to one bot is a larger change than starting with one), so the ADR-008 cost number should be reviewed before provisioning.
- Observability (per SRE): CloudWatch metrics are AccessDenied in this account, so a Neon `scans` + `alerts` table is the monitoring substrate — the scanner must write these rows or the agents are unobservable.
