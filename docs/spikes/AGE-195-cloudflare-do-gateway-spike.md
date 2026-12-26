# Spike: Can Cloudflare Durable Objects hold 3 always-on Discord Gateway sockets? (AGE-195 Phase 2)

**Author:** SRE (he-dq-main2-sre) · **Date:** 2026-12-26 · **Status:** docs-research done; live test BLOCKED ON ERIC

## Bottom line

**NO-GO on the "free, no server" premise if we run three separate Durable Objects (one per bot).** Three always-on Gateway sockets cost ~2.5× the free daily duration allowance, so the free plan can't hold them and the paid plan runs ~$12–13/month.

**But there's a design change that likely restores "free": hold all three sockets in ONE Durable Object.** Duration is billed at a flat 128 MB per active DO regardless of how many sockets it holds, so one DO with three Gateway connections costs the same as one socket — which fits inside the free daily allowance with ~17% headroom. The trade is shared fate (if that one DO dies, all three bots go deaf at once).

Either way, the capability and the exact billing/eviction numbers need a real ≥24h deployed test, which needs a Cloudflare account and a Discord bot token from Eric (checklist at the bottom).

---

## 1. Spike plan — the questions and the pass/fail bar

| # | Question | How answered | Status |
|---|---|---|---|
| Q1 | Can a DO hold a **persistent outbound (client) WebSocket** at all? | docs | ✅ Yes |
| Q2 | Can that outbound socket **hibernate** (evict from memory while staying connected)? | docs | ❌ No — pinned in memory 24/7 |
| Q3 | What does one pinned socket **cost in duration** vs the free allowance? | docs + math | ✅ ~10,800 GB-s/day; free = 13,000/day → 1 fits, 3 don't |
| Q4 | Does Cloudflare egress reach **IPv4-only** Discord Gateway? | docs | ⚠️ Likely yes for plain `fetch`; confirm live |
| Q5 | Can one DO hold **3 concurrent** sockets, and does that change the cost? | docs + math | ✅ 1 DO × 3 sockets = same 128 MB flat → fits free |
| Q6 | **Heartbeat/resume** handling — does the mandatory Gateway heartbeat force the DO awake? | docs | ✅ Yes, ~every 41s; reinforces "can't hibernate" |
| Q7 | **Cost past free tier** for the 3-separate-DO design | math | ✅ ~$12–13/mo on Workers Paid |

**Pass/fail bar** (from ADR-008): *"Does a single 24/7 Discord Gateway WebSocket fit within the DO free-tier quota under sustained real load?"*
- **PASS** = measured GB-s/day for the chosen design sits under 13,000/day with margin, over a ≥24h run, with the socket staying connected (auto-resuming across any eviction).
- **FAIL** = it exceeds the free cap, or the socket cannot stay reliably connected.

---

## 2. What the docs settle (no account needed)

**Q1 — Outbound WebSocket capability: YES.** A DO can open an outbound client socket with `new WebSocket(url)`. Confirmed by Cloudflare's own docs and the workerd issue that discusses exactly this pattern.

**Q2 — Outbound hibernation: NO (the load-bearing finding).** Hibernation only works for *incoming* server sockets accepted via `ctx.acceptWebSocket()`. For an *outbound* socket (our Discord Gateway case) there is no hibernation. Cloudflare's own docs: a DO maintaining a persistent connection to an external WebSocket service "cannot hibernate and will remain **pinned in memory indefinitely**." A Cloudflare engineer (kentonv) confirmed on the tracking issue that supporting it "requires some deep architectural changes" — i.e. no near-term fix. So the socket-holder bills duration continuously, 24/7.

**Q3 — Duration math (the decisive number):**
- A pinned DO bills wall-clock time at a flat **128 MB** (0.125 GB) minimum while active.
- 0.125 GB × 86,400 s/day = **~10,800 GB-s/day per always-on DO.**
- **Free allowance = 13,000 GB-s/day.**
- **1 socket** → 10,800/day → fits free with ~17% headroom (tight but viable).
- **3 separate DOs** → 32,400/day → **2.5× over the free cap.** On the free plan, once the daily cap is hit, operations of that type fail — so three separate DOs would go deaf partway through each UTC day. Not viable on free.

**Q5 — Consolidation rescues "free":** duration is billed per *active DO* at the 128 MB flat rate, not per socket. One DO holding all three Gateway connections (three bot tokens, three WebSockets, one process) still bills ~10,800 GB-s/day — the same as one socket — because Discord identity is per-connection (per token), not per-process. **One DO × three sockets fits the free tier.** Cost of this choice: a single point of failure for all three bots.

**Q6 — Heartbeats force the DO awake anyway.** Discord Gateway requires the client to send a heartbeat about every 41s or the connection is dropped. A process that must proactively act every 41s can't meaningfully idle — which is a second, independent reason the socket-holder can't hibernate. Heartbeat traffic itself is trivial for the request quota (~2,100/day/socket vs 100,000/day free).

**Q7 — Cost past free (3 separate DOs):** Workers Paid base $5/mo includes 400,000 GB-s/month. Three sockets ≈ 985,000 GB-s/month → ~585,000 overage × $12.50/M ≈ **$7.3/mo overage + $5 base ≈ $12–13/mo.** Requests are a non-issue. So the realistic numbers are: **one-DO-all-three = $0 (free tier)**; **three-separate-DOs = ~$12–13/mo.**

**Q4 — IPv4 egress: likely fine, but the one thing I'd prove live.** ADR-008's constraint is that Discord Gateway is IPv4-only. A plain Worker/DO `fetch`/`new WebSocket` to `gateway.discord.gg` resolves its IPv4 (A) records and connects — standard Worker egress reaches IPv4 hosts. The IPv6-without-fallback failures I found are specific to the **VPC-egress / cloudflared tunnel binding** feature (which we would NOT use), not plain `fetch`. Also noted: raw `connect()` TCP sockets don't use dedicated egress IPs — irrelevant to us since we use WebSocket, not raw TCP. **Confidence: high that plain WebSocket egress works over IPv4; still the top thing to confirm in the live test because Cloudflare's networking has IPv4/IPv6 edge cases.**

---

## 3. Recommendation

1. **Change the design to ONE Durable Object holding all three Gateway sockets.** It fits the free tier (~10,800 of 13,000 GB-s/day), needs no paid plan, and keeps the serverless/no-VM win that got Oracle rejected. Accept the shared-fate risk, or mitigate it (see below).
2. If product requires three isolated processes (blast-radius isolation), that's **~$12–13/mo on Workers Paid** — still cheaper and lower-ops than an Oracle VM, and no idle-reclaim risk. Not free, though.
3. **Mitigate the single-DO shared-fate risk** with a liveness check: an external heartbeat (e.g. the existing EventBridge cron, or a Cloudflare cron trigger) pings the DO every few minutes and alerts if it's not holding all three sockets. This is also exactly the observability I'd want (see §5).
4. Whichever design, **the live ≥24h test must confirm**: (a) the socket(s) stay connected with correct heartbeat/resume, (b) measured GB-s/day matches the ~10,800-per-active-DO estimate, (c) IPv4 egress to Discord Gateway actually works, (d) eviction behavior — if Cloudflare evicts the DO, does our resume logic reconnect cleanly?

---

## 4. What I could NOT do without Eric (and why a local test doesn't substitute)

- **No Cloudflare account / API token** → cannot deploy a DO to real Cloudflare infra, so cannot measure real GB-s, eviction behavior, or edge IPv4 egress.
- **No Discord bot token** → cannot make a real Gateway connection.
- **A local `wrangler dev` / miniflare run would NOT answer the real questions.** Local only proves "a DO can open an outbound socket" — which the docs already confirm. The unknowns that matter (actual duration billing, 24/7 eviction, Cloudflare-edge IPv4 egress) exist only on deployed infra. So I deliberately did not install wrangler for a local proof — it would burn effort without reducing the real risk. I can run that local capability proof on request, but it won't change the GO/NO-GO.

---

## 5. If this ships, here's the observability I'd want (ties to AGE-195 Q4)

- **Socket liveness:** the DO exposes "are all 3 Gateway sockets currently connected?" — checked every few minutes by an external pinger; alert if any is down or the DO isn't resident.
- **Reconnect/resume rate:** a spike in reconnects = Discord disconnects or evictions; sustained reconnect loops = the "can't stay up" failure.
- **Duration burn vs cap:** track GB-s/day against the 13,000 free cap (or the paid budget); alert at ~80% so a leak doesn't silently kill the bots mid-day.
- **"Went deaf" detection:** last-event-received timestamp per socket; if no Gateway event (incl. heartbeat ACK) in > ~2 min, the relay is deaf even if the process looks up.

---

## 6. Unblock checklist for Eric (wizard-style)

To run the live ≥24h test, I need (nothing here spends money unless you pick the paid plan in step 2):

1. **Cloudflare account** (free signup) with **Workers** enabled. → share the account, or add me, or create an API token (step 3).
2. **Plan choice:**
   - To test the **recommended one-DO-all-three** design → **free plan is enough.**
   - To test **three separate DOs** → needs **Workers Paid ($5/mo)**; confirm you're OK spending that.
3. **A Cloudflare API token** scoped to Workers (Edit), OR approve me to run `wrangler login` (OAuth in your browser).
4. **Discord test bot token(s)** + app(s) with **Message Content Intent** toggled on, in the Discord dev portal:
   - 1 token proves the single-socket capability + billing.
   - 3 tokens prove the three-identity concurrency (one DO, three connections). Ideally provide 3.
5. **A test Discord guild/channel** the bot(s) can join (a throwaway server is fine).
6. **Approve a local `wrangler` install** (`npm i -g wrangler`, free) so I can deploy.

Give me 1, 3, 4 (one token), and 5 and I can run the single-socket free-tier test end to end and report measured numbers. Add the 3 tokens and I can validate the consolidated three-socket design.

---

## Sources
- [Cloudflare Durable Objects docs (llms-full)](https://developers.cloudflare.com/durable-objects/llms-full.txt)
- [workerd #4864 — hibernation for outbound WebSockets (kentonv response)](https://github.com/cloudflare/workerd/issues/4864)
- [Durable Objects pricing partial (cloudflare-docs)](https://github.com/cloudflare/cloudflare-docs/blob/production/src/content/partials/durable-objects/durable-objects-pricing.mdx)
- [Workers platform pricing](https://developers.cloudflare.com/workers/platform/pricing/)
- [DO pricing / hibernation math writeup](https://leanopstech.com/blog/cloudflare-durable-objects-pricing/)
- [Workers VPC IPv6-without-IPv4-fallback issue (edge case, not plain fetch)](https://github.com/cloudflare/cloudflared/issues/1738)
