# Sentinel Gateway Relay — POC (no framework)

**Purpose:** prove the single riskiest unknown in AGE-195 — can a Cloudflare
Durable Object hold a persistent *outbound* Discord Gateway WebSocket, 24/7,
egressing IPv4, inside the free tier — and round-trip a natural `@mention` to a
reply. No Lambda, no Claude, no watches. Just: socket connects, stays up,
replies.

Spec: `docs/specs/2026-12-26-age-195-watchlist-event-monitor.md`
ADR: `docs/adr/ADR-008-persistent-gateway-relay-host.md`

## What this is
- A Cloudflare Worker + one SQLite-backed Durable Object (`GatewayRelay`).
- The DO opens a Gateway socket as **@Sentinel**, heartbeats, and on an
  `@Sentinel` mention in the `test` channel posts a reply via Discord REST.
- SQLite-backed DO class is required for the free tier (ADR-008).

## Plan this POC sits inside
1. **No framework (this):** DO + Gateway + echo reply.
2. **After it passes:** two review branches re-doing the tool loop —
   Claude Agent SDK, and LangGraph (ADR-007 comparison).
3. QE: light smoke, basic-level confirmation only; halt only on show-stoppers.

## Deploy + test
```bash
cd poc/gateway-relay

# 1. Set the bot token as a Worker secret (ERIC runs this — reads .env.local, never prints it):
grep -E "^DISCORD_SENTINEL_TOKEN=" ../../.env.local | cut -d= -f2- | tr -d "'\"" \
  | npx wrangler secret put DISCORD_SENTINEL_TOKEN

# 2. Deploy:
npx wrangler deploy

# 3. Start the socket (hit the deployed URL once):
curl "$WORKER_URL/start"

# 4. In the Discord #test channel, type:  @Sentinel hello
#    Expect a reply from Sentinel.

# Watch logs live:
npx wrangler tail
```

## What a pass looks like
- `wrangler tail` shows: socket accepted → identified → `READY as Sentinel` →
  `mention from …` → `reply status 200`.
- A visible reply appears in `#test`.
- The socket stays connected (heartbeat ACKs, no reconnect storm) over a soak.

## Known POC risks (watch for)
- **Heartbeat via `setInterval`** — if DO timers don't fire reliably, Discord
  will disconnect after a missed heartbeat. First thing to confirm in `tail`.
- **DO eviction** — the open outbound socket should pin the DO in memory; if it
  gets evicted, the socket drops. The soak tests exactly this.
- **IPv4 egress** — Discord Gateway has no IPv6; confirm the DO reaches it.
