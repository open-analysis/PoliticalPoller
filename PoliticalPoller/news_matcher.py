# -*- coding: utf-8 -*-

"""
Description: Links saved news articles to saved candidates ("mentions"), so
    a candidate's page can list the coverage that names them.

    Matching is deliberately conservative, because a false link between a
    person and a news story is worse than a missed one:
      - only a candidate's FULL name counts (first + last, with or without
        middle names/initials), matched as whole words, case-insensitively,
        in the article's title or summary;
      - names are normalised from the forms state lists use ("Moody, Ashley",
        "*STEVE DAINES", "Michael \"Dr. Mike\" Katz", "Jr."/"III" suffixes);
      - a local or state outlet is only matched against candidates from the
        states it covers; a national outlet against every state, and when
        the same name is a candidate in two states the mention is stored
        for both but marked ambiguous.

    Mentions are saved per candidate site in data/mentions_<site>.json:
        {candidate_id: [{url, title, outlet, news_site, published_date,
                         matched_in, ambiguous, first_seen}]}
    Never deleted automatically, like the other stores.
LLM: claude-opus-5.5
"""

import glob
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DEFAULT_STORE_DIR = "data"
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
_TITLES = {"dr", "mr", "mrs", "ms", "rev", "hon", "sen", "rep", "gov"}


"""
Description: The name forms an article might use for a candidate:
    "First Last" and, when the list has middle names or initials,
    "First Middle Last" too. Nicknames in quotes or parentheses become
    their own "Nickname Last" form.
Param[in] raw:    The candidate_name as the state list writes it
Param[out] forms: Sorted list of lowercase name strings (empty when the
    name has fewer than two usable words)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def name_forms(raw: str) -> list:
    name = (raw or "").replace("*", " ").strip()
    nicknames = re.findall(r"[\"“”']([^\"“”']+)[\"“”']|\(([^)]+)\)", name)
    name = re.sub(r"[\"“”'][^\"“”']+[\"“”']|\([^)]*\)", " ", name)
    if "," in name:
        last, _, rest = name.partition(",")
        rest_words = [w for w in rest.replace(",", " ").split() if w.strip(".").lower() not in _SUFFIXES]
        name = " ".join(rest_words + [last])
    words = [w.strip(".,") for w in name.split()]
    words = [w for w in words if w and w.lower() not in _SUFFIXES and w.lower() not in _TITLES]
    if len(words) < 2:
        return []
    first, last = words[0], words[-1]
    if len(last) < 2:
        return []
    forms = {f"{first} {last}".lower(), " ".join(words).lower()}
    for groups in nicknames:
        nick = " ".join(g for g in groups if g).strip()
        nick_words = [w for w in nick.replace(".", " ").split() if w.lower() not in _TITLES]
        if nick_words and nick.lower() not in _SUFFIXES and len(nick_words) == 1:
            forms.add(f"{nick_words[0]} {last}".lower())
    return sorted(forms)


def _pattern(form: str):
    parts = [re.escape(p) + (r"\.?" if len(p) == 1 else "") for p in form.split()]
    return re.compile(r"(?<![\w])" + r"\s+".join(parts) + r"(?![\w])", re.I)


def _postal(state_name: str) -> str:
    import state_registry
    entry = state_registry.find_state(state_name or "")
    return entry["abbr"] if entry else ""


"""
Description: Builds the name index over every candidate store in store_dir.
Param[in] store_dir:  Folder holding candidates_<site>.json files
Param[out] index:     List of {"site", "candidate_id", "name", "state",
    "postal", "forms", "patterns"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def build_index(store_dir: str = DEFAULT_STORE_DIR) -> list:
    index = []
    for path in sorted(glob.glob(os.path.join(glob.escape(store_dir), "candidates_*.json"))):
        site = os.path.basename(path)[len("candidates_"):-len(".json")]
        try:
            with open(path, encoding="utf-8") as f:
                store = json.load(f)
        except (OSError, ValueError):
            continue
        for cid, record in store.items():
            if cid.startswith("_") or not isinstance(record, dict):
                continue
            forms = name_forms(record.get("candidate_name"))
            if not forms:
                continue
            index.append({"site": site, "candidate_id": cid, "name": record.get("candidate_name"),
                          "state": record.get("state") or "", "postal": _postal(record.get("state")),
                          "forms": forms, "patterns": [_pattern(f) for f in forms]})
    return index


"""
Description: Finds which indexed candidates an article names.
Param[in] article:  A saved news article (title, summary, states, scope)
Param[in] index:    From build_index()
Param[out] hits:    List of (index entry, "title"|"summary", ambiguous: bool)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def match_article(article: dict, index: list) -> list:
    title = article.get("title") or ""
    summary = article.get("summary") or ""
    scope = article.get("scope") or "national"
    states = {s.upper() for s in article.get("states") or []}
    hits = []
    for entry in index:
        if scope != "national" and states and entry["postal"] and entry["postal"] not in states:
            continue
        where = None
        for pattern in entry["patterns"]:
            if pattern.search(title):
                where = "title"
                break
            if summary and pattern.search(summary):
                where = "summary"
        if where:
            hits.append((entry, where))
    # The same full name in several states is ambiguous for a national story.
    by_name = {}
    for entry, _ in hits:
        by_name.setdefault(entry["forms"][0], set()).add(entry["postal"] or entry["site"])
    return [(entry, where, len(by_name[entry["forms"][0]]) > 1) for entry, where in hits]


def _load(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


"""
Description: Matches every saved news article (data/news_*.json) against
    every saved candidate and merges new mentions into
    data/mentions_<site>.json.
Param[in] store_dir:   Folder with the candidate, news and mention files
Param[in] news_sites:  Only these news files (None = all)
Param[out] summary:    {"new_mentions": [{"site", "candidate_id", "name",
    "title", "url", "outlet", "ambiguous"}], "total": mentions on file,
    "articles_checked": n, "candidates_indexed": n}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def update_mentions(store_dir: str = DEFAULT_STORE_DIR, news_sites=None) -> dict:
    index = build_index(store_dir)
    now = datetime.now(timezone.utc).isoformat()
    mentions = {}
    for path in glob.glob(os.path.join(glob.escape(store_dir), "mentions_*.json")):
        mentions[os.path.basename(path)[len("mentions_"):-len(".json")]] = _load(path)

    new, checked = [], 0
    for path in sorted(glob.glob(os.path.join(glob.escape(store_dir), "news_*.json"))):
        news_site = os.path.basename(path)[len("news_"):-len(".json")]
        if news_sites is not None and news_site not in news_sites:
            continue
        for article in _load(path).values():
            if not isinstance(article, dict) or not article.get("url"):
                continue
            checked += 1
            for entry, where, ambiguous in match_article(article, index):
                site_mentions = mentions.setdefault(entry["site"], {})
                rows = site_mentions.setdefault(entry["candidate_id"], [])
                if any(r.get("url") == article["url"] for r in rows):
                    continue
                rows.append({"url": article["url"], "title": article.get("title"),
                             "outlet": article.get("outlet") or news_site, "news_site": news_site,
                             "published_date": article.get("published_date"), "matched_in": where,
                             "ambiguous": ambiguous, "first_seen": now})
                new.append({"site": entry["site"], "candidate_id": entry["candidate_id"], "name": entry["name"],
                            "title": article.get("title"), "url": article["url"],
                            "outlet": article.get("outlet") or news_site, "ambiguous": ambiguous})

    os.makedirs(store_dir, exist_ok=True)
    total = 0
    for site, site_mentions in mentions.items():
        for rows in site_mentions.values():
            rows.sort(key=lambda r: r.get("published_date") or "", reverse=True)
            total += len(rows)
        with open(os.path.join(store_dir, f"mentions_{site}.json"), "w", encoding="utf-8") as f:
            json.dump(site_mentions, f, indent=2, sort_keys=True)
    return {"new_mentions": new, "total": total, "articles_checked": checked, "candidates_indexed": len(index)}
