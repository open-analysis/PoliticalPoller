# -*- coding: utf-8 -*-

"""
Description: Reads candidate lists that states publish only as documents
    (PDF, XLSX or CSV) instead of an HTML table. Two steps:

      1. locate_document(): find the CURRENT file. Several states rename the
         file with every update ("...as of 3-10-2026", "_1.pdf"), so a config
         normally names a landing page and a link pattern, and the newest
         matching link is used. A fixed "document_url" is also allowed.
      2. parse_document(): turn the file into rows of cell text (pdfplumber
         for PDFs, openpyxl for XLSX, csv for CSV) and map the columns by
         header text with election_table_parsers.parse_rows(), the same way
         the HTML states are read.

    run_document_site() ties them together and returns records shaped like
    run_election_spider()'s, so the candidate store, the all-states run and
    the website treat document states like any other.
LLM: claude-opus-5.5
"""

import csv
import io
import os
import re
import sys
from urllib.parse import urljoin, urlparse

from parsel import Selector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from election_table_parsers import build_candidate_records, parse_rows  # noqa: E402

_YEAR_RE = re.compile(r"(20\d{2})")
_DATE_IN_NAME_RE = re.compile(r"(?<!\d)(\d{1,2})[-._](\d{1,2})[-._](\d{2,4})(?!\d)")


"""
Description: Works out a document's type from its URL, then its bytes
    (an HTML page holding the list as a table counts as "html").
Param[in] content:  The file's bytes
Param[in] url:      Where it came from
Param[out] kind:    "pdf", "xlsx", "csv", "html" or "" (unknown)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def document_kind(content: bytes, url: str = "") -> str:
    path = urlparse(url).path.lower()
    if path.endswith(".pdf") or content[:5] == b"%PDF-":
        return "pdf"
    if path.endswith((".xlsx", ".xlsm")) or content[:2] == b"PK":
        return "xlsx"
    if path.endswith((".csv", ".txt")):
        return "csv"
    head = content[:4096].lstrip().lower()
    if path.endswith((".html", ".htm", ".aspx", ".asp", ".php")) or head.startswith((b"<!doctype html", b"<html")) \
            or b"<table" in content[:200000].lower():
        return "html"
    return ""


"""
Description: Rows of cell text from a PDF, one list per table row, across
    every page. Uses pdfplumber's table finder; a config can pass
    "pdf_table_settings" (e.g. {"vertical_strategy": "text",
    "horizontal_strategy": "text"}) for PDFs drawn without ruling lines.
Param[in] content:  PDF bytes
Param[in] config:   The document config
Param[out] rows:    List of lists of str
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def pdf_rows(content: bytes, config: dict) -> list:
    import pdfplumber
    rows = []
    settings = config.get("pdf_table_settings") or {}
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables(settings) or []:
                rows.extend([["" if c is None else c for c in row] for row in table])
    return rows


"""
Description: Rows of cell text from every sheet (or config "sheet") of an
    XLSX workbook.
Param[in] content:  XLSX bytes
Param[in] config:   The document config
Param[out] rows:    List of lists of str
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def xlsx_rows(content: bytes, config: dict) -> list:
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    sheets = [book[config["sheet"]]] if config.get("sheet") else book.worksheets
    rows = []
    for sheet in sheets:
        for row in sheet.iter_rows(values_only=True):
            rows.append(["" if v is None else (v.strftime("%m/%d/%Y") if hasattr(v, "strftime") else str(v))
                         for v in row])
    return rows


"""
Description: Rows of cell text from a CSV (UTF-8, falling back to cp1252,
    which several state exports use).
Param[in] content:  CSV bytes
Param[out] rows:    List of lists of str
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def csv_rows(content: bytes) -> list:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return [row for row in csv.reader(io.StringIO(text))]


"""
Description: Parses a downloaded candidate-list document into raw records
    (no site/state/source stamps yet).
Param[in] content:  The file's bytes
Param[in] url:      Where it came from (for the type)
Param[in] config:   The document config ("table_parser_config" holds the
    parse_rows() options)
Param[out] records: List of dicts from parse_rows()
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def parse_document(content: bytes, url: str, config: dict) -> list:
    kind = config.get("document_type") or document_kind(content, url)
    if kind == "pdf":
        rows = pdf_rows(content, config)
    elif kind == "xlsx":
        rows = xlsx_rows(content, config)
    elif kind == "csv":
        rows = csv_rows(content)
    elif kind == "html":
        # The "document" is a web page with the list as an HTML table
        # (Colorado links its official candidate list this way).
        from election_table_parsers import parse_table
        html = content.decode("utf-8", "replace")
        return parse_table(Selector(text=html), "header_table", config.get("table_parser_config") or {})
    else:
        raise ValueError(f"Can't tell what kind of document {url!r} is; set document_type in its config.")
    return parse_rows(rows, config.get("table_parser_config") or {})


def _link_rank(url: str, text: str, prefer: list) -> tuple:
    """Higher sorts first: preferred words, then the newest year, then the
    newest date-like token in the file name, then the longer (more
    specific) URL."""
    blob = f"{url} {text}".lower()
    pref = sum(1 for word in prefer if word.lower() in blob)
    years = [int(y) for y in _YEAR_RE.findall(blob)]
    dates = []
    for m in _DATE_IN_NAME_RE.finditer(urlparse(url).path):
        month, day, year = (int(g) for g in m.groups())
        year += 2000 if year < 100 else 0
        if 1 <= month <= 12 and 1 <= day <= 31:
            dates.append((year, month, day))
    return (pref, max(years) if years else 0, max(dates) if dates else (0, 0, 0), len(url))


"""
Description: Finds the current candidate-list file for a document state.
    With "document_url" in the config, that URL is used as is. Otherwise
    the "landing_url" is fetched and every link whose URL or text matches
    "link_pattern" (a regex) is ranked: words in "prefer" first (e.g.
    "general"), then the newest year, then the newest date in the file name.
Param[in] config:  The document config
Param[in] fetch:   A function url -> Fetcher.fetch()-shaped dict
Param[out] found:  {"url", "fetched" (the document's fetch result),
    "link_text", "choices" (the other matching links, best first)}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def locate_document(config: dict, fetch) -> dict:
    if config.get("document_url"):
        url = config["document_url"]
        return {"url": url, "fetched": fetch(url), "link_text": "", "choices": []}

    landing = fetch(config["landing_url"])
    if landing.get("robots_blocked"):
        raise RuntimeError(f"robots.txt disallows {config['landing_url']}")
    if landing["status"] is None or landing["status"] >= 400:
        raise RuntimeError(f"landing page {config['landing_url']} failed: {landing.get('error')}")
    pattern = re.compile(config["link_pattern"], re.I)
    selector = Selector(text=landing["text"] or "<html></html>")
    candidates, seen = [], set()
    for a in selector.css("a[href]"):
        href = a.attrib["href"].strip()
        text = " ".join(" ".join(a.css("::text").getall()).split())
        url = urljoin(landing["url"], href)
        if url in seen or not (pattern.search(href) or pattern.search(text)):
            continue
        seen.add(url)
        candidates.append((url, text))
    if not candidates:
        from state_check import candidate_links
        seen_links = candidate_links(selector, landing["url"], limit=8)
        hint = ("; candidate-list links on the page: "
                + "; ".join(f"{l['text'] or '(no text)'} <{l['url']}>" for l in seen_links)) if seen_links else \
            "; the page has no candidate-list links at all (it may build them with JavaScript: try requires_browser)"
        raise RuntimeError(f"no link on {config['landing_url']} matches {config['link_pattern']!r}{hint}")
    prefer = config.get("prefer") or []
    candidates.sort(key=lambda c: _link_rank(c[0], c[1], prefer), reverse=True)
    url, text = candidates[0]
    return {"url": url, "fetched": fetch(url), "link_text": text,
            "choices": [{"kind": "link", "text": t, "value": u} for u, t in candidates[1:10]]}


"""
Description: Locates, downloads and parses every document of a document
    state (a config may list several under "documents", e.g. a statewide
    and an all-counties file) and returns stamped candidate records.
Param[in] site:    Key in document_site_configs.DOCUMENT_SITE_CONFIGS
Param[in] fetch:   A function url -> Fetcher.fetch()-shaped dict; None
    builds a state_check.Fetcher (robots.txt honoured), or the Playwright
    browser for configs with requires_browser=True
Param[out] records: List of dicts shaped like run_election_spider() output
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def run_document_site(site: str, fetch=None) -> list:
    from document_site_configs import get_document_site_config
    config = get_document_site_config(site)
    if fetch is None and config.get("requires_browser"):
        from utils import fetch_persistent_browser_raw
        fetch = lambda url: fetch_persistent_browser_raw(url, block_markers=config.get("block_markers"))  # noqa: E731
    elif fetch is None:
        from state_check import Fetcher
        fetch = Fetcher(delay=2.0).fetch
    records = []
    for doc in config.get("documents") or [config]:
        merged = {**config, **doc}
        located = locate_document(merged, fetch)
        fetched = located["fetched"]
        if fetched.get("robots_blocked"):
            print(f"WARNING: {site}: robots.txt disallows {located['url']}; skipped.", file=sys.stderr)
            continue
        if fetched["status"] is None or fetched["status"] >= 400:
            print(f"WARNING: {site}: {located['url']} failed ({fetched.get('error')}); skipped.", file=sys.stderr)
            continue
        raw = parse_document(fetched["content"], located["url"], merged)
        if not raw:
            print(f"WARNING: {site}: parsed 0 records from {located['url']}. "
                  f"Run ./check_states.sh {site} and look at the saved file.", file=sys.stderr)
        records.extend(build_candidate_records(raw, site, config.get("state", ""), located["url"]))
    return records
