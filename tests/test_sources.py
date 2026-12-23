import os
from unittest.mock import patch

from agent.sources import SOURCES
from agent.discord import post_health_check

EXPECTED_KEYS = {
    "beckers", "kff", "cigna", "sutter", "uc_davis", "ucsd", "uci",
    "ucla", "ucsf", "sharp", "scripps", "providence", "hoag", "john_muir",
    "covered_ca",
    "healthcare_dive",
    "calpers",
    "uhg",
    "pih_health",
    "scan",
    "dmhc",
    "aetna",
    "caloptima",
    "city_of_hope",
}


def test_registry_covers_every_source():
    assert set(SOURCES) == EXPECTED_KEYS


def test_every_entry_has_label_run_and_link_kwargs():
    for key, src in SOURCES.items():
        assert isinstance(src["label"], str) and src["label"], key
        assert callable(src["run"]), key
        hc = src["health_check"]
        has_web_feed = "web_url" in hc and "feed_url" in hc
        has_groups = "link_groups" in hc
        assert has_web_feed or has_groups, f"{key} has neither web/feed nor link_groups"


def _capture_posted_content(label, hc_kwargs):
    """Post a health check with the registry kwargs; return the Discord content string."""
    captured = {}

    class _Resp:
        status_code = 204

        def raise_for_status(self):
            return None

    def _fake_post(url, json=None, timeout=None, **_k):
        captured["content"] = (json or {}).get("content", "")
        return _Resp()

    with patch.dict(os.environ, {"DISCORD_HEALTH_CHECK_WEBHOOK_URL": "https://example.test/webhook"}), \
            patch("agent.discord.requests.post", side_effect=_fake_post):
        post_health_check(label, [], **hc_kwargs)
    return captured.get("content", "")


def test_kff_header_carries_web_and_feed_links():
    # Regression for AGE-201: the health-check header must carry links in EVERY environment,
    # not a simplified/linkless header. Assert on what actually gets sent.
    src = SOURCES["kff"]
    content = _capture_posted_content(src["label"], src["health_check"])
    assert src["label"] in content
    assert "[web](" in content
    assert "[feed](" in content


def test_every_source_header_carries_a_link():
    for key, src in SOURCES.items():
        content = _capture_posted_content(src["label"], src["health_check"])
        assert "[web](" in content or "[feed](" in content, f"{key} header has no link"
