"""state_check.py: walking every state's spider against (fake) live pages."""
import json
import os
from datetime import date

import pytest
from parsel import Selector

import election_site_configs as esc
import state_check as sc
import state_registry

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
TODAY = date(2026, 12, 13)


def page(text, status=200, url="https://x.test/", content=None):
    return {"status": status, "url": url, "text": text, "content": content if content is not None else text.encode(),
            "content_type": "text/html", "error": None if status and status < 400 else f"HTTP {status}",
            "robots_blocked": False}


class FakeFetcher:
    def __init__(self, pages=None, default=None):
        self.pages, self.default, self.calls = pages or {}, default, []

    def fetch(self, url):
        self.calls.append(url)
        if url in self.pages:
            return self.pages[url]
        if self.default is not None:
            return {**self.default, "url": url}
        return page("", status=404, url=url)


GOOD = ("<html><head><title>2028 General Election Candidate List</title></head><body>"
        "<table><tr><th>Office</th><th>Name</th><th>Party</th></tr>"
        "<tr><td>Governor</td><td>Test Person</td><td>IND</td></tr></table></body></html>")
PAST = GOOD.replace("2028 General", "2026 General")


class TestCheckPage:
    cfg = {"table_parser": "header_table", "table_parser_config": {}}

    def test_ok(self):
        result = sc.check_page(self.cfg, page(GOOD), TODAY)
        assert result["status"] == "OK" and result["records"] == 1 and result["with_office"] == 1
        assert result["election"]["stale"] is False

    def test_past_election_is_flagged_stale(self):
        assert sc.check_page(self.cfg, page(PAST), TODAY)["election"]["stale"] is True

    @pytest.mark.parametrize("html,status", [
        ("<html><div id=app></div></html>", "NO_TABLES"),
        ("<html><p>Please complete the CAPTCHA</p></html>", "BLOCKED"),
        ("<table><tr><th>Aspirant</th><th>Seat</th></tr><tr><td>a</td><td>b</td></tr></table>", "EMPTY"),
    ])
    def test_failure_kinds(self, html, status):
        assert sc.check_page(self.cfg, page(html), TODAY)["status"] == status

    def test_http_error_and_robots(self):
        assert sc.check_page(self.cfg, page("", status=404), TODAY)["status"] == "HTTP_ERROR"
        blocked = {**page(""), "status": None, "robots_blocked": True}
        assert sc.check_page(self.cfg, blocked, TODAY)["status"] == "ROBOTS"

    def test_site_block_markers_override_the_defaults(self):
        cfg = {**self.cfg, "block_markers": ["cf-chl"]}
        assert sc.check_page(cfg, page("<html><script>cf-chl</script></html>"), TODAY)["status"] == "BLOCKED"


class TestElectionHelpers:
    def test_dates_beat_years(self):
        sel = Selector(text="<title>Candidates</title><h1>General Election November 3, 2026</h1>")
        info = sc.election_info(sel, TODAY)
        assert info["dates"] == ["2026-11-03"] and info["stale"] is True
        assert sc.election_info(sel, date(2026, 10, 1))["stale"] is False

    def test_election_options_from_selects_and_links(self):
        sel = Selector(text=(
            "<select name='ddlElection'><option value='775'>2028 Primary</option></select>"
            "<select name='county'><option value='1'>Ada</option></select>"
            "<a href='CandidateList.aspx?eid=776'>2028 General Election</a><a href='/about'>About</a>"))
        opts = sc.election_options(sel, "https://vip.test/CandidateList.aspx?eid=774")
        assert {"kind": "option", "text": "2028 Primary", "value": "775"} in opts
        assert {"kind": "link", "text": "2028 General Election",
                "value": "https://vip.test/CandidateList.aspx?eid=776"} in opts
        assert len(opts) == 2

    def test_candidate_links_prefer_documents(self):
        sel = Selector(text=("<a href='/c.html'>Candidate list</a><a href='/x/2028-candidates.pdf'>2028</a>"
                             "<a href='/news'>News</a>"))
        links = sc.candidate_links(sel, "https://s.test/")
        assert [link["url"] for link in links] == ["https://s.test/x/2028-candidates.pdf", "https://s.test/c.html"]


class TestCheckSite:
    def test_every_start_url_is_checked_and_rolled_up(self, monkeypatch, tmp_path):
        cfg = {"state": "Testland", "allowed_domains": ["t.test"], "requires_browser": False,
               "start_urls": ["https://t.test/1", "https://t.test/2"], "table_parser": "header_table",
               "table_parser_config": {}}
        monkeypatch.setitem(esc.ELECTION_SITE_CONFIGS, "tt", cfg)
        fetcher = FakeFetcher({"https://t.test/1": page(GOOD, url="https://t.test/1")})
        result = sc.check_site("tt", fetcher, today=TODAY, save_dir=str(tmp_path))
        assert fetcher.calls == ["https://t.test/1", "https://t.test/2"]
        assert result["status"] == "PARTIAL" and result["records"] == 1
        assert any("failed to load" in p for p in result["problems"])
        assert os.path.exists(tmp_path / "tt_00.html")

    def test_stale_sites_list_the_election_choices(self, monkeypatch):
        cfg = {"state": "Testland", "allowed_domains": ["t.test"], "requires_browser": False,
               "start_urls": ["https://t.test/1"], "table_parser": "header_table", "table_parser_config": {}}
        monkeypatch.setitem(esc.ELECTION_SITE_CONFIGS, "tt", cfg)
        html = PAST.replace("</body>", "<a href='list.aspx?eid=9'>2028 General Election</a></body>")
        result = sc.check_site("tt", FakeFetcher(default=page(html)), today=TODAY)
        assert result["status"] == "OK" and result["stale"] is True
        assert any("already over" in p and "2028 General Election" in p for p in result["problems"])

    def test_browser_fallback_retries_js_pages(self, monkeypatch):
        cfg = {"state": "Testland", "allowed_domains": ["t.test"], "requires_browser": False,
               "start_urls": ["https://t.test/1"], "table_parser": "header_table", "table_parser_config": {}}
        monkeypatch.setitem(esc.ELECTION_SITE_CONFIGS, "tt", cfg)
        result = sc.check_site("tt", FakeFetcher(default=page("<div id=app></div>")), today=TODAY,
                               browser_fallback=True, browser_fetch_fn=lambda url, **kw: page(GOOD, url=url))
        assert result["status"] == "OK"
        assert "requires_browser=True" in result["pages"][0]["error"]

    def test_requires_browser_sites_use_the_browser(self):
        seen = []
        files = {"federal_state_county": {"content": b"1;Ada Example;1;Governor;88;DFL;;;;;;;;;;ada.test;;;;",
                                          "filename": "state.txt"},
                 "local": {"content": b"9;Ben Sample;2;Council Member;62;;;NP;;;;;;;;;;;",
                           "filename": "local.txt"}}
        result = sc.check_site("mn", FakeFetcher(), today=TODAY,
                               browser_downloads_fn=lambda url, items, **kw: seen.append((url, kw)) or files)
        assert seen[0][1]["ready_selector"] == "#ctl00_ContentPlaceHolder1_lbStateMediaFile"
        assert result["status"] == "OK" and result["records"] == 2 and result["pages"][0]["via_browser"]


class TestDocumentAndLanding:
    def test_document_state_finds_the_newest_file(self):
        landing = ("<a href='2026_GG_statewide_candidatelist.csv'>Download (CSV)</a>"
                   "<a href='2026_GG_governor_candidatelist.csv'>Governor (CSV)</a>")
        csv_body = ("Office Name,Contest Run By District Name and Number,Candidate Ballot Last Name and Suffix,"
                    "Candidate First Name and Middle Name,Office Political Party,Candidate Status\n"
                    "Governor / Lt. Governor,,Example,Ada,Democratic,Active\n")
        base = "https://elections.maryland.gov/elections/2026/general_candidates/"
        pages = {
            base + "2026_GG_statewide_candidatelist.html": page(landing, url=base + "2026_GG_statewide_candidatelist.html"),
            base + "2026_GG_statewide_candidatelist.csv": page(csv_body, url=base + "2026_GG_statewide_candidatelist.csv"),
        }
        result = sc.check_document_site("md", FakeFetcher(pages), today=TODAY)
        ok = [p for p in result["pages"] if p["status"] == "OK"]
        assert ok and ok[0]["sample"][0]["candidate_name"] == "Ada Example"
        assert ok[0]["sample"][0]["party"] == "Democratic" and ok[0]["sample"][0]["office"] == "Governor / Lt. Governor"
        assert result["status"] == "PARTIAL"  # the all-counties landing page 404s in this fake
        assert result["stale"] is False  # Maryland is off cycle until 2028, so a past list is expected

    def test_unconfigured_state_lists_candidate_links(self):
        entry = state_registry.STATES["GA"]
        fetcher = FakeFetcher({entry["landing_url"]: page("<a href='/q.pdf'>Qualified candidates</a>",
                                                          url=entry["landing_url"])})
        result = sc.check_landing(entry, fetcher)
        assert result["status"] == "NOT_CONFIGURED" and result["links"][0]["document"] is True


class TestMain:
    def test_writes_reports_and_exit_status(self, tmp_path, monkeypatch, capsys):
        status = sc.main(["sd", "--out", str(tmp_path), "--no-save"], fetcher=FakeFetcher(default=page(GOOD)),
                         today=TODAY)
        assert status == 0
        (run_dir,) = list(tmp_path.iterdir())
        report = json.loads((run_dir / "report.json").read_text())
        assert report["results"][0]["site"] == "sd" and report["results"][0]["status"] == "OK"
        assert "| South Dakota | sd | html | OK |" in (run_dir / "report.md").read_text()

    def test_failure_gives_status_1(self, tmp_path):
        assert sc.main(["sd", "--out", str(tmp_path), "--no-save"], fetcher=FakeFetcher(), today=TODAY) == 1

    def test_unknown_state(self, tmp_path, capsys):
        assert sc.main(["atlantis", "--out", str(tmp_path)], fetcher=FakeFetcher(), today=TODAY) == 2

    def test_targets_cover_all_fifty_states_plus_dc(self):
        sites, docs, county_states, landings, unknown = sc.select_targets([])
        covered = set(sites) | set(docs) | set(county_states) | {e["abbr"] for e in landings}
        assert len(sites) + len(docs) + len(county_states) + len(landings) == 51 and not unknown
        assert county_states == ["tx", "oh"]
        assert "example_open_state" not in covered

    def test_names_resolve_by_code_name_or_key(self):
        sites, docs, counties, landings, unknown = sc.select_targets(["WA", "Maryland", "nd", "Georgia", "Texas",
                                                                      "oh_franklin", "tx_statewide"])
        assert sites == ["wa", "nd", "tx_statewide"] and docs == ["md", "oh_franklin"]
        assert counties == ["tx"] and [e["abbr"] for e in landings] == ["GA"]


class TestFetcherRobots:
    def test_robots_txt_is_honoured(self, monkeypatch):
        fetcher = sc.Fetcher(delay=0)

        class Resp:
            status_code, text, ok, url, content, headers = 200, "User-agent: *\nDisallow: /private", True, "", b"", {}

        monkeypatch.setattr(fetcher.session, "get", lambda url, timeout=None: Resp())
        assert fetcher.fetch("https://r.test/private/list")["robots_blocked"] is True
        assert fetcher.fetch("https://r.test/public")["status"] == 200


class TestOutletCheck:
    def test_configured_feed(self):
        from datetime import datetime, timezone
        from email.utils import format_datetime
        rss = ("<?xml version='1.0'?><rss><channel><item><title>T</title><link>https://n/1</link>"
               f"<pubDate>{format_datetime(datetime.now(timezone.utc))}</pubDate></item></channel></rss>")
        fetcher = FakeFetcher({"https://feeds.npr.org/1014/rss.xml": page(rss, url="https://feeds.npr.org/1014/rss.xml")})
        result = sc.check_outlet("npr", fetcher)
        assert result["status"] == "OK" and result["records"] == 1

    def test_discovery_failure_is_explained(self):
        result = sc.check_outlet("mn_startribune", FakeFetcher(default=page("<html></html>")))
        assert result["status"] == "EMPTY" and "news_outlets.py" in result["problems"][-1]
        assert any("not a feed" in p for p in result["problems"])

    def test_news_only_cli(self, tmp_path):
        status = sc.main(["MN", "--news-only", "--out", str(tmp_path), "--no-save"],
                         fetcher=FakeFetcher(), today=TODAY)
        assert status == 1
        report = json.loads(next(tmp_path.iterdir()).joinpath("report.json").read_text())
        assert {r["kind"] for r in report["results"]} == {"news"}
