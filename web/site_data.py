"""
Description: Reads the spiders' saved output (the per-site JSON files written
    by candidate_store.py) and shapes it for the web pages: which sites have
    data, each site's candidates grouped by office, one candidate's full
    filing history, and the saved news articles. This file knows nothing about
    Pyramid, so the page logic can be tested, and reused, without a web app.

    Files read from the store directory (see candidate_store.DEFAULT_STORE_DIR):
      candidates_<site>.json   dict of candidate_id -> candidate record, plus
                               reserved "_review" / "_collisions" keys, which
                               are skipped here
      news_<site>.json         dict of article url -> article record
    A missing, unreadable, or malformed file is treated as "no data" rather
    than an error, so one bad file never takes the whole site down.
LLM: claude-sonnet-5.5
"""

import glob
import json
import os
import re
from urllib.parse import urlparse

# Site keys become part of file names and URLs, so only plain keys are accepted.
SITE_KEY_PATTERN = r"[a-z0-9_]+"
CANDIDATE_ID_PATTERN = r"[A-Za-z0-9_-]+"
_SITE_KEY = re.compile(rf"^{SITE_KEY_PATTERN}$")
_CANDIDATE_ID = re.compile(rf"^{CANDIDATE_ID_PATTERN}$")


"""
Description: Returns `url` only if it is an http(s) link with a host, else "".
    Scraped fields (a candidate's website, an article's link) are untrusted
    text, and a value such as "javascript:..." must never become an href.
Param[in] url:   Value scraped from a site, or None
Param[out] url:  The stripped URL, or "" if it is not a safe web link
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def safe_url(url) -> str:
    url = (url or "").strip()
    try:
        parts = urlparse(url)
    except ValueError:
        return ""
    return url if parts.scheme in ("http", "https") and parts.netloc else ""


def _is_write_in(value) -> bool:
    """A write-in cell ("Yes", "Y", "X", "Write-In", True) as a bool."""
    if isinstance(value, bool):
        return value
    return (str(value or "").strip().lower()) in ("yes", "y", "x", "true", "1", "write-in", "write in")


"""
Description: Loads one JSON file, returning None if it is missing, unreadable,
    or not valid JSON.
Param[in] path:  File to read
Param[out] data: The parsed JSON, or None
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def _read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


"""
Description: Sorts case-insensitively, with blanks last, so "" never leads a list.
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def _text_key(value) -> tuple:
    value = (value or "").strip()
    return (value == "", value.lower())


"""
Description: Read-only view of a store directory. Files are read lazily and
    each is cached for the life of the instance, so a long-running server
    creates one per request (always fresh) while a static build creates one
    and reuses it for every page.
Param[in] store_dir:  Directory holding candidates_<site>.json / news_<site>.json
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
class SiteData:
    def __init__(self, store_dir: str):
        self.store_dir = store_dir
        self._candidates = {}
        self._news = {}
        self._mentions = {}

    # ------------------------------------------------------------ discovery
    def _site_keys(self, prefix: str) -> list:
        keys = []
        for path in glob.glob(os.path.join(glob.escape(self.store_dir), f"{prefix}_*.json")):
            key = os.path.basename(path)[len(prefix) + 1:-len(".json")]
            if _SITE_KEY.match(key):
                keys.append(key)
        return sorted(keys)

    def candidate_sites(self) -> list:
        """Site keys that have a non-empty candidate file."""
        return [s for s in self._site_keys("candidates") if self.candidates(s)]

    def news_sites(self) -> list:
        """Site keys that have a non-empty news file."""
        return [s for s in self._site_keys("news") if self.news(s)]

    # ----------------------------------------------------------- candidates
    def candidates(self, site: str) -> list:
        """All candidate records for a site, sorted by name. [] if none."""
        if not _SITE_KEY.match(site or ""):
            return []
        if site not in self._candidates:
            store = _read_json(os.path.join(self.store_dir, f"candidates_{site}.json"))
            records = []
            if isinstance(store, dict):
                for cid, record in store.items():
                    if cid.startswith("_") or not isinstance(record, dict):
                        continue
                    if not _CANDIDATE_ID.match(cid) or not isinstance(record.get("offices"), dict):
                        continue
                    records.append({**record, "candidate_id": cid})
            records.sort(key=lambda r: _text_key(r.get("candidate_name")))
            self._candidates[site] = records
        return self._candidates[site]

    def candidate(self, site: str, candidate_id: str):
        """One candidate record, or None."""
        if not _CANDIDATE_ID.match(candidate_id or ""):
            return None
        return next((c for c in self.candidates(site) if c["candidate_id"] == candidate_id), None)

    def state_name(self, site: str) -> str:
        """The state's display name (from the records), else the site key upper-cased."""
        for record in self.candidates(site):
            if record.get("state"):
                return record["state"]
        return site.upper()

    def offices(self, site: str) -> list:
        """A site's candidates grouped by office, offices sorted by name:
        [{"office", "office_level", "candidates": [{...candidate, **office entry}]}].
        A candidate who filed for several offices appears under each."""
        grouped = {}
        for record in self.candidates(site):
            for office, entry in record["offices"].items():
                entry = entry if isinstance(entry, dict) else {}
                group = grouped.setdefault(
                    office, {"office": office, "office_level": entry.get("office_level") or "", "candidates": []}
                )
                group["office_level"] = group["office_level"] or entry.get("office_level") or ""
                group["candidates"].append({
                    "candidate_id": record["candidate_id"],
                    "candidate_name": record.get("candidate_name") or "(unnamed)",
                    "party": entry.get("party") or "",
                    "website": safe_url(entry.get("website")),
                    "file_date": entry.get("file_date") or "",
                    "status": entry.get("status") or "",
                    "write_in": _is_write_in(entry.get("write_in")),
                    "office_level": entry.get("office_level") or "",
                    "county": entry.get("county") or "",
                    "mentions": len(self.mentions(site, record["candidate_id"])),
                })
        groups = sorted(grouped.values(), key=lambda g: _text_key(g["office"]))
        for group in groups:
            group["candidates"].sort(key=lambda c: _text_key(c["candidate_name"]))
        return groups

    def candidate_offices(self, candidate: dict) -> list:
        """One candidate's office entries, newest cycle first, each with its
        website reduced to a safe link."""
        rows = []
        for office, entry in candidate["offices"].items():
            entry = entry if isinstance(entry, dict) else {}
            rows.append({
                "office": office,
                "office_level": entry.get("office_level") or "",
                "party": entry.get("party") or "",
                "cycle": entry.get("cycle"),
                "file_date": entry.get("file_date") or "",
                "status": entry.get("status") or "",
                "write_in": _is_write_in(entry.get("write_in")),
                "county": entry.get("county") or "",
                "website": safe_url(entry.get("website")),
                "source_url": safe_url(entry.get("source_url")),
                "first_seen": entry.get("first_seen") or "",
                "last_seen": entry.get("last_seen") or "",
                "history": [h for h in (entry.get("history") or []) if isinstance(h, dict)],
            })
        rows.sort(key=lambda r: (-(r["cycle"] or 0) if isinstance(r["cycle"], int) else 0, r["office"].lower()))
        return rows

    # ----------------------------------------------------------------- news
    def news(self, site: str) -> list:
        """A site's saved articles, newest first. [] if none. Articles with
        no title or no usable link are kept (shown without a link)."""
        if not _SITE_KEY.match(site or ""):
            return []
        if site not in self._news:
            store = _read_json(os.path.join(self.store_dir, f"news_{site}.json"))
            articles = []
            if isinstance(store, dict):
                for key, article in store.items():
                    if not isinstance(article, dict):
                        continue
                    articles.append({
                        "title": (article.get("title") or "").strip() or key,
                        "url": safe_url(article.get("url") or key),
                        "published_date": article.get("published_date") or "",
                        "first_seen": article.get("first_seen") or "",
                        "outlet": (article.get("outlet") or "").strip(),
                        "summary": (article.get("summary") or "").strip(),
                    })
            articles.sort(key=lambda a: a["published_date"] or a["first_seen"], reverse=True)
            self._news[site] = articles
        return self._news[site]

    # ------------------------------------------------------------- mentions
    def mentions(self, site: str, candidate_id: str) -> list:
        """News articles that name a candidate (news_matcher.py's
        mentions_<site>.json), newest first, links made safe."""
        if not _SITE_KEY.match(site or ""):
            return []
        if site not in self._mentions:
            data = _read_json(os.path.join(self.store_dir, f"mentions_{site}.json"))
            self._mentions[site] = data if isinstance(data, dict) else {}
        rows = []
        for m in self._mentions[site].get(candidate_id) or []:
            if not isinstance(m, dict) or not safe_url(m.get("url")):
                continue
            rows.append({"title": (m.get("title") or "").strip() or m["url"], "url": safe_url(m.get("url")),
                         "outlet": m.get("outlet") or "", "published_date": m.get("published_date") or "",
                         "ambiguous": bool(m.get("ambiguous"))})
        rows.sort(key=lambda r: r["published_date"], reverse=True)
        return rows

    # ------------------------------------------------------------- counties
    def county_coverage(self, site: str):
        """For county states (TX, OH): {"configured", "total", "ok", "failing":
        [county names]} from county_site_configs and county_status_<site>.json;
        None for every other site."""
        if not _SITE_KEY.match(site or ""):
            return None
        try:
            import county_site_configs as csc
        except ImportError:
            import sys
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                            "PoliticalPoller"))
            try:
                import county_site_configs as csc
            except ImportError:
                return None
        if site not in csc.COUNTY_STATES:
            return None
        cov = csc.coverage(site)
        status = _read_json(os.path.join(self.store_dir, f"county_status_{site}.json"))
        status = status if isinstance(status, dict) else {}
        return {"configured": cov["configured"], "total": cov["counties"],
                "ok": sum(1 for v in status.values() if isinstance(v, dict) and v.get("ok")),
                "failing": sorted((v.get("county") or k) for k, v in status.items()
                                  if isinstance(v, dict) and not v.get("ok"))}

    # --------------------------------------------------------------- review
    def review_flags(self) -> list:
        """Open review flags from every candidate store:
        [{"site", "state", "flag_id", "kind", "detail", "candidate_id", "raised"}]."""
        rows = []
        for site in self._site_keys("candidates"):
            store = _read_json(os.path.join(self.store_dir, f"candidates_{site}.json"))
            if not isinstance(store, dict):
                continue
            known = {c["candidate_id"] for c in self.candidates(site)}
            for flag in store.get("_review") or []:
                if not isinstance(flag, dict) or flag.get("status") != "open":
                    continue
                cid = flag.get("candidate_id")
                rows.append({"site": site, "state": self.state_name(site), "flag_id": flag.get("flag_id") or "",
                             "kind": flag.get("kind") or "", "detail": flag.get("detail") or "",
                             "candidate_id": cid if cid in known else None,
                             "raised": (flag.get("flagged_at") or "")[:10]})
        rows.sort(key=lambda r: (r["site"], r["kind"], r["detail"].lower()))
        return rows

    # --------------------------------------------------------------- search
    def search_index(self) -> list:
        """Every candidate filing on every site, for the cross-site search page:
        [{"n": name, "s": site, "st": state, "o": office, "l": level, "p": party, "id": candidate_id}]."""
        rows = []
        for site in self.candidate_sites():
            state = self.state_name(site)
            for group in self.offices(site):
                for c in group["candidates"]:
                    rows.append({"n": c["candidate_name"], "s": site, "st": state, "o": group["office"],
                                 "l": c["office_level"] or group["office_level"], "p": c["party"],
                                 "id": c["candidate_id"]})
        return rows

    # -------------------------------------------------------------- summary
    def site_summaries(self) -> list:
        """One row per site that has candidates or news, for the home page:
        [{"site", "state", "candidates", "offices", "news", "updated"}]."""
        keys = sorted(set(self.candidate_sites()) | set(self.news_sites()))
        rows = []
        for site in keys:
            candidates = self.candidates(site)
            seen = [c.get("last_seen") for c in candidates if c.get("last_seen")]
            rows.append({
                "site": site,
                "state": self.state_name(site) if candidates else site.upper(),
                "candidates": len(candidates),
                "offices": len(self.offices(site)),
                "news": len(self.news(site)),
                "updated": max(seen)[:10] if seen else "",
            })
        return rows
