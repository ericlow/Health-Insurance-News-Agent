"""Single source of truth for the per-source Discord health-check header.

Both `scheduler.run_pipeline()` (production) and `qa/preprod_scrape.py` (preprod) build
the health-check message from this table, so the header is IDENTICAL in every environment.
Previously each defined its own args, which let preprod drift from prod (AGE-201).

HEALTH_CHECK maps a source key -> (label, post_health_check kwargs). Kwargs are either
`web_url` + `feed_url` (the common case) or `link_groups` (multi-page sources). Order
defines the order health checks are posted.
"""
from config import BECKERS_PAYER_FEED_URL
from agent.kff_monitor import FEED_URLS as KFF_FEED_URLS
from agent.cigna_monitor import FEED_URL as CIGNA_FEED_URL
from agent.sutter_monitor import FEED_URL as SUTTER_FEED_URL
from agent.uc_davis_monitor import FEED_URL as UC_DAVIS_FEED_URL
from agent.ucsd_monitor import LISTING_URL as UCSD_LISTING_URL
from agent.uci_health_monitor import LISTING_URL as UCI_HEALTH_LISTING_URL
from agent.ucla_health_monitor import LISTING_URL as UCLA_HEALTH_LISTING_URL
from agent.ucsf_monitor import LISTING_URL as UCSF_LISTING_URL
from agent.sharp_monitor import LISTING_URL as SHARP_LISTING_URL
from agent.scripps_monitor import LISTING_URL as SCRIPPS_LISTING_URL
from agent.providence_monitor import LISTING_URL as PROVIDENCE_LISTING_URL
from agent.hoag_monitor import LISTING_URL as HOAG_LISTING_URL
from agent.john_muir_monitor import LISTING_URL as JOHN_MUIR_LISTING_URL

HEALTH_CHECK = {
    "beckers":    ("Becker's Payer",   {"web_url": "https://www.beckerspayer.com/", "feed_url": BECKERS_PAYER_FEED_URL}),
    # NOTE: KFF's 7-state web+feed display is PR #75 (open). When #75 merges, replace this
    # entry's kwargs with {"link_groups": STATE_LINK_GROUPS} from agent.kff_monitor.
    "kff":        ("KFF Health News",  {"web_url": "https://kffhealthnews.org/", "feed_url": KFF_FEED_URLS[0]}),
    "cigna":      ("Cigna Newsroom",   {"web_url": "https://newsroom.cigna.com/", "feed_url": CIGNA_FEED_URL}),
    "sutter":     ("Sutter Health",    {"web_url": "https://vitals.sutterhealth.org/", "feed_url": SUTTER_FEED_URL}),
    "uc_davis":   ("UC Davis Health",  {"web_url": "https://health.ucdavis.edu/news/", "feed_url": UC_DAVIS_FEED_URL}),
    "ucsd":       ("UCSD Health",      {"web_url": UCSD_LISTING_URL, "feed_url": UCSD_LISTING_URL}),
    "uci":        ("UCI Health",       {"web_url": UCI_HEALTH_LISTING_URL, "feed_url": UCI_HEALTH_LISTING_URL}),
    "ucla":       ("UCLA Health",      {"web_url": UCLA_HEALTH_LISTING_URL, "feed_url": UCLA_HEALTH_LISTING_URL}),
    "ucsf":       ("UCSF",             {"web_url": UCSF_LISTING_URL, "feed_url": UCSF_LISTING_URL}),
    "sharp":      ("Sharp Health",     {"web_url": SHARP_LISTING_URL, "feed_url": SHARP_LISTING_URL}),
    "scripps":    ("Scripps Health",   {"web_url": SCRIPPS_LISTING_URL, "feed_url": SCRIPPS_LISTING_URL}),
    "providence": ("Providence CA",    {"web_url": PROVIDENCE_LISTING_URL, "feed_url": PROVIDENCE_LISTING_URL}),
    "hoag":       ("Hoag Health",      {"web_url": "https://www.hoag.org/news/", "feed_url": HOAG_LISTING_URL}),
    "john_muir":  ("John Muir Health", {"web_url": JOHN_MUIR_LISTING_URL, "feed_url": JOHN_MUIR_LISTING_URL}),
}
