# -*- coding: utf-8 -*-

"""
Description: Helps fill in county_data/<state>.csv for the counties that
    have no source yet. Two steps, both reading only official pages and
    honouring robots.txt:

      1. websites  The state's directory of county election offices
                   (COUNTY_STATES[...]["directory_url"]) is fetched and each
                   county's election-office website is matched to it (by the
                   county's name in the link, its URL, or the row/list item
                   around the link).
      2. lists     Each county website found is fetched and the links on it
                   that look like candidate lists are collected (documents
                   first), with state_check.candidate_links().

    The result is a suggestions CSV (data/county_discovery/<state>_<time>.csv)
    to review. Nothing changes in county_data/ unless asked:
      --apply       write each found website into landing_url for counties
                    whose row is still blank (kind stays blank)
      --apply-kind  also configure counties whose website links a candidate
                    DOCUMENT: kind=document, link_pattern="candidate",
                    verification="discovered" -- then run
                    ./check_states.sh <state> to see which really parse

    Run:  python3 PoliticalPoller/cli.py counties tx --discover [--apply] [--limit 20]
LLM: claude-opus-5.5
"""

import csv
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from parsel import Selector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import county_site_configs as csc  # noqa: E402

CSV_FIELDS = ["county_key", "county", "fips", "kind", "landing_url", "start_url", "link_pattern", "prefer",
              "verification", "notes"]


def _base_name(county: str) -> str:
    return re.sub(r"\s+County$", "", county or "").strip()


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", (text or "").lower())


"""
Description: Matches every county to a website link on a directory page.
Param[in] html:      The directory page HTML
Param[in] base_url:  Its URL (for absolute links, and to skip links back to
    the directory's own site)
Param[in] counties:  load_counties() rows
Param[out] found:    {county_key: url}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def match_directory(html: str, base_url: str, counties: list) -> dict:
    sel = Selector(text=html or "<html></html>")
    own_host = urlparse(base_url).hostname or ""
    anchors = []
    for a in sel.css("a[href]"):
        href = a.attrib["href"].strip()
        if href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        url = urljoin(base_url, href)
        host = urlparse(url).hostname or ""
        if not host or host == own_host:
            continue
        text = " ".join(" ".join(a.css("::text").getall()).split())
        block = a.xpath("ancestor::*[self::tr or self::li or self::p or self::dd or self::div][1]")
        context = " ".join(" ".join(block[0].css("::text").getall()).split())[:300] if block else ""
        anchors.append((url, text, context, host))
    found = {}
    for row in counties:
        name = _base_name(row["county"])
        word = re.compile(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", re.I)
        slug = _letters(name)
        best = None
        for url, text, context, host in anchors:
            if word.search(text) or (len(slug) >= 4 and slug in _letters(host)):
                best = url
                break
            if best is None and re.search(rf"(?<![A-Za-z]){re.escape(name)}\s+County(?![A-Za-z])", context, re.I):
                best = url
        if best:
            found[row["county_key"]] = best
    return found


"""
Description: Runs discovery for a county state (see the module docstring).
Param[in] state_key:  "tx" / "oh"
Param[in] fetch:      url -> Fetcher.fetch()-shaped dict
Param[in] limit:      Only fetch this many county websites (None = all)
Param[in] only_unconfigured:  Skip counties that already have a kind
Param[out] rows:      One dict per county: county_key, county, website,
    candidate_links (list), suggestion ("document"/"page"/"none"), error
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def discover(state_key: str, fetch, limit: int = None, only_unconfigured: bool = True) -> list:
    from state_check import candidate_links
    meta = csc.COUNTY_STATES[state_key]
    counties = csc.load_counties(state_key)
    websites = {r["county_key"]: r["landing_url"] for r in counties if r.get("landing_url")}
    directory = meta.get("directory_url")
    if directory:
        page = fetch(directory)
        if page.get("status") and page["status"] < 400:
            for key, url in match_directory(page["text"], page["url"], counties).items():
                websites.setdefault(key, url)
        else:
            print(f"WARNING: directory {directory} failed: {page.get('error')}", file=sys.stderr)
    rows, fetched = [], 0
    for row in counties:
        if only_unconfigured and row.get("kind"):
            continue
        out = {"county_key": row["county_key"], "county": row["county"],
               "website": websites.get(row["county_key"], ""), "candidate_links": [], "suggestion": "none",
               "error": ""}
        if out["website"] and (limit is None or fetched < limit):
            fetched += 1
            page = fetch(out["website"])
            if page.get("status") and page["status"] < 400:
                links = candidate_links(Selector(text=page["text"] or "<html></html>"), page["url"], limit=8)
                out["candidate_links"] = links
                if any(link["document"] for link in links):
                    out["suggestion"] = "document"
                elif links:
                    out["suggestion"] = "page"
            else:
                out["error"] = page.get("error") or f"HTTP {page.get('status')}"
        elif not out["website"]:
            out["error"] = "no website found in the directory"
        rows.append(out)
    return rows


def save_counties(state_key: str, rows: list) -> str:
    path = os.path.join(csc.COUNTY_DATA_DIR, csc.COUNTY_STATES[state_key]["csv"])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in CSV_FIELDS})
    os.replace(tmp, path)
    return path


"""
Description: Writes discovery results into county_data/<state>.csv, only
    into rows that are not configured yet.
Param[in] state_key:   "tx" / "oh"
Param[in] results:     discover() output
Param[in] set_kind:    Also configure counties whose site links a document
Param[out] changed:    County keys whose row changed
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def apply_results(state_key: str, results: list, set_kind: bool = False) -> list:
    by_key = {r["county_key"]: r for r in results}
    rows = csc.load_counties(state_key)
    changed = []
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for row in rows:
        found = by_key.get(row["county_key"])
        if not found or row.get("kind"):
            continue
        before = dict(row)
        if found["website"] and not row.get("landing_url"):
            row["landing_url"] = found["website"]
        if set_kind and found["suggestion"] == "document":
            row["kind"] = "document"
            row["link_pattern"] = row.get("link_pattern") or "candidate"
            row["verification"] = "discovered"
            row["notes"] = (f"Found by county_discovery.py on {stamp}; candidate document links on the "
                            f"site: {len([l for l in found['candidate_links'] if l['document']])}. Not checked.")
        if row != before:
            changed.append(row["county_key"])
    if changed:
        save_counties(state_key, rows)
    return changed


def write_suggestions(state_key: str, results: list, out_dir: str = os.path.join("data", "county_discovery")) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{state_key}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.csv")
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["county_key", "county", "website", "suggestion", "candidate_links", "error"])
        for r in results:
            writer.writerow([r["county_key"], r["county"], r["website"], r["suggestion"],
                             " | ".join(f"{l['text']} <{l['url']}>" for l in r["candidate_links"]), r["error"]])
    return path
