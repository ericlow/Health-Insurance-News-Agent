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
