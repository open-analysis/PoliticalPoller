"""header_table options added for the layouts seen in Dec 2026 (FL, MO, DE), parse_rows()
for document states, and ElectionSpider's postback paging and index-link following."""
from parsel import Selector
from scrapy.http import FormRequest, HtmlResponse, Request

import election_site_configs as esc
import election_table_parsers as ep
from PoliticalPoller.spiders.election_spider import ElectionSpider


def parse(site, html):
    cfg = esc.ELECTION_SITE_CONFIGS[site]
    return ep.parse_table(Selector(text=html), cfg["table_parser"], cfg["table_parser_config"])


FL_HTML = """
<p><b>United States Senator</b></p>
<table><tr><th>Candidate</th><th>Status</th><th>Primary</th><th>General</th></tr>
  <tr><td><a href="CanDetail.asp?account=111">Example</a><a href="#">,</a> <a href="#">Ada</a> (REP), Incumbent</td>
      <td>Elected</td><td>Won</td><td>Won</td></tr>
  <tr><td><a href="CanDetail.asp?account=222">Sample, Ben J.</a> (NPA)</td><td>Defeated</td><td></td><td>Eliminated</td></tr>
</table>
<p><b>United States Representative</b></p>
<table><tr><th>District</th><th>Candidate</th><th>Status</th><th>Primary</th><th>General</th></tr>
  <tr><td>1</td><td><a href="CanDetail.asp?account=333">Test, Cleo</a> (DEM)</td><td>Qualified</td><td></td><td></td></tr>
</table>
"""


class TestFloridaLayout:
    def test_office_party_and_filer_id(self):
        rows = parse("fl", FL_HTML)
        assert [(r["candidate_name"], r["party"], r["office"], r["filer_id"], r["status"]) for r in rows] == [
            ("Example, Ada", "REP", "United States Senator", "111", "Elected"),
            ("Sample, Ben J.", "NPA", "United States Senator", "222", "Defeated"),
            ("Test, Cleo", "DEM", "United States Representative (1)", "333", "Qualified"),
        ]


MO_HTML = """
<h3>State Auditor</h3>
<i>Republican</i>
<table><tr><th>Name</th><th>Mailing Address</th><th>Random Number</th><th>Date Filed</th></tr>
  <tr><td>Ada Example</td><td>PO BOX 1</td><td>274</td><td>2/24/2026</td></tr></table>
<i>Democratic</i>
<table><tr><th>Name</th><th>Mailing Address</th><th>Random Number</th><th>Date Filed</th></tr>
  <tr><td>Ben Sample</td><td>PO BOX 2</td><td>102</td><td>2/24/2026</td></tr></table>
<h3>State Treasurer</h3>
<i>Libertarian</i>
<table><tr><th>Name</th><th>Mailing Address</th><th>Random Number</th><th>Date Filed</th></tr>
  <tr><td>Cleo Test</td><td>PO BOX 3</td><td>5</td><td>3/1/2026</td></tr></table>
"""


class TestMissouriLayout:
    def test_office_and_party_come_from_headings(self):
        rows = parse("mo", MO_HTML)
        assert [(r["candidate_name"], r["office"], r["party"], r["file_date"]) for r in rows] == [
            ("Ada Example", "State Auditor", "Republican", "2/24/2026"),
            ("Ben Sample", "State Auditor", "Democratic", "2/24/2026"),
            ("Cleo Test", "State Treasurer", "Libertarian", "3/1/2026"),
        ]


class TestDelawareLayout:
    def test_name_first_line_and_website_from_the_name_cell(self):
        html = ("<table><tr><th>Office</th><th>County</th><th>Party</th><th>Candidate</th><th>Status</th><th>Filed</th></tr>"
                "<tr><td>U.S. Senator</td><td>Statewide</td><td>Democratic</td>"
                "<td>Ada Example<br>PO Box 1<br><a href='mailto:a@x.test'>a@x.test</a> "
                "<a href='https://adaexample.test'>adaexample.test</a></td><td>Qualified</td><td>6/12/2026</td></tr></table>")
        (row,) = parse("de", html)
        assert row["candidate_name"] == "Ada Example" and row["website"] == "https://adaexample.test"
        assert row["office"] == "U.S. Senator" and row["status"] == "Qualified" and row["file_date"] == "6/12/2026"


class TestWriteIn:
    def test_write_in_column_is_captured(self):
        html = ("<table><tr><th>Name</th><th>Write-In</th><th>Office</th></tr>"
                "<tr><td>Ada Example</td><td>Yes</td><td>Mayor</td></tr></table>")
        (row,) = ep.parse_header_table(Selector(text=html), {})
        assert row["write_in"] == "Yes"
        (record,) = ep.build_candidate_records([row], "il", "Illinois", "u")
        assert record["write_in"] == "Yes"


class TestParseRows:
    def test_group_rows_and_split_names(self):
        rows = [
            ["Candidate List", "", ""],
            ["Last Name", "First Name", "Party"],
            ["Governor", "", ""],
            ["Example", "Ada", "DEM"],
            ["", "", ""],
            ["State Senate", None, None],
            ["Sample", "Ben", "REP"],
        ]
        cfg = {"group_rows": "office", "name_parts": ["first_name", "last_name"],
               "header_aliases": {"first_name": ["first name"], "last_name": ["last name"],
                                  "candidate_name": ["candidate full name"]}}
        got = ep.parse_rows(rows, cfg)
        assert [(r["candidate_name"], r["office"], r["party"]) for r in got] == [
            ("Ada Example", "Governor", "DEM"), ("Ben Sample", "State Senate", "REP")]

    def test_rows_before_a_header_are_ignored(self):
        assert ep.parse_rows([["Ada", "Governor"]], {}) == []


def _response(url, body, meta=None):
    request = Request(url, meta=meta or {})
    return HtmlResponse(url=url, body=body.encode(), encoding="utf-8", request=request)


GRID_PAGE = """<html><body><form method="post" action="CandidateList.aspx?eid=1">
<input type="hidden" name="__VIEWSTATE" value="vs{page}">
<table><tr><th>Contest</th><th>Name</th><th>Party</th></tr>
<tr><td>Governor</td><td>Person {page}</td><td>IND</td></tr></table>
<div class="rgPager"><div class="rgNumPart">
<a href="javascript:__doPostBack('grid$ctl00$ctl03$ctl01$ctl01','')">1</a>
<a href="javascript:__doPostBack('grid$ctl00$ctl03$ctl01$ctl02','')">2</a>
</div></div>
<span>2 items in 2 pages</span>
</form></body></html>"""


class TestPostbackPaging:
    def test_walks_to_the_next_page_then_stops(self):
        spider = ElectionSpider(site="sd")
        url = spider.start_urls[0]
        out = list(spider.parse(_response(url, GRID_PAGE.format(page=1))))
        items = [o for o in out if not isinstance(o, Request)]
        (req,) = [o for o in out if isinstance(o, FormRequest)]
        assert items[0]["candidate_name"] == "Person 1"
        body = req.body.decode()
        assert "__EVENTTARGET=grid%24ctl00%24ctl03%24ctl01%24ctl02" in body and "__VIEWSTATE=vs1" in body
        assert req.meta["postback_page"] == 2

        last = list(spider.parse(_response(url, GRID_PAGE.format(page=2), meta={"postback_page": 2})))
        assert not [o for o in last if isinstance(o, Request)]
        assert last[0]["candidate_name"] == "Person 2"


class TestFollowLinks:
    def test_virginia_index_links_are_followed_once(self):
        spider = ElectionSpider(site="va")
        index = """<a href="/casting-a-ballot/candidate-list/november-3-2026-gen-elect-all-offices/">2026 November All
          Offices Candidate List</a>
          <a href="/casting-a-ballot/candidate-list/november-3-2026-gen-elect-federal-offices/">Federal Offices Candidate List</a>
          <a href="/casting-a-ballot/previous-candidate-lists/">Previous Candidate Lists</a>"""
        out = list(spider.parse(_response(spider.start_urls[0], index)))
        assert [r.url for r in out] == [
            "https://www.elections.virginia.gov/casting-a-ballot/candidate-list/november-3-2026-gen-elect-all-offices/"]
        assert out[0].meta["followed"] is True
        followed = list(spider.parse(_response(out[0].url, index, meta={"followed": True})))
        assert followed == []
