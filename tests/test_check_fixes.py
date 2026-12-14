"""Fixes from the Dec 2026 ./check_states.sh --news run: picking the next election from
the page, "nobody has filed yet", firewall pages, browser fallback triggers, index-link
following in the check, off-cycle sites, Florida's nested headings, filter-row headers,
HTML and browser-fetched documents, rate limits, and news feed discovery. Each fake page
mirrors what the real run reported."""
from datetime import date

from parsel import Selector
from scrapy.http import HtmlResponse, Request

import document_reader as dr
import election_select as es
import election_site_configs as esc
import election_table_parsers as ep
import state_check as sc
import state_registry
from PoliticalPoller.spiders.election_spider import ElectionSpider
from PoliticalPoller.spiders.news_spider import NewsSpider, fix_feed_url

TODAY = date(2026, 12, 13)

# Washington's election dropdown, as listed in the report.
WA_SELECT = """<select name="ctl00$ddlElections" id="ddlElections">
<option value="906">GENERAL 2027 (11/02/2027) (General)</option>
<option value="905">PRIMARY 2027 (08/03/2027) (Primary)</option>
<option value="904">April Special (04/27/2027) (Special)</option>
<option value="907">King Conservation District 2027 (02/09/2027) (Conservation)</option>
<option selected="selected" value="899">GENERAL 2026 (11/03/2026) (General)</option>
<option value="898">PRIMARY 2026 (08/04/2026) (Primary)</option>
</select>"""
GRID = ("<table><tr><th>District Type</th><th>Race</th><th>Name</th><th>Party Preference</th></tr>"
        "{rows}</table>")
ROW = "<tr><td>State</td><td>Governor</td><td>{name}</td><td>IND</td></tr>"


def page(text, status=200, url="https://x.test/"):
    return {"status": status, "url": url, "text": text, "content": text.encode() if isinstance(text, str) else text,
            "content_type": "text/html", "error": None if status and status < 400 else f"HTTP {status}",
            "robots_blocked": False}


class FakeFetcher:
    def __init__(self, pages, default=None):
        self.pages, self.default, self.calls = pages, default, []

    def fetch(self, url):
        self.calls.append(url)
        if url in self.pages:
            result = self.pages[url]
            return result(url) if callable(result) else {**result, "url": url}
        return {**(self.default or page("", 404)), "url": url}


# ---------------------------------------------------------------- election select
class TestElectionSelect:
    def test_picks_the_earliest_upcoming_primary_or_general(self):
        options = es.read_options(Selector(text=WA_SELECT), {})
        assert len(options) == 6 and options[4]["selected"]
        assert es.pick_election(options, TODAY)["value"] == "905"         # PRIMARY 2027, not the special
        assert es.pick_election(options, date(2027, 9, 1))["value"] == "906"
        # Nothing upcoming (Montana in Dec 2026): keep the most recent past one.
        assert es.pick_election(options, date(2028, 1, 1))["value"] == "906"
        assert es.pick_election([], TODAY) is None

    def test_rewrite_keeps_other_parameters(self):
        assert es.rewrite_url("https://v.test/CandidateList.aspx?e=899&c=40", "e", "905") == \
            "https://v.test/CandidateList.aspx?e=905&c=40"
        assert es.rewrite_url("https://v.test/l.aspx?EID=1", "eid", "2") == "https://v.test/l.aspx?EID=2"
        assert es.rewrite_url("https://v.test/l.aspx", "e", "3") == "https://v.test/l.aspx?e=3"

    def test_spider_probes_then_crawls_every_url_for_the_chosen_election(self, monkeypatch):
        spider = ElectionSpider(site="wa")
        import asyncio

        async def collect():
            return [r async for r in spider.start()]
        (probe,) = asyncio.run(collect())
        assert probe.callback == spider.choose_election
        body = (WA_SELECT + GRID.format(rows=ROW.format(name="A"))).encode()
        response = HtmlResponse(url=probe.url, body=body, encoding="utf-8", request=Request(probe.url))
        out = list(spider.choose_election(response))
        urls = [o.url for o in out if isinstance(o, Request)]
        assert len(urls) == len(spider.start_urls) and all("e=905" in u for u in urls)

    def test_state_check_uses_the_chosen_election(self, monkeypatch):
        cfg = {"state": "T", "allowed_domains": ["v.test"], "requires_browser": False,
               "start_urls": ["https://v.test/l.aspx?e=899", "https://v.test/l.aspx?e=899&c=1"],
               "table_parser": "header_table", "table_parser_config": {}, "election_select": {"param": "e"}}
        monkeypatch.setitem(esc.ELECTION_SITE_CONFIGS, "tt", cfg)
        listing = WA_SELECT + GRID.format(rows=ROW.format(name="A"))
        fetcher = FakeFetcher({"https://v.test/l.aspx?e=899": page(listing)}, default=page(listing))
        result = sc.check_site("tt", fetcher, today=TODAY)
        assert fetcher.calls[1:] == ["https://v.test/l.aspx?e=905", "https://v.test/l.aspx?e=905&c=1"]
        assert result["election_chosen"]["value"] == "905" and result["status"] == "OK"
        assert "PRIMARY 2027" in result["problems"][0]

    def test_bpro_and_washington_configs_select_elections(self):
        for site, param in (("wa", "e"), ("mt", "e"), ("nd", "eid"), ("sd", "eid"), ("nm", "eid")):
            assert esc.ELECTION_SITE_CONFIGS[site]["election_select"] == {"param": param}


# ---------------------------------------------------------------- page ratings
CFG = {"table_parser": "header_table", "table_parser_config": {}}


class TestRatings:
    def test_header_without_rows_is_none_filed(self):
        # Kentucky's 2027 primary offices nobody has filed for yet; Washington county 40.
        html = ("<table><tr><th>Office</th><th>First Name</th><th>Last Name</th><th>Party</th></tr></table>")
        assert sc.check_page({**CFG, "table_parser_config": {"name_parts": ["first_name", "last_name"]}},
                             page(html), TODAY)["status"] in ("NONE_FILED", "EMPTY")
        html = GRID.format(rows="")
        assert sc.check_page(CFG, page(html), TODAY)["status"] == "NONE_FILED"
        status, _ = sc.summarize_pages([{"status": "OK", "records": 1, "with_office": 1, "with_party": 1,
                                         "incomplete": None, "page_size_select": None},
                                        {"status": "NONE_FILED", "records": 0, "with_office": 0, "with_party": 0,
                                         "incomplete": None, "page_size_select": None}])
        assert status == "OK"

    def test_f5_firewall_page_is_blocked(self):
        html = "<html><head><title>Request Rejected</title></head><body>The requested URL was rejected.</body></html>"
        assert sc.check_page(CFG, page(html), TODAY)["status"] == "BLOCKED"

    def test_filter_row_headers_ignore_dropdown_text(self):
        # North Dakota's grid header cells hold the filter dropdowns.
        html = ("<table><tr><th>Jurisdiction<select><option>All</option><option>Judicial</option></select></th>"
                "<th>Contest</th><th>Candidate<select><option>All</option></select></th></tr>"
                "<tr><td>Statewide</td><td>Governor</td><td>Ada Example</td></tr></table>")
        (row,) = ep.parse_header_table(Selector(text=html), {})
        assert row["candidate_name"] == "Ada Example" and row["office"] == "Governor"


class TestBrowserFallbackTriggers:
    def _site(self, monkeypatch):
        cfg = {"state": "T", "allowed_domains": ["o.test"], "requires_browser": False,
               "start_urls": ["https://o.test/list"], "table_parser": "header_table", "table_parser_config": {}}
        monkeypatch.setitem(esc.ELECTION_SITE_CONFIGS, "tt", cfg)

    def test_403_and_empty_grids_retry_in_the_browser(self, monkeypatch):
        self._site(monkeypatch)
        good = page(GRID.format(rows=ROW.format(name="A")))
        for first in (page("", 403), page("<table><tr><td>x</td></tr></table>")):
            result = sc.check_site("tt", FakeFetcher({}, default=first), today=TODAY, browser_fallback=True,
                                   browser_fetch_fn=lambda url, **kw: {**good, "url": url})
            assert result["status"] == "OK" and "requires_browser=True" in result["pages"][0]["error"]

    def test_403_problem_points_at_the_browser(self, monkeypatch):
        self._site(monkeypatch)
        result = sc.check_site("tt", FakeFetcher({}, default=page("", 403)), today=TODAY)
        assert any("refuses scripts" in p for p in result["problems"])


class TestFollowLinksInTheCheck:
    def test_virginia_index_links_are_checked(self, monkeypatch):
        index = ('<a href="/casting-a-ballot/candidate-list/november-2-2027-gen-elect-all-offices/">'
                 "2027 November All Offices Candidate List</a>")
        base = esc.ELECTION_SITE_CONFIGS["va"]["start_urls"][0]
        target = "https://www.elections.virginia.gov/casting-a-ballot/candidate-list/november-2-2027-gen-elect-all-offices/"
        listing = ("<table><tr><th>Office</th><th>Candidate</th><th>Party</th></tr>"
                   "<tr><td>Governor</td><td>Ada Example</td><td>D</td></tr></table>")
        fetcher = FakeFetcher({base: page(index), target: page(listing)})
        result = sc.check_site("va", fetcher, today=TODAY)
        assert [p["status"] for p in result["pages"]] == ["INDEX", "OK"]
        assert result["status"] == "OK" and result["records"] == 1

    def test_an_index_with_nothing_posted_yet_is_none_filed(self):
        result = sc.check_site("va", FakeFetcher({}, default=page("<p>No lists yet</p>")), today=TODAY)
        assert result["status"] == "NO_TABLES"  # no links at all: config or site problem, reported


class TestOffCycle:
    def test_off_cycle_failures_are_not_failures(self):
        # Alaska: a past election shows no table at all.
        html = "<html><title>Candidates</title><p>The election you selected has already occurred.</p></html>"
        result = sc.check_site("ak", FakeFetcher({}, default=page(html)), today=TODAY)
        assert result["status"] == "OFF_CYCLE" and "2028-01-01" in result["problems"][0]
        assert sc.check_site("ak", FakeFetcher({}, default=page(html)), today=date(2028, 2, 1))["status"] == "NO_TABLES"

    def test_registry_helper_and_run_all_skip(self, tmp_path, monkeypatch):
        import run_all
        import spider_runner
        assert state_registry.off_cycle_until("ak", "2026-12-13") == "2028-01-01"
        assert state_registry.off_cycle_until("ak", "2028-01-02") is None
        assert state_registry.off_cycle_until("wa", "2026-12-13") is None
        monkeypatch.setattr(spider_runner, "sync_election_candidates",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not run")))
        row = run_all._sync_one("ak", "PoliticalPoller", str(tmp_path), 10)
        assert row["ok"] and row["skipped"] == "off cycle until 2028-01-01"


# ---------------------------------------------------------------- Florida layout
class TestFloridaNested:
    def test_heading_found_for_tables_nested_in_a_layout_table(self):
        cfg = esc.ELECTION_SITE_CONFIGS["fl"]["table_parser_config"]
        html = """<table class="layout"><tr><td>
          <table><tr><td class="office"><font>United States Senator</font></td></tr></table>
          <table><tr><th>Candidate</th><th>Status</th><th>Primary</th><th>General</th></tr>
            <tr><td><a href="CanDetail.asp?account=1">Example, Ada</a> (REP)</td><td>Active</td><td></td><td></td></tr></table>
          <table><tr><td class="office"><font>Governor</font></td></tr></table>
          <table><tr><th>Candidate</th><th>Status</th><th>Primary</th><th>General</th></tr>
            <tr><td><a href="CanDetail.asp?account=2">Sample, Ben</a> (DEM)</td><td>Active</td><td></td><td></td></tr></table>
        </td></tr></table>"""
        rows = ep.parse_table(Selector(text=html), "header_table", cfg)
        assert [(r["candidate_name"], r["office"], r["party"]) for r in rows] == [
            ("Example, Ada", "United States Senator", "REP"), ("Sample, Ben", "Governor", "DEM")]


# ---------------------------------------------------------------- record cleanup
class TestRecordCleanup:
    def test_bare_domains_become_urls(self):
        assert ep.normalize_website("www.wesmoore.com") == "https://www.wesmoore.com"
        assert ep.normalize_website("dancoxforgovernor.com/about") == "https://dancoxforgovernor.com/about"
        assert ep.normalize_website("https://a.test") == "https://a.test"
        assert ep.normalize_website("N/A") == "N/A" and ep.normalize_website("") == ""

    def test_statewide_district_is_not_added_to_the_office(self):
        rows = [["Office Name", "Contest Run By District Name and Number", "Candidate Ballot Last Name and Suffix",
                 "Candidate First Name and Middle Name"], ["Governor", "State Of Maryland", "Moore", "Wes"],
                ["House of Delegates", "District 1A", "Doe", "Jane"]]
        import document_site_configs as dsc
        got = ep.parse_rows(rows, dsc.DOCUMENT_SITE_CONFIGS["md"]["table_parser_config"])
        assert [r["office"] for r in got] == ["Governor", "House of Delegates (District 1A)"]


# ---------------------------------------------------------------- documents
class TestDocumentFixes:
    def test_an_html_list_page_is_read_as_a_document(self):
        # Colorado's "official candidate list" is a web page.
        html = (b"<html><body><table><tr><th>Office</th><th>Candidate</th><th>Party</th></tr>"
                b"<tr><td>Governor</td><td>Ada Example</td><td>DEM</td></tr></table></body></html>")
        assert dr.document_kind(html, "https://s.test/pubs/elections/vote/generalCandidates.html") == "html"
        rows = dr.parse_document(html, "https://s.test/generalCandidates.html", {"table_parser_config": {}})
        assert rows[0]["candidate_name"] == "Ada Example"

    def test_no_matching_link_lists_what_the_page_does_link(self):
        landing = "<a href='/files/Candidate_Listing_2026.csv'>Candidate Listing</a>"
        try:
            dr.locate_document({"landing_url": "https://n.test/c", "link_pattern": r"nomatch"},
                               lambda url: page(landing, url=url))
        except RuntimeError as e:
            assert "Candidate_Listing_2026.csv" in str(e)
        else:  # pragma: no cover
            raise AssertionError("expected an error")

    def test_403_landing_page_retries_in_the_browser(self, monkeypatch):
        import document_site_configs as dsc
        monkeypatch.setitem(dsc.DOCUMENT_SITE_CONFIGS, "zz", {
            "state": "Z", "landing_url": "https://z.test/c", "link_pattern": r"\.csv$", "table_parser_config": {}})
        browser_pages = {"https://z.test/c": page("<a href='list.csv'>Candidates</a>", url="https://z.test/c"),
                         "https://z.test/list.csv": page("Name,Office\nAda Example,Mayor\n", url="https://z.test/list.csv")}
        result = sc.check_document_site("zz", FakeFetcher({}, default=page("", 403)), today=TODAY,
                                        browser_fallback=True,
                                        browser_raw_fn=lambda url, **kw: browser_pages[url])
        assert result["status"] == "OK" and "requires_browser=True" in result["pages"][0]["error"]

    def test_new_states_from_the_report(self):
        assert state_registry.STATES["NE"]["document_site"] == "ne"
        assert state_registry.STATES["KS"]["election_site"] == "ks"


# ---------------------------------------------------------------- fetcher
class TestRateLimit:
    def test_429_is_retried_after_retry_after(self, monkeypatch):
        fetcher = sc.Fetcher(delay=0, obey_robots=False)
        answers = [429, 200]

        class Resp:
            def __init__(self, code):
                self.status_code, self.ok, self.url = code, code < 400, "https://r.test/"
                self.text, self.content, self.headers = "ok", b"ok", {"Retry-After": "0"}
        monkeypatch.setattr(fetcher.session, "get", lambda url, timeout=None: Resp(answers.pop(0)))
        monkeypatch.setattr(sc.time, "sleep", lambda s: None)
        assert fetcher.fetch("https://r.test/feed")["status"] == 200


# ---------------------------------------------------------------- news
class TestNewsFixes:
    def test_disabled_outlets_are_skipped(self):
        import news_outlets
        assert "fl_orlandosentinel" not in news_outlets.outlets_for_states(["FL"])
        assert "fl_orlandosentinel" in news_outlets.outlets_for_states(["FL"], include_disabled=True)
        result = sc.check_outlet("ap", FakeFetcher({}))
        assert result["status"] == "DISABLED"

    def test_blox_topstory_feed_is_widened(self):
        url = ("http://tulsaworld.com/search/?f=rss&t=article&l=50&s=start_time&sd=desc&k%5B%5D=%23topstory")
        assert fix_feed_url(url) == "http://tulsaworld.com/search/?f=rss&t=article&l=50&s=start_time&sd=desc"
        import news_outlets
        assert news_outlets.NEWS_OUTLETS["ok_tulsaworld"]["feeds"] == [news_outlets.blox_feed("tulsaworld.com")]

    def test_homepage_without_feed_probes_common_paths(self):
        sp = NewsSpider(site="mn_startribune")
        home = HtmlResponse(url="https://www.startribune.com/", body=b"<html></html>", encoding="utf-8",
                            request=Request("https://www.startribune.com/"))
        urls = [r.url for r in sp.discover_feeds(home)]
        assert "https://www.startribune.com/feed/" in urls and "https://www.startribune.com/arc/outboundfeeds/rss/" in urls

    def test_check_explains_old_entries_and_html_responses(self):
        rss = ("<?xml version='1.0'?><rss><channel><item><title>Old</title><link>https://n/1</link>"
               "<pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item></channel></rss>")
        result = sc.check_outlet("npr", FakeFetcher({"https://feeds.npr.org/1014/rss.xml": page(rss)}))
        assert result["status"] == "EMPTY" and "1 entries, none in the last 30 days (newest dated 2024-01-01)" in \
            result["problems"][0]
        html = FakeFetcher({"https://feeds.npr.org/1014/rss.xml": page("<!DOCTYPE html><html>Just a moment</html>")})
        assert "not a feed" in sc.check_outlet("npr", html)["problems"][0]
