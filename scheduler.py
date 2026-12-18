import logging

import psycopg2

from agent.sources import SOURCES
from agent.triage import run_triage
from agent.summarizer import run_summarizer
from agent.discord import send_alerts, send_no_alerts, post_health_check, fetch_verdicts_for_articles, post_error

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
)
log = logging.getLogger(__name__)

# The source whose scrape run_id anchors triage/briefing records for the whole run.
_CANONICAL_SOURCE = 'beckers'


def _post_health_check(source_key, new_ids):
    src = SOURCES[source_key]
    post_health_check(src['label'], fetch_verdicts_for_articles(new_ids), **src['health_check'])


def list_sources():
    """Return the source keys the pipeline monitors (in order)."""
    return list(SOURCES)


def run_source(source_key):
    """Run one source's monitor and post its health check (no triage).

    Returns (run_id, new_article_ids). Used for single-source runs such as preprod checks.
    """
    run_id, new_ids = SOURCES[source_key]['run']()
    _post_health_check(source_key, new_ids)
    return run_id, new_ids


def run_pipeline():
    """Execute one full monitor-triage-brief-alert pipeline run across all sources."""
    log.info('[scheduler] Starting pipeline run.')

    # Scrape every source (in registry order).
    results = {key: SOURCES[key]['run']() for key in SOURCES}  # key -> (run_id, new_ids)
    new_ids_by_source = {key: new_ids for key, (_run_id, new_ids) in results.items()}
    combined_ids = [article_id for new_ids in new_ids_by_source.values() for article_id in new_ids]
    log.info('[scheduler] %d new articles across %d sources: %s',
             len(combined_ids), len(SOURCES),
             ', '.join(f'{key}={len(ids)}' for key, ids in new_ids_by_source.items()))

    # The canonical source's run_id anchors triage/briefing records for the run.
    canonical_run_id = results[_CANONICAL_SOURCE][0]
    flagged_ids = run_triage(combined_ids, canonical_run_id)

    for key in SOURCES:
        _post_health_check(key, new_ids_by_source[key])
    log.info('[scheduler] %d articles flagged for briefing.', len(flagged_ids))

    briefing_ids = run_summarizer(flagged_ids, canonical_run_id)
    log.info('[scheduler] %d briefings created.', len(briefing_ids))

    sent = send_alerts()
    if sent:
        log.info('[scheduler] Discord alert posted (%d briefings).', sent)
    else:
        log.info('[scheduler] No alerts to send this run.')

    no_sent = send_no_alerts()
    if no_sent:
        log.info('[scheduler] Discord no-channel posted (%d articles).', no_sent)

    log.info('[scheduler] Pipeline run complete.')


if __name__ == '__main__':
    try:
        run_pipeline()
    except psycopg2.OperationalError as exc:
        msg = '⚠️ Pipeline failed — could not connect to the database.'
        if 'Connection refused' in str(exc):
            msg += ' If running locally, Docker Desktop may not be running.'
        log.error('[scheduler] %s: %s', msg, exc)
        post_error(msg)
