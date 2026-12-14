# -*- coding: utf-8 -*-

"""
Description: Walks a site's saved candidates and checks every campaign
    website link on file (README TODO "Scraped politician 1"):

      ok        the page loads and its title / site name / first heading
                mentions the candidate's last name
      dead      HTTP 4xx/5xx, DNS failure, timeout
      mismatch  the page loads but nothing on it names the candidate
                (a parked domain, a recycled URL, somebody else's site)
      unsafe    not an http(s) link (e.g. "javascript:...")
      skipped   robots.txt disallows checking it

    Without --apply it only reports. With --apply, dead, mismatched and
    unsafe links are REMOVED from the office entry and kept under that
    entry's "removed_links" (url, reason, when), so nothing is lost and a
    wrong call can be undone by hand. The removed URL is also remembered,
    so a later sync re-adding the same link is reported again rather than
    silently trusted. A link is only removed after it fails on two
    separate runs (min_failures, default 2), since sites go down briefly.
LLM: claude-opus-5.5
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

from parsel import Selector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import candidate_store  # noqa: E402
from news_matcher import name_forms  # noqa: E402


def _normalise_url(url: str) -> str:
    url = (url or "").strip()
    if url and not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) and "." in url and " " not in url:
        url = "https://" + url  # lists often write "janedoe.com"
    return url


"""
Description: Classifies one link for one candidate.
Param[in] url:       The link as stored
Param[in] name:      The candidate's name as stored
Param[in] fetch:     A function url -> Fetcher.fetch()-shaped dict
Param[out] result:   {"url", "status": ok|dead|mismatch|unsafe|skipped,
    "detail"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_link(url: str, name: str, fetch) -> dict:
    full = _normalise_url(url)
    if not re.match(r"^https?://", full, re.I):
        return {"url": url, "status": "unsafe", "detail": "not an http(s) link"}
    fetched = fetch(full)
    if fetched.get("robots_blocked"):
        return {"url": url, "status": "skipped", "detail": "robots.txt disallows it"}
    if fetched["status"] is None or fetched["status"] >= 400:
        return {"url": url, "status": "dead", "detail": fetched.get("error") or f"HTTP {fetched['status']}"}
    sel = Selector(text=fetched.get("text") or "<html></html>")
    parts = [sel.css("title::text").get() or "",
             sel.css('meta[property="og:site_name"]::attr(content)').get() or "",
             sel.css('meta[property="og:title"]::attr(content)').get() or "",
             " ".join(sel.css("h1 ::text").getall()[:6]),
             " ".join(sel.css("header ::text").getall()[:40])]
    text = " ".join(" ".join(parts).split()).lower()
    forms = name_forms(name)
    last = forms[0].split()[-1] if forms else ((name or "").split() or [""])[-1].lower()
    # The final URL also counts: janedoeforsenate.com names her even when the
    # page title is just "Home".
    host = re.sub(r"[^a-z]", "", (fetched.get("url") or full).lower())
    if last and (re.search(rf"(?<![a-z]){re.escape(last)}(?![a-z])", text) or last.replace(" ", "") in host):
        return {"url": url, "status": "ok", "detail": ""}
    return {"url": url, "status": "mismatch",
            "detail": f"page title {(sel.css('title::text').get() or '').strip()[:80]!r} does not name {name!r}"}


"""
Description: Checks every website link in a site's candidate store and,
    with apply=True, removes the ones that failed on min_failures runs.
Param[in] site:          Candidate site key, e.g. "mn"
Param[in] fetch:         url -> fetch dict; None builds a polite Fetcher
Param[in] store_dir:     Where candidates_<site>.json lives
Param[in] apply:         Remove failing links (else only report)
Param[in] min_failures:  Failed runs needed before a link is removed
Param[out] summary:      {"checked", "ok", "dead", "mismatch", "unsafe",
    "skipped", "removed": [labels], "problems": [labels]}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_site_links(site: str, fetch=None, store_dir: str = candidate_store.DEFAULT_STORE_DIR,
                     apply: bool = False, min_failures: int = 2) -> dict:
    if fetch is None:
        from state_check import Fetcher
        fetch = Fetcher(delay=1.0, timeout=20).fetch
    store = candidate_store.load_candidate_store(site, store_dir)
    now = datetime.now(timezone.utc).isoformat()
    counts = {"checked": 0, "ok": 0, "dead": 0, "mismatch": 0, "unsafe": 0, "skipped": 0}
    removed, problems, cache = [], [], {}
    for cid, candidate in store.items():
        if cid.startswith("_") or not isinstance(candidate, dict):
            continue
        for office, entry in (candidate.get("offices") or {}).items():
            url = (entry.get("website") or "").strip()
            if not url:
                continue
            key = (url, candidate.get("candidate_name"))
            if key not in cache:
                cache[key] = check_link(url, candidate.get("candidate_name"), fetch)
            result = cache[key]
            counts["checked"] += 1
            counts[result["status"]] += 1
            label = f"{candidate.get('candidate_name')} -- {office}: {url}"
            if result["status"] in ("ok", "skipped"):
                entry.pop("link_failures", None)
                continue
            failures = entry.get("link_failures") or {}
            if failures.get("url") != url:
                failures = {"url": url, "count": 0}
            failures.update(count=failures["count"] + 1, status=result["status"],
                            detail=result["detail"], last=now)
            entry["link_failures"] = failures
            problems.append(f"[{result['status']}] {label} ({result['detail']}; failed {failures['count']}x)")
            if apply and (failures["count"] >= min_failures or result["status"] == "unsafe"):
                entry.setdefault("removed_links", []).append(
                    {"url": url, "reason": result["status"], "detail": result["detail"], "removed_at": now})
                entry["website"] = ""
                entry.pop("link_failures", None)
                removed.append(label)
    candidate_store.save_candidate_store(site, store, store_dir)
    return {**counts, "removed": removed, "problems": problems}


"""
Description: CLI entry point; see the module docstring.
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check (and optionally remove) bad candidate website links.")
    ap.add_argument("sites", nargs="+", help="candidate site keys, e.g. mn wa")
    ap.add_argument("--apply", action="store_true", help="remove links that failed on enough runs")
    ap.add_argument("--min-failures", type=int, default=2)
    ap.add_argument("--store-dir", default=candidate_store.DEFAULT_STORE_DIR)
    args = ap.parse_args(argv)
    for site in args.sites:
        summary = check_site_links(site, store_dir=args.store_dir, apply=args.apply,
                                   min_failures=args.min_failures)
        print(f"{site}: " + json.dumps({k: v for k, v in summary.items() if not isinstance(v, list)}))
        for line in summary["problems"]:
            print(f"  {line}")
        for line in summary["removed"]:
            print(f"  - removed {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
