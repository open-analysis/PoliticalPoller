# -*- coding: utf-8 -*-

"""
Description: Picks which election a candidate-list page should show, from
    the election dropdown on the page itself, so a config never has to be
    edited when one election ends and the next opens.

    Washington and the BPro states (MT, ND, SD, NM) put every election in a
    dropdown whose option text carries its date and type, e.g.
        <option value="906">GENERAL 2027 (11/02/2027) (General)</option>
    and take the chosen election as a URL parameter (?e=906 / ?eid=906).

    The rule (pick_election): the EARLIEST election on or after today whose
    type is wanted (default primaries and generals; specials, conservation
    districts and the like are left out). Earliest, because new candidates
    file for the primary first. When nothing upcoming is listed yet, the
    most recent past one is kept, so the list still parses.

    Config, on an election-site config:
        "election_select": {
            "param": "e",                      # URL parameter holding the id
            "select": "select[id*='lection']", # CSS for the dropdown (default: any select whose id/name mentions elec)
            "types": ["general", "primary"],   # words that must appear in the option text
            "exclude": "special|conservation", # regex of options to skip
        }
LLM: claude-opus-5.5
"""

import re
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

DEFAULT_TYPES = ("general", "primary")
DEFAULT_EXCLUDE = r"special|conservation|recall|runoff|bond|levy"
_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def _select_css(config: dict) -> str:
    return config.get("select") or "select[id*='lec'], select[name*='lec'], select[id*='Lec'], select[name*='Lec']"


"""
Description: Reads the election dropdown's options with their dates.
Param[in] selector:  parsel Selector (or Scrapy response) for the page
Param[in] config:    The site's election_select config
Param[out] options:  List of {"value", "text", "date" (date or None),
    "selected" (bool)}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def read_options(selector, config: dict) -> list:
    options = []
    for opt in selector.css(_select_css(config)).css("option"):
        value = (opt.attrib.get("value") or "").strip()
        text = " ".join(" ".join(opt.css("::text").getall()).split())
        if not value:
            continue
        when = None
        m = _DATE_RE.search(text)
        if m:
            try:
                when = date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            except ValueError:
                when = None
        options.append({"value": value, "text": text, "date": when, "selected": "selected" in opt.attrib})
    return options


"""
Description: Chooses the election to scrape (see the module docstring).
Param[in] options:  read_options() output
Param[in] today:    The date to compare against
Param[in] config:   The site's election_select config
Param[out] option:  The chosen option dict, or None when no option has a
    date of a wanted type
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def pick_election(options: list, today: date, config: dict = None):
    config = config or {}
    types = [t.lower() for t in config.get("types") or DEFAULT_TYPES]
    exclude = re.compile(config.get("exclude") or DEFAULT_EXCLUDE, re.I)
    wanted = [o for o in options if o["date"] and not exclude.search(o["text"])
              and any(t in o["text"].lower() for t in types)]
    if not wanted:
        return None
    upcoming = sorted((o for o in wanted if o["date"] >= today), key=lambda o: o["date"])
    if upcoming:
        return upcoming[0]
    return max(wanted, key=lambda o: o["date"])


"""
Description: Returns `url` with its `param` query parameter set to `value`
    (added if missing), leaving every other parameter as it was.
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def rewrite_url(url: str, param: str, value: str) -> str:
    parts = urlparse(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    found = False
    new_query = []
    for key, val in query:
        if key.lower() == param.lower():
            new_query.append((key, value))
            found = True
        else:
            new_query.append((key, val))
    if not found:
        new_query.append((param, value))
    return urlunparse(parts._replace(query=urlencode(new_query)))


"""
Description: The current value of `param` in `url`, or None.
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def current_value(url: str, param: str):
    for key, val in parse_qsl(urlparse(url).query, keep_blank_values=True):
        if key.lower() == param.lower():
            return val
    return None


"""
Description: Rewrites every start URL of a site to the chosen election,
    given the first page's HTML.
Param[in] selector:   The first start URL's page
Param[in] start_urls: The configured start URLs
Param[in] config:     The site's election_select config
Param[in] today:      The date to compare against
Param[out] (urls, chosen): the rewritten URLs (unchanged when nothing could
    be chosen) and the chosen option (or None)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def choose_urls(selector, start_urls: list, config: dict, today: date):
    chosen = pick_election(read_options(selector, config), today, config)
    if not chosen:
        return list(start_urls), None
    return [rewrite_url(u, config["param"], chosen["value"]) for u in start_urls], chosen
