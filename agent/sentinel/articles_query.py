"""Read-only article-database queries for Sentinel (AGE-230).

Backs the `search_articles` tool: lets Sentinel answer "what have we already
captured about X" from the scraped `articles` table, rather than searching the
live web. SELECT-only — this module never writes.

The key correctness decision is that a provider query is scoped by `source`,
NOT by matching the provider's name in the title. Many provider articles don't
name the provider in the title (e.g. a UC Davis post titled "5 tips to manage
your mental health during the holidays"), so a title keyword search would miss
them. We map a free-text provider name ("UC Davis") to the source domain(s)
that hold its articles ("health.ucdavis.edu") and filter on those.
"""
import os
import re

import psycopg2

DEFAULT_LIMIT = 10
MAX_LIMIT = 25

# Minimum token length for substring matching against a source domain. Shorter
# strings (e.g. "uc", "ca") would match far too many domains, so they only
# resolve through the explicit alias map below.
MIN_TOKEN = 3

# Human names that normalization alone can't match to a source domain, mapped to
# the domain-substring token(s) that do. Normalization already handles the common
# case (e.g. "UC Davis" -> "ucdavis" is a substring of "health.ucdavis.edu"), so
# this only covers the gaps. Deliberately NOT mapping "kaiser" -> KFF: a user
# asking about "Kaiser" means Kaiser Permanente (no source here), not the Kaiser
# Family Foundation, so that query should honestly resolve to nothing.
ALIASES = {
    "ucsandiego": ["ucsd"],
    "ucsandiegohealth": ["ucsd"],
    "uhc": ["unitedhealthgroup"],
    "unitedhealthcare": ["unitedhealthgroup"],
    "coveredcalifornia": ["coveredca"],
    "kaiserfamilyfoundation": ["kffhealthnews"],
}


def _conn():
    return psycopg2.connect(os.environ["DATABASE_URL"])


def _norm(s: str) -> str:
    """Lowercase and strip to alphanumerics so 'UC Davis' and 'health.ucdavis.edu'
    become comparable ('ucdavis' vs 'healthucdavisedu')."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _distinct_sources(cur) -> list:
    cur.execute("SELECT DISTINCT source FROM articles WHERE source IS NOT NULL")
    return [r[0] for r in cur.fetchall()]


def _resolve_sources(provider: str, sources: list) -> list:
    """Map a free-text provider name to the source domains present in the DB.

    Returns every source whose normalized form contains the normalized provider
    (or one of its alias tokens). Returns [] when nothing matches, so the caller
    can tell the user instead of silently filtering to zero rows."""
    key = _norm(provider)
    if not key:
        return []
    tokens = set()
    if len(key) >= MIN_TOKEN:
        tokens.add(key)
    tokens.update(ALIASES.get(key, []))
    if not tokens:
        return []
    return [s for s in sources if any(tok in _norm(s) for tok in tokens)]


def search(provider: str = "", keyword: str = "", days: int = None, limit: int = DEFAULT_LIMIT) -> dict:
    """Return stored articles, newest first, optionally scoped by provider,
    keyword, and recency.

    - provider: free-text name resolved to source domain(s). An unresolved
      provider (matches no source) and a resolved provider with no matching
      articles return DIFFERENT notes, so the two are never confused.
      A provider that matches several sources searches the union of them and
      always reports which sources it used (`sources`).
    - keyword: ILIKE match on title or body_text.
    - days: recency window on COALESCE(published_at, first_seen_at) — the same
      expression used to order, so the window and the sort agree and a row with
      a null published_at falls back to first_seen_at rather than being dropped.
    - limit: capped at MAX_LIMIT. If more rows match than are returned, the
      result is flagged `truncated` with the full `total_matching` count — never
      a silent cap.
    """
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    db = _conn()
    try:
        with db.cursor() as cur:
            resolved = []
            if provider:
                resolved = _resolve_sources(provider, _distinct_sources(cur))
                if not resolved:
                    known = ", ".join(sorted(_distinct_sources(cur)))
                    return {
                        "articles": [],
                        "count": 0,
                        "resolved": False,
                        "note": (
                            f"No source in the database matches '{provider}'. "
                            f"Known sources: {known}."
                        ),
                    }

            where, params = [], []
            if resolved:
                where.append("source = ANY(%s)")
                params.append(resolved)
            if keyword:
                where.append("(title ILIKE %s OR body_text ILIKE %s)")
                params += [f"%{keyword}%", f"%{keyword}%"]
            if days:
                where.append("COALESCE(published_at, first_seen_at) > now() - make_interval(days => %s)")
                params.append(int(days))
            clause = (" WHERE " + " AND ".join(where)) if where else ""

            sql = (
                "SELECT title, url, source, published_at, first_seen_at FROM articles"
                + clause
                + " ORDER BY COALESCE(published_at, first_seen_at) DESC LIMIT %s"
            )
            # Probe one extra row so we can tell "this is everything" from
            # "there's more" without a count on every call.
            cur.execute(sql, params + [limit + 1])
            rows = cur.fetchall()
            truncated = len(rows) > limit
            rows = rows[:limit]

            total = None
            if truncated:
                cur.execute("SELECT count(*) FROM articles" + clause, params)
                total = cur.fetchone()[0]

        articles = [
            {
                "title": r[0],
                "url": r[1],
                "source": r[2],
                # published_at is the real date; fall back to first_seen_at.
                "published_at": (r[3] or r[4]).date().isoformat() if (r[3] or r[4]) else None,
            }
            for r in rows
        ]
        result = {"articles": articles, "count": len(articles)}
        if resolved:
            result["resolved"] = True
            result["sources"] = resolved

        if truncated:
            result["truncated"] = True
            result["total_matching"] = total
            result["note"] = (
                f"Showing the {len(articles)} most recent of {total} matching articles. "
                "Narrow with a keyword, a shorter time window, or a more specific provider."
            )
        elif not articles:
            # Resolved (or unfiltered) but nothing matched — distinct from the
            # unresolved-provider case handled above.
            scope = []
            if resolved:
                scope.append(f"source(s) {', '.join(resolved)}")
            if keyword:
                scope.append(f"keyword '{keyword}'")
            if days:
                scope.append(f"the last {int(days)} days")
            where_desc = ", ".join(scope) if scope else "the database"
            result["note"] = f"No articles matched {where_desc}."
        return result
    finally:
        db.close()
