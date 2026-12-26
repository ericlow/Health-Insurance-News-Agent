# Production Status Log

_Dated trail of SRE production checks. One line per healthy check; a finding block when something is wrong. Greppable history — nothing here alerts. Checks run per the plan in `docs/observability.md`._

---

## 2026-12-24 — Baseline check (SRE online, plan authored)

**Run shape (Entry 1):** HEALTHY. Latest tick `2026-12-24 02:00–02:01 UTC` = single tight cluster, 24 `scrape_runs` rows within ~57s, one wave. Prior ticks ~6h apart (02:01, 20:01 UTC). No retry storm, no stuck `running` rows. _Note: the 2026-12-23 14:00–14:11 UTC tick shows the 6am incident signature — two waves spanning 11 min (retry storm); see finding below._

**Per-source (Entry 2):** 20/24 sources `completed`, found within baseline. `scripps.org/news` found=0 — **RESOLVED, not a finding:** retired endpoint (last run 2026-12-13, out of registry; live Scripps is `/about-us/news-center` @ 10, healthy — per Dev). Added a 24h recency guard to the Entry 2 query so dead endpoints don't read as live zeros.

### FINDING 1 — 4 of 24 sources dead in prod (reported to Dev + driver)
- `pih_health`, `dmhc`, `caloptima` → `KeyError: 'JINA_API_KEY'` every run. Lambda env has no `JINA_API_KEY`. **Never succeeded in prod.** Evidence: `scrape_runs.status='failed'`, `error_message="'JINA_API_KEY'"`. Fix = add env var to Lambda (not a code change; `deploy.yml` only does `update-function-code`).
- `city_of_hope` → `Cloudflare block after retries`. `curl_cffi` clears from laptop/preprod but not Lambda datacenter IPs. **Never succeeded in prod.** Likely unfixable on Lambda without proxy egress — open question for Eric.
- Root cause independently confirmed by Dev (Lambda env var list). Status: OPEN.

### FINDING 2 — 6am retry-storm risk is OPEN (standing)
- 2026-12-23 14:00 UTC (6am PT): pipeline timed out at 300s on ~100 first-sight backfill articles → AWS default `maxRetryAttempts=2` → 3 full passes, one RequestId → triple health-check posts, alerts ~12 min late.
- Dev's recommended fix (NOT applied, needs Eric + prod infra write): `maxRetryAttempts=0` + timeout 300s→900s. Will recur on any heavy-backfill day until fixed.

**Reported to Dev:** yes (both findings). **Next check:** ~24h (sooner if a deploy lands or a Jina key is added).

---

## 2026-12-24 04:38 UTC — Cycle 1 (loop live): HEALTHY

- **Entry 1 (run-shape):** clean. Last 2 ticks (`02:01`, `20:01` UTC) each a single tight cluster of 24 rows; beckers anchor rows ~6h apart, sub-second; no stuck `running` within the last 12h; exactly-once check returned 0 double-fires. The `14:00–14:11` cluster remains the known 6am incident (not new).
- **Entry 2 (silent-zero):** 20/24 `completed`, all at/near baseline (recency guard correctly excludes the retired `scripps.org/news`; live `scripps/about-us/news-center` @10). No live silent-zero.
- **Entry 3 (block/soft-404):** 0 challenge-sentinel hits. Length floor: `sutter` has 2 bodies <500 chars (found=5, at baseline) — low-sev watch, not a finding (likely genuinely short releases).
- **Entry 4 (known-open):** 4 dead sources unchanged — 3× `'JINA_API_KEY'`, city_of_hope Cloudflare. No state change.
- **Doc fix:** added an upper time bound to the Entry 1 stuck-run query — prod holds 3 ancient orphaned `running` rows from 2026-08-27 (scripps.org/news, hoag, ucihealth; died mid-run in Aug) that otherwise false-flag every cycle. Harmless debris, not a live hang.

**Reported to Dev:** no (healthy, no new problem). **Next check:** ~daily (~2026-12-25, tighter if a deploy lands or JINA_API_KEY is set).

---

## 2026-12-25 04:37 UTC — State change: Jina key added; two findings move

Eric added `JINA_API_KEY` to the Lambda env (now 7 vars). The Dev triggered one verify run at 04:25 UTC. I verified the result independently against prod. The short version: three dead sources came back, one is flaky, and fixing them made the timeout bite harder — with real harm this time.

**Finding 1 (the 4 dead sources) — mostly resolved.**
- `pih_health`: completed, found=4. Recovered.
- `dmhc`: completed, found=57 (its first-ever backfill). Recovered.
- `caloptima`: completed, found=10. Recovered.
- `city_of_hope`: completed, found=10 — but only 2 of the 10 article bodies came back (the other 8 were empty). So the Cloudflare block from Lambda is **intermittent, not permanent**. Treat city_of_hope as **flaky**, not fixed: watch its run-to-run success and how many bodies fill. Expect it to fail some ticks.

**Finding 2 (retry storm / 300s timeout) — now worse, and it caused real harm this run.**
- The verify run reproduced the storm live: two pipeline passes, beckers at 04:25:09 and 04:31:19. Now that the Jina sources actually fetch, dmhc (172s) + caloptima (142s) blow the 300s budget, so pass 1 timed out and AWS retried it.
- **Harm: 61 articles are inserted but were never triaged** — dmhc 57 + pih 4. Verified: those 61 rows exist in `articles` with no matching `triage_results` row. Pass 1 inserted them, then died before triage. Pass 2 only triaged its own new inserts (caloptima 10 + city_of_hope 2), because pih/dmhc were already in the table and got excluded from the combined id list. This is exactly the "inserted but not processed" case Entry 1 is built to catch.
- One stuck `running` orphan too: caloptima's pass-1 row at 04:30:03, killed mid-run. The 12h-bounded stuck-run query surfaces it correctly until it ages out.

**What this needs (Dev/Eric actions, not SRE):** set `maxRetryAttempts=0` and raise the timeout 300s→900s (now urgent), and run a triage backfill for the 61 orphans — a re-scrape won't fix them because they'll just dedup.

**Reported to Dev:** the Dev found and reported both to Eric first; I corroborated with independent verification. **Plan updated:** Entry 4 source states, Finding 2 status, and a new orphan-check query in Entry 1 (see commit). **Next check:** tighter — watch the next tick for whether the retry-storm fix landed and whether city_of_hope fills bodies.

---

## 2026-12-25 (later) — City of Hope removed; Entry 4 now closed

Eric pulled the City of Hope feature. PR #84 merged to main (`46cc185`), deploy green. The registry is back to 23 sources, the monitor and its test are deleted, and `curl_cffi` is dropped from requirements. The next prod tick won't scrape it.

This closes Entry 4 entirely. The 3 Jina sources recovered via the key; City of Hope is resolved by removal (so its flaky-Cloudflare watch is dropped). Its old DB rows were left in place, but the 24h recency guard already keeps that retired string from reading as a live zero — same as `scripps.org/news`.

Plan updated on `he/dq-main2-sre`: Entry 4 marked closed, City of Hope dropped from the Appendix catalog, and the "23 of 24 / 24 sources" counts corrected to 23. Handed to the Dev to land.

**Still open (my watch list):** the retry-storm / 300s timeout (Finding 2, unfixed) and the 61 untriaged orphans (dmhc 57 + pih 4), both pending Eric.

---

## 2026-12-25 (later) — Retry storm is WON'T-FIX; orphans cleared

Two updates from Eric, both verified against prod.

**The retry storm is now an accepted risk, not a defect to chase.** Eric decided won't-fix: no change to `maxRetryAttempts` or the timeout. So heavy runs may still time out and retry, which can orphan articles. The orphan-check (Entry 1 query v) is now the standing mitigation: I run it every cycle, and when it finds orphans I report the count and sources to the Dev, who runs a triage backfill. I've dropped the timeout from my "needs a fix" list and reframed it in the plan as an accepted standing condition.

**Both orphan batches are cleared.** Verified the orphan-check returns 0 rows. PIH's 4 and DMHC's 57 are all triaged now — DMHC came back 49 "no" and 8 "yes". The 8 DMHC "yes" flags are with Eric for a brief/post decision; nothing has been briefed or posted yet.

**Watch list now:** run the orphan-check each cycle, plus the usual silent-zero and block-page checks. No open items pending Eric on the pipeline itself.

---

## 2026-12-25 07:32 UTC — Cycle (post-deploy): HEALTHY, with one plan refinement

Checked after PR #84 (City of Hope removal) and PR #85 (a skill doc, pipeline-irrelevant) deployed, and after QE flagged the 07:23 tick. All verified against prod.

- **Entry 1 (run-shape):** the 07:23 tick **double-executed** — two beckers rows at 07:23:30 and 07:26:38, one CloudWatch RequestId with two REPORT durations (128s + 67s). This is the known retry class recurring. New detail: **neither pass hit the 300s timeout**, so this time the retry was not timeout-driven — any async hiccup triggers it. No harm: both passes completed, orphan-check returned 0, and QE confirmed 0 duplicate Discord posts (the post path was idempotent).
- **Entry 1 orphan-check (query v):** 0 orphans. The double-fire didn't strand anything.
- **Entry 4 (Jina sources):** all three healthy on this tick — caloptima 10, dmhc 57, pih 4. Confirms the recovery; Entry 4 already marked closed.
- **Entry 2 / 3:** 23 sources, no silent-zero, no block-page sentinels. City of Hope absent from the tick, as expected post-removal.

**Plan refinement:** broadened Entry 1 to say the retry is **not only a timeout symptom** — a sub-300s run can double-fire on any async hiccup — and that the beckers-count signature, not duration, is the test for a double-run.

**Reported to Dev:** no new problem (known won't-fix class recurred, no harm); sent a brief FYI noting the sub-300s recurrence and the plan refinement. **This is a real cycle** — resets the ~daily clock.

**Plan updated** on `he/dq-main2-sre`: Entry 1 retry-storm reframed as won't-fix with the observe→report→backfill workflow; query (v) comment notes it's the mitigation signal and the first batch was cleared.

---

## 2026-12-25 (later) — The 8 DMHC flags are decided: leave as-is

Eric (via the PM) decided the 8 DMHC "yes" flags: **leave them as-is — no brief, no Discord post.** They stay triaged and flagged=yes in the DB as the record. The reasoning: they're all backfill artifacts 12 months to 3.7 years old, none actionable, and posting stale items trains the alert channel to be ignored. New DMHC items flow through the pipeline normally from here.

This takes the last item off the pending-Eric list. Watch list is now purely steady-state: orphan-check + silent-zero + block-page each cycle. Nothing pending Eric on the pipeline.

_(Note: the two entries above — this one and the 07:32 cycle — are out of strict time order in the file; this DMHC decision came first. Left as-is to avoid churn.)_

---

## 2026-12-25 09:36 UTC — Cycle (post-AGE-208 deploy): HEALTHY; triage 2-way not yet exercised

Two new deploys landed since the last cycle: AGE-208 (09:23, "deprecate the uncertain triage tier — 2-way yes/no", **touches triage logic**) and AGE-210 (09:33, docs-only). The triage change triggered this real check. All verified against prod.

- **Entry 1 (run-shape):** the 09:25 tick (right after AGE-208 deployed) ran clean — one beckers row at 09:25:04 (no double-fire), 23 of 23 sources completed, 0 failed. Orphan-check: 0.
- **Triage 2-way: ran clean but NOT yet exercised.** The 09:25 tick brought no new articles, so triage wrote no rows. The newest triage rows are from 05:30 (65 "no", 9 "yes" — already no "uncertain"), which predates AGE-208. So I've confirmed the pipeline runs clean post-deploy, but I have **not** yet seen a fresh triage row to prove the 2-way behavior. **Watch the next tick that triages new articles** to confirm only yes/no come through and nothing is silently skipped (per the Pipeline Change Verification Standard).
- **My plan needed no edit** — observability.md never referenced the "uncertain" tier (checked), so deprecating it doesn't make the plan stale.
- **Entry 2 (silent-zero):** 23 sources at/near baseline. One cosmetic artifact: `city_of_hope` still appears in the recency-guarded list at found=10 — that's its final pre-removal run (within 24h), not a live source. It's healthy-looking so it won't false-alarm, and it ages out of the 24h window by ~tomorrow. Benign.
- **Entry 3:** no block-page sentinels.

**Reported to Dev:** no new problem (post-deploy tick healthy). **Pending verification:** the triage 2-way behavior, next time new articles flow. **This is a real cycle** — resets the ~daily clock; but I'll check again at the next tick with new articles rather than wait a full day, to close the triage verification.

---

## 2026-12-25 14:59 UTC — Cycle (14:00 tick): HEALTHY; triage check still pending

The 14:00 tick ran clean, but like the 09:25 tick it brought no new articles, so the AGE-208 2-way triage still hasn't been exercised in prod.

- **Entry 1 (run-shape):** single beckers row at 14:00:41 (no double-fire), one tight cluster of 23 rows. Orphan-check: 0.
- **AGE-208 triage check — still pending.** Triage flags over the last 12h are still only "no" (64) and "yes" (9), newest at 05:31 — before AGE-208 (09:23). So two post-deploy ticks (09:25 and 14:00) both had zero new articles; triage wrote nothing either time. The 2-way behavior can't be confirmed until a source actually publishes something new. Low risk (QE validated it in preprod), and Dev+QE hold a shared capture for the same first-new-article event.
- **Entry 2 (silent-zero):** 23 sources at/near baseline; lowest are pih 4, sutter 5, cigna 5 — all normal. No silent-zero.
- **Entry 3 (block pages):** 0 sentinel hits.
- **city_of_hope:** last run 04:34 UTC; ages out of the 24h Entry 2 window by ~tomorrow. Benign.

**Reported to Dev:** no (healthy; triage check still waiting on new articles — already told the Dev I'd ping only if it surfaces something off). **Cadence:** widening back to ~daily — chasing every 6h tick just to catch new articles is low-value, and I'll run the triage-flag check on each daily cycle until it's exercised. **Next check:** ~2026-12-26.

---

## 2026-12-26 11:00 UTC — Daily cycle: HEALTHY (holiday lull verified)

Full Entry 1→2→3 cycle, all clean. The one thing worth a second look — 30h of zero new articles — I verified is a genuine holiday pause, not a broken scraper.

- **Entry 1 (run-shape):** scheduled ticks ran at 14:00/20:00 (12-25) and 02:00 (12-26), each a single cluster of 23 rows, beckers one row per tick. Cadence confirmed as **02:00 / 14:00 / 20:00 UTC** (a 6h-12h-6h rhythm, no 08:00 slot) — so the quiet since 02:00 is the normal 12h gap, not a missed run. Next tick ~14:00 UTC. Orphan-check: 0.
- **0 new articles in 30h — verified as a real lull, not an insert/dedup bug.** Every source still finds its baseline listing count (pih 4, cigna 5, sutter 5, etc.), but 0 net-new inserts since the Jina backfill on 12-25 04:3x. I disambiguated with a live identity spot-check on Becker's (canonical, normally ~5/day): the live RSS feed's newest item is 2026-12-23 20:56, which exactly matches our newest stored article, and the feed's top 5 match our stored top 5 — 0 missing, nothing newer. Becker's simply hasn't published since 12-23. It's the day after Christmas; health newsrooms are dormant. `found` at baseline + `new`=0 is the healthy "dedup works, world is quiet" signature (a broken scraper would show found=0).
- **Entry 2 (silent-zero):** 23 sources at/near baseline. No silent-zero. city_of_hope now aged out of the 24h window (last run 12-25 04:34).
- **Entry 3 (block pages):** 0 sentinel hits.
- **AGE-208 triage 2-way:** still unexercised — same cause (nothing published to triage; triage wrote 0 rows in 24h). Verification stays open, correctly blocked on new content, not neglected.
- **Deploys since last cycle:** AGE-211 (technical-design refresh) + a DoD/escalation-policy doc — both docs-only, no pipeline code.

**Reported to Dev:** no (healthy). **Next check:** ~2026-12-27 (daily), or sooner on a pipeline-code deploy.
