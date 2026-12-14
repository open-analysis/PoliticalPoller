# -*- coding: utf-8 -*-

"""
Description: Per-site crawl/parse configuration for ElectionSpider and for
    the Playwright-based government-site fetchers in site_reader.py.

Unlike news sites, government election sites split cleanly into two
groups that need different handling:

  - Plain HTML sites with no meaningful bot protection: ElectionSpider
    (a regular Scrapy spider) can crawl these directly. Set
    "requires_browser": False.

  - Sites that gate access behind a CAPTCHA/bot-protection challenge (like
    Minnesota's), where a plain HTTP client gets blocked outright. These
    need the browser-automation path in site_reader.py
    (fetch_soup_persistent_browser) instead of Scrapy's downloader. Set
    "requires_browser": True -- ElectionSpider will refuse to crawl these
    itself and point to run_election_spider() in site_reader.py, which
    routes them correctly.

Either way, the actual table parsing is shared (see
election_table_parsers.py) via "table_parser" / "table_parser_config".
LLM: claude-sonnet-5
"""

# Config keys beyond the parser settings:
#   verification  "layout_observed": the live page's column headers were read
#                 and the config was checked against them.
#                 "url_only": the URL comes from 2026_state_candidate_list_sources.md
#                 and the table layout is ASSUMED. Run probe_site.py on it
#                 before trusting its output.
#   notes         what the list covers, and known gaps (paging, postbacks,
#                 election IDs still to pick).
#   ready_selector  (optional, browser-path sites) CSS selector only the real
#                 results page contains (default "table"); it is how the
#                 browser fetcher knows a manually-solved CAPTCHA has cleared.
#   pagination_hint_regex  (optional) regex with two groups (total items,
#                 total pages); ElectionSpider warns when a page says there
#                 are more pages than it fetched, so missing rows are never
#                 silent.
#   page_size     (optional) {"select": <CSS for the grid's page-size dropdown>,
#                 "value": <its "All" option>}; ElectionSpider first posts that
#                 choice so one response holds every row (see
#                 ElectionSpider._page_size_request()).
#   election_select (optional) {"param": "e"}: read the page's election
#                 dropdown and move every start URL to the next upcoming
#                 election (election_select.py), so configs don't go stale.
#   off_cycle_until (optional) "YYYY-MM-DD": the site has no election with
#                 candidate filing before this date; the state check doesn't
#                 count its between-cycles answers as failures and the
#                 all-states run skips it until then.
#   browser_downloads (optional, with requires_browser) list of {"name",
#                 "click": CSS of a download link, "label": the link's text
#                 (for the manual instructions), "parser": parse_delimited()
#                 config}: the list comes as files behind postback links (MN).
#                 When the automatic download gets stuck, a headed run prints
#                 manual steps and picks up files saved by hand in
#                 data/manual_downloads/<site>/<name>.txt.
#   block_markers (optional) case-insensitive substrings that mark this site's
#                 bot-protection page (default "captcha", "radware").
#   postback_paging  (optional) {} or {"pager_selector": CSS, "max_pages": N};
#                 ElectionSpider walks the grid's numbered pager links by
#                 postback, one page at a time (Telerik RadGrid / GridView).
#   follow_links  (optional) {"pattern": URL regex, "text_pattern": link-text
#                 regex, "exclude": URL regex}; links on a start page that
#                 match are crawled and parsed too (index pages, one level).
VERIFICATION_LEVELS = ("layout_observed", "links_observed", "url_only")

# Washington: county filter ids are the alphabetical position of the county
# in the site's own dropdown (17 = King, 18 = Kitsap, 27 = Pierce, 28 = San
# Juan were seen in live URLs); 33 is "State". e=898 is the 2026 primary
# (seen live); e=899 is the 2026 general per the research notes.
WA_GENERAL_ELECTION_ID = 899
WA_COUNTY_IDS = range(1, 41)

# Kentucky's candidate pages are one page per office category (?id=N); ids
# 3 (U.S. Senator), 11 (State Senator), 13 (Commonwealth's Attorney),
# 14 (Supreme Court) and 23 (a ballot amendment) were seen live.
KY_CATEGORY_IDS = range(1, 28)


def _bpro_config(state: str, host: str, urls: list, notes: str, verification: str, param: str = "eid",
                 **extra) -> dict:
    """The Dakota/Montana/New Mexico candidate lists share one ASP.NET
    CandidateList.aspx design (likely one vendor), so one parser config
    covers them. South Dakota's was observed live with these columns:
    Contest | Name | Party | Petition Filing Date | District/County |
    Ballot Order | Mailing Address."""
    return {
        "state": state,
        "allowed_domains": [host],
        "start_urls": urls,
        "requires_browser": False,
        "table_parser": "header_table",
        "table_parser_config": {},
        # Telerik RadGrid paged by postback ("380 items in 4 pages" on Montana).
        "postback_paging": {},
        "pagination_hint_regex": r"(\d+)\s+items?\s+in\s+(\d+)\s+pages?",
        # The page's election dropdown lists every election with its date, so
        # the next upcoming one is picked each run (election_select.py).
        "election_select": {"param": param},
        "verification": verification,
        "notes": notes,
        **extra,
    }


ELECTION_SITE_CONFIGS = {
    "mn": {
        "state": "Minnesota",
        "allowed_domains": ["candidates.sos.mn.gov"],
        "start_urls": ["https://candidates.sos.mn.gov/"],
        # Bot-protected (Radware/perfdrive): only the persistent browser gets in.
        "requires_browser": True,
        # Seen Dec 2026: the start page is a search FORM, not a list. Its layout
        # is built from <table>s, so "table" can't mean "the page has loaded";
        # wait for the download link instead.
        "ready_selector": "#ctl00_ContentPlaceHolder1_lbStateMediaFile",
        # The full lists are "Downloadable Text Files" behind __doPostBack links:
        # semicolon-separated ASCII, no header row, layout published at
        # /Media/MediaFileFormat.txt (read Nov 2026; the site says it may change
        # until election day). Column indexes below are 0-based.
        "browser_downloads": [
            {
                "name": "federal_state_county",
                "click": "#ctl00_ContentPlaceHolder1_lbStateMediaFile",
                "label": "Candidate Filings - Federal, State, and County Offices",
                # 1 Office ID; 2 Candidate Name; 3 Office ID; 4 Office Title; 5 County ID
                # (88 = statewide or multi-county); 6 Party Abbreviation; 7-10 residence;
                # 11-14 campaign address; 15 phone; 16 website; 17 email; 18-20 running mate.
                "parser": {"delimiter": ";", "columns": {"candidate_name": 1, "office": 3, "party": 5,
                                                         "website": 15},
                           "county_id_column": 4, "county_ids": "MN", "statewide_county_ids": ["88"],
                           "office_level": "State & Federal", "office_level_county": "County"},
            },
            {
                "name": "local",
                "click": "#ctl00_ContentPlaceHolder1_lbLocalMediaFile",
                "label": "Candidate Filings - Local Offices (Municipal, School District, and Hospital District)",
                # 1 Office Code; 2 Candidate Name; 3 Office ID; 4 Office Title; 5 County ID;
                # 6 MCD FIPS; 7 School District Number; 8 Party (always NP); 9-16 addresses;
                # 17 phone; 18 website; 19 email.
                "parser": {"delimiter": ";", "columns": {"candidate_name": 1, "office": 3, "party": 7,
                                                         "website": 17},
                           "county_id_column": 4, "county_ids": "MN", "statewide_county_ids": ["88"],
                           "office_level": "Local"},
            },
        ],
        # The old results-page parser, kept for a results page saved by hand.
        "table_parser": "colspan_hierarchy",
        "table_parser_config": {},
        "verification": "layout_observed",
        "notes": ("Bot-protected (CAPTCHA); run through the browser path (solve once with --headed). "
                  "Reads the two downloadable files: federal/state/county offices and local offices "
                  "(municipal, school district, hospital district). County and local races are scoped to "
                  "their county like Texas and Ohio. The file layout lists \"Office ID\" twice (fields 1 "
                  "and 3); if field 1 turns out to be a candidate ID, map it to filer_id."),
    },

    # ------------------------------------------------------------------
    # Open state sites (no bot protection known). All use header_table, which
    # finds columns by header text.
    # ------------------------------------------------------------------
    "wa": {
        "state": "Washington",
        "allowed_domains": ["voter.votewa.gov"],
        # One URL per election (e=), optionally filtered to a county (c=);
        # the county pages add county and local races (and PCOs).
        "start_urls": (
            [f"https://voter.votewa.gov/CandidateList.aspx?e={WA_GENERAL_ELECTION_ID}"]
            + [f"https://voter.votewa.gov/CandidateList.aspx?e={WA_GENERAL_ELECTION_ID}&c={c}"
               for c in WA_COUNTY_IDS]
        ),
        "requires_browser": False,
        "table_parser": "header_table",
        "table_parser_config": {},
        # The grid shows "215 items in 3 pages" and pages 100 rows at a time
        # through an ASP.NET postback this spider does not perform.
        "pagination_hint_regex": r"(\d+)\s+items?\s+in\s+(\d+)\s+pages?",
        # Walk the grid's numbered pager links by postback (ElectionSpider.
        # _next_page_request); the hint above then only fires if that fails.
        "postback_paging": {},
        # The election dropdown lists every election with its date ("GENERAL
        # 2027 (11/02/2027) (General)" = 906, "PRIMARY 2027 (08/03/2027)" = 905,
        # seen Dec 2026); the next upcoming primary/general is picked each run
        # and every URL's e= is rewritten to it.
        "election_select": {"param": "e"},
        "verification": "layout_observed",
        "notes": (
            "Columns (seen on the e=898/899 pages): District Type, District, Race, Term Type, "
            "Term Length, Name, Mailing Address, Email, Phone, Filing Date, Party Preference. "
            "The configured e= is only a starting point: election_select moves every URL to the next "
            "upcoming election (PRIMARY 2027, e=905, as of Dec 2026). A county page with no races "
            "for that election shows the grid with no rows (NONE_FILED in the state check)."
        ),
    },
    "ok": {
        "state": "Oklahoma",
        "allowed_domains": ["filings.okelections.gov"],
        # /ViewCandidates/<filing start><filing end>/<county code>/<office filter>;
        # county 99 = all counties, which includes county offices.
        "start_urls": ["https://filings.okelections.gov/ViewCandidates/2026040120260403/99/all"],
        "requires_browser": False,
        "table_parser": "header_table",
        "table_parser_config": {},
        "verification": "url_only",
        "notes": (
            "URL pattern from the research notes and a Wikipedia citation. In Dec 2026 both this URL "
            "and the site's home page refused an automated fetch (client error), so the portal may "
            "block non-browser clients. If ./check_states.sh ok reports HTTP_ERROR/BLOCKED/NO_TABLES, "
            "re-run it with --browser-fallback; if that parses, set requires_browser=True. The path "
            "holds the filing period (YYYYMMDDYYYYMMDD), so each cycle needs the new dates."
        ),
    },
    "ky": {
        "state": "Kentucky",
        "allowed_domains": ["web.sos.ky.gov"],
        # Statewide filings (one page per office category) plus the separate
        # county-clerk filings page, all on one domain.
        "start_urls": (
            [f"https://web.sos.ky.gov/CandidateFilings/default.aspx?id={i}" for i in KY_CATEGORY_IDS]
            + ["https://web.sos.ky.gov/CandidateFilings/countyfilings.aspx"]
        ),
        "requires_browser": False,
        "table_parser": "header_table",
        # Ballot amendments appear as "candidates" named Yes/No.
        "table_parser_config": {"skip_office_patterns": [r"constitutional amendment", r"ballot question"]},
        "verification": "layout_observed",
        "notes": (
            "Columns: Name / Running Mate, POBox Address / Email, Office, District/Division, Party, "
            "Date Filed. ?id=N is an office category, not an election; ids that do not exist return "
            "an empty list. countyfilings.aspx is a postback form (pick a county) and may return "
            "nothing to a plain GET."
        ),
    },
    "fl": {
        "state": "Florida",
        "allowed_domains": ["dos.elections.myflorida.com"],
        "start_urls": ["https://dos.elections.myflorida.com/candidates/CanList.asp?elecid=20281107-GEN"],
        "requires_browser": False,
        "table_parser": "header_table",
        # Seen live (Dec 2026): one table per office, the office name is a bold
        # line BEFORE each table, columns "Candidate | Status | Primary | General"
        # (U.S. Representative adds "District"), and the name cell reads
        # "Moody, Ashley (REP), Incumbent" with a CanDetail.asp?account=N link.
        "table_parser_config": {
            "group_rows": "office",
            # Nearest text-bearing heading-like element before each table. Broader
            # than <b>/<strong> because the Dec 2026 check found 867 candidates
            # but no offices: the candidate tables are nested in a layout table,
            # so the heading may be a plain <td>/<font> cell.
            "office_heading_xpath": ("preceding::*[self::b or self::strong or self::font or self::h2 or "
                                     "self::h3 or self::h4 or self::caption or self::td or self::th]"
                                     "[normalize-space()][not(.//table)][1]"),
            "party_in_name": True,
            "filer_id_href_regex": r"account=(\d+)",
        },
        "verification": "layout_observed",
        "notes": (
            "Federal, statewide and legislative races only; county races are with the 67 county "
            "Supervisors of Elections. Status is Elected/Defeated/Qualified etc. The office heading "
            "is outside each table (office_heading_xpath). Pointed at the 2028 general (20281107-GEN): "
            "Florida candidates appear on the list as soon as they open a campaign account, long "
            "before qualifying, so this is where new candidates show up. The 2026 list is "
            "20261103-GEN."
        ),
    },
    "mo": {
        "state": "Missouri",
        "allowed_domains": ["s1.sos.mo.gov"],
        "start_urls": ["https://s1.sos.mo.gov/candidatesonweb/displaycandidatesplacement.aspx"],
        "requires_browser": False,
        "table_parser": "header_table",
        # Seen live (Dec 2026, "Certified Candidate List", 2026 Primary): one
        # table per office+party, the office an <h3> above it and the party an
        # italic label above it; columns Name | Mailing Address | Random Number |
        # Date Filed. A summary table (Offices | Republican | ...) comes first.
        "table_parser_config": {
            "group_rows": "office",
            "office_heading_xpath": "preceding::h3[1]",
            "party_heading_xpath": "preceding::*[self::i or self::em][1]",
        },
        # Next statewide filing opens Feb 2028; until then the page keeps showing
        # the 2026 primary, which still parses (510 rows in the Dec 2026 check).
        "off_cycle_until": "2028-01-01",
        "verification": "layout_observed",
        "notes": (
            "Plain GET shows the site's current default election (the 2026 PRIMARY at last check; "
            "the page links a 'List of Offices' with election code 750006905). The general list may "
            "need the election chosen on the office-list page. The heading tags were read from a "
            "text rendering, so confirm with ./check_states.sh mo."
        ),
    },
    "il": {
        "state": "Illinois",
        "allowed_domains": ["www.elections.il.gov"],
        # ElectionID is the site's own token for the 11/3/2026 GENERAL ELECTION,
        # taken from the link on CandidateOfficeFilingSearch.aspx. The bare
        # CandidateList.aspx (no ElectionID) returns the site's error page with
        # HTTP 200, which is why the old config silently yielded 0 records.
        "start_urls": ["https://www.elections.il.gov/ElectionOperations/CandidateList.aspx?ElectionID=sejIrI%2bQmww%3d"],
        "requires_browser": False,
        "table_parser": "header_table",
        # The Name cell also holds the mailing address after <br> tags on some lists.
        "table_parser_config": {"name_first_line": True},
        # The grid shows 10 rows per page; "All" (32767) returns every row at once.
        "page_size": {"select": "select[id$='_PageSize']", "value": "32767"},
        "verification": "layout_observed",
        "notes": (
            "Columns: Name, Write-In, Objection Pending, Office, Party, File Date, Status. "
            "The election is chosen by the ElectionID token in the URL (general 11/3/2026 = 559 "
            "filings at last check; the 4/6/2027 consolidated election has its own ID). The ID "
            "looks like an encrypted token and may change; if the result is 0 records or the "
            "wrong election, get the current link from CandidateOfficeFilingSearch.aspx. Party is "
            "blank for nonpartisan/local offices. The Write-In column is captured as `write_in`."
        ),
    },
    "ak": {
        "state": "Alaska",
        "allowed_domains": ["www.elections.alaska.gov"],
        "start_urls": ["https://www.elections.alaska.gov/candidates/?election=26gen"],
        "requires_browser": False,
        "table_parser": "header_table",
        "table_parser_config": {},
        # No state-run election until the 2028 primary; between cycles the page
        # shows no table for a past election (seen Dec 2026), which is expected.
        # Switch to ?election=28prim once Alaska posts it.
        "off_cycle_until": "2028-01-01",
        "verification": "url_only",
        "notes": (
            "Seen Dec 2026: for an election that has already happened the page shows no candidate "
            "table at all (\"The election you selected has already occurred\" plus a link to "
            "results), so 26gen now parses to 0 by design. The next ids follow the pattern 28prim / "
            "28gen. Candidates are populated from a selected election, possibly by JavaScript; if a "
            "current election also shows no <table>, set requires_browser=True. State offices only."
        ),
    },
    # Found by the Dec 2026 state check: Kansas's elections landing page links a
    # "Candidate List" page. Columns not seen yet.
    "ks": {
        "state": "Kansas",
        "allowed_domains": ["sos.ks.gov"],
        "start_urls": ["https://sos.ks.gov/elections/elections_upcoming_candidate.aspx"],
        "requires_browser": False,
        "table_parser": "header_table",
        "table_parser_config": {"group_rows": "office"},
        "verification": "links_observed",
        "notes": ("Linked as \"Candidate List\" from sos.ks.gov's elections pages (Dec 2026 check). Its "
                  "layout has not been read; run ./check_states.sh ks and adjust header_aliases."),
    },
    # Maryland moved to document_site_configs.py: its list pages have no
    # <table> (each candidate is a block of labelled fields) but link CSVs.
    "va": {
        "state": "Virginia",
        "allowed_domains": ["www.elections.virginia.gov"],
        # The index page lists the current election's lists ("2026 November All
        # Offices Candidate List", "... Federal Offices ...", "... Local Offices
        # ...", seen Dec 2026); following them means a new election's lists are
        # picked up without a config change.
        "start_urls": ["https://www.elections.virginia.gov/casting-a-ballot/candidate-list/"],
        "follow_links": {
            "pattern": r"/casting-a-ballot/candidate-list/[^/]+-(all|local)-offices/?$",
            "text_pattern": r"candidate list",
        },
        "requires_browser": False,
        "table_parser": "header_table",
        "table_parser_config": {"group_rows": "office"},
        "verification": "url_only",
        "notes": (
            "The index page was read (Dec 2026); its links are to /candidate-list/<election>-all-offices/ "
            "(and -federal-offices/, -local-offices/). The list pages themselves refused an automated "
            "fetch (client error), so they may be bot-protected: if ./check_states.sh va reports "
            "BLOCKED/HTTP_ERROR on them, set requires_browser=True. A one-off special election is "
            "posted as an .xlsx instead. Earlier report of a numeric 'party' column is unresolved."
        ),
    },
    "de": {
        "state": "Delaware",
        "allowed_domains": ["elections.delaware.gov"],
        "start_urls": ["https://elections.delaware.gov/candidates/candidatelist/genl_fcddt_2026.html"],
        "requires_browser": False,
        "table_parser": "header_table",
        # Seen live (Dec 2026): one table, columns Office | County | Party |
        # Candidate | Status | Filed; the Candidate cell also holds the mailing
        # address and the campaign website.
        "table_parser_config": {"name_first_line": True, "website_in_name_cell": True},
        # No state election until 2028 (the 2028 list will be genl_fcddt_2028.html).
        # The Dec 2026 check got Delaware's firewall page ("Request Rejected")
        # instead of the list; if --browser-fallback parses it, set
        # requires_browser=True.
        "off_cycle_until": "2028-01-01",
        "verification": "layout_observed",
        "notes": (
            "The statewide list includes county offices; an Excel version (same name, .xlsx) also "
            "exists. Next cycle: genl_fcddt_2028.html (and prim_fcddt_2028.html for the primary)."
        ),
    },
    "mt": _bpro_config(
        "Montana", "candidatefiling.mt.gov",
        ["https://candidatefiling.mt.gov/candidatefiling/CandidateList.aspx?e=450002928"],
        "e=450002928 is the FEDERAL PRIMARY 2026 (seen Dec 2026: title \"FEDERAL PRIMARY 2026 "
        "Candidate List\", 380 items in 4 pages, columns Status, District Type, District, Race, Term "
        "Type, Term Length, Name, Mailing Address, Email/Web Address, Phone, Filing Date, Party "
        "Preference, Ballot Order, Status). The election dropdown also offers FEDERAL GENERAL 2026 "
        "(11/03/2026); its e= value was not visible -- ./check_states.sh mt lists it. County races "
        "are with county election administrators.",
        "layout_observed", param="e", off_cycle_until="2028-01-01"),
    "nd": _bpro_config(
        "North Dakota", "vip.sos.nd.gov",
        ["https://vip.sos.nd.gov/candidatelist.aspx?eid=346"],
        "eid=346 is the 2026 primary (seen Dec 2026: \"2026 Primary Election Contest/Candidate List\", "
        "columns Jurisdiction, District, Contest, Candidate). The general-election eid still needs to be "
        "found (./check_states.sh nd lists the election choices). Includes county and city races.",
        "layout_observed"),
    "sd": _bpro_config(
        "South Dakota", "vip.sdsos.gov",
        ["https://vip.sdsos.gov/candidatelist.aspx?eid=774"],
        "eid=774 is the 2026 general (confirmed: page title \"2026 General Election Candidate List\"; "
        "columns Contest, Name, Party, Petition Filing Date, District/County, Ballot Order, Mailing "
        "Address). eid=773 is the primary. County races are with county auditors.",
        "layout_observed"),
    "nm": _bpro_config(
        "New Mexico", "candidateportal.servis.sos.state.nm.us",
        ["https://candidateportal.servis.sos.state.nm.us/CandidateList.aspx?eid=2911&cty=99"],
        "eid=2911 is the 2026 primary (seen Dec 2026: \"2026 Primary Election Contest/Candidate "
        "List\"; columns Contest, Contest, District, Filing County, Name, First/Middle/Last Name, Party, "
        "addresses, Email, Website, Filing Date/Time, Ballot Order, Status, DistrictType). cty=99 is "
        "all counties. The general-election eid still needs to be found. The page also offers "
        "Excel/CSV exports.",
        "layout_observed"),

    # Example second site, shown as a template for adding an open (i.e.
    # not bot-protected) state or county site with a flat candidate table.
    "example_open_state": {
        "state": "Example State",
        "allowed_domains": ["elections.example.gov"],
        "start_urls": ["https://elections.example.gov/candidates/2026"],
        "requires_browser": False,
        "verification": "url_only",
        "notes": "Template for adding a state with a flat candidate table; not a real site.",
        "table_parser": "simple_table",
        "table_parser_config": {
            "row_selector": "table.candidate-list tr",
            "name_selector": "td.candidate-name::text",
            "office_selector": "td.office::text",
            "party_selector": "td.party::text",
            "website_selector": "td.website a::attr(href)",
            "file_date_selector": "td.filed-date::text",
            # If the site shows a candidate/filer ID, add it -- it is the
            # only reliable way to tell same-named people apart:
            # "filer_id_selector": "td.filer-id::text",
        },
    },
}


def get_election_site_config(site: str) -> dict:
    try:
        return ELECTION_SITE_CONFIGS[site]
    except KeyError:
        # County sub-sites of a county state (county_site_configs.py), e.g. "tx_harris".
        try:
            import county_site_configs as _csc
        except ImportError:
            from PoliticalPoller import county_site_configs as _csc
        source = _csc.find_source(site)
        if source and source["kind"] == "html":
            return source["config"]
        if site in _csc.COUNTY_STATES:
            raise ValueError(
                f"{site!r} is a county state (county_site_configs.py): its counties are separate "
                f"sources. Sync it with ./sync_candidates.sh -s {site}; check it with "
                f"./check_states.sh {site}; probe one county with ./probe_site.sh {site}_<county>."
            )
        try:
            from document_site_configs import DOCUMENT_SITE_CONFIGS
        except ImportError:
            from PoliticalPoller.document_site_configs import DOCUMENT_SITE_CONFIGS
        if site in DOCUMENT_SITE_CONFIGS:
            raise ValueError(
                f"{site!r} is a document state (document_site_configs.py), not an HTML election "
                f"site. Use ./check_states.sh {site} to check it, or ./sync_candidates.sh -s {site}."
            )
        raise ValueError(
            f"Unknown election site {site!r}. Add a config for it in "
            f"election_site_configs.py. Known sites: "
            f"{sorted(ELECTION_SITE_CONFIGS)}"
        )