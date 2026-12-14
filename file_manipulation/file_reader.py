"""
Description: This file contains the various file reader functions.
"""

import csv
import json
import os
from typing import List

"""
Description: This function reads the input website file and returns a list of the sites to scrape.
    Accepted formats, chosen by extension:
      .json   a list of strings, a list of objects with a "site" or "url" key,
              or an object whose keys are site names
      .csv    a header row with a "site" or "url" column (other columns kept)
      other   plain text, one site per line; blank lines and lines starting
              with "#" are ignored
    Every entry comes back as a dict with at least "site" (the key or URL as
    written) and, when it looks like a URL, "url". Duplicates are dropped,
    first one wins.
Param[in] input_file:       Input file path as a string to be read
Return List:                List of the sites to scrape (dicts)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def read_sites_file(input_file: str) -> List:
    ext = os.path.splitext(input_file)[1].lower()
    entries = []
    with open(input_file, encoding="utf-8-sig") as f:
        if ext == ".json":
            data = json.load(f)
            if isinstance(data, dict):
                data = [{"site": key, **(value if isinstance(value, dict) else {})} for key, value in data.items()]
            for item in data:
                if isinstance(item, str):
                    entries.append({"site": item})
                elif isinstance(item, dict) and (item.get("site") or item.get("url")):
                    entries.append({**item, "site": item.get("site") or item.get("url")})
        elif ext == ".csv":
            for row in csv.DictReader(f):
                row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
                if row.get("site") or row.get("url"):
                    entries.append({**row, "site": row.get("site") or row.get("url")})
        else:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    entries.append({"site": line})
    seen, result = set(), []
    for entry in entries:
        site = str(entry["site"]).strip()
        if not site or site in seen:
            continue
        seen.add(site)
        entry["site"] = site
        if site.startswith(("http://", "https://")):
            entry.setdefault("url", site)
        result.append(entry)
    return result

"""
Description: This function reads the input politician's file and returns a list of their information.
    Reads either a saved candidate store (data/candidates_<site>.json: an
    object keyed by candidate id, with "_"-prefixed bookkeeping keys) or a
    find_politician() result file (candidate_results_<date>.json: a list of
    match objects). Each item returned is one office filing:
    {candidate_id, candidate_name, state, office, office_level, party,
     website, file_date, cycle, status}.
Param[in] input_file:       Input file path as a string to be read
Return List:                List of the politician's information
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def read_politician_file(input_file: str) -> List:
    with open(input_file, encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    if isinstance(data, dict):
        for cid, record in data.items():
            if cid.startswith("_") or not isinstance(record, dict):
                continue
            for office, entry in (record.get("offices") or {}).items():
                entry = entry if isinstance(entry, dict) else {}
                rows.append({
                    "candidate_id": cid, "candidate_name": record.get("candidate_name"),
                    "state": record.get("state"), "office": office,
                    "office_level": entry.get("office_level"), "party": entry.get("party"),
                    "website": entry.get("website"), "file_date": entry.get("file_date"),
                    "cycle": entry.get("cycle"), "status": entry.get("status"),
                })
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("candidate_name"):
                rows.append({key: item.get(key) for key in (
                    "candidate_id", "candidate_name", "state", "office", "office_level", "party",
                    "website", "file_date", "cycle", "status")})
    return rows
