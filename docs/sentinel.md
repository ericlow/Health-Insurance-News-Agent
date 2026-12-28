# Sentinel — architecture, capabilities & test contract

Living reference for Sentinel (AGE-195): what it does, how it's wired, and the
exact input → observable-output contract for each capability. The capability
table doubles as QE's test matrix. **Failure behavior is stated as a specific
observable, not "degrades gracefully" — and known gaps are named, not hidden.**

_Last updated: 2026-12-28. Versioned with the code; update it in the same PR as
a behavior change._

---

## 1. Architecture

```mermaid
flowchart LR
    U[User @mentions Sentinel] -->|Gateway WS MESSAGE_CREATE| R[Relay: Cloudflare Durable Object]
    R -->|SigV4 async invoke| L[Lambda analyst-handler, mode=sentinel]
    R -->|posts ack + reply as Sentinel| D[(Discord REST)]
    L -->|Claude tool loop| O[OpenRouter anthropic/claude-opus-4.8]
    L <-->|memory, watches| N[(Neon Postgres)]
    L -->|search_web / fetch_url| J[(Jina)]
    L -->|posts reply as Sentinel| D
```

- **Relay** (`poc/gateway-relay/`): one Durable Object holds a Discord Gateway
  socket as the @Sentinel bot. On a mention it posts a `🔎` ack and fires a
  **SigV4-signed async (Event) invoke** of the Lambda. Self-heals via
  auto-reconnect (AGE-182).
- **Lambda** `analyst-handler`, `mode=sentinel` dispatch (`agent/analyst/interactions.py`):
  runs the home-grown agent loop (`agent/sentinel/agent.py`) on OpenRouter and
  posts the reply **as Sentinel** (`DISCORD_SENTINEL_TOKEN`).
- **Neon**: `sentinel_conversations` (memory), `watches`, `sentinel_schema_migrations`.

## 2. The `mode=sentinel` contract (the invoke interface)

Every tool and the relay use the **same** entry — no logic is reimplemented:

```
invoke analyst-handler with:
  {"mode": "sentinel", "channel_id": "<id>", "message": "<user text>"}
returns:
  {"reply": "<agent answer>"}
```

Side effects: the reply is also **posted to `channel_id` as Sentinel** (a fake
channel_id 404s harmlessly — tools assert on the returned `reply`), and memory
for that channel is updated (§5). `channel_id` present → memory-aware
(`run_in_conversation`); absent → stateless `run`.

## 3. Capability contract table (QE test matrix)

| Capability | Trigger / input | Reply shape | DB side-effect (assert by identity) | Failure behavior (specific observable) |
|---|---|---|---|---|
| **Research** | a question | sourced answer, <150 words | none | LLM/tool fail → see §4 |
| **Memory recall** | fact in turn 1, ask in turn 2 (same channel) | turn 2 states the fact, no web | `sentinel_conversations[channel_id].messages` grows by the turn's user+assistant blocks | DB-down → no reply, no write (§4) |
| **Channel isolation** | ask in a *different* channel | does NOT know the other channel's fact | separate `sentinel_conversations` row per `channel_id` | — |
| **Ambient awareness** | others post in channel, then ask "what's being discussed" | summarizes others' recent msgs, flags "not addressed to me" | **none** — ambient is fetch-at-wake, NOT persisted | Discord read fails → ambient silently empty, turn still answers (best-effort) |
| **Identity** | any mention | reply authored by **Sentinel** (id `1586569688182300886`), not AgentAnalyst | none | missing `DISCORD_SENTINEL_TOKEN` → no reply posted, CloudWatch KeyError |
| **Create watch** | "watch the X renewal" | confirms scope + 60-day expiry | `watches` row: `status=active`, `expires_at = created_at + 60d`, `channel_id`, `subject` | DB-down → no reply, no row (§4) |

## 4. Per-capability failure semantics (current behavior — honest)

Verified against the code, not aspirational:

- **LLM call fails** (OpenRouter raises): `_loop` raises **before** `memory.save`
  → the ack is already posted, **no answer follows**, CloudWatch shows the
  invocation error, and **memory is unchanged** (the user turn is not persisted —
  no partial/corrupt state). Observable: ack with no reply + CloudWatch error +
  no new `sentinel_conversations` turn.
- **DB unavailable** (Neon down): `memory.load` raises first → same shape as
  above (ack, no reply, CloudWatch error, no write). A `create_watch` during a DB
  outage → no reply, **no `watches` row**.
- **Relay redelivery / at-least-once** (same mention delivered twice): ⚠️ **KNOWN
  GAP — Sentinel is NOT idempotent today.** Each delivery is a full invoke, so a
  duplicate → **two replies, two user+assistant pairs in memory, and (for a watch
  request) two `watches` rows.** Planned fix: dedup on the Discord message id
  (store last-seen per channel / unique key). Tracked, not papered over. See §8.
- **Empty / malformed input** (`message: ""`): no crash — the model answers
  generically; an empty user turn is persisted. Benign.
- **No-history channel**: `memory.load` → `[]` → answers normally, creates the
  channel's first row.
- **Watch never matches**: ⚠️ **the scanner does not exist yet (AGE-221).** A
  created watch is **inert** — stored with `status=active` until `expires_at`, but
  **nothing scans or fires it**. Creation is half the feature; firing/liveness/
  auto-expire are unbuilt (AGE-221/222/224). Do not expect a watch to alert yet.

## 5. Data model

**`sentinel_conversations`** — per-channel memory.
| col | meaning |
|---|---|
| `channel_id` (PK) | the channel; **memory is channel-scoped** (§7) |
| `messages` (JSONB) | the Matt↔Sentinel turns (user + assistant, incl. tool blocks) |
| `updated_at` | last turn |

Bounding: on every `save`, trimmed to **≤ 40 messages**, cut at a clean
user-prompt boundary (never splits a tool_use/tool_result). Identity key =
`channel_id`.

**`watches`** — standing monitor requests.
| col | meaning |
|---|---|
| `id` (PK) | watch id |
| `agent_type` | `sentinel` (for now) |
| `channel_id`, `created_by` | where/who |
| `subject`, `instructions` | what to watch (natural language) |
| `status` | `active` \| `expired` \| `snoozed` |
| `created_at`, `expires_at` | `expires_at = created_at + 60 days` |

**`sentinel_schema_migrations`** — the migration ledger (`version` PK). Schema is
applied by `agent/sentinel/migrate.py`, **never at request time** (AGE-216).

## 6. Relay contract & liveness

- **Deaf** = the relay is not holding a live Gateway socket, so `@mentions` are
  silently dropped. Precisely (per QE): `reconnecting=false` **while**
  `msSinceLastEvent` climbs unbounded despite real traffic.
- **Detection**: `GET $WORKER_URL/status` →
  `{connected, reconnecting, stopped, hasSession, reconnectCount, lastEventAt, msSinceLastEvent}`.
  Healthy = `connected:true`, `lastAck:true`, `msSinceLastEvent` small/bounded.
- **Self-heal** (AGE-182): on socket close, auto-reconnect with capped backoff,
  RESUMEing the session when possible (close-code policy in `src/resumable.ts`).
- **Recovery assertion** (not "a flag flipped"): after `GET /disconnect`, confirm
  events **actually flow again** — `msSinceLastEvent` drops to small after a real
  inbound event, and `reconnectCount` incremented. A flag alone is the system
  reporting on itself.
- Ties to `docs/observability.md` ENTRY 6. Deploy caveat: an active socket pins
  the DO so `wrangler deploy` won't hot-reload it — relay changes need a bootstrap
  restart (and a relay CI-deploy, pending).

## 7. Channel isolation invariant

**Per-channel:** memory (`sentinel_conversations[channel_id]`), watches
(`watches.channel_id`), and ambient context (fetched from that channel).
**Not per-user:** two people @mentioning Sentinel in the *same* channel share one
memory thread and one watch set. **Global/none:** the agent has no cross-channel
memory. QE: assert a fact planted in channel A is invisible in channel B.

## 8. Idempotency / redelivery (AGE-226)

The relay is **at-least-once** (a reconnect replays events). Dedup is keyed on the
Discord **message id** with a **commit-on-success** rule (`agent/sentinel/dedup.py`,
`sentinel_processed_events`):

- A row is written **only after** a mention's side-effects (reply + memory + watch)
  have committed — via `mark_done`, which runs **last**.
- The dispatch no-ops a message id **only if `is_done`** (a prior attempt
  succeeded). So:
  1. **happy redelivery** (dup of a completed message) → no-op.
  2. **post-success redelivery** → no-op.
  3. **post-FAILURE redelivery** (first attempt raised on LLM/DB) → **re-processes**
     (no row was written) — *not* eaten as a duplicate. This is the anti-silent-drop
     guarantee: never trade a double for a dropped hit (the AGE-208 lesson).

Verify by identity: `0` extra `sentinel_conversations` turns, `0` extra `watches`,
`0` extra replies on a completed-message redelivery; **full** processing on a
failed-then-redelivered message.

**Residuals (honest):** (a) two *truly simultaneous* deliveries can both pass
`is_done` before either marks done → a double (narrow vs the sequential
reconnect-replay case this fixes); (b) if memory saved but the reply POST then
fails, a redelivery doubles the memory turn (no double reply). Both documented,
not hidden.

**Sequencing decision (Dev, 2026-12-28, per QE):** AGE-182 auto-reconnect
*increases* redelivery — a reconnect replays the Gateway's at-least-once backlog —
so it makes this gap **worse exactly as it lands**. Therefore **dedup ships before
auto-reconnect goes live in prod.** AGE-182 is code-merged (PR #102) but **not yet
deployed** (needs the relay CI-deploy + a bootstrap restart), so there is a clean
window: land the message-id dedup first, then bring reconnect live on top of it.
This is a decision, not an accident — a conscious choice of "dedup before
reconnect-live," flagged to the PM for ship-order.
