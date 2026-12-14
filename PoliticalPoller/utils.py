"""
Description: Generic, reusable utility functions split out of
    site_reader.py: everything here is a building block (an HTTP/browser
    fetch strategy, or a low-level HTML parsing helper) rather than a
    top-level entry point. site_reader.py imports from this module and
    stays focused on orchestration (read_page, find_politician, etc.).

The candidate results page this was originally written against renders a
single results table where each <tr> has up to 6 <td> cells that encode a
hierarchy through *which column* has text:

    col 0 -> Office Level   (e.g. "Federal Offices", "State Offices")
    col 1 -> Office/Race    (e.g. "U.S. Senator", "State Senator District 1")
    col 2 -> Candidate Name (or the literal header "Candidate Name")
    col 3 -> Party
    col 4 -> Website
    col 5 -> File Date

Rows that only set col 0 or col 1 are "header" rows that update the current
context; blank rows are separators; rows with a real name in col 2 are
candidate records.
LLM: claude-sonnet-5
"""

import logging
import re
import time
import requests
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from playwright_stealth import Stealth
import sys, os
sys.path.append(os.path.join(os.path.dirname(__file__), '../utils'))
import custom_exceptions

# A more browser-like header set. A bare User-Agent alone is an easy
# fingerprint for bot-detection; matching what a real Chrome request sends
# (Accept, Accept-Language, Accept-Encoding, Sec-Fetch-* hints) makes the
# request look far less automated.
# LLM: claude-sonnet-5
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

"""
Description: Extracts the base URL (scheme + host, including the full
    domain and any port) from a page URL, for use as the warm-up/session
    target in make_session(). The host must contain one of the recognized
    suffixes (.gov/.com/.org/.net) as a whole domain label, so
    "candidates.sos.mn.gov" and "example.gov.uk" qualify but
    "example.community" and a ".com" that only appears in the URL's path do
    not. A URL given without a scheme is treated as https.
Param[in] url:  Full page URL, e.g. "https://candidates.sos.mn.gov/results"
Param[out] base_url:  Scheme + host, e.g. "https://candidates.sos.mn.gov"
Raises UnableToFindBaseUrlError if the host has no recognized suffix.
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def get_base_url(url: str) -> str:
    domain_names = [".gov", ".com", ".org", ".net"]
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = parsed.hostname or ""
    host_labels = host.split(".")[1:]
    if not any(f".{label}" in domain_names for label in host_labels):
        raise custom_exceptions.UnableToFindBaseUrlError(
            f"No recognized domain suffix in the host of {url!r}", url, domain_names
        )
    port = f":{parsed.port}" if parsed.port else ""
    base_url = f"{parsed.scheme}://{host}{port}"
    logging.debug(f"Base URL ({base_url}) found")
    return base_url

"""
Description: Builds a requests.Session with full browser-like headers and
    performs a warm-up GET against the site's base URL first, so any
    anti-bot session cookies the site issues on first contact get captured
    and replayed on the real request.
Param[out] session:  A requests.Session pre-loaded with browser headers
    and warm-up cookies
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def make_session(base_url: str) -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)

    try:
        warm_up = session.get(base_url, timeout=30)
        print(f"Warm-up request to {base_url} -> status {warm_up.status_code}, "
              f"{len(warm_up.text)} bytes, cookies: {list(session.cookies.keys())}")
    except requests.RequestException as e:
        print(f"Warm-up request failed (continuing anyway): {e}")

    return session


"""
Description: Fetches the candidate results page using a plain
    requests.Session and returns it as parsed BeautifulSoup. Raises if the
    response looks like a CAPTCHA/bot-protection page instead of the real
    results table.
Param[in] url:      Page URI to fetch
Param[in] session:  Optional pre-built session (falls back to
    make_session() if not provided)
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def fetch_soup(url: str, session: requests.Session = None) -> BeautifulSoup:
    """Fetch the page and return a parsed BeautifulSoup object."""
    if session is None:
        session = make_session(get_base_url(url))

    res = session.get(url, timeout=30)
    res.raise_for_status()

    if "captcha" in res.text.lower() or "incident id" in res.text.lower():
        raise RuntimeError(
            "Blocked by a CAPTCHA/bot-protection page instead of the real "
            "results page. Session headers/cookies weren't enough to get "
            "through this time -- browser automation or a CAPTCHA-solving "
            "service would be the next step."
        )

    return BeautifulSoup(res.content, "html.parser")


DEFAULT_PROFILE_DIR = "playwright_profile"

"""
Description: Returns True if the given page HTML contains signs of a
    CAPTCHA/bot-protection challenge. The markers default to "captcha" and
    "radware" (Minnesota's); a site config can set its own with
    "block_markers" (e.g. ["cf-chl", "attention required"] for Cloudflare).
Param[in] content:  Raw page HTML to inspect
Param[in] markers:  Case-insensitive substrings; None = DEFAULT_BLOCK_MARKERS
Owner: @open-analysis
LLM: claude-sonnet-5
"""
# "request rejected" is the F5 firewall page Delaware and New Mexico serve to scripts.
DEFAULT_BLOCK_MARKERS = ("captcha", "radware", "request rejected", "the requested url was rejected")


def _looks_blocked(content: str, markers=None) -> bool:
    lowered = content.lower()
    return any(m.lower() in lowered for m in (markers or DEFAULT_BLOCK_MARKERS))

"""
Description: Returns True if the given Playwright page looks like the real
    results page again, i.e. a manually-solved CAPTCHA has cleared. Site
    independent: all three of these must hold.
      - the page is on `expected_host` (or a subdomain of it), so a
        redirect to a challenge or login host does not count;
      - the page is not showing a block page (_looks_blocked); and
      - the page contains an element matching `ready_selector`, e.g. the
        results table. A site whose real page has no <table> sets its own
        selector in election_site_configs.py ("ready_selector").
Param[in] page:            Live Playwright page object to inspect
Param[in] expected_host:   Hostname the results page is served from, e.g.
    "candidates.sos.mn.gov"
Param[in] ready_selector:  CSS selector that only the real page contains
Param[out] solved:         True when the page looks solved
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def _looks_solved(page, expected_host: str, ready_selector: str = "table", block_markers=None) -> bool:
    host = (urlparse(page.url).hostname or "").lower()
    expected = expected_host.lower()
    if not expected or not (host == expected or host.endswith("." + expected)):
        return False
    if _looks_blocked(page.content(), block_markers):
        return False
    return page.query_selector(ready_selector) is not None

class BrowserFetchError(RuntimeError):
    """A browser fetch that didn't reach the page's content. Carries what the
    browser was showing (html, url, title) so callers can save it."""

    def __init__(self, message: str, html: str = "", url: str = "", title: str = ""):
        super().__init__(message)
        self.html, self.url, self.title = html, url, title


class BrowserTimeoutError(BrowserFetchError, TimeoutError):
    """Nobody solved the page within manual_wait_seconds."""


def _safe_content(page) -> str:
    """page.content(), or "" while the page is mid-navigation (a challenge
    page redirecting itself raises 'Execution context was destroyed')."""
    try:
        return page.content()
    except Exception:
        return ""


def _page_title(page) -> str:
    try:
        return (page.title() or "").strip()
    except Exception:
        return ""


"""
Description: Opens `url` in a page and gets it to the point where
    ready_selector is showing: waits out interstitials (_settle), and in a
    headed run waits for a human to solve any check. Shared by every
    persistent-browser fetch.
Param[in] page:  A Playwright page from the persistent context
Param[in] url, headless, ready_selector, block_markers, settle_seconds,
    manual_wait_seconds:  As fetch_soup_persistent_browser
Param[out] None; raises BrowserFetchError / BrowserTimeoutError
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def _reach_page(page, url: str, headless: bool, ready_selector: str, block_markers, settle_seconds: int,
                manual_wait_seconds: int) -> None:
    expected_host = urlparse(url).hostname or ""
    page.goto(url, wait_until="domcontentloaded", timeout=30000)

    state = _settle(page, expected_host, ready_selector, block_markers, settle_seconds)
    if state != "ready":
        if headless:
            reason = ("a CAPTCHA/bot check" if state == "blocked"
                      else f"no {ready_selector!r} after {settle_seconds}s")
            raise BrowserFetchError(
                f"Blocked ({reason}), and running headless so there's no window to "
                "solve it in. Re-run with headless=False (--headed) once to solve it manually -- "
                "the persistent profile will then keep working (including headless=True) until "
                "the session expires again.",
                html=_safe_content(page), url=page.url, title=_page_title(page))

        print(f"The page at {url} hasn't shown the candidate list yet"
              + (" (it's showing a CAPTCHA/bot check)" if state == "blocked" else "")
              + ". Complete any check in the browser window; it closes by itself once the list "
                f"loads (waiting up to {manual_wait_seconds // 60} min).", flush=True)
        waited = 0
        last_message_at = 0
        while waited < manual_wait_seconds:
            if _looks_solved(page, expected_host, ready_selector, block_markers):
                print("Looks solved! Continuing...")
                break
            if waited - last_message_at >= 15:
                print(f"  ...still waiting ({waited}s elapsed; page title {_page_title(page)!r})")
                last_message_at = waited
            time.sleep(1)
            waited += 1
        else:
            raise BrowserTimeoutError(
                f"Gave up after {manual_wait_seconds}s without detecting "
                "a solved page.", html=_safe_content(page), url=page.url, title=_page_title(page))


"""
Description: Watches a freshly loaded page until it settles: the list is
    there ("ready"), a block page is showing ("blocked"), or neither after
    settle_seconds ("unknown" -- e.g. a "verifying your browser" interstitial
    whose CAPTCHA appears later, or a page that never shows the list).
    Deciding from the first snapshot alone is what used to close a headed
    window before there was anything to solve.
Param[in] page, expected_host, ready_selector, block_markers:  As _looks_solved
Param[in] settle_seconds:  How long to watch
Param[out] state:          "ready" / "blocked" / "unknown"
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def _settle(page, expected_host: str, ready_selector: str, block_markers, settle_seconds: int) -> str:
    waited = 0
    while True:
        content = _safe_content(page)
        if content and _looks_blocked(content, block_markers):
            return "blocked"
        if content and _looks_solved(page, expected_host, ready_selector, block_markers):
            return "ready"
        if waited >= settle_seconds:
            return "unknown"
        time.sleep(1)
        waited += 1


"""
Description: Fetches the page using a real Chromium browser with a
    persistent, on-disk profile so cookies/fingerprint stay consistent
    across runs. If blocked and running with a visible window, pauses and
    polls until a human manually solves the CAPTCHA, then continues; if
    headless with no window available, raises immediately with
    instructions to rerun non-headless once. This is the recommended
    method since keeping the solve and the scrape in one consistent
    browser identity avoids the TLS/JS fingerprint mismatch that breaks
    replaying saved cookies through plain requests.
Param[in] url:                  Page URI to fetch
Param[in] user_data_dir:        Folder to persist the browser profile in
Param[in] headless:             Whether to run without a visible window
Param[in] manual_wait_seconds:  Max seconds to wait for a manual CAPTCHA
    solve when headless=False and a block is detected
Param[in] ready_selector:       CSS selector that only the real results page
    contains; used to tell when a CAPTCHA has been solved (see
    _looks_solved). The expected host is taken from `url`.
Param[in] block_markers:        Site-specific block-page markers (see
    _looks_blocked); None = the defaults
Param[in] settle_seconds:       How long to watch a freshly loaded page for
    the list or a block page before deciding (see _settle). A headed run
    whose page shows neither then waits for a human like a CAPTCHA does;
    a headless one raises BrowserFetchError carrying the page it saw
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def fetch_soup_persistent_browser(
    url: str,
    user_data_dir: str = DEFAULT_PROFILE_DIR,
    headless: bool = True,
    manual_wait_seconds: int = 600,
    ready_selector: str = "table",
    block_markers=None,
    settle_seconds: int = 20,
) -> BeautifulSoup:
    expected_host = urlparse(url).hostname or ""
    with sync_playwright() as p:
        try:
            context = p.chromium.launch_persistent_context(
                user_data_dir,
                headless=headless,
                viewport={"width": 1920, "height": 1080},
            )
        except Exception as e:
            if re.search(r"ProcessSingleton|SingletonLock|already running|user data directory is already in use",
                         str(e), re.I):
                raise RuntimeError(
                    f"The browser profile {os.path.abspath(user_data_dir)!r} is in use by another browser window "
                    "(an earlier run still open, or one that crashed). Close that window, or delete the "
                    "SingletonLock file in the profile folder, and try again."
                ) from e
            raise
        try:
            stealth = Stealth()
            stealth.apply_stealth_sync(context)

            page = context.pages[0] if context.pages else context.new_page()
            _reach_page(page, url, headless, ready_selector, block_markers, settle_seconds, manual_wait_seconds)
            content = _safe_content(page)
        except BrowserFetchError:
            raise
        except Exception as e:
            raise BrowserFetchError(f"{type(e).__name__}: {e}") from e
        finally:
            context.close()

        if _looks_blocked(content, block_markers):
            raise BrowserFetchError(
                "Still blocked after the solve attempt. Something's off -- "
                "the page the browser ended on is saved with the check report.", html=content)

        return BeautifulSoup(content, "html.parser")

"""
Description: Fetches the page using a fresh, stealth-patched Playwright
    browser with no session persistence between runs. Since this site's
    CAPTCHA requires solving, a fresh unauthenticated browser hits the
    wall on every call; kept only for reference/comparison against
    fetch_soup_persistent_browser.
Param[in] url:                        Page URI to fetch
Param[in] headless:                   Whether to run without a visible
    window
Param[in] page_load_timeout_ms:       Timeout for page navigation/table
    wait, in milliseconds
Param[in] extra_wait_if_blocked_s:    Extra seconds to wait and recheck if
    a CAPTCHA page is detected, in case it's a timed challenge
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def fetch_soup_playwright(
    url: str,
    headless: bool = True,
    page_load_timeout_ms: int = 20000,
    extra_wait_if_blocked_s: int = 10,
) -> BeautifulSoup:
    with Stealth().use_sync(sync_playwright()) as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        page = context.new_page()

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=page_load_timeout_ms)

            try:
                page.wait_for_selector("table", timeout=page_load_timeout_ms)
            except PlaywrightTimeoutError:
                pass  # fall through and check content below regardless

            content = page.content()

            if "captcha" in content.lower() or "incident id" in content.lower():
                print(
                    f"CAPTCHA page detected. Waiting an extra "
                    f"{extra_wait_if_blocked_s}s in case it's a timed challenge..."
                )
                time.sleep(extra_wait_if_blocked_s)
                content = page.content()

            if "captcha" in content.lower() or "incident id" in content.lower():
                raise RuntimeError(
                    "Still blocked by CAPTCHA even with Playwright + stealth. "
                    "Next steps: try headless=False, or use a CAPTCHA-solving "
                    "service (2Captcha/Anti-Captcha/CapSolver) to "
                    "programmatically solve the challenge shown on this page."
                )

            return BeautifulSoup(content, "html.parser")

        finally:
            browser.close()

"""
Description: Returns the stripped visible text of a <td>, or an empty
    string if the cell is None.
Param[in] td:  BeautifulSoup <td> tag to read
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def _cell_text(td) -> str:
    return td.get_text(strip=True) if td is not None else ""

"""
Description: Extracts a candidate's website value from a <td>, preferring
    the href of an embedded <a> link and falling back to its visible text;
    ignores empty or placeholder hrefs (e.g. "javascript:...", bare
    "http://").
Param[in] td:  BeautifulSoup <td> tag containing the website cell
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def _extract_website(td) -> str:
    if td is None:
        return ""
    a = td.find("a")
    if a is not None:
        href = a.get("href", "").strip()
        # Ignore empty/placeholder hrefs like "http://" or "javascript:..."
        if href and not href.lower().startswith("javascript:") and href.lower() != "http://":
            return href
        text = a.get_text(strip=True)
        if text:
            return text
        return ""
    return _cell_text(td)

"""
Description: Returns the integer colspan attribute of a <td>, defaulting
    to 1 if missing or unparseable.
Param[in] td:  BeautifulSoup <td> tag to read
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def _colspan(td) -> int:
    try:
        return int(td.get("colspan", 1))
    except (TypeError, ValueError):
        return 1

"""
Description: Walks every <tr> in the parsed results page in document
    order, tracking the current office level and office name as they
    appear in header rows, and emits one record per candidate data row
    encountered.

    Note: this duplicates the row-shape logic now generalized in
    PoliticalPoller/election_table_parsers.py's
    parse_colspan_hierarchy_table(). It's kept here, unchanged, only
    because read_page() (this module's original all-in-one entry point)
    still calls it directly; new code should prefer
    run_election_spider()/sync_election_candidates() in spider_runner.py,
    which go through the shared, config-driven parser instead.
Param[in] soup:  Parsed BeautifulSoup of the results page
Param[out] records:  Flat list of dicts, each with level, office, name,
    party, website, file_date
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def parse_candidates(soup: BeautifulSoup) -> list:
    """
    Row shapes, confirmed against the real site markup (not just a
    markdown-flattened guess):

      Level row   (e.g. "Federal Offices"):
          1 <td colspan="6"> containing the label.

      Office row  (e.g. "U.S. Senator"):
          2 <td>s -- a small empty spacer <td>, then a
          <td colspan="5"> containing the label.

      Column header row ("Candidate Name" / "Party" / "Website" / "File Date"):
          6 separate <td>s, with "Candidate Name" in the 3rd.

      Candidate data row:
          5 <td>s -- an empty <td colspan="2"> (collapsing what would be
          the first two columns), then name / party / website / file date.
    """
    records = []
    current_level = None
    current_office = None

    rows = soup.find_all("tr")

    for tr in rows:
        tds = tr.find_all("td", recursive=False) or tr.find_all("td")
        if not tds:
            continue

        # --- Level row: single td, colspan >= 6 ---
        if len(tds) == 1 and _colspan(tds[0]) >= 6:
            label = _cell_text(tds[0])
            if label:
                current_level = label
            continue

        # --- Office row: 2 tds, second has colspan >= 5 ---
        if len(tds) == 2 and _colspan(tds[1]) >= 5:
            label = _cell_text(tds[1])
            if label:
                current_office = label
            continue

        # --- Column header row: 6 separate tds ---
        if len(tds) == 6:
            if _cell_text(tds[2]) == "Candidate Name":
                continue  # just the header labels, not data
            # An unexpected 6-td row that isn't the header -- skip rather
            # than misparse, since we don't have confirmed evidence of
            # this shape carrying real data.
            continue

        # --- Candidate data row: 5 tds, first is an empty colspan=2 spacer ---
        if len(tds) == 5 and _colspan(tds[0]) == 2:
            name = _cell_text(tds[1])
            if not name:
                continue  # no real candidate name; skip
            party = _cell_text(tds[2])
            website = _extract_website(tds[3])
            file_date = _cell_text(tds[4])

            records.append(
                {
                    "level": current_level,
                    "office": current_office,
                    "name": name,
                    "party": party,
                    "website": website,
                    "file_date": file_date,
                }
            )
            continue

        # Any other row shape (page chrome, nav, unrelated tables elsewhere
        # on the page) is intentionally ignored.

    return records

"""
Description: Reshapes a flat list of candidate records into a nested dict
    keyed first by office level, then by office name, each mapping to a
    list of candidate detail dicts.
Param[in] records:  Flat list of candidate dicts, as produced by
    parse_candidates
Param[out] grouped:  Nested dict of { level: { office: [candidates] } }
Owner: @open-analysis
LLM: claude-sonnet-5
"""
def group_by_office(records: list) -> dict:
    grouped = {}
    for r in records:
        level = r["level"] or "Unknown Level"
        office = r["office"] or "Unknown Office"
        candidate = {
            "name": r["name"],
            "party": r["party"],
            "website": r["website"],
            "file_date": r["file_date"],
        }
        grouped.setdefault(level, {}).setdefault(office, []).append(candidate)
    return grouped


"""
Description: Fetches one URL in the persistent Playwright browser and
    returns it in the same shape as state_check.Fetcher.fetch(), bytes
    included -- for document states whose sites refuse plain HTTP clients
    (HTTP 403 to scripts). Pages are opened in a tab (so JavaScript
    challenges run); files (PDF/XLSX/CSV) are downloaded with the browser's
    own request context after visiting the site's home page, so they carry
    the same cookies. Raises like fetch_soup_persistent_browser() when a
    CAPTCHA appears while headless.
Param[in] url:            Page or file to fetch
Param[in] user_data_dir:  Persistent profile directory
Param[in] headless:       Hide the window
Param[in] block_markers:  See _looks_blocked
Param[out] result:        {"status", "url", "text", "content",
    "content_type", "error", "robots_blocked": False}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def fetch_persistent_browser_raw(url: str, user_data_dir: str = DEFAULT_PROFILE_DIR, headless: bool = True,
                                 block_markers=None) -> dict:
    import re as _re
    is_file = bool(_re.search(r"\.(pdf|xlsx?|csv)(\?|$)", urlparse(url).path + "?", _re.I))
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(user_data_dir, headless=headless,
                                                       viewport={"width": 1920, "height": 1080})
        try:
            Stealth().apply_stealth_sync(context)
            page = context.pages[0] if context.pages else context.new_page()
            if is_file:
                parts = urlparse(url)
                page.goto(f"{parts.scheme}://{parts.netloc}/", wait_until="domcontentloaded", timeout=30000)
                resp = context.request.get(url, timeout=60000)
                body = resp.body()
                return {"status": resp.status, "url": resp.url, "text": "", "content": body,
                        "content_type": resp.headers.get("content-type", ""),
                        "error": None if resp.ok else f"HTTP {resp.status}", "robots_blocked": False}
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            content = page.content()
            if _looks_blocked(content, block_markers):
                raise RuntimeError("Blocked in the browser too" + (" (headless; re-run with --headed to solve a "
                                                                   "CAPTCHA)" if headless else ""))
            status = resp.status if resp else 200
            return {"status": status, "url": page.url, "text": content, "content": content.encode(),
                    "content_type": "text/html", "error": None if status < 400 else f"HTTP {status}",
                    "robots_blocked": False}
        finally:
            context.close()


"""
Description: Gets files a site only hands out from a button or postback
    link (Minnesota's "Downloadable Text Files" are __doPostBack links, not
    URLs). Opens `url` in the persistent browser, gets past any bot check
    exactly like fetch_soup_persistent_browser(), then clicks each link and
    captures the download it starts.
Param[in] url:        The page with the download links
Param[in] downloads:  List of {"name": key for the result, "click": CSS
    selector of the link/button}
Param[in] user_data_dir, headless, ready_selector, block_markers,
    settle_seconds, manual_wait_seconds:  As fetch_soup_persistent_browser;
    ready_selector should be something only the real page has (a download
    link), never just "table"
Param[in] download_timeout:  Seconds of automatic attempts per file before
    falling back to the manual process
Param[in] manual_dir:  Folder for files saved by hand (see
    manual_download_instructions); None = no manual fallback
Param[in] site_name:   Shown in the manual instructions
Param[out] files:     {name: {"content": bytes, "filename": suggested name}}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def fetch_downloads_persistent_browser(
    url: str,
    downloads: list,
    user_data_dir: str = DEFAULT_PROFILE_DIR,
    headless: bool = True,
    ready_selector: str = "table",
    block_markers=None,
    settle_seconds: int = 20,
    manual_wait_seconds: int = 600,
    download_timeout: int = 120,
    manual_dir: str = None,
    site_name: str = "",
) -> dict:
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(user_data_dir, headless=headless, accept_downloads=True,
                                                       viewport={"width": 1920, "height": 1080})
        try:
            Stealth().apply_stealth_sync(context)
            page = context.pages[0] if context.pages else context.new_page()
            _reach_page(page, url, headless, ready_selector, block_markers, settle_seconds, manual_wait_seconds)
            _pause_for_page(page, 2)   # let the form finish loading before clicking
            files = {}
            start_url = page.url
            run_started = time.time()
            for item in downloads:
                # A capture navigates away from the form; come back for the next link.
                if not page.query_selector(item["click"]):
                    _reach_page(page, url, headless, ready_selector, block_markers, settle_seconds,
                                manual_wait_seconds)
                    _pause_for_page(page, 2)
                files[item["name"]] = _capture_file(
                    page, context, item["click"], download_timeout, start_url, headless=headless,
                    block_markers=block_markers, manual_wait_seconds=manual_wait_seconds,
                    manual_path=os.path.join(manual_dir, f"{item['name']}.txt") if manual_dir else None,
                    manual_help=manual_download_instructions(site_name or urlparse(url).hostname, url, downloads,
                                                             manual_dir) if manual_dir else None,
                    manual_since=run_started)
            return files
        except BrowserFetchError:
            raise
        except Exception as e:
            raise BrowserFetchError(f"{type(e).__name__}: {e}") from e
        finally:
            context.close()


def _looks_like_delimited(text: str) -> bool:
    """True for text that looks like a semicolon/comma/tab-separated data file
    (several lines with several separators), not an HTML page's prose."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return False
    for sep in (";", "\t", "|", ","):
        rich = [ln for ln in lines[:50] if ln.count(sep) >= 4]
        if len(rich) >= max(1, min(len(lines), 50) // 2):
            return True
    return False


"""
Description: Clicks a link that should hand over a file and captures the
    file however the site delivers it. Sites differ: some send an
    attachment (a browser "download"), some send the file as the page
    itself (text/plain shown in the tab instead of saved), some redirect to
    a viewer URL such as "...?download=false". In order of preference:
      1. a browser download event
      2. the non-HTML document (or attachment) response the click led to
      3. the text of the page the click opened, when it is delimited data
      4. for a "download=false" URL, the same URL with download=true,
         fetched in the same browser session (same cookies)
Param[in] page, context:  The Playwright page/context (on the form page)
Param[in] selector:       CSS of the link/button
Param[in] timeout:        Seconds to wait for something to arrive
Param[in] form_url:       The form page's URL (to tell when the click navigated)
Param[out] file:          {"content": bytes, "filename": str, "via": how}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def _capture_file(page, context, selector: str, timeout: int, form_url: str, headless: bool = True,
                  block_markers=None, manual_wait_seconds: int = 600, manual_path: str = None,
                  manual_help: str = None, manual_since: float = None) -> dict:
    downloads, responses = [], []

    def on_download(download):
        downloads.append(download)

    def on_response(response):
        try:
            headers = {k.lower(): v for k, v in response.headers.items()}
            ctype = headers.get("content-type", "").lower()
            disposition = headers.get("content-disposition", "").lower()
            kind = response.request.resource_type
        except Exception:
            return
        if response.status >= 400:
            return
        if "attachment" in disposition or (kind == "document" and ctype and not ctype.startswith("text/html")):
            responses.append(response)

    new_pages = []

    def on_page(new_page):
        new_pages.append(new_page)
        new_page.on("download", on_download)

    page.on("download", on_download)
    context.on("response", on_response)   # every tab, including one the click opens
    context.on("page", on_page)
    try:
        page.click(selector)
        waited, blocked_for = 0.0, 0.0
        tried_urls, clicked_on = set(), set()
        announced = None
        manual_started = None   # seconds into the wait when the manual instructions were printed
        seen_sizes = {}
        while True:   # ends by returning a file or by the breaks below
            if downloads:
                d = downloads[0]
                with open(d.path(), "rb") as f:
                    return {"content": f.read(), "filename": d.suggested_filename, "via": "download"}
            for response in responses:
                try:
                    body = response.body()
                except Exception:
                    continue
                if body:
                    name = urlparse(response.url).path.rsplit("/", 1)[-1] or "file"
                    return {"content": body, "filename": name, "via": "response"}
            blocked = False
            for shown in [page] + new_pages:
                if shown.url in (form_url, "about:blank"):
                    continue
                html = _safe_content(shown)
                if html and _looks_blocked(html, block_markers):
                    blocked = True   # a CAPTCHA on the way to the file
                    continue
                if shown.url != announced:
                    announced = shown.url
                    print(f"  waiting for the file on {shown.url}", flush=True)
                    _pause_for_page(shown, 3)   # a viewer page may still be filling in its text
                text = _page_text(shown)
                if _looks_like_delimited(text):
                    return {"content": text.encode("utf-8"), "filename": urlparse(shown.url).path.rsplit("/", 1)[-1],
                            "via": "page text"}
                # A viewer page ("...TextView.aspx?download=false"): ask for the download itself.
                if "download=false" in shown.url.lower() and shown.url not in tried_urls:
                    tried_urls.add(shown.url)
                    alt = re.sub(r"(?i)download=false", "download=true", shown.url)
                    try:
                        resp = context.request.get(alt, timeout=60000)
                        body = resp.body() if resp.ok else b""
                        headers = {k.lower(): v for k, v in resp.headers.items()}
                        ctype = headers.get("content-type", "").lower()
                        text_body = body.decode("utf-8", "replace") if body else ""
                        is_html = ctype.startswith("text/html") or text_body.lstrip()[:15].lower().startswith(
                            ("<!doctype", "<html"))
                        if body and not is_html and not _looks_blocked(text_body[:20000], block_markers):
                            return {"content": body, "filename": urlparse(alt).path.rsplit("/", 1)[-1],
                                    "via": "download=true"}
                        if body and is_html and not _looks_blocked(text_body[:20000], block_markers):
                            # The download=true page may itself show the data in a text box.
                            data = _html_text_data(text_body)
                            if _looks_like_delimited(data):
                                return {"content": data.encode("utf-8"), "filename": "download.txt",
                                        "via": "download=true page text"}
                    except Exception as e:
                        print(f"  download=true request failed: {e}", flush=True)
                # A viewer page with its own Download button/link: click it once.
                if shown.url not in clicked_on:
                    clicked_on.add(shown.url)
                    button = _find_download_control(shown)
                    if button is not None:
                        print(f"  clicking the page's download control on {shown.url}", flush=True)
                        try:
                            button.click()
                        except Exception:
                            pass
            # A file saved by hand (the manual process) wins as soon as it is complete.
            manual = _read_manual_file(manual_path, manual_since, seen_sizes)
            if manual is not None:
                print(f"  got {manual_path} -- thanks, continuing.", flush=True)
                return {"content": manual, "filename": os.path.basename(manual_path), "via": "manual file"}
            if blocked and not headless:
                # Time spent solving a CAPTCHA doesn't count against the file wait.
                blocked_for += 0.5
                if blocked_for > manual_wait_seconds:
                    break
            elif manual_started is not None:
                if waited - manual_started > manual_wait_seconds:
                    break
                waited += 0.5
            else:
                waited += 0.5
                if waited > timeout and manual_help and not headless:
                    # Automatic attempts are used up: hand over to a human, keep the window open.
                    manual_started = waited
                    print(manual_help, flush=True)
                    print(f"  (watching for {manual_path}; waiting up to {manual_wait_seconds // 60} min)",
                          flush=True)
                    continue
                if waited > timeout:
                    break
            time.sleep(0.5)
        last = new_pages[-1] if new_pages else page
        if manual_help and headless:
            print(manual_help, flush=True)
        raise BrowserFetchError(
            f"Clicking {selector!r} delivered no file within {timeout}s (the browser ended on {last.url}"
            + (" in a new tab" if new_pages else "") + "). The page it showed is saved with the check report."
            + (" See the manual download steps printed above." if manual_help else ""),
            html=_safe_content(last), url=last.url, title=_page_title(last))
    finally:
        for target, event, handler in ((page, "download", on_download), (context, "response", on_response),
                                       (context, "page", on_page)):
            try:
                target.remove_listener(event, handler)
            except Exception:
                pass
        for extra in new_pages:
            try:
                extra.close()
            except Exception:
                pass


def _find_download_control(page):
    """A link or button on a viewer page whose text/value says Download."""
    for css in ("a", "button", "input[type=submit]", "input[type=button]"):
        try:
            for handle in page.query_selector_all(css):
                label = " ".join([(handle.inner_text() if css in ("a", "button") else "") or "",
                                  handle.get_attribute("value") or "", handle.get_attribute("id") or ""])
                if re.search(r"download", label, re.I):
                    return handle
        except Exception:
            continue
    return None


def _html_text_data(html: str) -> str:
    """Delimited data held in an HTML page: the contents of a <textarea> or
    <pre>, else the visible text."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup.find_all(["textarea", "pre"]):
        text = tag.get_text()
        if _looks_like_delimited(text):
            return text
    return soup.get_text("\n")


def _page_text(page) -> str:
    """The data text a page shows: the value of a <textarea> (a "text view"
    page usually puts the file in one, and textarea contents are NOT part of
    the page's visible text), a <pre> (how Chromium shows a plain-text file),
    or else the whole visible text."""
    try:
        values = page.evaluate(
            "() => Array.from(document.querySelectorAll('textarea')).map(t => t.value).join('\\n')")
        if values and values.strip():
            return values
    except Exception:
        pass
    try:
        pre = page.query_selector("pre")
        if pre is not None:
            return pre.inner_text()
        return page.inner_text("body")
    except Exception:
        return ""



def _pause_for_page(page, seconds: float) -> None:
    """Lets a page finish loading (load event, then a short pause) before the
    next step reads or clicks it; clicking too early is what made the
    Minnesota run look like it was "moving too fast"."""
    try:
        page.wait_for_load_state("load", timeout=15000)
    except Exception:
        pass
    time.sleep(seconds)


def _read_manual_file(path, since, seen_sizes: dict):
    """The bytes of a hand-saved file once it exists, is non-empty, was saved
    after this run started (`since`, so a leftover file from an earlier run
    isn't taken for this one), and has the same size on two checks in a row
    (the editor has finished writing it); else None."""
    if not path or not os.path.exists(path):
        return None
    try:
        mtime, size = os.path.getmtime(path), os.path.getsize(path)
    except OSError:
        return None
    if size == 0 or (since is not None and mtime < since - 1):
        return None
    if seen_sizes.get(path) != size:
        seen_sizes[path] = size
        return None
    with open(path, "rb") as f:
        return f.read()


"""
Description: The step-by-step manual process for getting a site's
    download-only candidate files by hand, printed when the automatic
    download gets stuck (Minnesota's CandidateFilingTextView.aspx?
    download=false page) and written next to the files as HOW_TO.txt.
Param[in] site:       Site key or name, for the heading
Param[in] url:        The page with the download links
Param[in] downloads:  The site's browser_downloads items ("name", "click",
    optional "label": the link's text on the page)
Param[in] manual_dir: Where the files go
Param[out] text:      The instructions
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def manual_download_instructions(site: str, url: str, downloads: list, manual_dir: str) -> str:
    folder = os.path.abspath(manual_dir)
    lines = [
        "",
        "=" * 78,
        f"MANUAL DOWNLOAD NEEDED -- {site}",
        "=" * 78,
        "The automatic download is stuck. Do these steps by hand; this run keeps the",
        "browser open and continues by itself as soon as each file is saved.",
        "",
        f"1. In the browser window (or any browser), open {url}",
        "   and complete the CAPTCHA / bot check if one appears.",
    ]
    step = 2
    for item in downloads:
        label = item.get("label") or item["click"]
        target = os.path.join(folder, f"{item['name']}.txt")
        lines += [
            f"{step}. Under \"Downloadable Text Files\", click: {label}",
            f"{step + 1}. On the page that opens (e.g. ...TextView.aspx?download=false), get the text out:",
            "     - if there is a Download / Save button or link, click it and save the file;",
            "     - otherwise click into the text, press Ctrl+A (Cmd+A on a Mac), then Ctrl+C,",
            "       and paste it into a new plain-text file (Notepad / TextEdit in plain-text mode);",
            "     - or use the browser's File > Save Page As... with format \"Text\" / \"Web Page, HTML only\".",
            f"{step + 2}. Save it as exactly:",
            f"       {target}",
            "   then go back to the start page for the next file.",
        ]
        step += 3
    lines += [
        "",
        "Lines should look like  value;value;value;...  (semicolon-separated, one candidate per line).",
        "",
        "Already have the files, or the browser window closed? Put them in that folder and run:",
        f"   python3 PoliticalPoller/cli.py manual-import {site}      (merge into the candidate store)",
        f"   ./check_states.sh {site} --manual-files                  (check them without the browser)",
        "=" * 78,
        "",
    ]
    text = "\n".join(lines)
    try:
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "HOW_TO.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass
    return text


"""
Description: Reads a site's hand-saved download files from its manual
    folder, in the same shape fetch_downloads_persistent_browser() returns,
    so everything downstream (parsing, the check, the store) is unchanged.
    A file saved from the viewer page as HTML is reduced to its text.
Param[in] manual_dir:  The folder (data/manual_downloads/<site>)
Param[in] downloads:   The site's browser_downloads items
Param[out] files:      {name: {"content", "filename", "via": "manual file",
    "path", "mtime"}}; raises FileNotFoundError naming every missing file
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def read_manual_downloads(manual_dir: str, downloads: list) -> dict:
    files, missing = {}, []
    for item in downloads:
        candidates = [os.path.join(manual_dir, f"{item['name']}{ext}") for ext in (".txt", ".html", ".htm")]
        path = next((c for c in candidates if os.path.exists(c) and os.path.getsize(c) > 0), None)
        if not path:
            missing.append(candidates[0])
            continue
        with open(path, "rb") as f:
            content = f.read()
        head = content[:200].lstrip().lower()
        if head.startswith((b"<!doctype", b"<html")) or path.endswith((".html", ".htm")):
            content = _html_text_data(content.decode("utf-8", "replace")).encode("utf-8")
        files[item["name"]] = {"content": content, "filename": os.path.basename(path), "via": "manual file",
                               "path": path, "mtime": os.path.getmtime(path)}
    if missing:
        raise FileNotFoundError("Missing hand-saved file(s): " + ", ".join(missing)
                                + ". See HOW_TO.txt in that folder for the steps.")
    return files
