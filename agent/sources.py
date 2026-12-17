"""Single source of truth for the news sources the pipeline monitors.

This is business code. Both the production scheduler and any trigger (e.g.
qa/preprod_scrape.py) read this registry, so there is ONE definition of which
sources exist, how to run each one, and how its Discord health-check header is
built — identical in every environment.

SOURCES maps a source key -> {
    "label":        display name used in the Discord health check,
    "run":          the monitor's run function, returning (run_id, new_article_ids),
    "health_check": kwargs for discord.post_health_check (web_url+feed_url, or link_groups),
}
Order defines the order sources are scraped and health checks are posted.
"""
from agent.scraper import run_scrape
from agent.kff_monitor import run_monitor as kff_run_monitor, FEED_URLS as KFF_FEED_URLS
from agent.cigna_monitor import run_monitor as cigna_run_monitor, FEED_URL as CIGNA_FEED_URL
from agent.sutter_monitor import run_monitor as sutter_run_monitor, FEED_URL as SUTTER_FEED_URL
from agent.uc_davis_monitor import run_monitor as uc_davis_run_monitor, FEED_URL as UC_DAVIS_FEED_URL
from agent.ucsd_monitor import run_monitor as ucsd_run_monitor, LISTING_URL as UCSD_LISTING_URL
from agent.uci_health_monitor import run_monitor as uci_health_run_monitor, LISTING_URL as UCI_HEALTH_LISTING_URL
from agent.ucla_health_monitor import run_monitor as ucla_health_run_monitor, LISTING_URL as UCLA_HEALTH_LISTING_URL
from agent.ucsf_monitor import run_monitor as ucsf_run_monitor, LISTING_URL as UCSF_LISTING_URL
from agent.sharp_monitor import run_monitor as sharp_run_monitor, LISTING_URL as SHARP_LISTING_URL
from agent.scripps_monitor import run_monitor as scripps_run_monitor, LISTING_URL as SCRIPPS_LISTING_URL
from agent.providence_monitor import run_monitor as providence_run_monitor, LISTING_URL as PROVIDENCE_LISTING_URL
from agent.hoag_monitor import run_monitor as hoag_run_monitor, LISTING_URL as HOAG_LISTING_URL
from agent.john_muir_monitor import run_monitor as john_muir_run_monitor, LISTING_URL as JOHN_MUIR_LISTING_URL
from config import BECKERS_PAYER_FEED_URL

SOURCES = {
    "beckers":    {"label": "Becker's Payer",   "run": run_scrape,              "health_check": {"web_url": "https://www.beckerspayer.com/", "feed_url": BECKERS_PAYER_FEED_URL}},
    # NOTE: KFF's 7-state web+feed display is PR #75 (open). When #75 merges, replace this
    # entry's health_check with {"link_groups": STATE_LINK_GROUPS} from agent.kff_monitor.
    "kff":        {"label": "KFF Health News",  "run": kff_run_monitor,         "health_check": {"web_url": "https://kffhealthnews.org/", "feed_url": KFF_FEED_URLS[0]}},
    "cigna":      {"label": "Cigna Newsroom",   "run": cigna_run_monitor,       "health_check": {"web_url": "https://newsroom.cigna.com/", "feed_url": CIGNA_FEED_URL}},
    "sutter":     {"label": "Sutter Health",    "run": sutter_run_monitor,      "health_check": {"web_url": "https://vitals.sutterhealth.org/", "feed_url": SUTTER_FEED_URL}},
    "uc_davis":   {"label": "UC Davis Health",  "run": uc_davis_run_monitor,    "health_check": {"web_url": "https://health.ucdavis.edu/news/", "feed_url": UC_DAVIS_FEED_URL}},
    "ucsd":       {"label": "UCSD Health",      "run": ucsd_run_monitor,        "health_check": {"web_url": UCSD_LISTING_URL, "feed_url": UCSD_LISTING_URL}},
    "uci":        {"label": "UCI Health",       "run": uci_health_run_monitor,  "health_check": {"web_url": UCI_HEALTH_LISTING_URL, "feed_url": UCI_HEALTH_LISTING_URL}},
    "ucla":       {"label": "UCLA Health",      "run": ucla_health_run_monitor, "health_check": {"web_url": UCLA_HEALTH_LISTING_URL, "feed_url": UCLA_HEALTH_LISTING_URL}},
    "ucsf":       {"label": "UCSF",             "run": ucsf_run_monitor,        "health_check": {"web_url": UCSF_LISTING_URL, "feed_url": UCSF_LISTING_URL}},
    "sharp":      {"label": "Sharp Health",     "run": sharp_run_monitor,       "health_check": {"web_url": SHARP_LISTING_URL, "feed_url": SHARP_LISTING_URL}},
    "scripps":    {"label": "Scripps Health",   "run": scripps_run_monitor,     "health_check": {"web_url": SCRIPPS_LISTING_URL, "feed_url": SCRIPPS_LISTING_URL}},
    "providence": {"label": "Providence CA",    "run": providence_run_monitor,  "health_check": {"web_url": PROVIDENCE_LISTING_URL, "feed_url": PROVIDENCE_LISTING_URL}},
    "hoag":       {"label": "Hoag Health",      "run": hoag_run_monitor,        "health_check": {"web_url": "https://www.hoag.org/news/", "feed_url": HOAG_LISTING_URL}},
    "john_muir":  {"label": "John Muir Health", "run": john_muir_run_monitor,   "health_check": {"web_url": JOHN_MUIR_LISTING_URL, "feed_url": JOHN_MUIR_LISTING_URL}},
}
