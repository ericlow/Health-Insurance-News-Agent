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
from agent.kff_monitor import run_monitor as kff_run_monitor, STATE_LINK_GROUPS as KFF_STATE_LINK_GROUPS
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
from agent.covered_ca_monitor import run_monitor as covered_ca_run_monitor, LISTING_URL as COVERED_CA_LISTING_URL
from agent.healthcare_dive_monitor import run_monitor as healthcare_dive_run_monitor, FEED_URL as HEALTHCARE_DIVE_FEED_URL
from agent.calpers_monitor import run_monitor as calpers_run_monitor, LISTING_URL as CALPERS_LISTING_URL
from agent.uhg_monitor import run_monitor as uhg_run_monitor, LISTING_URL as UHG_LISTING_URL
from agent.pih_health_monitor import run_monitor as pih_health_run_monitor, LISTING_URL as PIH_HEALTH_LISTING_URL
from agent.scan_monitor import run_monitor as scan_run_monitor, LISTING_URL as SCAN_LISTING_URL
from agent.dmhc_monitor import run_monitor as dmhc_run_monitor, LISTING_URL as DMHC_LISTING_URL
from agent.aetna_monitor import run_monitor as aetna_run_monitor, LISTING_URL as AETNA_LISTING_URL
from agent.caloptima_monitor import run_monitor as caloptima_run_monitor, LISTING_URL as CALOPTIMA_LISTING_URL
from agent.city_of_hope_monitor import run_monitor as city_of_hope_run_monitor, LISTING_URL as CITY_OF_HOPE_LISTING_URL
from config import BECKERS_PAYER_FEED_URL

SOURCES = {
    "beckers":    {"label": "Becker's Payer",   "run": run_scrape,              "health_check": {"web_url": "https://www.beckerspayer.com/", "feed_url": BECKERS_PAYER_FEED_URL}},
    # KFF shows all 7 target states, each with its own web + feed link (AGE-197 / #75).
    "kff":        {"label": "KFF Health News",  "run": kff_run_monitor,         "health_check": {"link_groups": KFF_STATE_LINK_GROUPS}},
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
    "covered_ca": {"label": "Covered California", "run": covered_ca_run_monitor, "health_check": {"web_url": COVERED_CA_LISTING_URL, "feed_url": COVERED_CA_LISTING_URL}},
    "healthcare_dive": {"label": "Healthcare Dive (Payers)", "run": healthcare_dive_run_monitor, "health_check": {"web_url": "https://www.healthcaredive.com/topic/payers/", "feed_url": HEALTHCARE_DIVE_FEED_URL}},
    "calpers":    {"label": "CalPERS Newsroom", "run": calpers_run_monitor,     "health_check": {"web_url": CALPERS_LISTING_URL, "feed_url": CALPERS_LISTING_URL}},
    "uhg":        {"label": "UnitedHealth Group", "run": uhg_run_monitor,       "health_check": {"web_url": UHG_LISTING_URL, "feed_url": UHG_LISTING_URL}},
    "pih_health": {"label": "PIH Health",       "run": pih_health_run_monitor,  "health_check": {"web_url": PIH_HEALTH_LISTING_URL, "feed_url": PIH_HEALTH_LISTING_URL}},
    "scan":       {"label": "SCAN Health Plan", "run": scan_run_monitor,        "health_check": {"web_url": SCAN_LISTING_URL, "feed_url": SCAN_LISTING_URL}},
    "dmhc":       {"label": "DMHC Newsroom",    "run": dmhc_run_monitor,        "health_check": {"web_url": DMHC_LISTING_URL, "feed_url": DMHC_LISTING_URL}},
    "aetna":      {"label": "Aetna (CVS Health)", "run": aetna_run_monitor,     "health_check": {"web_url": AETNA_LISTING_URL, "feed_url": AETNA_LISTING_URL}},
    "caloptima":  {"label": "CalOptima Health",  "run": caloptima_run_monitor,  "health_check": {"web_url": CALOPTIMA_LISTING_URL, "feed_url": CALOPTIMA_LISTING_URL}},
    "city_of_hope": {"label": "City of Hope",    "run": city_of_hope_run_monitor, "health_check": {"web_url": CITY_OF_HOPE_LISTING_URL, "feed_url": CITY_OF_HOPE_LISTING_URL}},
}
