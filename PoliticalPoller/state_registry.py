# -*- coding: utf-8 -*-

"""
Description: One entry per state (plus DC) saying where its official
    candidate list lives and how far this project gets with it. It is the
    "which states are available" list that the state check
    (state_check.py) and the all-states run (run_all.py) walk, so a state
    is never forgotten just because nobody wrote a scraper for it yet.

    Fields per state:
      name          Full state name
      source_type   "html" (live HTML list), "document" (PDF/XLSX only),
                    "county" (decentralized; per-county lists), "unknown"
      landing_url   The official page that lists or links the candidate list
                    (from 2026_state_candidate_list_sources.md). The state
                    check fetches it for states with no scraper yet.
      election_site The key in election_site_configs.ELECTION_SITE_CONFIGS
                    when a scraper exists, else None
      document_site The key in document_site_configs.DOCUMENT_SITE_CONFIGS
                    when a PDF/XLSX reader exists, else None
      county_site   The key in county_site_configs.COUNTY_STATES for states
                    scraped county by county (TX, OH), else None
LLM: claude-opus-5.5
"""

STATES = {
    "AL": {"name": "Alabama", "source_type": "document", "landing_url": "https://www.sos.alabama.gov/alabama-votes/voter/election-information"},
    "AK": {"name": "Alaska", "source_type": "html", "landing_url": "https://www.elections.alaska.gov/candidates/", "election_site": "ak"},
    "AZ": {"name": "Arizona", "source_type": "html", "landing_url": "https://azsos.gov/elections"},
    "AR": {"name": "Arkansas", "source_type": "html", "landing_url": "https://www.sos.arkansas.gov/elections/for-candidates"},
    "CA": {"name": "California", "source_type": "document", "landing_url": "https://www.sos.ca.gov/elections/upcoming-elections"},
    "CO": {"name": "Colorado", "source_type": "document", "landing_url": "https://www.sos.state.co.us/pubs/elections/Candidates/CandidateHome.html", "document_site": "co"},
    "CT": {"name": "Connecticut", "source_type": "document", "landing_url": "https://portal.ct.gov/sots/election-services"},
    "DE": {"name": "Delaware", "source_type": "html", "landing_url": "https://elections.delaware.gov/candidates/candidatelist/", "election_site": "de"},
    "DC": {"name": "District of Columbia", "source_type": "unknown", "landing_url": "https://www.dcboe.org/candidates"},
    "FL": {"name": "Florida", "source_type": "html", "landing_url": "https://dos.elections.myflorida.com/candidates/", "election_site": "fl"},
    "GA": {"name": "Georgia", "source_type": "html", "landing_url": "https://sos.ga.gov/candidate-qualifying-elected-office"},
    "HI": {"name": "Hawaii", "source_type": "html", "landing_url": "https://elections.hawaii.gov/candidates/candidate-reports/"},
    "ID": {"name": "Idaho", "source_type": "html", "landing_url": "https://voteidaho.gov/candidate-filing/"},
    "IL": {"name": "Illinois", "source_type": "html", "landing_url": "https://www.elections.il.gov/ElectionOperations/CandidateOfficeFilingSearch.aspx", "election_site": "il"},
    "IN": {"name": "Indiana", "source_type": "document", "landing_url": "https://www.in.gov/sos/elections/candidate-information/"},
    "IA": {"name": "Iowa", "source_type": "document", "landing_url": "https://sos.iowa.gov/elections/candidates", "document_site": "ia"},
    "KS": {"name": "Kansas", "source_type": "html", "landing_url": "https://sos.ks.gov/elections/elections_upcoming_candidate.aspx", "election_site": "ks"},
    "KY": {"name": "Kentucky", "source_type": "html", "landing_url": "https://web.sos.ky.gov/CandidateFilings/", "election_site": "ky"},
    "LA": {"name": "Louisiana", "source_type": "html", "landing_url": "https://voterportal.sos.la.gov/candidateinquiry"},
    "ME": {"name": "Maine", "source_type": "document", "landing_url": "https://www.maine.gov/sos/elections-voting/upcoming-elections", "document_site": "me"},
    "MD": {"name": "Maryland", "source_type": "html", "landing_url": "https://elections.maryland.gov/elections/", "document_site": "md"},
    "MA": {"name": "Massachusetts", "source_type": "html", "landing_url": "https://www.sec.state.ma.us/divisions/elections/elections-and-voting.htm"},
    "MI": {"name": "Michigan", "source_type": "html", "landing_url": "https://www.michigan.gov/sos/elections"},
    "MN": {"name": "Minnesota", "source_type": "html", "landing_url": "https://candidates.sos.mn.gov/", "election_site": "mn"},
    "MS": {"name": "Mississippi", "source_type": "html", "landing_url": "https://sos.ms.gov/content/CandidateQualifying/default.aspx"},
    "MO": {"name": "Missouri", "source_type": "html", "landing_url": "https://s1.sos.mo.gov/candidatesonweb/", "election_site": "mo"},
    "MT": {"name": "Montana", "source_type": "html", "landing_url": "https://candidatefiling.mt.gov/candidatefiling/", "election_site": "mt"},
    "NE": {"name": "Nebraska", "source_type": "document", "landing_url": "https://sos.nebraska.gov/elections", "document_site": "ne"},
    "NV": {"name": "Nevada", "source_type": "html", "landing_url": "https://www.nvsos.gov/SOSCandidateServices/AnonymousAccess/CEFDSearchUU/CertCandList.aspx"},
    "NH": {"name": "New Hampshire", "source_type": "document", "landing_url": "https://www.sos.nh.gov/elections", "document_site": "nh"},
    "NJ": {"name": "New Jersey", "source_type": "document", "landing_url": "https://www.nj.gov/state/elections/"},
    "NM": {"name": "New Mexico", "source_type": "html", "landing_url": "https://candidateportal.servis.sos.state.nm.us/", "election_site": "nm"},
    "NY": {"name": "New York", "source_type": "document", "landing_url": "https://elections.ny.gov/election-information"},
    "NC": {"name": "North Carolina", "source_type": "document", "landing_url": "https://www.ncsbe.gov/candidates", "document_site": "nc"},
    "ND": {"name": "North Dakota", "source_type": "html", "landing_url": "https://vip.sos.nd.gov/", "election_site": "nd"},
    "OH": {"name": "Ohio", "source_type": "county", "landing_url": "https://www.ohiosos.gov/elections/", "county_site": "oh"},
    "OK": {"name": "Oklahoma", "source_type": "html", "landing_url": "https://filings.okelections.gov/", "election_site": "ok"},
    "OR": {"name": "Oregon", "source_type": "html", "landing_url": "https://secure.sos.state.or.us/orestar/CFSearchPage.do"},
    "PA": {"name": "Pennsylvania", "source_type": "html", "landing_url": "https://www.pa.gov/agencies/dos/programs/voting-and-elections/running-for-office"},
    "RI": {"name": "Rhode Island", "source_type": "html", "landing_url": "https://vote.sos.ri.gov/Candidates/CandidateSearch"},
    "SC": {"name": "South Carolina", "source_type": "html", "landing_url": "https://scvotes.gov/candidates/"},
    "SD": {"name": "South Dakota", "source_type": "html", "landing_url": "https://vip.sdsos.gov/", "election_site": "sd"},
    "TN": {"name": "Tennessee", "source_type": "document", "landing_url": "https://sos.tn.gov/elections"},
    "TX": {"name": "Texas", "source_type": "county", "landing_url": "https://www.sos.texas.gov/elections/candidates/index.shtml", "county_site": "tx"},
    "UT": {"name": "Utah", "source_type": "html", "landing_url": "https://vote.utah.gov/"},
    "VT": {"name": "Vermont", "source_type": "html", "landing_url": "https://sos.vermont.gov/elections/election-info-resources/candidates"},
    "VA": {"name": "Virginia", "source_type": "html", "landing_url": "https://www.elections.virginia.gov/casting-a-ballot/candidate-list/", "election_site": "va"},
    "WA": {"name": "Washington", "source_type": "html", "landing_url": "https://voter.votewa.gov/CandidateList.aspx", "election_site": "wa"},
    "WV": {"name": "West Virginia", "source_type": "document", "landing_url": "https://sos.wv.gov/elections"},
    "WI": {"name": "Wisconsin", "source_type": "document", "landing_url": "https://elections.wi.gov/candidate-tracking-reports", "document_site": "wi"},
    "WY": {"name": "Wyoming", "source_type": "document", "landing_url": "https://sos.wyo.gov/Elections/", "document_site": "wy"},
}

for _abbr, _entry in STATES.items():
    _entry.setdefault("election_site", None)
    _entry.setdefault("document_site", None)
    _entry.setdefault("county_site", None)
    _entry["abbr"] = _abbr


"""
Description: Looks a state up by postal code, full name, or election-site
    key ("mn", "MN", "Minnesota" all give Minnesota's entry).
Param[in] value:   Postal code, name, or site key
Param[out] entry:  The state's dict (with "abbr"), or None
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def find_state(value: str):
    if not value:
        return None
    key = value.strip()
    if key.upper() in STATES:
        return STATES[key.upper()]
    for entry in STATES.values():
        if entry["name"].lower() == key.lower() or key.lower() in (
                entry.get("election_site"), entry.get("document_site"), entry.get("county_site")):
            return entry
    return None


"""
Description: The states that have a scraper of some kind (an HTML
    election-site config, a document reader, or county-by-county sources).
    A county state counts as soon as it is set up, even before its first
    county is configured; the state check reports its county coverage.
Param[out] entries:  List of state dicts, in postal-code order
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def available_states() -> list:
    return [s for _, s in sorted(STATES.items())
            if s.get("election_site") or s.get("document_site") or s.get("county_site")]


def scraper_key(entry: dict):
    """The site key a state's scraper runs under, or None."""
    return entry.get("election_site") or entry.get("document_site") or entry.get("county_site")


"""
Description: The config of any scraper site key: an HTML election site, a
    document site, or a county sub-site. None for county-state keys
    ("tx") and unknown keys.
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def site_config(key: str):
    from election_site_configs import ELECTION_SITE_CONFIGS
    from document_site_configs import DOCUMENT_SITE_CONFIGS
    import county_site_configs
    if key in ELECTION_SITE_CONFIGS:
        return ELECTION_SITE_CONFIGS[key]
    if key in DOCUMENT_SITE_CONFIGS:
        return DOCUMENT_SITE_CONFIGS[key]
    source = county_site_configs.find_source(key)
    return source["config"] if source else None


"""
Description: The off_cycle_until date of a site when it is still in the
    future, else None.
Param[in] key:    Scraper site key
Param[in] today:  ISO date string to compare against (default: today)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def off_cycle_until(key: str, today: str = None):
    from datetime import date
    config = site_config(key) or {}
    until = config.get("off_cycle_until")
    today = today or date.today().isoformat()
    return until if until and today < until else None
