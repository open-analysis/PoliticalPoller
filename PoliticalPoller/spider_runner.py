"""
Description: Functions that run the PoliticalPoller project's spiders
    (news_spider.py / election_spider.py) -- or, for bot-protected
    election sites, the equivalent Playwright-based fetch-and-parse path
    -- and return their results as plain lists of dicts. Split out of
    site_reader.py so site_reader.py can stay focused on the
    find_politician() orchestration layer, and so
    other code can import just these spider-running functions without
    pulling in site_reader.py's requests/BeautifulSoup/Playwright fetch
    machinery it doesn't need.
LLM: claude-sonnet-5
"""

import json
import os
import re
import subprocess
import sys
import tempfile

from utils import fetch_soup_persistent_browser

"""
Description: Returns True if `article`'s title or summary mentions every one of the
    given candidate/election/location terms (case-insensitive substring
    match) in its title or summary (NewsArticleItem.summary: the feed's
    description, or the page's og:description). Terms left as None are
    simply not checked.
Param[in] article:    One article dict, as returned by run_news_spider()
Param[in] candidate:  Candidate name to require in the title, or None
Param[in] election:   Election name/cycle to require in the title (e.g.
    "2026 midterms"), or None
Param[in] location:   State/location to require in the title, or None
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def _article_matches(
    article: dict,
    candidate: str = None,
    election: str = None,
    location: str = None,
) -> bool:
    text = ((article.get("title") or "") + " " + (article.get("summary") or "")).lower()
    terms = [t for t in (candidate, election, location) if t]
    return all(t.lower() in text for t in terms)

"""
Description: Runs the PoliticalPoller Scrapy project's NewsSpider for a
    given configured site (see PoliticalPoller/site_configs.py) and returns
    the scraped articles as a list of dicts, optionally filtered down to
    ones mentioning a given candidate, election, and/or state/location.

    Runs Scrapy out-of-process via `scrapy crawl`, rather than importing
    CrawlerProcess in-process, so its Twisted reactor never has to share a
    process with the synchronous Playwright browser calls used elsewhere
    (utils.py's fetch_soup_* functions) -- both manage their own event
    loop and don't mix safely in one process.
Param[in] site:         Site key from PoliticalPoller/site_configs.py,
    e.g. "cnn"
Param[in] candidate:    Only return articles whose title mentions this
    candidate name, if given
Param[in] election:     Only return articles whose title mentions this
    election name/cycle, if given
Param[in] location:     Only return articles whose title mentions this
    state/location, if given
Param[in] project_dir:  Path to the PoliticalPoller project (the directory
    containing scrapy.cfg)
Param[in] timeout:      Max seconds to let the crawl run before killing it
Param[in] save:         If True (default), merge everything the crawl
    scraped into candidate_store's news store (news_<site>.json in
    store_dir, alongside the candidates_<site>.json election files).
    The *unfiltered* scrape is saved, so the store stays a complete record
    of the site regardless of what filters this call used.
Param[in] store_dir:    Directory the per-site JSON files live in; None
    uses candidate_store.DEFAULT_STORE_DIR (the same one election data uses)
Param[in] verbose:      Print the save summary (False when run in bulk)
Param[in] spider_args:  Extra spider arguments (-a key=value), e.g.
    {"max_age_days": 7} for feed-mode outlets
Param[out] articles:    List of dicts (title, url, site, published_date,
    scraped_at), one per scraped article matching every given filter (or
    every scraped article, if no filters were given)
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def run_news_spider(
    site: str,
    candidate: str = None,
    election: str = None,
    location: str = None,
    project_dir: str = "PoliticalPoller",
    timeout: int = 1800,
    save: bool = True,
    store_dir: str = None,
    spider_args: dict = None,
    verbose: bool = True,
) -> list:
    with tempfile.NamedTemporaryFile(
        suffix=".jsonl", delete=False
    ) as tmp:
        output_path = tmp.name

    cmd = [
        "scrapy", "crawl", "news",
        "-a", f"site={site}",
        "-o", output_path,
    ]
    for key, value in (spider_args or {}).items():
        cmd += ["-a", f"{key}={value}"]

    try:
        result = subprocess.run(
            cmd,
            cwd=project_dir,
            timeout=timeout,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            f"scrapy crawl news -a site={site} did not finish within "
            f"{timeout}s."
        ) from e

    if result.returncode != 0:
        raise RuntimeError(
            f"scrapy crawl news -a site={site} failed "
            f"(exit {result.returncode}):\n{result.stderr}"
        )

    articles = []
    with open(output_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                articles.append(json.loads(line))
    os.remove(output_path)

    if save:
        sys.path.append(project_dir)
        import candidate_store

        kwargs = {} if store_dir is None else {"store_dir": store_dir}
        summary = candidate_store.upsert_news_articles(site, articles, **kwargs)
        if verbose:
            print(
                f"Saved news for {site!r} to {summary['path']}: "
                f"{len(summary['new_articles'])} new, "
                f"{len(summary['updated_articles'])} updated, "
                f"{summary['unchanged']} unchanged ({summary['total']} total on file)."
            )

    if candidate or election or location:
        articles = [
            a for a in articles
            if _article_matches(a, candidate=candidate, election=election, location=location)
        ]

    return articles

"""
Description: Condenses a finished `scrapy crawl` run's stderr into the facts
    that explain an empty result: the HTTP statuses it got, whether a
    pipeline dropped items (Scrapy's `item_dropped_count`), whether
    robots.txt blocked requests, and any "parsed 0 records" lines the
    ElectionSpider logged (which carry the page title and header cells).
Param[in] stderr:  The crawl's captured stderr (may be empty or None)
Param[out] facts:  List of short strings, empty if nothing notable was found
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def _scrapy_run_facts(stderr: str) -> list:
    stderr = stderr or ""
    facts = []
    statuses = re.findall(r"'downloader/response_status_count/(\d+)': (\d+)", stderr)
    if statuses:
        facts.append("HTTP responses: " + ", ".join(f"{n}x {code}" for code, n in statuses))
    dropped = re.search(r"'item_dropped_count': (\d+)", stderr)
    if dropped and int(dropped.group(1)):
        facts.append(
            f"{dropped.group(1)} parsed item(s) were dropped by a pipeline "
            "(see the 'Dropped:' lines in the Scrapy log)"
        )
    if "robotstxt/forbidden" in stderr:
        facts.append("robots.txt forbade one or more requests")
    for line in stderr.splitlines():
        if "parsed 0 records" in line:
            facts.append(line.split("] ", 1)[-1].strip())
    return facts


"""
Description: Prints a one-paragraph warning to stderr when
    run_election_spider() is about to return no records, so an empty result
    is never silent (a wrong URL, a JavaScript-only page, an unknown header
    and a pipeline that drops everything all otherwise look identical).
Param[in] site:   Election site key
Param[in] facts:  Strings explaining what happened, e.g. from
    _scrapy_run_facts() or the browser path's page title / table count
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def _warn_no_records(site: str, facts: list) -> None:
    detail = "; ".join(facts) if facts else "no further detail was available"
    print(
        f"WARNING: run_election_spider({site!r}) returned 0 records -- {detail}. "
        f"Run ./probe_site.sh {site} to see what the parser sees.",
        file=sys.stderr,
    )


"""
Description: Fetches and parses a site's downloadable candidate files
    (config "browser_downloads"): solves any bot check in the persistent
    browser, clicks each download link, parses each file with
    parse_delimited() and its own column layout, and stamps the records.
Param[in] site:       Site key
Param[in] config:     The site's config
Param[in] headless:   Browser mode
Param[in] fetch_fn:   Injected for tests; defaults to
    utils.fetch_downloads_persistent_browser
Param[in] store_dir:  Data folder (the manual files live under it)
Param[in] manual_only: Skip the browser; read the hand-saved files from
    data/manual_downloads/<site>/ (utils.read_manual_downloads)
    When the live download fails, hand-saved files no older than
    _manual_fallback_days() are used instead (with a warning); without them
    it raises, pointing at the manual steps. Either way the outcome is
    written to data/download_status_<site>.json for the run report.
Param[out] records:   Stamped candidate records from every file
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def manual_download_dir(site: str, store_dir: str = None) -> str:
    """Where hand-saved download files for `site` go: data/manual_downloads/<site>/."""
    return os.path.join(store_dir or "data", "manual_downloads", site)


DEFAULT_MANUAL_FALLBACK_DAYS = 7


def download_status_path(site: str, store_dir: str = None) -> str:
    """data/download_status_<site>.json: how the last run got a download-only
    site's files (live, or hand-saved fallback), or why it couldn't."""
    return os.path.join(store_dir or "data", f"download_status_{site}.json")


def load_download_status(site: str, store_dir: str = None) -> dict:
    try:
        with open(download_status_path(site, store_dir), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_download_status(site: str, store_dir: str, status: dict) -> None:
    from datetime import datetime, timezone
    status = {"at": datetime.now(timezone.utc).isoformat(), **status}
    path = download_status_path(site, store_dir)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2)


def _manual_fallback_days(config: dict) -> float:
    """How old hand-saved files may be and still stand in for a failed live
    download: PP_MANUAL_FALLBACK_DAYS (set by run_all.sh --manual-max-age-days),
    else the site's manual_fallback_days, else 7. 0 turns the fallback off."""
    env = os.environ.get("PP_MANUAL_FALLBACK_DAYS")
    if env not in (None, ""):
        return float(env)
    return float(config.get("manual_fallback_days", DEFAULT_MANUAL_FALLBACK_DAYS))


"""
Description: Hand-saved files recent enough to stand in for a failed live
    download.
Param[in] manual_dir:  data/manual_downloads/<site>
Param[in] items:       The site's download items
Param[in] max_days:    Oldest allowed age; 0 = never fall back
Param[out] (files, saved_at ISO date of the OLDEST file) or None
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def _recent_manual_files(manual_dir: str, items: list, max_days: float):
    import time as _time
    from datetime import datetime, timezone
    from utils import read_manual_downloads
    if max_days <= 0:
        return None
    try:
        files = read_manual_downloads(manual_dir, items)
    except FileNotFoundError:
        return None
    oldest = min(f["mtime"] for f in files.values())
    if _time.time() - oldest > max_days * 86400:
        return None
    return files, datetime.fromtimestamp(oldest, timezone.utc).isoformat()


def run_browser_downloads(site: str, config: dict, headless: bool = True, fetch_fn=None, store_dir: str = None,
                          manual_only: bool = False) -> list:
    from election_table_parsers import apply_county_scope, build_candidate_records, parse_delimited
    from utils import manual_download_instructions
    start_url = config["start_urls"][0]
    specs = config["browser_downloads"]
    items = [{k: d[k] for k in ("name", "click", "label") if k in d} for d in specs]
    manual_dir = manual_download_dir(site, store_dir)
    how_to = os.path.join(manual_dir, "HOW_TO.txt")
    if manual_only:
        from utils import read_manual_downloads
        files = read_manual_downloads(manual_dir, items)
        from datetime import datetime, timezone
        _write_download_status(site, store_dir, {"ok": True, "via": "manual-import", "saved_at": datetime.fromtimestamp(
            min(f["mtime"] for f in files.values()), timezone.utc).isoformat()})
    else:
        if fetch_fn is None:
            from utils import fetch_downloads_persistent_browser as fetch_fn
        try:
            files = fetch_fn(start_url, items, headless=headless,
                             ready_selector=config.get("ready_selector", "table"),
                             block_markers=config.get("block_markers"), manual_dir=manual_dir, site_name=site)
            _write_download_status(site, store_dir, {
                "ok": True, "via": ", ".join(sorted({f.get("via", "download") for f in files.values()}))})
        except Exception as e:
            max_days = _manual_fallback_days(config)
            fallback = _recent_manual_files(manual_dir, items, max_days)
            manual_download_instructions(site, start_url, items, manual_dir)   # (re)writes HOW_TO.txt
            if fallback is None:
                _write_download_status(site, store_dir, {"ok": False, "error": str(e)[:500], "how_to": how_to})
                raise RuntimeError(
                    f"{site}: the automatic download failed ({str(e).splitlines()[0][:200]}) and there are no "
                    f"hand-saved files from the last {max_days:g} day(s) in {manual_dir}. "
                    f"Manual steps: {how_to}") from e
            files, saved_at = fallback
            print(f"WARNING: {site}: the automatic download failed; using the hand-saved files in {manual_dir} "
                  f"(saved {saved_at[:16].replace('T', ' ')} UTC).", file=sys.stderr)
            _write_download_status(site, store_dir, {"ok": True, "via": "hand-saved files (fallback)",
                                                     "saved_at": saved_at, "error": str(e)[:500],
                                                     "how_to": how_to})
    records = []
    for spec in specs:
        got = files.get(spec["name"])
        if not got:
            _warn_no_records(site, [f"the {spec['name']!r} download was not received"])
            continue
        raw = parse_delimited(got["content"], spec["parser"])
        if not raw:
            _warn_no_records(site, [f"the {spec['name']!r} file ({got.get('filename')}) parsed to nothing; "
                                    "its layout may have changed (see the site's file format description)"])
        apply_county_scope(raw, config.get("state", ""))
        records.extend(build_candidate_records(raw, site, config.get("state", ""),
                                               f"{start_url}#{spec['name']}"))
    return records


"""
Description: Runs the appropriate crawl path for a configured government
    election/candidate site and returns scraped candidates as a list of
    dicts, regardless of whether the site needs Scrapy or a real browser.

    Document states (document_site_configs.py) go through
    document_reader.run_document_site(). Otherwise dispatches on
    election_site_configs.py's "requires_browser" flag:
      - True  (e.g. "mn"): fetches with utils.fetch_soup_persistent_browser()
        (Playwright + stealth + manual-CAPTCHA-solve), then parses the
        resulting HTML with the *same* table parser ElectionSpider would
        use, via election_table_parsers.parse_table().
      - False: runs `scrapy crawl elections -a site=<site>` out-of-process,
        for the same reactor-isolation reason run_news_spider() does.

    Both paths finish by calling election_table_parsers.
    build_candidate_records() (the same helper ElectionSpider.parse()
    uses) to attach site/state/source_url/scraped_at, so this always
    returns the same shape of list[dict] that run_news_spider() does --
    one dict per record, every field present, regardless of which fetch
    strategy a given site needed.
Param[in] site:          Site key from
    PoliticalPoller/election_site_configs.py, e.g. "mn"
Param[in] project_dir:   Path to the PoliticalPoller project (only used
    for the Scrapy path)
Param[in] headless:      Only used for the browser path; pass False once
    if a site starts blocking, to solve a CAPTCHA manually
Param[in] timeout:       Max seconds for the Scrapy path before killing it
Param[in] store_dir:    County states only: where county_status_<state>.json
    is written (None = "data")
Param[out] candidates:   List of dicts, each with: site, state,
    office_level, office, candidate_name, party, website, file_date,
    source_url, scraped_at
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def run_election_spider(
    site: str,
    project_dir: str = "PoliticalPoller",
    headless: bool = True,
    timeout: int = 1800,
    store_dir: str = None,
) -> list:
    sys.path.append(project_dir)
    from election_site_configs import ELECTION_SITE_CONFIGS, get_election_site_config
    from election_table_parsers import build_candidate_records, parse_table

    # County states (TX, OH): every configured county, merged.
    import county_site_configs
    if site in county_site_configs.COUNTY_STATES:
        import county_runner
        records, report = county_runner.run_county_state(
            site, store_dir=store_dir or "data", headless=headless,
            timeout=min(timeout, 900))
        if report["failed"]:
            print(f"WARNING: {site}: {len(report['failed'])} of {report['sources']} source(s) failed: "
                  + "; ".join(f"{k} ({e})" for k, e in report["failed"][:10]), file=sys.stderr)
        if not records:
            _warn_no_records(site, [f"{report['sources']} county source(s) configured of "
                                    f"{report['counties']} counties; none returned records"])
        return records

    # Document states (PDF/XLSX/CSV lists) and document county sources have their own reader.
    if site not in ELECTION_SITE_CONFIGS:
        from document_site_configs import DOCUMENT_SITE_CONFIGS
        source = county_site_configs.find_source(site)
        if site in DOCUMENT_SITE_CONFIGS or (source and source["kind"] == "document"):
            import document_reader
            records = document_reader.run_document_site(site)
            if not records:
                _warn_no_records(site, ["the document(s) parsed to nothing"])
            return records

    config = get_election_site_config(site)

    if config.get("requires_browser") and config.get("browser_downloads"):
        # Lists offered only as files behind postback links (Minnesota).
        return run_browser_downloads(site, config, headless=headless, store_dir=store_dir)

    if config.get("requires_browser"):
        start_url = config["start_urls"][0]
        soup = fetch_soup_persistent_browser(
            start_url, headless=headless, ready_selector=config.get("ready_selector", "table"),
            block_markers=config.get("block_markers"),
        )

        from parsel import Selector
        selector = Selector(text=str(soup))
        raw_records = parse_table(
            selector, config["table_parser"], config.get("table_parser_config", {})
        )
        records = build_candidate_records(
            raw_records, site, config.get("state", ""), start_url
        )
        if not records:
            title = soup.title.get_text(strip=True) if soup.title else ""
            _warn_no_records(site, [
                f"the page at {start_url} had title {title!r} and "
                f"{len(soup.find_all('table'))} table(s)"
            ])
        return records

    with tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False) as tmp:
        output_path = tmp.name

    cmd = ["scrapy", "crawl", "elections", "-a", f"site={site}", "-o", output_path]

    try:
        result = subprocess.run(
            cmd, cwd=project_dir, timeout=timeout, capture_output=True, text=True
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            f"scrapy crawl elections -a site={site} did not finish within "
            f"{timeout}s."
        ) from e

    if result.returncode != 0:
        raise RuntimeError(
            f"scrapy crawl elections -a site={site} failed "
            f"(exit {result.returncode}):\n{result.stderr}"
        )

    # Already shaped by build_candidate_records() inside ElectionSpider --
    # this just loads what Scrapy's JSONL feed export wrote.
    candidates = []
    with open(output_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                candidates.append(json.loads(line))
    os.remove(output_path)

    if not candidates:
        _warn_no_records(site, _scrapy_run_facts(result.stderr))

    return candidates

"""
Description: Runs run_election_spider() for a site and merges the result
    into that site's persisted candidate store (see
    PoliticalPoller/candidate_store.py): candidates already on file get
    their fields refreshed in place, newly-filed candidates get added,
    and nothing is deleted just because one run didn't see it (a vanished
    row could be a site hiccup rather than a real withdrawal, so removal
    stays a human decision).

    This is the entry point to call each time an election cycle comes
    around (or periodically during filing season) to keep a site's saved
    candidate list in sync with what's actually posted, rather than
    re-scraping from scratch and discarding history every time.
Param[in] site:         Election site key from
    PoliticalPoller/election_site_configs.py, e.g. "mn"
Param[in] project_dir:  Path to the PoliticalPoller project (only used
    for sites crawled via Scrapy, and to import candidate_store.py)
Param[in] store_dir:    Directory the per-site candidate JSON files live
    in (see candidate_store.DEFAULT_STORE_DIR)
Param[in] headless:     Only used for sites fetched via browser; pass
    False once if a site starts blocking, to solve a CAPTCHA manually
Param[in] timeout:      Max seconds for the Scrapy path before killing it
Param[in] verbose:      Print the per-candidate summary (False when run in bulk)
Param[out] summary:     Dict with "new_candidates" / "new_offices" /
    "updated_offices" (lists of labels), "unchanged" (a count),
    "collisions" (notes on any newly-detected same-name candidates or splits
    -- see candidate_store.py), "review" (review flags newly raised this
    run), "open_review" (count of all open flags), and "store" (the full merged store just saved)
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def sync_election_candidates(
    site: str,
    project_dir: str = "PoliticalPoller",
    store_dir: str = None,
    headless: bool = True,
    timeout: int = 1800,
    verbose: bool = True,
) -> dict:
    sys.path.append(project_dir)
    import candidate_store

    fresh_records = run_election_spider(
        site, project_dir=project_dir, headless=headless, timeout=timeout, store_dir=store_dir
    )

    kwargs = {}
    if store_dir is not None:
        kwargs["store_dir"] = store_dir

    summary = candidate_store.upsert_candidates(site, fresh_records, **kwargs)
    if not verbose:
        return summary

    print(
        f"Synced {site!r}: {len(summary['new_candidates'])} new candidates, "
        f"{len(summary['new_offices'])} new offices for known candidates, "
        f"{len(summary['updated_offices'])} updated, {summary['unchanged']} unchanged."
    )
    for label in summary["new_candidates"]:
        print(f"  + {label}")
    for label in summary["new_offices"]:
        print(f"  » {label}")
    for label in summary["updated_offices"]:
        print(f"  ~ {label}")
    for note in summary.get("collisions", []):
        print(f"  ! possible same-name collision -- {note}")
    for flag in summary.get("review", []):
        print(f"  ? review [{flag['kind']}] {flag['detail']} (flag {flag['flag_id']})")
    other_open = summary.get("open_review", 0) - len(summary.get("review", []))
    if other_open > 0:
        print(f"  {other_open} earlier review flag(s) still open -- see "
              f"candidate_store.list_review_flags({site!r}) / dismiss_review_flag().")

    return summary