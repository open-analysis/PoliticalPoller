# -*- coding: utf-8 -*-

"""
Description: Configs for states that publish their candidate list as a
    document (PDF, XLSX or CSV) instead of an HTML table. Read by
    document_reader.py; checked by ./check_states.sh.

    Keys:
      state           Full state name
      landing_url     Page that links the current file (file names change
                      with every update in several states, so the link is
                      found fresh each run)
      link_pattern    Regex matched against each link's URL and text
      prefer          Words that make a link win (e.g. ["general"])
      document_url    A fixed file URL instead of landing_url/link_pattern
      documents       Several files for one state: a list of dicts with
                      any of the keys above (merged over the state's own)
      document_type   "pdf" / "xlsx" / "csv" when the URL doesn't say
      pdf_table_settings  pdfplumber table settings for PDFs without lines
      table_parser_config  election_table_parsers.parse_rows() options
                      (header_aliases, group_rows, name_parts, ...)
      requires_browser  Fetch the landing page and file in the Playwright
                      browser (sites that answer 403 to scripts)
      off_cycle_until "YYYY-MM-DD": no new list expected before then (see
                      election_site_configs.py)
      verification    "layout_observed" / "links_observed" (the landing page
                      and its links were seen, the file's columns were not) /
                      "url_only" (from the research notes; nothing seen)
      notes           Coverage and gaps

    Every config here is a starting point: run ./check_states.sh <site> and
    adjust header_aliases from the "headers seen" it reports.
LLM: claude-opus-5.5
"""

DOCUMENT_SITE_CONFIGS = {
    "md": {
        "state": "Maryland",
        "documents": [
            # The statewide page links one CSV per office plus this combined one.
            {"landing_url": "https://elections.maryland.gov/elections/2026/general_candidates/2026_GG_statewide_candidatelist.html",
             "document_url": None, "link_pattern": r"statewide_candidatelist\.csv$"},
            {"landing_url": "https://elections.maryland.gov/elections/2026/general_candidates/2026_GG_all_counties_candidatelist.html",
             "document_url": None, "link_pattern": r"all_?counties.*candidatelist\.csv$"},
        ],
        "table_parser_config": {
            # Maryland splits the name over two columns.
            "name_parts": ["first_name", "last_name"],
            "ignore_districts": ["State Of Maryland"],
            "header_aliases": {
                "candidate_name": ["candidate full name"],
                "first_name": ["candidate first name and middle name", "first name"],
                "last_name": ["candidate ballot last name and suffix", "last name"],
                "office": ["office name"],
                "district": ["contest run by district name and number", "district"],
                "party": ["office political party", "party"],
                "status": ["candidate status", "status"],
                "file_date": ["filing type and date", "filed"],
                "website": ["website"],
            },
        },
        # Parsed fine in the Dec 2026 check (373 statewide + 627 county rows);
        # nothing new until the 2028 lists are posted.
        "off_cycle_until": "2028-01-01",
        "verification": "layout_observed",
        "notes": (
            "The 2026 HTML pages have no <table> (each candidate is a block of labelled fields), "
            "but every page links CSV downloads (seen Dec 2026 for 2026_GG_*). This reads the "
            "combined CSVs. The URLs are for the 2026 general (now past); for 2028 replace 2026 with "
            "2028 in both once Maryland posts them. The CSV headers are the ones Maryland "
            "has used in past cycles and were not seen this time."
        ),
    },
    "me": {
        "state": "Maine",
        "landing_url": "https://www.maine.gov/sos/elections-voting/upcoming-elections",
        "link_pattern": r"candidate.*\.xlsx?$|candidates?\s+list",
        "prefer": ["general", "candidate"],
        "table_parser_config": {"group_rows": "office"},
        "verification": "url_only",
        "notes": "Maine posts an Excel candidates list per election. Municipal races are with town clerks.",
    },
    "ia": {
        "state": "Iowa",
        "landing_url": "https://sos.iowa.gov/elections/candidates",
        "link_pattern": r"candidate.*list.*\.pdf$|candidate list",
        "prefer": ["general", "all elections"],
        "table_parser_config": {"group_rows": "office"},
        "verification": "url_only",
        "notes": "The file name is versioned (\"..._1.pdf\"), so it is found from the landing page each run.",
    },
    "nc": {
        "state": "North Carolina",
        # ncsbe.gov/candidates builds its links with JavaScript (the Dec 2026
        # check found none), so the file is fetched directly from the State
        # Board's public data bucket. One CSV per election year.
        "document_url": "https://s3.amazonaws.com/dl.ncsbe.gov/Elections/2026/Candidate%20Filing/Candidate_Listing_2026.csv",
        "table_parser_config": {"header_aliases": {"candidate_name": ["name_on_ballot", "candidate name"],
                                                   "office": ["contest_name"], "party": ["party_candidate"],
                                                   "file_date": ["candidacy_dt"]}},
        "verification": "url_only",
        "notes": ("The State Board publishes Candidate_Listing_<year>.csv (all contests, county ones included) "
                  "under dl.ncsbe.gov/Elections/<year>/Candidate Filing/. The path and column names are from "
                  "past years, not seen this time. 2027 has municipal elections: switch to the 2027 file once "
                  "filing opens (July 2027)."),
    },
    "wy": {
        "state": "Wyoming",
        # This URL answered 404 in the Dec 2026 check: the page has moved. Find
        # the current candidate-list page on sos.wyo.gov/Elections and put it here.
        "landing_url": "https://sos.wyo.gov/Elections/State/Candidates.aspx",
        "link_pattern": r"Candidates.*\.pdf$",
        "prefer": ["general"],
        "table_parser_config": {"group_rows": "office"},
        "pdf_table_settings": {"vertical_strategy": "text", "horizontal_strategy": "text"},
        "verification": "url_only",
        "notes": "Primary/general candidate PDFs under /Elections/Docs/<year>/.",
    },
    "wi": {
        "state": "Wisconsin",
        "landing_url": "https://elections.wi.gov/candidate-tracking-reports",
        "link_pattern": r"candidate.*tracking.*\.pdf$|tracking by office",
        "prefer": ["office"],
        "table_parser_config": {"group_rows": "office"},
        "verification": "url_only",
        "notes": "\"Candidate Tracking by Office\" PDF. Local races are with county/municipal clerks.",
    },
    "co": {
        "state": "Colorado",
        # The landing page links an HTML list ("2026 General Election official
        # candidate list", generalCandidates.html), read as a document of kind
        # "html". Next state-run election with candidates: the 2028 primary.
        "off_cycle_until": "2028-01-01",
        "landing_url": "https://www.sos.state.co.us/pubs/elections/Candidates/CandidateHome.html",
        "link_pattern": r"candidate.*list|\.xlsx?$|\.pdf$",
        "prefer": ["general", "official"],
        "table_parser_config": {"group_rows": "office"},
        "verification": "url_only",
        "notes": "The official candidate list per cycle. County races are with county clerks.",
    },
    "ne": {
        "state": "Nebraska",
        # Found by the Dec 2026 state check on sos.nebraska.gov/elections:
        # ".../elections/2026/Final_Statewide_General_Candidate_Filing_List_9.11.26.pdf".
        "landing_url": "https://sos.nebraska.gov/elections",
        "link_pattern": r"Candidate_Filing_List.*\.pdf$",
        "prefer": ["final", "general"],
        "table_parser_config": {"group_rows": "office"},
        "off_cycle_until": "2028-01-01",
        "verification": "links_observed",
        "notes": ("Statewide filing lists as dated PDFs (newest date in the file name wins). The PDF's "
                  "columns have not been read; run ./check_states.sh ne."),
    },
    "nh": {
        "state": "New Hampshire",
        "landing_url": "https://www.sos.nh.gov/elections",
        "link_pattern": r"cumulative.*filings.*\.pdf$|filing period",
        "prefer": ["cumulative"],
        "table_parser_config": {"group_rows": "office"},
        "verification": "url_only",
        "notes": "Cumulative-filings PDFs with dated file names (newest date wins).",
    },
}


"""
Description: Returns a document state's config.
Param[in] site:     Key in DOCUMENT_SITE_CONFIGS, e.g. "md"
Param[out] config:  The config dict
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def get_document_site_config(site: str) -> dict:
    try:
        return DOCUMENT_SITE_CONFIGS[site]
    except KeyError:
        # County sub-sites of a county state (county_site_configs.py), e.g. "oh_franklin".
        try:
            import county_site_configs as _csc
        except ImportError:
            from PoliticalPoller import county_site_configs as _csc
        source = _csc.find_source(site)
        if source and source["kind"] == "document":
            return source["config"]
        raise ValueError(f"Unknown document site {site!r}. Known: {sorted(DOCUMENT_SITE_CONFIGS)}")
