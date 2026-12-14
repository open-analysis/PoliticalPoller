# -*- coding: utf-8 -*-

"""
Description: Scrapes a county state (Texas, Ohio) source by source and
    returns one merged list of candidate records for its state store.

    For each configured source (the statewide list, then every configured
    county) it runs the ordinary reader -- the election spider for "html"
    sources, document_reader for "document" sources -- then localizes the
    records (localize_records()):

      - site becomes the state key ("tx"), so everything lands in
        data/candidates_tx.json, and the sub-site key is kept as "source_site"
      - "county" is set ("Harris County") for county-scoped races
      - a county-scoped office is renamed "<County>: <office>" and given an
        "identity_scope" of "<State>/<County>", so candidate_store keeps a
        candidate's identity within their county (two different people
        named John Smith running for constable in two counties stay apart)
      - an office matching the state's statewide_office_patterns keeps its
        name and has no county, so the same Governor candidate listed by
        all 254 Texas counties merges into one record
      - office_level is filled in ("Federal", "State", "County") when the
        source didn't give one

    One source failing (HTTP error, parse error, 0 rows) is recorded and the
    rest still run. Per-source results are written to
    data/county_status_<state>.json, keeping each source's last success, so
    the state check, the all-states run and the website can show county
    coverage and which counties are failing.
LLM: claude-opus-5.5
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import county_site_configs as csc  # noqa: E402

_FEDERAL_RE = re.compile(r"\bpresident\b|\bu\.?\s?s\.?\b|\bunited states\b|\bcongress", re.I)


"""
Description: Says whether an office is county-scoped or shared across
    counties (federal, statewide, multi-county district), and its level.
Param[in] office:     Office text as the source wrote it
Param[in] state_key:  "tx" / "oh"
Param[out] (scope, level): scope "county" or "multi"; level "Federal",
    "State" or "County"
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def classify_office(office: str, state_key: str):
    text = office or ""
    if _FEDERAL_RE.search(text):
        return "multi", "Federal"
    for pattern in csc.COUNTY_STATES[state_key]["statewide_office_patterns"]:
        if re.search(pattern, text, re.I):
            return "multi", "State"
    return "county", "County"


"""
Description: Rewrites one source's records for the state store (see the
    module docstring).
Param[in] records:    Records from run_election_spider()/run_document_site()
Param[in] state_key:  "tx" / "oh"
Param[in] source:     The county_site_configs.sources() entry they came from
Param[out] records:   New list of dicts
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def localize_records(records: list, state_key: str, source: dict) -> list:
    meta = csc.COUNTY_STATES[state_key]
    county = source.get("county")
    out = []
    for record in records:
        r = dict(record)
        r["site"] = state_key
        r["state"] = meta["state"]
        r["source_site"] = source["key"]
        office = (r.get("office") or "").strip() or "Unknown Office"
        scope, level = classify_office(office, state_key)
        if scope == "county" and county:
            short = re.sub(r"\s+County$", "", county)
            if not re.search(rf"\b{re.escape(short)}\b", office, re.I):
                office = f"{county}: {office}"
            r["county"] = county
            r["identity_scope"] = f"{meta['state']}/{county}"
        else:
            r["county"] = None
            r["identity_scope"] = None
        r["office"] = office
        if not r.get("office_level"):
            r["office_level"] = level
        out.append(r)
    return out


"""
Description: Drops repeat listings of the same candidate in the same
    shared race: every county lists the Governor candidates, and the store
    should see each once per run, from the first source that listed them
    (the statewide list when there is one, else counties in CSV order), so
    source_url doesn't change from run to run.
Param[in] records:  Localized records, in source order
Param[out] (records, listed_by): the deduplicated list, and how many
    sources listed each kept record (keyed by its index in that list)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def dedupe_records(records: list):
    kept, index, listed_by = [], {}, {}
    for r in records:
        key = ((r.get("identity_scope") or r.get("state") or "").lower(),
               " ".join((r.get("candidate_name") or "").lower().split()), (r.get("office") or "").lower())
        if key in index:
            listed_by[index[key]] += 1
            continue
        index[key] = len(kept)
        listed_by[len(kept)] = 1
        kept.append(r)
    return kept, listed_by


def _status_path(state_key: str, store_dir: str) -> str:
    return os.path.join(store_dir, f"county_status_{state_key}.json")


"""
Description: Loads data/county_status_<state>.json.
Param[out] status:  {source_key: {"county", "kind", "ok", "records", "error",
    "last_run", "last_success", "seconds"}}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def load_status(state_key: str, store_dir: str = "data") -> dict:
    path = _status_path(state_key, store_dir)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _default_html_runner(key: str, headless: bool, timeout: int) -> list:
    from spider_runner import run_election_spider
    return run_election_spider(key, project_dir=os.path.dirname(os.path.abspath(__file__)),
                               headless=headless, timeout=timeout)


def _default_document_runner(key: str) -> list:
    import document_reader
    return document_reader.run_document_site(key)


"""
Description: Scrapes every configured source of a county state.
Param[in] state_key:   "tx" / "oh"
Param[in] counties:    Only these county keys/names (None = all configured);
    "statewide" selects the statewide source
Param[in] store_dir:   Where county_status_<state>.json goes
Param[in] headless:    Browser mode for requires_browser sources
Param[in] timeout:     Seconds per HTML source
Param[in] html_runner / document_runner:  Injected for tests
Param[out] (records, report): the merged localized records, and
    {"sources": n run, "ok": n, "failed": [(key, error)], "records": n
     (after dedupe_records()), "listings": n (before), "configured": n,
     "counties": n}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def run_county_state(state_key: str, counties=None, store_dir: str = "data", headless: bool = True,
                     timeout: int = 900, html_runner=None, document_runner=None):
    html_runner = html_runner or _default_html_runner
    document_runner = document_runner or _default_document_runner
    wanted = None
    if counties:
        wanted = {c.strip().lower().replace(" county", "").replace(" ", "_") for c in counties}
    chosen = [s for s in csc.configured_sources(state_key)
              if wanted is None or s["county_key"] in wanted]

    status = load_status(state_key, store_dir)
    records, failed, ok = [], [], 0
    now = datetime.now(timezone.utc).isoformat()
    for source in chosen:
        started = time.time()
        entry = {"county": source["county"], "kind": source["kind"], "last_run": now}
        try:
            if source["kind"] == "html":
                raw = html_runner(source["key"], headless, timeout)
            else:
                raw = document_runner(source["key"])
            local = localize_records(raw, state_key, source)
            entry.update(ok=bool(local), records=len(local), error=None if local else "0 records")
            if local:
                entry["last_success"] = now
                ok += 1
            else:
                failed.append((source["key"], "0 records"))
            records.extend(local)
        except Exception as e:
            message = str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__
            entry.update(ok=False, records=0, error=f"{type(e).__name__}: {message}"[:300])
            failed.append((source["key"], entry["error"]))
            print(f"WARNING: {source['key']}: {entry['error']}", file=sys.stderr)
        entry["seconds"] = round(time.time() - started, 1)
        previous = status.get(source["key"]) or {}
        if "last_success" not in entry and previous.get("last_success"):
            entry["last_success"] = previous["last_success"]
        status[source["key"]] = entry

    os.makedirs(store_dir, exist_ok=True)
    with open(_status_path(state_key, store_dir), "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2, sort_keys=True)
    listed = len(records)
    records, _ = dedupe_records(records)
    cov = csc.coverage(state_key)
    report = {"sources": len(chosen), "ok": ok, "failed": failed, "records": len(records), "listings": listed,
              "configured": cov["configured"], "counties": cov["counties"]}
    if not chosen:
        print(f"WARNING: {state_key}: no county sources configured yet "
              f"(edit PoliticalPoller/county_data/{csc.COUNTY_STATES[state_key]['csv']}).", file=sys.stderr)
    return records, report
