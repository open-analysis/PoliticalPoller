"""
Description: Spider for government candidate/ballot pages that don't sit
    behind bot protection -- a plain, polite Scrapy crawl is enough.

Sites that DO gate access behind a CAPTCHA (config "requires_browser":
True, e.g. "mn") are refused here on purpose: Scrapy's downloader is an
HTTP client, not a browser, so it can't solve or get past that kind of
challenge, and pretending otherwise would either hang or get the crawler
IP blocked. Those sites go through the Playwright-based
fetch_soup_persistent_browser() path in site_reader.py instead, which
shares this spider's table-parsing code via election_table_parsers.py --
see run_election_spider() in site_reader.py, which routes to whichever
path a site's config calls for.

Run directly with:
    scrapy crawl elections -a site=example_open_state -o candidates.jsonl
LLM: claude-sonnet-5
"""

import re

import scrapy

from PoliticalPoller.items import ElectionCandidateItem
from PoliticalPoller.election_site_configs import get_election_site_config
from PoliticalPoller.election_table_parsers import build_candidate_records, parse_table


class ElectionSpider(scrapy.Spider):
    """
    Description: Scrapy spider for government candidate/ballot pages that
        don't sit behind bot protection -- see the module docstring for
        why bot-protected sites are refused rather than attempted here.
    """
    name = "elections"

    # Government sites are often lower-capacity and more sensitive to
    # scraping traffic than commercial news sites; crawl them more gently
    # than the defaults in settings.py.
    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 3,
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
    }

    """
    Description: Loads `site`'s config, refuses to proceed if that site
        requires the browser path, and sets up this spider instance's
        allowed_domains/start_urls/table_parser from the config.
    Param[in] site:  Election site key, e.g. "example_open_state"
    Owner: @open-analysis
    LLM: claude-sonnet-5
    """
    def __init__(self, site: str = None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not site:
            raise ValueError(
                "ElectionSpider requires a site, e.g. "
                "`scrapy crawl elections -a site=example_open_state`"
            )
        config = get_election_site_config(site)

        if config.get("requires_browser"):
            raise ValueError(
                f"Site {site!r} is bot-protected (requires_browser=True) "
                "and can't be crawled by this Scrapy spider. Use "
                "run_election_spider() in site_reader.py instead -- it "
                "routes bot-protected sites through the Playwright-based "
                "fetcher and reuses this same table parser."
            )

        self.site = site
        self.state = config.get("state", "")
        self.allowed_domains = list(config["allowed_domains"])
        self.start_urls = list(config["start_urls"])
        self.table_parser = config["table_parser"]
        self.table_parser_config = config.get("table_parser_config", {})
        self.pagination_hint_regex = config.get("pagination_hint_regex")
        self.page_size = config.get("page_size")

    """
    Description: Scrapy's callback for each start_url response; parses
        the candidate table via the configured strategy and yields one
        ElectionCandidateItem per record found.
    Param[in] response:  The downloaded Response for a start_url
    Owner: @open-analysis
    LLM: claude-sonnet-5
    """
    def parse(self, response):
        # Sites that page their grid through an ASP.NET postback but offer a
        # page-size dropdown with an "All" choice: POST that choice once and
        # parse the single full-length response (see _page_size_request()).
        if self.page_size and not response.meta.get("page_size_set"):
            request = self._page_size_request(response)
            if request is not None:
                yield request
                return

        raw_records = parse_table(response.selector, self.table_parser, self.table_parser_config)

        # Shared with run_election_spider()'s browser-fetch path in
        # site_reader.py, so a Scrapy-crawled site and a browser-fetched
        # site yield identically-shaped records.
        records = build_candidate_records(raw_records, self.site, self.state, response.url)
        self.logger.info("%s: parsed %d record(s)", response.url, len(records))
        self._warn_if_empty(response, len(records))
        self._warn_if_paged(response, len(records))
        for record in records:
            yield ElectionCandidateItem(**record)

    """
    Description: Builds the postback that switches a paged ASP.NET grid to
        its largest page size, so every row arrives in one response. The
        config's "page_size" gives {"select": <CSS selector for the page-size
        <select>>, "value": <option value for "All">}. The postback target is
        read from the select's onchange __doPostBack('<target>', ...) call
        when it has one, else the select's own name (ASP.NET's AutoPostBack
        default); the form's hidden fields (__VIEWSTATE, __EVENTVALIDATION,
        ...) are carried over by FormRequest.from_response(), and no submit
        button is "clicked" so another button's handler can't fire instead.
        If the select isn't found, logs a warning and returns None so the
        default page is parsed (the result is then incomplete).
    Param[in] response:  The first-page Response
    Param[out] request:  A FormRequest back to parse(), or None
    Owner: @open-analysis
    LLM: claude-sonnet-5.5
    """
    def _page_size_request(self, response):
        selects = response.css(self.page_size["select"])
        if not selects:
            self.logger.warning(
                "%s: page-size select %r not found; parsing the default page only, "
                "so the result is probably incomplete.",
                response.url, self.page_size["select"],
            )
            return None
        select = selects[0]
        name = select.attrib.get("name")
        target = name
        match = re.search(
            r"""__doPostBack\(\s*\\?['"]([^'"\\]+)""", select.attrib.get("onchange", "")
        )
        if match:
            target = match.group(1)
        formdata = {
            "__EVENTTARGET": target,
            "__EVENTARGUMENT": "",
            name: str(self.page_size["value"]),
        }
        return scrapy.FormRequest.from_response(
            response,
            formdata=formdata,
            dont_click=True,
            callback=self.parse,
            meta={"page_size_set": True},
            dont_filter=True,
        )

    """
    Description: When a page parses to zero records, logs what the page
        actually was -- its <title>, how many <table>s it has, and the first
        header cells it saw -- and bumps the "elections/empty_pages" stat.
        An empty result has several very different causes (an error or
        landing page served with HTTP 200, a JavaScript-rendered table, a
        table whose headers the parser doesn't know) and the page title and
        headers usually say which at a glance. An empty page can be normal
        (e.g. a Kentucky category id with no filings), so this only warns;
        run_election_spider() reports the cases where the whole run is empty.
    Param[in] response:  The downloaded Response
    Param[in] parsed:    How many records were parsed from it
    Owner: @open-analysis
    LLM: claude-sonnet-5.5
    """
    def _warn_if_empty(self, response, parsed: int):
        if parsed:
            return
        title = " ".join((response.css("title::text").get() or "").split())
        headers = [
            " ".join(" ".join(th.xpath(".//text()").getall()).split())
            for th in response.css("table th")[:8]
        ]
        self.logger.warning(
            "%s: parsed 0 records (page title: %r; %d table(s); header cells seen: %s). "
            "An empty or error-page title usually means a wrong URL; no tables means the "
            "page is JavaScript-rendered or needs a form post; unrecognised headers need a "
            "header_aliases entry. Run ./probe_site.sh %s to see what the parser sees.",
            response.url, title, len(response.css("table")), headers or "none", self.site,
        )
        stats = getattr(getattr(self, "crawler", None), "stats", None)
        if stats:
            stats.inc_value("elections/empty_pages")

    """
    Description: Some sites page their candidate grid through a postback
        this spider does not perform. When the site's config gives a
        pagination_hint_regex (two groups: total items, total pages) and the
        page announces more than one page, log a warning and bump the
        "elections/incomplete_pages" stat, so rows missing from a result are
        never silent.
    Param[in] response:  The downloaded Response
    Param[in] parsed:    How many records were parsed from it
    Owner: @open-analysis
    LLM: claude-sonnet-5.5
    """
    def _warn_if_paged(self, response, parsed: int):
        if not self.pagination_hint_regex:
            return
        match = re.search(self.pagination_hint_regex, response.text)
        if not match or int(match.group(2)) <= 1:
            return
        self.logger.warning(
            "%s lists %s items over %s pages but only the first page was fetched "
            "(%s rows parsed); the result for this URL is incomplete.",
            response.url, match.group(1), match.group(2), parsed,
        )
        stats = getattr(getattr(self, "crawler", None), "stats", None)
        if stats:
            stats.inc_value("elections/incomplete_pages")