# ADR-008: Persistent Gateway Relay — Hosting

**Date:** 2026-12-23 (updated 2026-12-26)
**Status:** Proposed — Cloudflare Durable Object preferred (Eric, 2026-12-26); decision pending a **three-socket** free-tier/cost verification spike
**Amends:** ADR-006 (Compute Platform — Persistent Gateway Bot), "Hosting" section
**Informed by:** ADR-009 (watchlist agent topology) — the three-bot decision changes this spike from one socket to three

> **Update (2026-12-26):** Two AGE-195 decisions change this ADR. (1) **Three distinct bot identities** (@Sentinel, @Brief, @Analyst) are now in scope — three 24/7 Gateway sockets, not one. (2) Eric has chosen **Cloudflare Durable Objects** and rejected Oracle (idle-reclaim is disqualifying for a relay that must never go deaf).
>
> **Spike result (2026-12-26, `docs/spikes/AGE-195-cloudflare-do-gateway-spike.md`):** the docs-research verdict is **GO on free tier via a single consolidated DO.** Outbound WebSockets cannot hibernate on a DO, so a socket-holding DO is pinned in memory 24/7 and bills a flat ~10,800 GB-s/day regardless of how many sockets it holds (free allowance = 13,000 GB-s/day). Therefore:
> - **One DO holding all three sockets → ~10,800 GB-s/day → fits free (~17% headroom).** Recommended.
> - Three *separate* DOs (one per bot) → ~32,400 GB-s/day → 2.5× over free → ~$12–13/mo on Workers Paid.
>
> So three bot *identities* (three bot tokens = three WebSocket connections) live in **one** DO process and stay free. The trade is shared fate (one DO down → all three bots deaf), mitigated by a liveness pinger; blast-radius isolation (separate DOs) is the ~$12–13/mo option. **Remaining:** a live ≥24h test to confirm real billing/eviction and IPv4 egress — BLOCKED ON ERIC (Cloudflare account + a Discord test bot token; wizard checklist in the spike doc).

---

## Context

ADR-006 decided the persistent-agent **architecture**: a thin always-on relay holds the Discord Gateway WebSocket and dispatches to Lambda for the tool loop. ADR-006 also named a host — **Oracle Cloud Always Free** — justified mainly by "the Oracle account is already required for Kafka (ADR-005)."

A later analysis reopened the host choice on two grounds:

1. **Preference for serverless** — avoid operating a long-running VM (patching, uptime, Oracle's Always-Free idle-reclaim risk) if a serverless option can hold the socket.
2. **A networking constraint surfaced:** as of September 2026, **Discord's Gateway has no IPv6** — the host must be able to egress over **IPv4**. This eliminated GCP's free path (IPv6-only; IPv4 costs ~$44/yr or needs a proxy hack) and makes raw cost comparisons misleading.

Note the dependency: ADR-006's "we already have Oracle" rationale leans on **ADR-005 (Kafka), which is still Draft**. If Kafka does not happen, that rationale weakens.

The relay's job is unchanged from ADR-006 regardless of host: hold the Gateway socket, receive `MESSAGE_CREATE`, and invoke Lambda. Only *where* it runs is in question.

---

## Options

### Option 1 — Oracle Cloud Always Free (ARM Ampere A1) — ADR-006's choice
- Always-Free VM: 2 OCPUs, 12 GB RAM, free forever; egresses IPv4 (satisfies the Discord constraint).
- **For:** zero open questions; already in the plan via ADR-005; generous resources; full control.
- **Against:** a server to run and patch; Always-Free idle-reclaim risk; justification depends on Kafka/ADR-005 still happening; it is a VM when the workload is one WebSocket + event dispatch.

### Option 2 — Cloudflare Durable Object (free Workers plan)
- A Durable Object holds the Gateway socket 24/7 and forwards events to the existing Lambda engine (Python, unchanged). Cloudflare egresses IPv4.
- Free Workers plan allowance: 100k requests/day, 13k GB-s/day.
- **For:** no VM to operate; serverless; satisfies the IPv4 constraint.
- **Against:** one **unverified** assumption (below); introduces a new provider/runtime (Workers/JS for the relay shim).

### Rejected hosts
- **GCP free path** — IPv6-only; needs IPv4 rent (~$44/yr) or a proxy hack.
- **AWS EC2** — ~$88–143/yr; not free.
- **Oracle** was earlier noted as "excluded by preference" in favor of serverless — but it is retained here as Option 1 because it is the already-accepted, zero-open-question fallback.

---

## Blocking open question

**Do THREE concurrent 24/7 Discord Gateway WebSockets (one per bot identity) fit within the Cloudflare Durable Object free-tier quota (100k req/day, 13k GB-s/day), egressing IPv4, under sustained real load — and if not, what is the paid cost?**

This is the one figure that could sink the "$0, no server" claim for Option 2. DO bills on active duration (GB-seconds), so three always-active sockets is ~3× a single socket's consumption — the original one-socket estimate does not transfer. It must be answered with a real load test — not estimated — before Option 2 is confirmed. If 3× exceeds free tier, the decision becomes "accept a small paid DO cost" vs "reconsider topology (one bot, persona selector)" vs "Oracle fallback."

---

## Decision

**Pending.** Per the 2026-12-23 direction: **do not commit the host blind.** First run a verification spike (see below) to answer the blocking question. Then:

- If the DO free-tier quota comfortably holds one sustained Gateway socket → **choose Cloudflare Durable Object (Option 2)** — serverless, no VM to operate.
- If it does not hold (or is marginal / risks overage) → **fall back to Oracle Always Free (Option 1)**, the already-accepted, proven-free path.

The agentic-framework decision (ADR-007) is independent of this host choice and can proceed in parallel.

---

## Verification spike

Produce, before this ADR is marked Accepted:

1. A minimal Durable Object holding a Discord Gateway WebSocket connection to a live channel, for a sustained window (≥24h), confirming a DO can hold a persistent *outbound* WebSocket at all and egress IPv4 to Discord.
2. Measured DO request count and GB-seconds consumed over that window, extrapolated to daily and **multiplied by 3** for the three-bot topology, compared against the free-tier caps with margin.
3. A stated go/no-go on Option 2 with the measured numbers, and — if 3× exceeds free tier — the projected paid monthly cost.

---

## Consequences

- Until this spike completes, the persistent-bot work (ADR-006) has an undecided host and should not provision production hosting.
- Whichever host wins, the ADR-006 relay responsibilities and the Lambda dispatch are unchanged — this decision does not affect the agent's behavior, only where the socket is held.
- If Oracle is chosen, revisit whether ADR-005 (Kafka) is still live, since the shared-account rationale depends on it.
