"""Tests for Sentinel's read-only article-DB query (AGE-230).

Resolution tests use the real source domains that exist in the DB. Query-shape
tests drive search() through a fake cursor that records the SQL + params it was
handed and returns canned rows — so we assert on the query actually issued and
the rows returned, not on interaction counts.
"""
from unittest.mock import patch

import pytest

from agent.sentinel import articles_query as aq

# The source domains actually present in the articles table.
SOURCES = [
    "beckerspayer.com", "kffhealthnews.org", "health.ucdavis.edu",
    "uclahealth.org", "scripps.org", "ucsf.edu", "hoag.org", "dmhc.ca.gov",
    "calpers.ca.gov", "today.ucsd.edu", "ucihealth.org", "coveredca.com",
    "providence.org", "health.ucsd.edu", "johnmuirhealth.com", "sharp.com",
    "scanhealthplan.com", "newsroom.cigna.com", "caloptima.org",
    "unitedhealthgroup.com", "news.aetna.com", "pihhealth.org", "cityofhope.org",
    "https://vitals.sutterhealth.org/media-resources/press-releases",
]


# ---------------------------------------------------------------------------
# _resolve_sources: free-text provider -> source domain(s)
# ---------------------------------------------------------------------------

def test_uc_davis_resolves_to_its_single_source():
    assert aq._resolve_sources("UC Davis", SOURCES) == ["health.ucdavis.edu"]


def test_ucsd_resolves_to_both_ucsd_sources():
    # "UCSD" substring-matches both today.ucsd.edu and health.ucsd.edu.
    assert set(aq._resolve_sources("UCSD", SOURCES)) == {"today.ucsd.edu", "health.ucsd.edu"}


def test_uc_san_diego_resolves_via_alias():
    # "UC San Diego" -> "ucsandiego" only matches through the alias map.
    assert set(aq._resolve_sources("UC San Diego", SOURCES)) == {"today.ucsd.edu", "health.ucsd.edu"}


def test_uhc_resolves_to_unitedhealthgroup_via_alias():
    assert aq._resolve_sources("UHC", SOURCES) == ["unitedhealthgroup.com"]


def test_sutter_resolves_to_sutter_url_source():
    assert aq._resolve_sources("Sutter Health", SOURCES) == [
        "https://vitals.sutterhealth.org/media-resources/press-releases"
    ]


def test_cigna_resolves_through_newsroom_domain():
    assert aq._resolve_sources("Cigna", SOURCES) == ["newsroom.cigna.com"]


def test_kaiser_resolves_to_nothing():
    # Kaiser Permanente has no source here, and we deliberately don't map it to KFF.
    assert aq._resolve_sources("Kaiser", SOURCES) == []


def test_unknown_provider_resolves_to_nothing():
    assert aq._resolve_sources("Blue Shield of Texas", SOURCES) == []


def test_too_short_token_does_not_match():
    # "uc" (2 chars) must not match every UC domain; below MIN_TOKEN, no alias.
    assert aq._resolve_sources("uc", SOURCES) == []


# ---------------------------------------------------------------------------
# search(): query shape + result mapping, driven through a fake cursor
# ---------------------------------------------------------------------------

class FakeCursor:
    """Records (sql, params) of the last non-source-discovery query and returns
    canned rows for the article SELECT."""

    def __init__(self, rows):
        self._rows = rows
        self.article_sql = None
        self.article_params = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        if "DISTINCT source" in sql:
            self._mode = "sources"
        else:
            self._mode = "articles"
            self.article_sql = sql
            self.article_params = params

    def fetchall(self):
        if self._mode == "sources":
            return [(s,) for s in SOURCES]
        return self._rows


class FakeConn:
    def __init__(self, cur):
        self._cur = cur

    def cursor(self):
        return self._cur

    def close(self):
        pass


def _run_search(rows, **kwargs):
    cur = FakeCursor(rows)
    with patch.object(aq, "_conn", return_value=FakeConn(cur)):
        result = aq.search(**kwargs)
    return result, cur


def test_provider_search_filters_on_resolved_sources():
    rows = [("Title A", "https://health.ucdavis.edu/a", "health.ucdavis.edu",
             None, None)]
    result, cur = _run_search(rows, provider="UC Davis")
    assert "source = ANY(%s)" in cur.article_sql
    assert cur.article_params[0] == ["health.ucdavis.edu"]
    assert result["sources"] == ["health.ucdavis.edu"]
    assert result["count"] == 1
    assert result["articles"][0]["source"] == "health.ucdavis.edu"


def test_unknown_provider_returns_note_and_no_article_query():
    result, cur = _run_search([], provider="Kaiser")
    assert result["articles"] == []
    assert result["count"] == 0
    assert "Kaiser" in result["note"]
    # The article SELECT must never run for an unresolved provider.
    assert cur.article_sql is None


def test_limit_is_capped_at_max():
    _, cur = _run_search([], provider="UC Davis", limit=500)
    # LIMIT is always the last bound parameter.
    assert cur.article_params[-1] == aq.MAX_LIMIT


def test_keyword_adds_ilike_on_title_and_body():
    rows = [("Deal", "https://x/1", "beckerspayer.com", None, None)]
    result, cur = _run_search(rows, keyword="merger")
    assert "title ILIKE %s OR body_text ILIKE %s" in cur.article_sql
    assert "%merger%" in cur.article_params


def test_days_adds_recency_window():
    _, cur = _run_search([], keyword="x", days=7)
    assert "first_seen_at > now() - make_interval(days => %s)" in cur.article_sql
    assert 7 in cur.article_params


def test_published_at_falls_back_to_first_seen():
    import datetime as dt
    first_seen = dt.datetime(2026, 12, 20, 9, 0)
    rows = [("No pubdate", "https://x/2", "hoag.org", None, first_seen)]
    result, _ = _run_search(rows, provider="Hoag")
    assert result["articles"][0]["published_at"] == "2026-12-20"


def test_no_filters_returns_latest_across_all_sources():
    rows = [("Latest", "https://x/3", "ucsf.edu", None, None)]
    result, cur = _run_search(rows)
    assert "WHERE" not in cur.article_sql
    assert result["count"] == 1
