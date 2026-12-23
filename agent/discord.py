import logging
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from db.connection import get_connection, release_connection

DIVIDER = "━━━━━━━━━━━━━━━━━━━━━━"
_LA = ZoneInfo("America/Los_Angeles")
_DISCORD_MAX_CHARS = 2000


def _truncate(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit - 1] + "…"
_HEALTH_CHECK_MAX_ATTEMPTS = 3
_VERDICT_EMOJI = {'yes': '✅', 'uncertain': '❓', 'no': '❌'}


def _fetch_unsent_briefings(conn, verdict: str, run_id=None):
    """Fetch unsent briefings filtered by triage verdict ('yes' or 'uncertain')."""
    cur = conn.cursor()
    base = """
        SELECT b.id, b.what_happened, b.who, b.impact, b.why_it_matters,
               a.title, a.url
        FROM briefings b
        JOIN articles a ON a.id = b.article_id
        JOIN triage_results tr ON tr.id = b.triage_result_id
        WHERE b.discord_sent_at IS NULL
          AND tr.article_flag = %s
    """
    if run_id is not None:
        cur.execute(base + " AND b.scrape_run_id = %s ORDER BY b.created_at", (verdict, run_id))
    else:
        cur.execute(base + " ORDER BY b.created_at", (verdict,))
    rows = cur.fetchall()
    cur.close()
    return rows


def _fetch_unsent_no_articles(conn, run_id=None):
    """Fetch triage_results for 'no' articles not yet sent to the no channel."""
    cur = conn.cursor()
    base = """
        SELECT tr.id, a.title, a.url,
               tr.article_flag,
               tr.title_reason, tr.title_confidence, tr.title_scope,
               tr.article_reason, tr.article_confidence, tr.article_scope, tr.article_summary
        FROM triage_results tr
        JOIN articles a ON a.id = tr.article_id
        WHERE tr.discord_no_sent_at IS NULL
          AND (tr.article_flag = 'no'
               OR (tr.title_flag = 'no' AND tr.article_flag IS NULL))
    """
    if run_id is not None:
        cur.execute(base + " AND tr.scrape_run_id = %s ORDER BY tr.triaged_at", (run_id,))
    else:
        cur.execute(base + " ORDER BY tr.triaged_at")
    rows = cur.fetchall()
    cur.close()
    return rows


def _format_briefing(row):
    _, what_happened, who, impact, why_it_matters, title, url = row
    lines = [
        DIVIDER,
        f"📌 {_truncate(title, 200)}",
        "",
        f"What happened: {_truncate(what_happened, 400)}",
        "",
        f"Who's involved: {_truncate(who, 300)}",
        "",
        f"Members/revenue at stake: {_truncate(impact, 350)}",
        "",
        f"Why it matters: {_truncate(why_it_matters, 300)}",
        "",
        f"🔗 <{url}>",
        DIVIDER,
    ]
    return _truncate("\n".join(lines), _DISCORD_MAX_CHARS)


def _format_no_article(title, url, article_flag,
                       title_reason, title_confidence, title_scope,
                       article_reason, article_confidence, article_scope, article_summary):
    title_rejected = article_flag is None
    if title_rejected:
        label = "❌ Title rejected"
        reason = title_reason or ""
        confidence = title_confidence
        scope = title_scope or ""
        summary = None
    else:
        label = "❌ Article rejected"
        reason = article_reason or ""
        confidence = article_confidence
        scope = article_scope or ""
        summary = article_summary

    lines = [f"[{title}]({url})", label]
    if reason:
        lines.append(f"Reason: {_truncate(reason, 300)}")
    if summary:
        lines.append(f"Summary: {_truncate(summary, 400)}")
    meta = " | ".join(filter(None, [
        f"Confidence: {confidence}" if confidence else None,
        f"Scope: {scope}" if scope else None,
    ]))
    if meta:
        lines.append(meta)
    return "\n".join(lines)


def _mark_briefings_sent(conn, briefing_ids):
    now = datetime.now(timezone.utc)
    cur = conn.cursor()
    cur.execute(
        "UPDATE briefings SET discord_sent_at = %s WHERE id = ANY(%s)",
        (now, briefing_ids),
    )
    conn.commit()
    cur.close()


def _mark_no_sent(conn, triage_result_ids):
    now = datetime.now(timezone.utc)
    cur = conn.cursor()
    cur.execute(
        "UPDATE triage_results SET discord_no_sent_at = %s WHERE id = ANY(%s)",
        (now, triage_result_ids),
    )
    conn.commit()
    cur.close()


_DISCORD_SEND_DELAY = 0.5  # seconds between webhook POSTs to avoid rate limiting


def _post_briefings(conn, briefings, webhook_url):
    """POST briefing rows to a webhook, marking each sent immediately."""
    count = 0
    for row in briefings:
        message = _format_briefing(row)
        response = requests.post(webhook_url, json={"content": message, "flags": 4}, timeout=10)
        response.raise_for_status()
        _mark_briefings_sent(conn, [row[0]])
        count += 1
        time.sleep(_DISCORD_SEND_DELAY)
    return count


def send_alerts(run_id=None):
    """Route unsent briefings to verdict-specific channels.

    yes       → DISCORD_WEBHOOK_URL (main channel)
    uncertain → DISCORD_UNCERTAIN_WEBHOOK_URL

    Args:
        run_id: if provided, only sends briefings from that scrape run.

    Returns:
        int: total number of briefings sent across both channels.
    """
    conn = get_connection()
    try:
        yes_briefings = _fetch_unsent_briefings(conn, 'yes', run_id)
        uncertain_briefings = _fetch_unsent_briefings(conn, 'uncertain', run_id)

        sent = 0
        if yes_briefings:
            sent += _post_briefings(conn, yes_briefings, os.environ["DISCORD_WEBHOOK_URL"])
        if uncertain_briefings:
            sent += _post_briefings(conn, uncertain_briefings, os.environ["DISCORD_UNCERTAIN_WEBHOOK_URL"])

        return sent
    finally:
        release_connection(conn)


def send_no_alerts(run_id=None):
    """Post rejected ('no') articles to the no channel as title + link.

    Args:
        run_id: if provided, only sends articles from that scrape run.

    Returns:
        int: number of articles sent (0 means nothing to send).
    """
    conn = get_connection()
    try:
        articles = _fetch_unsent_no_articles(conn, run_id)
        if not articles:
            return 0

        webhook_url = os.environ["DISCORD_NO_WEBHOOK_URL"]
        count = 0
        for (triage_result_id, title, url,
             article_flag,
             title_reason, title_confidence, title_scope,
             article_reason, article_confidence, article_scope, article_summary) in articles:
            message = _format_no_article(
                title, url, article_flag,
                title_reason, title_confidence, title_scope,
                article_reason, article_confidence, article_scope, article_summary,
            )
            response = requests.post(webhook_url, json={"content": message, "flags": 4}, timeout=10)
            response.raise_for_status()
            _mark_no_sent(conn, [triage_result_id])
            count += 1
            time.sleep(_DISCORD_SEND_DELAY)
        return count
    finally:
        release_connection(conn)


def fetch_verdicts_for_articles(article_ids: list[int]) -> list[tuple[str, str, str]]:
    """Return (title, url, effective_verdict) for each article ID after triage."""
    if not article_ids:
        return []
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT a.id, a.title, a.url,
                   tr.title_flag, tr.article_flag
            FROM articles a
            LEFT JOIN triage_results tr ON tr.article_id = a.id
            WHERE a.id = ANY(%s)
            ORDER BY a.id
            """,
            (article_ids,),
        )
        rows = cur.fetchall()
        cur.close()
        result = []
        for (_aid, title, url, title_flag, article_flag) in rows:
            if article_flag is not None:
                verdict = article_flag
            elif title_flag == 'no':
                verdict = 'no'
            else:
                verdict = 'uncertain'
            result.append((title or '', url or '', verdict))
        return result
    finally:
        release_connection(conn)


def post_error(message: str) -> None:
    """Post a pipeline error to the health check channel without touching the DB. Never raises."""
    webhook_url = os.environ.get('DISCORD_HEALTH_CHECK_WEBHOOK_URL')
    if not webhook_url:
        logging.warning('[discord] DISCORD_HEALTH_CHECK_WEBHOOK_URL not set — cannot post error')
        return
    try:
        requests.post(webhook_url, json={'content': message, 'flags': 4}, timeout=10)
    except Exception as exc:
        logging.warning('[discord] failed to post error to Discord: %s', exc)


def post_health_check(
    label: str,
    articles: list[tuple[str, str, str]],
    web_url: str = '',
    feed_url: str = '',
    link_groups: list[tuple[str, list[tuple[str, str]]]] | None = None,
) -> None:
    """Post a health check message to the health check Discord channel.

    articles: list of (title, url, verdict) tuples; pass [] for a zero-article run.
    web_url: user-facing news page; feed_url: RSS/API feed being scraped.
    link_groups: optional list of (prefix, [(text, url), ...]) for sources that span
        several pages/feeds (e.g. KFF's 7 states, each with a web + feed link). Renders
        as "CA [web](…)/[feed](…), NV [web](…)/[feed](…), …" and replaces the web/feed pair.
    Never raises — a health check failure must not abort the pipeline.
    """
    webhook_url = os.environ.get('DISCORD_HEALTH_CHECK_WEBHOOK_URL')
    if not webhook_url:
        logging.warning('[discord] DISCORD_HEALTH_CHECK_WEBHOOK_URL not set — skipping health check')
        return

    now = datetime.now(_LA)
    timestamp = now.strftime('%Y-%m-%d %I:%M %p %Z')
    count = len(articles)
    noun = 'article' if count == 1 else 'articles'
    if link_groups:
        group_str = ', '.join(
            f"{prefix} {'/'.join(f'[{text}]({url})' for text, url in sublinks)}"
            for prefix, sublinks in link_groups
        )
        header = f'{label} ({group_str}) {count} new {noun} — {timestamp}'
    elif web_url and feed_url:
        header = f'{label} ([web]({web_url}), [feed]({feed_url})) {count} new {noun} — {timestamp}'
    else:
        header = f'{label} {count} new {noun} — {timestamp}'
    lines = [header]
    for i, (title, url, verdict) in enumerate(articles):
        emoji = _VERDICT_EMOJI.get(verdict, '❓')
        line = f'{emoji} [{title}]({url})'
        if len('\n'.join(lines + [line])) > _DISCORD_MAX_CHARS:
            # The "… and N more" marker must itself fit under the limit, so drop
            # trailing article lines until header + kept lines + marker fits.
            # (Appending it blindly can push content past _DISCORD_MAX_CHARS and
            # get the whole message rejected with a Discord 400.)
            marker = f'… and {len(articles) - i} more'
            while len(lines) > 1 and len('\n'.join(lines + [marker])) > _DISCORD_MAX_CHARS:
                lines.pop()
            lines.append(marker)
            break
        lines.append(line)
    content = '\n'.join(lines)

    for attempt in range(1, _HEALTH_CHECK_MAX_ATTEMPTS + 1):
        try:
            resp = requests.post(webhook_url, json={'content': content, 'flags': 4}, timeout=10)
            resp.raise_for_status()
            return
        except Exception as exc:
            if attempt < _HEALTH_CHECK_MAX_ATTEMPTS:
                time.sleep(2 ** (attempt - 1))
            else:
                logging.warning('[discord] health check failed after %d attempts: %s', _HEALTH_CHECK_MAX_ATTEMPTS, exc)
