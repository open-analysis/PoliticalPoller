# -*- coding: utf-8 -*-

"""
Description: Walks every state and checks that its spider still works,
    in one command, so a broken or out-of-date state is found before the
    all-states run silently returns nothing for it.

    For every state with an election-site config (election_site_configs.py)
    it fetches EVERY start URL (politely: robots.txt is honoured and there is
    a delay between requests), runs the configured table parser on the page,
    and rates the result:

      OK            records parsed from every URL
      PARTIAL       some URLs parsed, others came back empty
      EMPTY         pages loaded but nothing parsed (headers not recognised,
                    wrong URL, or an error page served with HTTP 200)
      NO_TABLES     no <table> at all: JavaScript-rendered or a form post
      BLOCKED       a CAPTCHA / bot-protection page
      HTTP_ERROR    the request failed (4xx/5xx, timeout, DNS)
      ROBOTS        robots.txt forbids the URL; the spider will not crawl it

    It also flags, without failing the state:
      stale         the page is for an election that has already happened,
                    so it will never show NEW candidates; the report lists the
                    election choices it found on the page (dropdown options
                    and election links) to pick the next one from
      incomplete    the page is paged and only page 1 is read

    States with a document reader (document_site_configs.py) have their
    landing page fetched and their PDF/XLSX parsed the same way. County
    states (TX, OH; county_site_configs.py) have every configured county
    checked one by one and rolled up, with their county coverage. States
    with no scraper yet get their landing page fetched and the candidate
    list links on it listed, which is the starting point for adding them.

    Every fetched page is saved under the report folder, so a failing
    state can be re-checked offline (./probe_site.sh <site> --html <file>)
    or turned into a test fixture.

    Output: a table on the console, plus report.json and report.md in
    data/state_check/<UTC time>/.

    With --news it also checks every news outlet for those states
    (news_outlets.py): that its feed or news sitemap loads and has recent
    entries.

    Run:  ./check_states.sh                 every state
          ./check_states.sh wa ky sd        just these
          ./check_states.sh --browser-fallback   retry NO_TABLES/BLOCKED
                                            pages in the Playwright browser
LLM: claude-opus-5.5
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timezone
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from parsel import Selector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from election_site_configs import ELECTION_SITE_CONFIGS, get_election_site_config  # noqa: E402
import county_site_configs  # noqa: E402
from election_table_parsers import follow_link_urls, has_candidate_header, parse_table  # noqa: E402
import state_registry  # noqa: E402

DEFAULT_REPORT_DIR = os.path.join("data", "state_check")
STATUS_ORDER = ("OK", "PARTIAL", "EMPTY", "NO_TABLES", "BLOCKED", "HTTP_ERROR", "ROBOTS", "NOT_CONFIGURED")
# Statuses that are a correct answer, not a failure: nobody has filed yet,
# the site is between election cycles, an index page whose links were followed.
SUCCESS_STATUSES = ("OK", "NONE_FILED", "OFF_CYCLE", "INDEX")
# "Request Rejected" is the F5 web-application-firewall page (Delaware, New Mexico).
_BLOCK_RE = re.compile(r"captcha|radware|incident id|access denied|unusual traffic|cf-chl|attention required|"
                       r"request rejected|the requested url was rejected", re.I)
# HTTP answers that usually mean "not from a script" rather than "not here".
_BOT_HTTP_STATUSES = (401, 403, 406, 429, 503)
_ELECTION_PARAM_RE = re.compile(r"[?&](e|eid|elecid|electionid|election|id)=([^&#]+)", re.I)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")
_DATE_RES = (
    re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b"),  # 11/3/2026
    re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
               r"\s+(\d{1,2}),?\s+(20\d{2})\b", re.I),
)
_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
_CANDIDATE_LINK_RE = re.compile(r"candidate|qualif|filing|ballot", re.I)
_DOC_EXT_RE = re.compile(r"\.(pdf|xlsx?|csv)(\?|$)", re.I)


def _user_agent() -> str:
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from PoliticalPoller import settings
        return settings.USER_AGENT
    except Exception:  # pragma: no cover - settings import should not fail
        return "PoliticalPoller-state-check (+https://github.com/open-analysis/PoliticalPoller)"


"""
Description: Fetches pages with one requests.Session, honouring robots.txt
    (cached per host) and waiting `delay` seconds between requests to the
    same host. Tests replace it with a fake that has the same fetch() method.
Owner: @open-analysis
LLM: claude-opus-5.5
"""
class Fetcher:
    """
    Description: Sets up the session.
    Param[in] delay:    Seconds between requests to one host
    Param[in] timeout:  Per-request timeout in seconds
    Param[in] obey_robots:  Check robots.txt before each URL
    Param[in] retries:  Retries after an HTTP 429/503 (honouring Retry-After, max 60 s)
    """
    def __init__(self, delay: float = 2.0, timeout: int = 30, obey_robots: bool = True, retries: int = 2):
        import requests
        self.session = requests.Session()
        self.user_agent = _user_agent()
        self.session.headers.update({"User-Agent": self.user_agent,
                                     "Accept": "text/html,application/xhtml+xml,*/*"})
        self.delay, self.timeout, self.obey_robots, self.retries = delay, timeout, obey_robots, retries
        self._robots, self._last = {}, {}

    def allowed(self, url: str) -> bool:
        if not self.obey_robots:
            return True
        parts = urlparse(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            parser = RobotFileParser()
            try:
                resp = self.session.get(base + "/robots.txt", timeout=self.timeout)
                parser.parse(resp.text.splitlines() if resp.status_code == 200 else [])
            except Exception:
                parser.parse([])  # robots.txt unreachable: treat as allowed, like Scrapy
            self._robots[base] = parser
        return self._robots[base].can_fetch(self.user_agent, url)

    """
    Description: GETs a URL.
    Param[out] result:  {"status": int|None, "url": final URL, "text": str,
        "content": bytes, "content_type": str, "error": str|None,
        "robots_blocked": bool}
    """
    def fetch(self, url: str) -> dict:
        if not self.allowed(url):
            return {"status": None, "url": url, "text": "", "content": b"", "content_type": "",
                    "error": "disallowed by robots.txt", "robots_blocked": True}
        host = urlparse(url).netloc
        wait = self.delay - (time.time() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self.session.get(url, timeout=self.timeout)
            for _ in range(self.retries):
                if resp.status_code not in (429, 503):
                    break
                # Rate limited: wait as asked (capped), then try once more.
                retry_after = resp.headers.get("Retry-After", "")
                wait_s = min(float(retry_after), 60.0) if retry_after.replace(".", "", 1).isdigit() else 15.0
                time.sleep(wait_s)
                resp = self.session.get(url, timeout=self.timeout)
            self._last[host] = time.time()
            return {"status": resp.status_code, "url": resp.url, "text": resp.text,
                    "content": resp.content, "content_type": resp.headers.get("Content-Type", ""),
                    "error": None if resp.ok else f"HTTP {resp.status_code}", "robots_blocked": False}
        except Exception as e:  # network errors are a result, not a crash
            self._last[host] = time.time()
            return {"status": None, "url": url, "text": "", "content": b"", "content_type": "",
                    "error": f"{type(e).__name__}: {e}", "robots_blocked": False}


"""
Description: Fetches a page in the persistent Playwright browser (used for
    requires_browser sites and, with --browser-fallback, to retry pages
    that came back with no tables or a block page).
Param[in] url:       Page to fetch
Param[in] headless:  Hide the window
Param[in] ready_selector:  See utils.fetch_soup_persistent_browser
Param[out] result:   Same shape as Fetcher.fetch()
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def browser_fetch(url: str, headless: bool = True, ready_selector: str = "table", block_markers=None) -> dict:
    try:
        from utils import fetch_soup_persistent_browser
        html = str(fetch_soup_persistent_browser(url, headless=headless, ready_selector=ready_selector,
                                                 block_markers=block_markers))
        return {"status": 200, "url": url, "text": html, "content": html.encode(), "content_type": "text/html",
                "error": None, "robots_blocked": False}
    except Exception as e:
        # Keep what the browser was showing, so the report rates it (BLOCKED,
        # NO_TABLES, ...) and saves it under pages/ for a look.
        seen = getattr(e, "html", "") or ""
        title = getattr(e, "title", "") or ""
        error = f"browser: {type(e).__name__}: {e}" + (f" (page title {title!r})" if title else "")
        return {"status": 200 if seen else None, "url": getattr(e, "url", "") or url, "text": seen,
                "content": seen.encode(), "content_type": "text/html", "error": error, "robots_blocked": False}


def _clean(text) -> str:
    return " ".join((text or "").split())


def _general_election_day(year: int) -> date:
    """The US general election day: the Tuesday after the first Monday in November."""
    first = date(year, 11, 1)
    first_monday = 1 + (7 - first.weekday()) % 7
    return date(year, 11, first_monday + 1)


"""
Description: Decides from a label with years but no full date (e.g. "2026
    General Election Candidate List", "2026_GG_statewide.csv") whether that
    election is over: any year before this one is; this year's general is
    over after general election day; this year's primary from October on.
Param[in] text:   The label
Param[in] years:  Years found in it
Param[in] today:  The date to compare against
Param[out] past:  bool
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def year_label_is_past(text: str, years: list, today: date) -> bool:
    if not years:
        return False
    newest = max(years)
    if newest < today.year:
        return True
    if newest > today.year:
        return False
    lowered = text.lower()
    if re.search(r"general|_gg_|-gen\b|gen\b", lowered):
        return today > _general_election_day(newest)
    if re.search(r"primary|prim", lowered):
        return today.month >= 10
    return False


"""
Description: Finds every election date / year a page talks about in its
    title, headings, and selected dropdown options, and decides whether the
    page is for an election that is already over.
Param[in] selector:  parsel Selector over the page
Param[in] today:     The date to compare against
Param[out] info:     {"label": short text naming the election, "dates":
    ISO dates found, "years": years found, "stale": bool}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def election_info(selector: Selector, today: date) -> dict:
    parts = [selector.css("title::text").get() or ""]
    parts += selector.css("h1 ::text, h2 ::text, h3 ::text, caption ::text").getall()[:12]
    parts += selector.css("select option[selected]::text").getall()[:4]
    text = _clean(" ".join(parts))
    dates = []
    for regex in _DATE_RES:
        for m in regex.finditer(text):
            try:
                if m.group(1).isdigit():
                    dates.append(date(int(m.group(3)), int(m.group(1)), int(m.group(2))))
                else:
                    dates.append(date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))))
            except ValueError:
                continue
    years = sorted({int(y) for y in _YEAR_RE.findall(text)})
    if dates:
        stale = max(dates) < today
    else:
        stale = year_label_is_past(text, years, today)
    return {"label": text[:160], "dates": sorted(d.isoformat() for d in set(dates)),
            "years": years, "stale": stale}


"""
Description: Lists the election choices a page offers -- options of any
    <select> whose id/name mentions "elec", and links whose URL carries an
    election id parameter -- so a stale config can be pointed at the next
    election without hunting through the site by hand.
Param[in] selector:  parsel Selector over the page
Param[in] base_url:  For making link URLs absolute
Param[in] limit:     Max entries returned
Param[out] options:  List of {"kind": "option"|"link", "text", "value"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def election_options(selector: Selector, base_url: str = "", limit: int = 25) -> list:
    found, seen = [], set()
    for sel in selector.css("select"):
        ident = (sel.attrib.get("id", "") + " " + sel.attrib.get("name", "")).lower()
        if "elec" not in ident:
            continue
        for opt in sel.css("option"):
            value, text = opt.attrib.get("value", ""), _clean(" ".join(opt.css("::text").getall()))
            if value and (value, text) not in seen:
                seen.add((value, text))
                found.append({"kind": "option", "text": text, "value": value})
    for a in selector.css("a[href]"):
        href = a.attrib["href"]
        text = _clean(" ".join(a.css("::text").getall()))
        if _ELECTION_PARAM_RE.search(href) and re.search(r"elect|general|primary|special|20\d\d", text, re.I):
            url = urljoin(base_url, href)
            if url not in seen:
                seen.add(url)
                found.append({"kind": "link", "text": text, "value": url})
    return found[:limit]


"""
Description: Links on a landing page that look like candidate lists:
    documents (PDF/XLSX/CSV) and pages whose link text mentions candidates,
    qualifying or filings. Used for states with no scraper yet and to find
    the current file for document states (their file names change).
Param[in] selector:  parsel Selector over the page
Param[in] base_url:  For making link URLs absolute
Param[in] limit:     Max entries returned
Param[out] links:    List of {"text", "url", "document": bool}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def candidate_links(selector: Selector, base_url: str = "", limit: int = 25) -> list:
    links, seen = [], set()
    for a in selector.css("a[href]"):
        href = a.attrib["href"].strip()
        if href.startswith(("#", "javascript:", "mailto:")):
            continue
        text = _clean(" ".join(a.css("::text").getall()))
        is_doc = bool(_DOC_EXT_RE.search(href))
        if not (_CANDIDATE_LINK_RE.search(text) or (is_doc and _CANDIDATE_LINK_RE.search(href))):
            continue
        url = urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        links.append({"text": text[:120], "url": url, "document": is_doc})
    links.sort(key=lambda link: not link["document"])
    return links[:limit]


"""
Description: Parses one fetched page with a site's configured parser and
    classifies it (see the module docstring for the statuses).
Param[in] config:   The site's election-site config
Param[in] fetched:  A Fetcher.fetch()-shaped result
Param[in] today:    For the stale-election check
Param[out] page:    Dict: url, http_status, status, records, with_office,
    with_party, title, tables, headers_seen, sample, election, election_options,
    page_size_select, incomplete, error
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_page(config: dict, fetched: dict, today: date) -> dict:
    block_re = (re.compile("|".join(re.escape(m) for m in config["block_markers"]), re.I)
                if config.get("block_markers") else _BLOCK_RE)
    page = {"url": fetched["url"], "http_status": fetched["status"], "records": 0, "with_office": 0,
            "with_party": 0, "title": "", "tables": 0, "headers_seen": [], "sample": [],
            "election": None, "election_options": [], "page_size_select": None,
            "incomplete": None, "error": fetched.get("error")}
    if fetched.get("robots_blocked"):
        page["status"] = "ROBOTS"
        return page
    if fetched["status"] is None or (fetched["status"] and fetched["status"] >= 400):
        page["status"] = "HTTP_ERROR"
        return page

    html = fetched["text"]
    selector = Selector(text=html or "<html></html>")
    page["title"] = _clean(selector.css("title::text").get())
    tables = selector.css("table")
    page["tables"] = len(tables)
    page["headers_seen"] = [_clean(" ".join(c.xpath(".//text()").getall()))
                            for c in selector.css("table th")[:12]]
    if not page["headers_seen"] and tables:
        first_row = tables[0].xpath("./tr[1]/td | ./tbody/tr[1]/td | ./thead/tr[1]/*")
        page["headers_seen"] = [_clean(" ".join(c.xpath(".//text()").getall())) for c in first_row[:12]]

    try:
        records = parse_table(selector, config["table_parser"], config.get("table_parser_config", {}))
    except Exception as e:  # a parser bug should be reported, not end the run
        records, page["error"] = [], f"parser error: {type(e).__name__}: {e}"
    page["records"] = len(records)
    page["with_office"] = sum(1 for r in records if r.get("office"))
    page["with_party"] = sum(1 for r in records if r.get("party"))
    page["sample"] = records[:3]
    page["election"] = election_info(selector, today)
    page["election_options"] = election_options(selector, fetched["url"])

    if config.get("page_size"):
        page["page_size_select"] = bool(selector.css(config["page_size"]["select"]))
    hint = config.get("pagination_hint_regex")
    match = re.search(hint, html) if hint else None
    if match and int(match.group(2)) > 1:
        page["incomplete"] = f"{match.group(1)} items over {match.group(2)} pages; only page 1 is read"

    if records:
        page["status"] = "OK"
    elif block_re.search(html[:20000]):
        page["status"] = "BLOCKED"
    elif (config.get("table_parser") == "header_table"
          and has_candidate_header(selector, config.get("table_parser_config", {}))):
        # The candidate table is there with its headers but has no rows:
        # nobody has filed for this list yet. A real answer, not a failure.
        page["status"] = "NONE_FILED"
    elif not tables:
        page["status"] = "NO_TABLES"
    else:
        page["status"] = "EMPTY"
    return page


"""
Description: Checks a site whose lists are files behind download links
    (config "browser_downloads", Minnesota): gets past the bot check in the
    browser, downloads every file, parses each with its column layout, and
    rates each file like a page.
Param[in] site, config, today, headless, save_dir:  As check_site()
Param[in] fetch_fn:  Injected for tests; defaults to
    utils.fetch_downloads_persistent_browser
Param[out] result:   Same keys as check_site()
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_browser_downloads(site: str, config: dict, today: date, headless: bool = True, save_dir: str = None,
                            fetch_fn=None, manual_files: bool = False, store_dir: str = "data") -> dict:
    from election_table_parsers import apply_county_scope, parse_delimited
    url = config["start_urls"][0]
    specs = config["browser_downloads"]
    from spider_runner import manual_download_dir
    manual_dir = manual_download_dir(site, store_dir)
    items = [{k: d[k] for k in ("name", "click", "label") if k in d} for d in specs]
    if not headless and not manual_files:
        print(f"  {site}: opening a browser window for {url} -- complete any check or CAPTCHA there; "
              "it downloads the candidate files and closes by itself. If it gets stuck, it prints "
              "manual steps and waits for you.", flush=True)
    pages, files, error = [], {}, None
    try:
        if manual_files:
            from utils import read_manual_downloads
            files = read_manual_downloads(manual_dir, items)
        else:
            if fetch_fn is None:
                from utils import fetch_downloads_persistent_browser as fetch_fn
            files = fetch_fn(url, items, headless=headless, ready_selector=config.get("ready_selector", "table"),
                             block_markers=config.get("block_markers"), manual_dir=manual_dir, site_name=site)
    except Exception as e:
        error = f"browser: {type(e).__name__}: {e}"
        seen = getattr(e, "html", "") or ""
        page = check_page(config, {"status": 200 if seen else None, "url": url, "text": seen,
                                   "content": seen.encode(), "error": error, "robots_blocked": False}, today)
        if page["status"] == "EMPTY":
            page["status"] = "HTTP_ERROR"  # the form page itself never has the list
        if save_dir and seen:
            os.makedirs(save_dir, exist_ok=True)
            page["saved_html"] = os.path.join(save_dir, f"{site}_00.html")
            with open(page["saved_html"], "w", encoding="utf-8") as f:
                f.write(seen)
        pages.append(page)
    for i, spec in enumerate(specs):
        if error:
            break
        got = files.get(spec["name"])
        page = {"url": f"{url}#{spec['name']}", "http_status": 200 if got else None, "records": 0,
                "with_office": 0, "with_party": 0, "title": (got or {}).get("filename", ""), "tables": 0,
                "headers_seen": [], "sample": [], "election": None, "election_options": [],
                "page_size_select": None, "incomplete": None, "error": None, "via_browser": True}
        if not got:
            page.update(status="HTTP_ERROR", error=f"the {spec['name']!r} download was not received")
        else:
            records = apply_county_scope(parse_delimited(got["content"], spec["parser"]), config.get("state", ""))
            page["delivered_via"] = got.get("via", "download")
            page.update(records=len(records), sample=records[:3],
                        with_office=sum(1 for r in records if r.get("office")),
                        with_party=sum(1 for r in records if r.get("party")),
                        status="OK" if records else "EMPTY")
            if not records:
                page["error"] = ("the file parsed to nothing: its column layout may have changed "
                                 "(compare the site's file format description with the config)")
            if save_dir:
                os.makedirs(save_dir, exist_ok=True)
                page["saved_html"] = os.path.join(save_dir, f"{site}_{i:02d}_{spec['name']}.txt")
                with open(page["saved_html"], "wb") as f:
                    f.write(got["content"])
        pages.append(page)
    status, problems = summarize_pages(pages)
    if error:
        problems.insert(0, f"Could not get the files: {error}")
    return {"site": site, "state": config.get("state", ""), "kind": "html", "status": status, "stale": False,
            "election_chosen": None, "records": sum(p["records"] for p in pages), "urls_checked": len(pages),
            "urls_total": len(specs), "problems": problems, "pages": pages,
            "verification": config.get("verification")}


"""
Description: Rolls a site's page results up into one status and a list of
    plain-English problems with what to do about each.
Param[in] pages:   check_page() results for every start URL
Param[out] (status, problems)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def summarize_pages(pages: list):
    statuses = [p["status"] for p in pages if p["status"] != "INDEX"]
    if statuses and all(st in SUCCESS_STATUSES for st in statuses):
        status = "OK" if "OK" in statuses else ("OFF_CYCLE" if "OFF_CYCLE" in statuses else "NONE_FILED")
    elif any(st in SUCCESS_STATUSES for st in statuses):
        status = "PARTIAL"
    else:
        for candidate in STATUS_ORDER[2:]:
            if candidate in statuses:
                status = candidate
                break
        else:
            status = "EMPTY"

    problems = []
    def count(s):
        return sum(1 for p in pages if p["status"] == s)
    if count("HTTP_ERROR"):
        errs = sorted({p["error"] or "" for p in pages if p["status"] == "HTTP_ERROR"})
        problems.append(f"{count('HTTP_ERROR')} URL(s) failed to load ({'; '.join(errs)[:200]}). "
                        "A 404 usually means the election id in the URL is gone; pick a new one.")
    if count("ROBOTS"):
        problems.append(f"{count('ROBOTS')} URL(s) are disallowed by robots.txt; the spider will skip them.")
    if count("BLOCKED"):
        problems.append("Bot protection / CAPTCHA / firewall page. Re-run with --browser-fallback; if that parses, "
                        "set requires_browser=True (run once with --headed if it asks for a CAPTCHA).")
    bot_http = [p for p in pages if p["status"] == "HTTP_ERROR" and p.get("http_status") in _BOT_HTTP_STATUSES]
    if bot_http:
        problems.append(f"{len(bot_http)} URL(s) answered HTTP {bot_http[0]['http_status']}, which usually means the "
                        "site refuses scripts rather than that the page is gone. Re-run with --browser-fallback.")
    if count("NONE_FILED"):
        problems.append(f"{count('NONE_FILED')} list(s) have the candidate table but nobody has filed yet "
                        "(normal early in a filing period; not a failure).")
    if count("NO_TABLES"):
        problems.append(f"{count('NO_TABLES')} page(s) had no <table>: JavaScript-rendered or a form post. "
                        "Re-run with --browser-fallback; if that parses, set requires_browser=True.")
    empty = [p for p in pages if p["status"] == "EMPTY"]
    if empty:
        heads = sorted({h for p in empty for h in p["headers_seen"] if h})[:15]
        titles = sorted({p["title"] for p in empty if p["title"]})[:3]
        problems.append(f"{len(empty)} page(s) had tables but no candidates (titles: {titles}; headers seen: "
                        f"{heads}). Add unknown labels to header_aliases, or check the URL is right.")
    ok = [p for p in pages if p["status"] == "OK"]
    if ok and sum(p["with_office"] for p in ok) < sum(p["records"] for p in ok) / 2:
        problems.append("Most records have no office: add the office header to header_aliases, or set "
                        "group_rows='office' if the office is a heading row.")
    if ok and not any(p["with_party"] for p in ok):
        problems.append("No record has a party (fine for nonpartisan lists; otherwise alias the party column).")
    if any(p["incomplete"] for p in pages):
        problems.append(f"{sum(1 for p in pages if p['incomplete'])} page(s) are paged and only page 1 is read.")
    if any(p["page_size_select"] is False for p in pages if p["status"] not in ("HTTP_ERROR", "ROBOTS")):
        problems.append("The configured page_size dropdown was not found; only the default page size is read.")
    return status, problems


"""
Description: Checks one configured election site: fetches every start URL
    (or the first `max_urls`), checks each page, and rolls them up.
Param[in] site:      Key in ELECTION_SITE_CONFIGS
Param[in] fetcher:   A Fetcher (or a fake with .fetch(url))
Param[in] today:     For the stale-election check
Param[in] max_urls:  Only check this many start URLs (None = all)
Param[in] browser_fallback:  Retry NO_TABLES/BLOCKED pages in the browser
Param[in] headless:  For the browser path
Param[in] save_dir:  Save every fetched page here (None = don't)
Param[in] browser_fetch_fn:  Injected for tests; defaults to browser_fetch
Param[out] result:   {"site", "state", "kind": "html", "status", "stale",
    "records", "urls_checked", "problems", "pages", "verification"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_site(site: str, fetcher, today: date = None, max_urls: int = None,
               browser_fallback: bool = False, headless: bool = True, save_dir: str = None,
               browser_fetch_fn=None, browser_downloads_fn=None, manual_files: bool = False) -> dict:
    today = today or date.today()
    browser_fetch_fn = browser_fetch_fn or browser_fetch
    config = get_election_site_config(site)  # also resolves county sub-sites ("tx_harris")
    if config.get("requires_browser") and config.get("browser_downloads"):
        return check_browser_downloads(site, config, today=today, headless=headless, save_dir=save_dir,
                                       fetch_fn=browser_downloads_fn, manual_files=manual_files)
    urls = list(config["start_urls"])
    ready = config.get("ready_selector", "table")
    chosen = None
    pre_fetched = {}
    if config.get("election_select") and urls and not config.get("requires_browser"):
        import election_select
        first = fetcher.fetch(urls[0])
        if first.get("text"):
            urls, chosen = election_select.choose_urls(Selector(text=first["text"]), urls,
                                                       config["election_select"], today)
            if urls[0] == config["start_urls"][0]:
                pre_fetched[urls[0]] = first
    urls = urls[: max_urls or None]
    pages = []
    queue = list(urls)
    followed = set()
    i = -1
    while queue:
        url = queue.pop(0)
        i += 1
        if url in pre_fetched:
            fetched = pre_fetched.pop(url)
            used_browser = False
        elif config.get("requires_browser"):
            if not headless:
                print(f"  {site}: opening a browser window for {url} -- complete any check or CAPTCHA there; "
                      "it closes by itself once the candidate list loads.", flush=True)
            fetched = browser_fetch_fn(url, headless=headless, ready_selector=ready,
                                       block_markers=config.get("block_markers"))
            used_browser = True
        else:
            fetched = fetcher.fetch(url)
            used_browser = False
        page = check_page(config, fetched, today)
        # Index pages (Virginia): check the lists they link to instead.
        if config.get("follow_links") and url not in followed and fetched.get("text") and not page["records"]:
            links = follow_link_urls(Selector(text=fetched["text"]), fetched["url"], config["follow_links"])
            if links:
                followed.update(links)
                queue.extend(links)
                page["status"] = "INDEX"
                page["followed_links"] = links
        needs_browser = (page["status"] in ("NO_TABLES", "BLOCKED", "EMPTY")
                         or (page["status"] == "HTTP_ERROR" and page["http_status"] in _BOT_HTTP_STATUSES))
        if browser_fallback and not used_browser and needs_browser:
            browser_fetched = browser_fetch_fn(url, headless=headless, ready_selector=ready,
                                               block_markers=config.get("block_markers"))
            retry = check_page(config, browser_fetched, today)
            retry["via_browser_fallback"] = True
            if retry["status"] == "OK":
                retry["error"] = "parsed only in the browser: set requires_browser=True"
            page = retry
            if browser_fetched.get("text"):
                fetched = browser_fetched
        page["via_browser"] = used_browser or page.get("via_browser_fallback", False)
        if save_dir and fetched.get("text"):
            os.makedirs(save_dir, exist_ok=True)
            path = os.path.join(save_dir, f"{site}_{i:02d}.html")
            with open(path, "w", encoding="utf-8") as f:
                f.write(fetched["text"])
            page["saved_html"] = path
        pages.append(page)

    status, problems = summarize_pages(pages)
    if config.get("follow_links") and pages and all(p["status"] == "INDEX" for p in pages):
        status = "NONE_FILED"
        problems.append("The index page links no candidate lists matching follow_links yet "
                        "(normal between elections).")
    elif config.get("follow_links") and pages and pages[0]["status"] not in ("INDEX", "OK") and \
            pages[0].get("tables") == 0:
        problems.append("The index page had none of the expected candidate-list links; check follow_links.")
    stale = bool(pages) and all(p["election"] and p["election"]["stale"] for p in pages if p["status"] == "OK") \
        and any(p["status"] == "OK" for p in pages)
    off_cycle = config.get("off_cycle_until")
    if off_cycle and today.isoformat() < off_cycle:
        # Between cycles the site may show a past election, nothing, or an
        # error page; none of that is a problem until the next cycle opens.
        if status not in ("OK", "PARTIAL"):
            problems = [f"Off cycle until {off_cycle} (no election with candidate filing before then); "
                        f"the page answered {status}, which is ignored until then."] + problems
            status = "OFF_CYCLE"
        stale = False
    if chosen:
        problems.insert(0, f"Election picked from the page's dropdown: {chosen['text']} "
                           f"({config['election_select']['param']}={chosen['value']}).")
    if stale:
        options = [o for p in pages for o in p["election_options"]][:10]
        problems.append("The page(s) show an election that is already over, so no NEW candidates will "
                        "appear. Point the config at the next election"
                        + (f"; choices seen on the page: {[o['text'] or o['value'] for o in options]}"
                           if options else " (no election choices were found on the page)") + ".")
    return {
        "site": site, "state": config.get("state", ""), "kind": "html", "status": status, "stale": stale,
        "election_chosen": chosen,
        "records": sum(p["records"] for p in pages), "urls_checked": len(pages),
        "urls_total": len(config["start_urls"]), "problems": problems, "pages": pages,
        "verification": config.get("verification"),
    }


"""
Description: Checks a state that has no scraper: fetches its landing page
    and lists the candidate-list links on it.
Param[in] entry:    A state_registry.STATES entry
Param[in] fetcher:  A Fetcher (or fake)
Param[in] save_dir: Save the landing page here (None = don't)
Param[out] result:  {"site": None, "state", "abbr", "kind": "landing",
    "status": "NOT_CONFIGURED" or "HTTP_ERROR"/"ROBOTS", "landing_url",
    "links", "problems"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_landing(entry: dict, fetcher, save_dir: str = None) -> dict:
    url = entry["landing_url"]
    fetched = fetcher.fetch(url)
    result = {"site": None, "state": entry["name"], "abbr": entry["abbr"], "kind": "landing",
              "source_type": entry["source_type"], "landing_url": url, "links": [], "problems": [],
              "records": 0, "stale": False}
    if fetched.get("robots_blocked"):
        result["status"] = "ROBOTS"
        result["problems"].append("robots.txt disallows the landing page.")
        return result
    if fetched["status"] is None or fetched["status"] >= 400:
        result["status"] = "HTTP_ERROR"
        result["problems"].append(f"Landing page failed: {fetched.get('error')}. The URL in state_registry.py "
                                  "may have moved.")
        return result
    selector = Selector(text=fetched["text"] or "<html></html>")
    result["links"] = candidate_links(selector, fetched["url"])
    result["status"] = "NOT_CONFIGURED"
    if save_dir and fetched.get("text"):
        os.makedirs(save_dir, exist_ok=True)
        path = os.path.join(save_dir, f"landing_{entry['abbr'].lower()}.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(fetched["text"])
        result["saved_html"] = path
    hint = {"html": "Add an election_site_configs.py entry (try header_table first).",
            "document": "Add a document_site_configs.py entry for its PDF/XLSX.",
            "county": "County-run: add per-county configs for the biggest counties.",
            "unknown": "Find the official list first."}[entry["source_type"]]
    result["problems"].append(f"No scraper yet ({entry['source_type']}). {hint}")
    return result


"""
Description: Works out which checks to run from the names given on the
    command line (site keys, postal codes or state names; nothing = all).
Param[in] names:  List of strings
Param[in] include_unconfigured:  Also check states with no scraper
Param[out] (sites, document_sites, county_states, landing_entries,
    unknown_names); county sub-sites ("tx_harris") go in sites or
    document_sites by their kind
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def select_targets(names: list, include_unconfigured: bool = True):
    real_sites = [s for s in ELECTION_SITE_CONFIGS if not s.startswith("example")]
    doc_sites = _document_sites()
    county_states = list(county_site_configs.COUNTY_STATES)
    if not names:
        sites = real_sites
        docs = list(doc_sites)
        landings = [e for _, e in sorted(state_registry.STATES.items())
                    if not state_registry.scraper_key(e)] if include_unconfigured else []
        return sites, docs, county_states, landings, []
    sites, docs, counties, landings, unknown = [], [], [], [], []
    for name in names:
        key = name.strip()
        if key.lower() in real_sites:
            sites.append(key.lower())
            continue
        if key.lower() in doc_sites:
            docs.append(key.lower())
            continue
        source = county_site_configs.find_source(key.lower())
        if source:  # one county of a county state, e.g. tx_harris
            (sites if source["kind"] == "html" else docs).append(key.lower())
            continue
        entry = state_registry.find_state(key)
        if entry is None:
            unknown.append(name)
        elif entry.get("election_site"):
            sites.append(entry["election_site"])
        elif entry.get("document_site"):
            docs.append(entry["document_site"])
        elif entry.get("county_site"):
            counties.append(entry["county_site"])
        else:
            landings.append(entry)
    return sites, docs, counties, landings, unknown


def _document_sites() -> dict:
    try:
        from document_site_configs import DOCUMENT_SITE_CONFIGS
        return DOCUMENT_SITE_CONFIGS
    except ImportError:  # pragma: no cover
        return {}


"""
Description: Checks one document (PDF/XLSX) state: finds the current file
    from its landing page (or uses the fixed URL), downloads it, and parses
    it with the configured document reader.
Param[in] site:     Key in document_site_configs.DOCUMENT_SITE_CONFIGS
Param[in] fetcher:  A Fetcher (or fake)
Param[in] today:    For the stale check (by year in the file name/link text)
Param[in] save_dir: Save the downloaded document here
Param[out] result:  Same keys as check_site(), kind "document"
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_document_site(site: str, fetcher, today: date = None, save_dir: str = None,
                        browser_fallback: bool = False, headless: bool = True, browser_raw_fn=None) -> dict:
    import document_reader
    today = today or date.today()
    from document_site_configs import get_document_site_config
    config = get_document_site_config(site)  # also resolves county sub-sites ("oh_franklin")
    docs = config.get("documents") or [config]
    result = {"site": site, "state": config.get("state", ""), "kind": "document", "status": "EMPTY",
              "stale": False, "records": 0, "urls_checked": 0, "urls_total": len(docs), "problems": [],
              "pages": [], "verification": config.get("verification")}
    pages, labels = [], []
    for i, doc in enumerate(docs):
        merged = {**config, **doc}
        page = {"url": merged.get("document_url") or merged.get("landing_url"), "http_status": None,
                "status": "HTTP_ERROR", "records": 0, "with_office": 0, "with_party": 0, "title": "",
                "tables": 0, "headers_seen": [], "sample": [], "election": None, "election_options": [],
                "page_size_select": None, "incomplete": None, "error": None}
        def browser_raw(url):
            fn = browser_raw_fn
            if fn is None:
                from utils import fetch_persistent_browser_raw as fn
            try:
                return fn(url, headless=headless, block_markers=merged.get("block_markers"))
            except Exception as e:
                return {"status": None, "url": url, "text": "", "content": b"", "content_type": "",
                        "error": f"browser: {e}", "robots_blocked": False}

        fetch = browser_raw if merged.get("requires_browser") else fetcher.fetch
        try:
            located = document_reader.locate_document(merged, fetch)
        except Exception as e:
            located = None
            # Sites that refuse scripts (HTTP 403) often serve a real browser.
            if browser_fallback and not merged.get("requires_browser") and \
                    any(f"HTTP {code}" in str(e) for code in _BOT_HTTP_STATUSES):
                try:
                    located = document_reader.locate_document(merged, browser_raw)
                    page["via_browser_fallback"] = True
                except Exception as e2:
                    e = e2
            if located is None:
                page["error"] = f"could not find the document: {e}"
                pages.append(page)
                continue
        fetched = located["fetched"]
        page.update(url=located["url"], http_status=fetched["status"], title=located.get("link_text", ""),
                    election_options=located.get("choices", []), error=fetched.get("error"))
        if page.get("via_browser_fallback") and page["http_status"] and page["http_status"] < 400:
            page["error"] = "loaded only in the browser: set requires_browser=True in document_site_configs.py"
        if fetched.get("robots_blocked"):
            page["status"] = "ROBOTS"
        elif fetched["status"] is None or fetched["status"] >= 400:
            page["status"] = "HTTP_ERROR"
        else:
            try:
                records = document_reader.parse_document(fetched["content"], located["url"], merged)
            except Exception as e:
                records, page["error"] = [], f"parser error: {type(e).__name__}: {e}"
            page.update(records=len(records), sample=records[:3],
                        with_office=sum(1 for r in records if r.get("office")),
                        with_party=sum(1 for r in records if r.get("party")),
                        status="OK" if records else "EMPTY")
            labels.append(located["url"] + " " + located.get("link_text", ""))
            if save_dir and fetched.get("content"):
                os.makedirs(save_dir, exist_ok=True)
                ext = os.path.splitext(urlparse(located["url"]).path)[1] or ".bin"
                path = os.path.join(save_dir, f"{site}_doc{i:02d}{ext}")
                with open(path, "wb") as f:
                    f.write(fetched["content"])
                page["saved_html"] = path
        pages.append(page)
    result["pages"] = pages
    result["urls_checked"] = len(pages)
    result["status"], result["problems"] = summarize_pages(pages)
    result["records"] = sum(p["records"] for p in pages)
    result["stale"] = result["records"] > 0 and bool(labels) and all(
        year_label_is_past(label, [int(y) for y in _YEAR_RE.findall(label)], today) for label in labels)
    off_cycle = config.get("off_cycle_until")
    if off_cycle and today.isoformat() < off_cycle:
        if result["status"] not in ("OK", "PARTIAL"):
            result["problems"].insert(0, f"Off cycle until {off_cycle}; the {result['status']} answer is "
                                         "ignored until then.")
            result["status"] = "OFF_CYCLE"
        result["stale"] = False
    if result["stale"]:
        result["problems"].append("The newest document found is for a past year; the next election's list "
                                  "may not be posted yet.")
    return result


"""
Description: Checks one news outlet the way NewsSpider reads it: its
    configured feeds, or the feeds/news sitemaps discovered from its
    homepage and robots.txt, parsed with NewsSpider.parse_feed() itself.
    Sitemap indexes are followed one level.
Param[in] key:       Key in news_outlets.NEWS_OUTLETS
Param[in] fetcher:   A Fetcher (or fake)
Param[in] max_age_days:  Only count entries this recent
Param[out] result:   {"site": key, "state": outlet name, "kind": "news",
    "status": OK/EMPTY/HTTP_ERROR/ROBOTS, "records": recent entries,
    "feeds": [{"url", "status", "entries"}], "problems"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_outlet(key: str, fetcher, max_age_days: int = 30) -> dict:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from scrapy.http import HtmlResponse, Request, TextResponse
    from PoliticalPoller.spiders.news_spider import NewsSpider
    import news_outlets
    outlet = news_outlets.NEWS_OUTLETS[key]
    result = {"site": key, "state": outlet["name"], "kind": "news", "status": "EMPTY", "records": 0,
              "feeds": [], "problems": [], "stale": False, "urls_checked": 0, "urls_total": 0}
    if outlet.get("disabled"):
        result["status"] = "DISABLED"
        result["problems"].append(f"Disabled: {outlet['disabled']}. Nothing fetched.")
        return result
    spider = NewsSpider(site=key, max_age_days=max_age_days)
    everything = NewsSpider(site=key, max_age_days=100000)  # to tell "old entries" from "no entries"

    def response_for(fetched, cls=TextResponse):
        return cls(url=fetched["url"], body=fetched["content"] or b"", encoding="utf-8",
                   request=Request(fetched["url"]))

    queue, discovered = list(spider.feeds), bool(spider.feeds)
    if not queue:
        home = fetcher.fetch(spider.homepage)
        if home["status"] and home["status"] < 400:
            queue += [r.url for r in spider.discover_feeds(response_for(home, HtmlResponse))
                      if r.callback == spider.parse_feed and "/robots.txt" not in r.url]
        else:
            queue += [r.url for r in spider.probe_common_paths()]
        robots_url = "{0.scheme}://{0.netloc}/robots.txt".format(urlparse(spider.homepage))
        robots = fetcher.fetch(robots_url)
        if robots["status"] == 200:
            queue += [r.url for r in spider.discover_sitemaps(response_for(robots))]
    statuses, followed, seen = [], 0, set()
    while queue:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        fetched = fetcher.fetch(url)
        entry = {"url": url, "status": fetched["status"], "entries": 0, "all_entries": 0, "newest": None,
                 "error": fetched.get("error")}
        if fetched.get("robots_blocked"):
            statuses.append("ROBOTS")
        elif not fetched["status"] or fetched["status"] >= 400:
            statuses.append("HTTP_ERROR")
        else:
            body = (fetched["content"] or b"")[:3000].lower()
            if not any(tag in body for tag in (b"<rss", b"<feed", b"<urlset", b"<sitemapindex", b"<rdf")):
                entry["error"] = ("not a feed: the response is " + ("an HTML page (possibly a bot check)"
                                  if b"<html" in body or b"<!doctype" in body else "not RSS/Atom/sitemap XML"))
                statuses.append("EMPTY")
                result["feeds"].append(entry)
                continue
            for out in spider.parse_feed(response_for(fetched)):
                if isinstance(out, Request):
                    if followed < spider.max_sitemaps:
                        queue.append(out.url)
                        followed += 1
                else:
                    entry["entries"] += 1
            dates = []
            for out in everything.parse_feed(response_for(fetched)):
                if not isinstance(out, Request):
                    entry["all_entries"] += 1
                    if out.get("published_date"):
                        dates.append(str(out["published_date"]))
            entry["newest"] = max(dates) if dates else None
            statuses.append("OK" if entry["entries"] else "EMPTY")
        result["feeds"].append(entry)
    # Probed paths that weren't feeds are noise; keep them only when nothing worked.
    if not discovered and "OK" in statuses:
        result["feeds"] = [f for f in result["feeds"] if f["entries"] or f["all_entries"]]
    result["records"] = sum(f["entries"] for f in result["feeds"])
    result["urls_checked"] = result["urls_total"] = len(result["feeds"])
    result["status"] = "OK" if "OK" in statuses else next(
        (st for st in ("ROBOTS", "HTTP_ERROR") if st in statuses), "EMPTY")
    for f in result["feeds"]:
        if f["entries"]:
            continue
        if f["all_entries"]:
            why = (f"{f['all_entries']} entries, none in the last {max_age_days} days"
                   + (f" (newest dated {f['newest'][:10]})" if f["newest"] else " (entries carry no dates)"))
        else:
            why = f["error"] or "no entries"
        result["problems"].append(f"{f['url']}: {why}")
    if result["status"] != "OK":
        result["problems"].append("No working feed. Find the outlet's RSS feed and add it under 'feeds' in "
                                  "news_outlets.py, or mark the outlet disabled if it refuses automated readers.")
    return result


"""
Description: Checks a county state (TX, OH): every configured source (the
    statewide list and each configured county) with check_site() /
    check_document_site(), rolled up into one result with county coverage.
    With max_counties, only the first N configured counties are checked
    (the statewide source always is).
Param[in] state_key:  "tx" / "oh"
Param[in] fetcher:    A Fetcher (or fake)
Param[in] today, max_urls, browser_fallback, headless, save_dir:  As check_site()
Param[in] max_counties:  Limit on counties checked (None = all configured)
Param[out] result:    {"site": state_key, "state", "kind": "county", "status",
    "stale", "records", "counties": [{"key", "county", "status", "records",
    "stale"}], "coverage": county_site_configs.coverage(), "problems", "pages"}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def check_county_state(state_key: str, fetcher, today: date = None, max_urls: int = None,
                       browser_fallback: bool = False, headless: bool = True, save_dir: str = None,
                       max_counties: int = None) -> dict:
    meta = county_site_configs.COUNTY_STATES[state_key]
    cov = county_site_configs.coverage(state_key)
    sources = county_site_configs.configured_sources(state_key)
    statewide = [s for s in sources if s["county"] is None]
    county_sources = [s for s in sources if s["county"]][: max_counties or None]
    results, rows = [], []
    for source in statewide + county_sources:
        try:
            if source["kind"] == "html":
                r = check_site(source["key"], fetcher, today=today, max_urls=max_urls,
                               browser_fallback=browser_fallback, headless=headless, save_dir=save_dir)
            else:
                r = check_document_site(source["key"], fetcher, today=today, save_dir=save_dir,
                                        browser_fallback=browser_fallback, headless=headless)
        except Exception as e:
            r = {"status": "HTTP_ERROR", "records": 0, "stale": False, "pages": [],
                 "problems": [f"check crashed: {e!r}"]}
        results.append((source, r))
        rows.append({"key": source["key"], "county": source["county"] or "(statewide)", "status": r["status"],
                     "records": r["records"], "stale": r.get("stale", False)})

    problems = [f"{cov['configured']} of {cov['counties']} counties configured"
                + (", plus the statewide list" if cov["statewide"] else "")
                + f". Add counties in PoliticalPoller/county_data/{meta['csv']} "
                  f"(./PoliticalPoller/cli.py counties {state_key} --discover helps find their lists)."]
    for source, r in results:
        if r["status"] != "OK":
            label = source["county"] or "statewide list"
            problems += [f"{label} ({source['key']}): {p}" for p in r["problems"][:3]] or \
                        [f"{label} ({source['key']}): {r['status']}"]
    statuses = [r["status"] for _, r in results]
    if not results:
        status = "NOT_CONFIGURED"
    elif all(st in SUCCESS_STATUSES for st in statuses):
        status = "OK" if "OK" in statuses else "NONE_FILED"
    elif any(st in SUCCESS_STATUSES for st in statuses):
        status = "PARTIAL"
    else:
        status = next((st for st in STATUS_ORDER[2:] if st in statuses), "EMPTY")
    ok_results = [r for _, r in results if r["status"] == "OK"]
    return {
        "site": state_key, "state": meta["state"], "kind": "county", "status": status,
        "stale": bool(ok_results) and all(r.get("stale") for r in ok_results),
        "records": sum(r["records"] for _, r in results), "urls_checked": len(results),
        "urls_total": len(sources), "counties": rows, "coverage": cov, "problems": problems,
        "pages": [p for _, r in results for p in r.get("pages", [])],
    }


"""
Description: Writes report.json and report.md for a finished check.
Param[in] results:  List of check_* results
Param[in] out_dir:  Folder to write into
Param[in] started:  When the run started (UTC datetime)
Param[out] paths:   (json_path, md_path)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def write_report(results: list, out_dir: str, started: datetime):
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "report.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({"started": started.isoformat(), "results": results}, f, indent=2, default=str)

    lines = [f"# State check, {started:%Y-%m-%d %H:%M} UTC", "",
             "| State | Site | Kind | Status | Records | URLs | Past election? |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['state']} | {r.get('site') or '-'} | {r['kind']} | {r['status']} | {r['records']} | "
                     f"{r.get('urls_checked', '-')}/{r.get('urls_total', '-')} | {'yes' if r.get('stale') else ''} |")
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    lines += ["", "**Totals:** " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), ""]
    for r in results:
        if not r["problems"] and not r.get("links"):
            continue
        lines += [f"## {r['state']} ({r.get('site') or r.get('abbr')}) - {r['status']}", ""]
        lines += [f"- {p}" for p in r["problems"]]
        for page in r.get("pages", []):
            if page["status"] != "OK":
                lines.append(f"  - `{page['status']}` {page['url']}"
                             + (f" (saved: `{page['saved_html']}`)" if page.get("saved_html") else ""))
        if r.get("kind") == "county":
            lines.append("")
            lines.append("  | County | Source | Status | Records |")
            lines.append("  |---|---|---|---|")
            for row in r["counties"]:
                lines.append(f"  | {row['county']} | {row['key']} | {row['status']} | {row['records']} |")
        for feed in r.get("feeds", []):
            lines.append(f"  - feed {feed['url']}: {feed['entries']} recent entries")
        for link in r.get("links", [])[:10]:
            lines.append(f"  - {'[doc] ' if link['document'] else ''}[{link['text'] or link['url']}]({link['url']})")
        lines.append("")
    md_path = os.path.join(out_dir, "report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return json_path, md_path


def _print_row(r: dict) -> None:
    flag = " (past election)" if r.get("stale") else ""
    urls = f"{r.get('urls_checked', '-')}/{r.get('urls_total', '-')}" if r["kind"] != "landing" else "-"
    unit = "sources" if r["kind"] == "county" else "urls"
    print(f"  {r['state'][:16]:<16} {str(r.get('site') or r.get('abbr')):<6} {r['status']:<14} "
          f"{r['records']:>6} rec  {urls:>6} {unit}{flag}", flush=True)


"""
Description: CLI entry point; see the module docstring. Exit status is 0
    when every configured state is OK, 1 otherwise (2 for bad arguments).
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def main(argv=None, fetcher=None, today: date = None) -> int:
    ap = argparse.ArgumentParser(description="Check every state's candidate-list spider against the live site.")
    ap.add_argument("states", nargs="*", help="site keys, postal codes or state names (default: all)")
    ap.add_argument("--max-urls", type=int, default=None,
                    help="check only the first N start URLs per site (default: all)")
    ap.add_argument("--browser-fallback", action="store_true",
                    help="retry pages with no tables / a block page in the Playwright browser")
    ap.add_argument("--headed", action="store_true", help="show the browser window (CAPTCHAs)")
    ap.add_argument("--manual-files", action="store_true",
                    help="download-only sites (mn): check the hand-saved files in data/manual_downloads/<site>/ "
                         "instead of opening the browser")
    ap.add_argument("--skip-browser-sites", action="store_true",
                    help="skip requires_browser sites (e.g. mn) entirely")
    ap.add_argument("--max-counties", type=int, default=None,
                    help="county states (TX, OH): check only the first N configured counties")
    ap.add_argument("--configured-only", action="store_true",
                    help="don't fetch landing pages of states with no scraper")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between requests to one host")
    ap.add_argument("--no-save", action="store_true", help="don't save fetched pages")
    ap.add_argument("--out", default=DEFAULT_REPORT_DIR, help="report folder root")
    ap.add_argument("--json", action="store_true", help="print the full JSON report to stdout")
    ap.add_argument("--news", action="store_true",
                    help="also check the news outlets for the chosen states (all outlets when no states given)")
    ap.add_argument("--news-only", action="store_true", help="check only the news outlets")
    args = ap.parse_args(argv)

    sites, docs, county_states, landings, unknown = select_targets(
        args.states, include_unconfigured=not args.configured_only)
    if unknown:
        print(f"Unknown state/site: {unknown}. Known sites: {sorted(ELECTION_SITE_CONFIGS)}", file=sys.stderr)
        return 2
    if args.skip_browser_sites:
        sites = [s for s in sites if not get_election_site_config(s).get("requires_browser")]

    started = datetime.now(timezone.utc)
    out_dir = os.path.join(args.out, started.strftime("%Y%m%dT%H%M%SZ"))
    save_dir = None if args.no_save else os.path.join(out_dir, "pages")
    fetcher = fetcher or Fetcher(delay=args.delay)
    today = today or date.today()

    outlets = []
    if args.news or args.news_only:
        import news_outlets
        postal = [state_registry.find_state(n)["abbr"] for n in args.states if state_registry.find_state(n)]
        outlets = news_outlets.outlets_for_states(postal or None)
    if args.news_only:
        sites, docs, county_states, landings = [], [], [], []

    print(f"Checking {len(sites)} HTML site(s), {len(docs)} document site(s), {len(county_states)} county "
          f"state(s), {len(landings)} unconfigured state(s), {len(outlets)} news outlet(s)...", flush=True)
    results = []
    for site in sites:
        try:
            r = check_site(site, fetcher, today=today, max_urls=args.max_urls,
                           browser_fallback=args.browser_fallback, headless=not args.headed, save_dir=save_dir,
                           manual_files=args.manual_files)
        except Exception as e:  # one broken site must not end the walk
            r = {"site": site, "state": get_election_site_config(site).get("state", site), "kind": "html",
                 "status": "HTTP_ERROR", "stale": False, "records": 0, "problems": [f"check crashed: {e!r}"],
                 "pages": []}
        results.append(r)
        _print_row(r)
    for site in docs:
        try:
            r = check_document_site(site, fetcher, today=today, save_dir=save_dir,
                                    browser_fallback=args.browser_fallback, headless=not args.headed)
        except Exception as e:
            r = {"site": site, "state": site, "kind": "document",
                 "status": "HTTP_ERROR", "stale": False, "records": 0, "problems": [f"check crashed: {e!r}"],
                 "pages": []}
        results.append(r)
        _print_row(r)
    for state_key in county_states:
        r = check_county_state(state_key, fetcher, today=today, max_urls=args.max_urls,
                               browser_fallback=args.browser_fallback, headless=not args.headed,
                               save_dir=save_dir, max_counties=args.max_counties)
        results.append(r)
        _print_row(r)
        for row in r["counties"]:
            print(f"      {row['county'][:22]:<22} {row['key']:<20} {row['status']:<12} {row['records']:>6} rec"
                  + (" (past election)" if row["stale"] else ""), flush=True)
    for entry in landings:
        r = check_landing(entry, fetcher, save_dir=save_dir)
        results.append(r)
        _print_row(r)
    for key in outlets:
        try:
            r = check_outlet(key, fetcher)
        except Exception as e:
            r = {"site": key, "state": key, "kind": "news", "status": "HTTP_ERROR", "records": 0, "stale": False,
                 "problems": [f"check crashed: {e!r}"], "feeds": []}
        results.append(r)
        _print_row(r)

    json_path, md_path = write_report(results, out_dir, started)
    print(f"\nReport: {md_path}\n        {json_path}")
    if args.json:
        print(json.dumps(results, indent=2, default=str))
    configured = [r for r in results if r["kind"] not in ("landing", "news")]
    if args.news_only:
        configured = results
    return 0 if all(r["status"] in SUCCESS_STATUSES for r in configured) else 1


if __name__ == "__main__":
    sys.exit(main())
