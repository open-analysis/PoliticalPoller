# -*- coding: utf-8 -*-

"""
Description: Configs for states whose candidate lists are kept county by
    county instead of in one statewide list: Texas (254 counties) and Ohio
    (88 county boards of elections).

    A "county state" is scraped as many small sources merged into ONE
    candidate store per state (data/candidates_tx.json, ..._oh.json):

      statewide  optional state-run list for state/federal offices
                 (an HTML election site or a document)
      counties   one source per county, each an HTML election site or a
                 document (PDF/XLSX/CSV) -- the same two readers every other
                 state uses, so nothing about parsing is county-specific

    Every source gets a sub-site key, "<state>_<county>" ("tx_harris",
    "oh_franklin", "tx_statewide"). get_election_site_config() and
    get_document_site_config() resolve these keys too, so each county can
    be scraped, probed and checked on its own (./sync_candidates.sh is
    still run on the whole state: -s tx).

    Where the counties are listed
    -----------------------------
    county_data/<state>.csv has EVERY county (from the Census FIPS list),
    one row each, so coverage is always measured against the full set:

      county_key    slug used in sub-site keys (fort_bend, de_witt)
      county        "Harris County"
      fips          5-digit county FIPS code
      kind          "document", "html", or blank (= not configured yet)
      landing_url   document: page that links the current candidate file
      start_url     html: the candidate-list page (";"-separated if several);
                    document: a fixed file URL instead of landing_url
      link_pattern  document: regex picking the file link on landing_url
      prefer        document: ";"-separated words that make a link win
      verification  layout_observed / links_observed / url_only
      notes         free text

    Adding a county that needs nothing unusual is a one-row CSV edit (no
    code). Anything the CSV can't say (header_aliases, group_rows, PDF table
    settings, requires_browser) goes in COUNTY_OVERRIDES below, keyed by the
    sub-site key, and is merged over the CSV row.

    Office scope
    ------------
    The same statewide race (Governor, U.S. Senator) shows up on every
    county's list; a county race (County Judge, Constable Pct. 1) exists in
    every county but is a different race in each. county_runner.py uses
    STATEWIDE_OFFICE_PATTERNS to tell them apart: matching offices keep
    their name and merge across counties; everything else is renamed
    "<County>: <office>" and its candidates are kept apart per county, so
    two different "John Smith"s running for constable in two counties
    never merge into one person.
LLM: claude-opus-5.5
"""

import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
COUNTY_DATA_DIR = os.path.join(HERE, "county_data")

# Offices that are NOT county-scoped (federal, statewide, and multi-county
# state districts). Regexes, case-insensitive, matched with re.search.
_COMMON_MULTI_COUNTY = [
    r"\bpresident\b", r"\bu\.?\s?s\.?\b", r"\bunited states\b", r"\bcongress", r"\bgovernor\b",
    r"\blieutenant governor\b", r"\battorney general\b", r"\bsecretary of state\b",
    r"\bstate (senator|senate|representative|rep\.?)\b", r"\bstate board of education\b",
    # Not a bare "justice": Texas's Justice of the Peace is a county precinct office.
    r"\bsupreme court\b", r"\bcourt of appeals?\b",
]

COUNTY_STATES = {
    "tx": {
        "state": "Texas",
        "postal": "TX",
        "csv": "tx.csv",
        # SOS list of every county's election officials, with links to their
        # websites; county_discovery.py matches counties to it.
        "directory_url": "https://www.sos.state.tx.us/elections/voter/county.shtml",
        # The Secretary of State's TEAM system lists qualified candidates for
        # federal, statewide and district offices (party primaries are filed
        # with the parties; county offices with each county).
        "statewide": {
            "kind": "html",
            "config": {
                "allowed_domains": ["candidate.texas-election.com"],
                "start_urls": ["https://candidate.texas-election.com/Elections/getQualifiedCandidatesInfo.do"],
                "requires_browser": False,
                "table_parser": "header_table",
                "table_parser_config": {"group_rows": "office"},
                "verification": "url_only",
                "notes": ("Texas SOS TEAM qualified-candidates page. It may need an election chosen in a "
                          "form; if ./check_states.sh tx reports EMPTY/NO_TABLES for tx_statewide, set "
                          "requires_browser or point start_urls at the election's results page."),
            },
        },
        "statewide_office_patterns": _COMMON_MULTI_COUNTY + [
            r"\brailroad commission", r"\bcomptroller\b", r"\bcommissioner of (the )?general land office\b",
            r"\bcommissioner of agriculture\b", r"\bcourt of criminal appeals\b",
            r"\bdistrict judge\b", r"\bdistrict attorney\b", r"\bjudicial district\b",
        ],
    },
    "oh": {
        "state": "Ohio",
        "postal": "OH",
        "csv": "oh.csv",
        "directory_url": "https://www.ohiosos.gov/elections/elections-officials/county-boards-of-elections-directory/",
        # Statewide candidates file with the Secretary of State, but Ohio's
        # site had no candidate list on its elections page in Dec 2026, so the
        # county boards (which list every race on their ballots) are the source.
        "statewide": None,
        "statewide_office_patterns": _COMMON_MULTI_COUNTY + [
            r"\bauditor of state\b", r"\btreasurer of state\b", r"\bstate central committee\b",
            r"\bboard of education\b.*\bstate\b",
        ],
    },
}

# Per-county settings the CSV can't express, merged over the CSV row's
# config. Keyed by sub-site key.
COUNTY_OVERRIDES = {
    # "tx_harris": {"table_parser_config": {"group_rows": "office", "header_aliases": {...}}},
}


def sub_site_key(state_key: str, county_key: str) -> str:
    return f"{state_key}_{county_key}"


def _split(value: str) -> list:
    return [v.strip() for v in (value or "").split(";") if v.strip()]


"""
Description: Reads a county state's CSV.
Param[in] state_key:  "tx" or "oh"
Param[out] rows:      List of dicts, one per county, in CSV order
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def load_counties(state_key: str) -> list:
    meta = COUNTY_STATES[state_key]
    with open(os.path.join(COUNTY_DATA_DIR, meta["csv"]), encoding="utf-8", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


"""
Description: Builds the scraper config for one county row: an
    election-site config (kind "html") or a document config (kind
    "document"), with COUNTY_OVERRIDES merged over it.
Param[in] state_key:  "tx" / "oh"
Param[in] row:        A load_counties() row
Param[out] (kind, config) -- kind None when the county isn't configured
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def county_config(state_key: str, row: dict):
    meta = COUNTY_STATES[state_key]
    kind = row.get("kind") or None
    key = sub_site_key(state_key, row["county_key"])
    if kind not in ("html", "document"):
        return None, None
    common = {"state": meta["state"], "county": row["county"], "fips": row["fips"],
              "verification": row.get("verification") or "url_only", "notes": row.get("notes", "")}
    if kind == "html":
        from urllib.parse import urlparse
        urls = _split(row.get("start_url"))
        config = {**common, "start_urls": urls,
                  "allowed_domains": sorted({urlparse(u).hostname for u in urls if urlparse(u).hostname}),
                  "requires_browser": False, "table_parser": "header_table",
                  "table_parser_config": {"group_rows": "office"}}
    else:
        config = {**common, "table_parser_config": {"group_rows": "office"}}
        if row.get("start_url"):
            config["document_url"] = _split(row["start_url"])[0]
        else:
            config["landing_url"] = row.get("landing_url", "")
            config["link_pattern"] = row.get("link_pattern") or r"candidate"
            config["prefer"] = _split(row.get("prefer"))
    override = COUNTY_OVERRIDES.get(key) or {}
    merged = {**config, **override}
    if "table_parser_config" in override:
        merged["table_parser_config"] = {**config["table_parser_config"], **override["table_parser_config"]}
    return kind, merged


"""
Description: Every source of a county state, configured or not.
Param[in] state_key:  "tx" / "oh"
Param[out] sources:   List of {"key", "county", "county_key", "fips", "kind",
    "config"}; the statewide source first (county None), then every county
    (kind/config None when not configured)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def sources(state_key: str) -> list:
    meta = COUNTY_STATES[state_key]
    out = []
    if meta.get("statewide"):
        out.append({"key": sub_site_key(state_key, "statewide"), "county": None, "county_key": "statewide",
                    "fips": None, "kind": meta["statewide"]["kind"],
                    "config": {"state": meta["state"], **meta["statewide"]["config"]}})
    for row in load_counties(state_key):
        kind, config = county_config(state_key, row)
        out.append({"key": sub_site_key(state_key, row["county_key"]), "county": row["county"],
                    "county_key": row["county_key"], "fips": row["fips"], "kind": kind, "config": config})
    return out


def configured_sources(state_key: str) -> list:
    return [s for s in sources(state_key) if s["kind"]]


"""
Description: Resolves a sub-site key ("tx_harris") to its source, for
    get_election_site_config() / get_document_site_config().
Param[in] key:     Sub-site key
Param[out] source: The sources() entry, or None (unknown or not configured)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def find_source(key: str):
    state_key = (key or "").split("_", 1)[0]
    if state_key not in COUNTY_STATES:
        return None
    for source in sources(state_key):
        if source["key"] == key:
            return source if source["kind"] else None
    return None


"""
Description: Coverage numbers for a county state.
Param[in] state_key:  "tx" / "oh"
Param[out] coverage:  {"counties": n, "configured": n, "statewide": bool,
    "by_verification": {level: n}}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def coverage(state_key: str) -> dict:
    all_sources = sources(state_key)
    counties = [s for s in all_sources if s["county"]]
    configured = [s for s in counties if s["kind"]]
    levels = {}
    for s in configured:
        level = s["config"].get("verification", "url_only")
        levels[level] = levels.get(level, 0) + 1
    return {"counties": len(counties), "configured": len(configured),
            "statewide": any(s["county"] is None for s in all_sources), "by_verification": levels}
