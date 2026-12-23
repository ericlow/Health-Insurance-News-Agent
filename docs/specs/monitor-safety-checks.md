# Design Spec — Monitor safety checks (HTTP-status + content/shape validation)
Status: DRAFT for driver/Eric review. No implementation yet.

## Bottom line
Two gaps let a broken/blocked scraper look healthy: (1) the Jina path returns HTTP 200 with a
block/error page embedded in the body, and a few monitors use raw requests; (2) nothing
validates the shape/count of what a run produced, and a blocked source posts a benign
"0 new" health check with no alert. Fix with a shared validation module + a checked Jina
fetch + a per-source expectation declared in the SOURCES registry, rolled out in phases
(shared helpers + 2-3 reference monitors first, then the rest). One real fork for Eric: the
count-floor must be per-source, not a global "<3", or healthy small sources will false-alarm.

## Audit findings (current behavior on main @ 7a11845)
1. HTTP status today:
   - agent/http_utils.get() already calls raise_for_status() — monitors on it are covered for
     real HTTP errors.
   - jina_fetch() returns resp.text if resp.ok else None. Jina returns HTTP 200 even when the
     TARGET was blocked/404 — it embeds "Warning: Target URL returned error <code>" and the
     block page text ("Attention Required! | Cloudflare", Akamai "Access Denied", "Vercel
     Security Checkpoint") INSIDE the 200 body. jina_fetch does NOT detect this -> callers
     (pih, dmhc, caloptima) can ingest a block page as content. (caloptima/dmhc added ad-hoc
     per-monitor guards; not uniform.)
   - Raw-requests monitors (bypass http_utils): scraper/Becker's, sutter, uc_davis, kff.
     sutter calls raise_for_status() inline; the others fetch for feedparser and need an
     explicit status-check review. No monitor should keep a raw unchecked requests.get.
2. Health check / alerting today:
   - post_health_check() posts "<label> (links) <count> new articles — <ts>". For a blocked or
     failed source count=0 -> it posts "... 0 new articles", IDENTICAL to a legitimately quiet
     run. It confirms the JOB RAN; it does NOT signal blocked/failed.
   - A monitor that fails sets scrape_runs.status='failed' (via _fail_run) and returns (run_id,
     []). run_source/run_pipeline STILL post a benign "0 new" health check for it. No alert.
   - post_error() exists but is only wired to a psycopg2 DB-connection failure in
     scheduler.__main__ — NOT to a monitor-level failure. => blocked/failed sources are
     currently SILENT. This is the alerting gap to close.
3. found vs new (critical distinction): a healthy run can legitimately insert 0 NEW (nothing
   changed since last run). Validation must key off FOUND entries from the listing, never off
   new_ids, or every quiet run would false-fail.

## Design
### A. Checked Jina fetch (highest leverage, lowest risk — do first)
Harden agent/analyst/tools/fetch_url.jina_fetch so a blocked/errored target becomes a hard
failure (return None), not silent content:
- Detect embedded failure markers in the 200 body and return None:
  - 'Target URL returned error' (Jina's own upstream-status warning; capture the code if present)
  - block pages: 'Attention Required! | Cloudflare', 'Just a moment' (CF JS), 'Access Denied'
    + 'edgesuite' (Akamai), 'Vercel Security Checkpoint'
- Keep returning None on !resp.ok and on exception (unchanged).
- This fixes ALL Jina callers at once; dmhc/caloptima/pih then rely on it (their ad-hoc guards
  can collapse into this, or stay as belt-and-suspenders).
Open sub-point: expose a structured result (ok/blocked/not_found/reason) vs just None? v1 =
None is enough for monitors; richer result only if the alert wants the reason.

### B. Shared validation module — agent/validation.py (new, generic)
    class SourceSpec:   # built from the SOURCES registry entry (see D)
        url_pattern: regex the article URL must match (host + path)
        min_found: int   # per-source count floor (default 1)
    def validate_entries(entries, spec) -> None:
        # raises ValidationError if:
        #   - len(entries) < spec.min_found              (count floor; on FOUND, not new)
        #   - any entry: empty/whitespace title
        #   - any entry: url does not match spec.url_pattern
        #   - any entry: published_at not a real datetime (when the source provides dates)
    def validate_body(text) -> bool:   # True = looks like real content
        # False if text is empty/short, or contains a soft-404 / block marker
        # ('could not be found', 'page not found', + the A-list block markers).
        # Generalizes the uhg #64 soft-404 fix and the dmhc/caloptima guards.

### C. Where it plugs into run_monitor (per monitor)
Validation needs the FOUND entries, which only exist inside run_monitor (scheduler.run_source
only sees run_id + new_ids). So each run_monitor gains two call sites:
    entries = _fetch_listing()
    validate_entries(entries, SPEC)            # <-- count floor + per-entry schema; raises
    for entry in entries:
        ... body = _fetch_article_body(...)     # body fetch already returns None on block via (A)
        if not validate_body(body): continue    # soft-404/block guard (or raise — see semantics)
        ...
On ValidationError the existing except-block already calls _fail_run (status='failed') and
returns (run_id, []). We add the ALERT there (see E). Net monitor change is ~2-3 lines +
one SPEC lookup; no restructure.
(Considered centralizing in scheduler, rejected for v1: run_source doesn't receive the found
entries, and a shared run_monitor template is a bigger refactor — propose as a later cleanup.)

### D. Declaring per-source expectations (extend SOURCES registry)
Add an optional "validation" key to each SOURCES entry (agent/sources.py):
    "covered_ca": {... , "validation": {"url_pattern": r"^https://www\.coveredca\.com/press-releases/",
                                        "min_found": 3}},
- url_pattern: the host/path each article URL must match (per source).
- min_found: per-source count floor. Default (unset) = 1.
- scheduler/run_monitor reads SOURCES[key]["validation"] and passes it to validate_entries.
This keeps all per-source expectations in the one registry that's already the single source of
truth, and tests/test_sources.py can assert every source declares a validation block.

### E. Hard-fail vs warn semantics
- HARD FAIL (status='failed' + ALERT, store nothing): listing fetch blocked/errored; count
  floor not met; a found entry fails url_pattern (wrong host => likely parsing the wrong thing).
- Per-entry soft issues inside a run: a single article whose BODY is a block/soft-404 ->
  skip that entry (do not store garbage), continue; if that drops the run below min_found,
  the floor check fails the run. (Matches dmhc's "insert even if body None" only where the
  title is the signal — keep that source-specific; default is skip.)
- NOT a failure: 0 NEW with found >= min_found (normal quiet run) -> clean completed + normal
  health check.
- published_at: if a source legitimately has no per-entry date, its spec omits the date rule;
  don't force dates where the source doesn't provide them.

### F. Close the alert gap (health check)
Today a failed/blocked source is silent. Options (recommend F1):
- F1: scheduler.run_source / run_pipeline detect a failed scrape_run (or a run that returns 0
  new AND the monitor signalled failure) and call post_error("⚠️ <label>: scrape FAILED —
  <reason> (0 stored)") to the health-check channel, IN ADDITION to the normal per-source
  health check. Requires run_monitor to surface failure to the scheduler — simplest is for the
  monitor to re-raise after _fail_run, or return a status flag. (Today it swallows the
  exception and returns (run_id, []).) Design fork: change run_monitor contract to signal
  failure (flag or exception) vs scheduler reading scrape_runs.status for the run_id. Reading
  scrape_runs.status by run_id is the least invasive (no contract change) — recommend that.
- F2 (smaller, complementary): post_health_check shows an explicit "⚠️ FAILED/blocked" header
  when the run's scrape_runs row is 'failed', instead of "0 new articles", so the p-system
  channel visibly distinguishes blocked from quiet.
Recommend F1 (reads scrape_runs.status) + F2 (clearer header). Both are scheduler/discord-only,
no per-monitor change.

## Phased rollout (not one 23-file change)
- Phase 0: agent/validation.py + hardened jina_fetch (A, B) with unit tests. No monitor wired
  yet -> zero behavior change, safe to merge.
- Phase 1: scheduler/discord alert gap (F1+F2) — turns today's silent failures into alerts
  with no per-monitor edits. High value, low blast radius.
- Phase 2: wire validation into 2-3 REFERENCE monitors spanning the fetch types: one http_utils
  RSS (healthcare_dive), one http_utils HTML (calpers or scan), one Jina (dmhc or caloptima).
  Add their validation blocks to SOURCES. Prove in preprod + QE.
- Phase 3: roll to the remaining monitors in small batches (≈4-5/PR), each QE'd; add
  validation blocks for all; flip test_sources to require a validation block on every source.
- Phase 4 (optional cleanup): factor the common run_monitor shape into a shared template so
  the validate calls aren't copy-pasted 23x.

## Forks that need Eric
1. COUNT FLOOR must be per-source, NOT a global "<3". Real counts: cigna caps at 5, covered_ca
   ~4-10, pih ~4, caloptima ~10, dmhc ~57. A global floor of 3 would false-alarm healthy small
   sources and a floor on NEW would fire on every quiet run. Proposal: floor on FOUND, per-source
   min_found (default 1), "<3 suspicious" becomes a WARN annotation in the health check, not a
   hard fail. Confirm.
2. Alert routing/severity: send failures to p-system (health-check channel) as today, or a
   dedicated alert? Recommend p-system via post_error for now.
3. run_monitor failure signalling for F1: read scrape_runs.status by run_id (no contract change,
   recommended) vs change run_monitor to re-raise/return a status. Confirm the no-contract-change
   approach is acceptable.

## Out of scope / notes
- Not changing triage/relevance filtering (the aetna community-noise question is separate).
- The 2 pre-existing main test failures are unrelated.
