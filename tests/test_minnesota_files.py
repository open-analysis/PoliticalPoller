"""Minnesota: the start page became a search form (Dec 2026), so the candidates come from
its two downloadable semicolon-separated files. Layout from /Media/MediaFileFormat.txt:
federal/state/county = Office ID; Candidate Name; Office ID; Office Title; County ID (88 =
statewide or multi-county); Party Abbreviation; residence x4; campaign address x4; phone;
website; email; running mate x3. Local = Office Code; Candidate Name; Office ID; Office Title;
County ID; MCD FIPS; School District Number; Party (NP); addresses x8; phone; website; email."""
import os
from datetime import date

from parsel import Selector

import candidate_store
import election_site_configs as esc
import election_table_parsers as ep
import spider_runner as sr
import state_check as sc

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
MN = esc.ELECTION_SITE_CONFIGS["mn"]
STATE_SPEC, LOCAL_SPEC = MN["browser_downloads"]


def state_line(name, office, county_id, party="DFL", website=""):
    fields = ["101", name, "101", office, county_id, party, "1 Main St", "Town", "MN", "55000",
              "", "", "", "", "651-555-0100", website, "a@b.test", "", "", ""]
    return ";".join(fields)


def local_line(name, office, county_id):
    fields = ["9001", name, "77", office, county_id, "2743000", "", "NP", "1 Elm St", "City", "MN", "55400",
              "", "", "", "", "612-555-0100", "", ""]
    return ";".join(fields)


STATE_FILE = "\n".join([
    state_line("Ada Example", "U.S. Senator", "88", website="adaexample.test"),
    state_line("John Smith", "County Commissioner District 2", "62"),    # Ramsey
    state_line("Cleo Test", "County Sheriff", "43", party="NP"),         # McLeod, not Mahnomen
    "short;line",
]).encode("cp1252")
LOCAL_FILE = "\n".join([
    local_line("John Smith", "Council Member Ward 3 (Minneapolis)", "27"),  # Hennepin
    local_line("Dana Ex", "School Board Member (ISD #625)", "62"),
]).encode()


class TestParse:
    def test_federal_state_county_file(self):
        rows = ep.apply_county_scope(ep.parse_delimited(STATE_FILE, STATE_SPEC["parser"]), "Minnesota")
        assert [(r["candidate_name"], r["office"], r["party"], r["county"], r["office_level"]) for r in rows] == [
            ("Ada Example", "U.S. Senator", "DFL", "", "State & Federal"),
            ("John Smith", "Ramsey County: County Commissioner District 2", "DFL", "Ramsey County", "County"),
            ("Cleo Test", "McLeod County: County Sheriff", "NP", "McLeod County", "County"),
        ]
        assert rows[0]["website"] == "adaexample.test" and rows[0].get("identity_scope") is None
        assert rows[1]["identity_scope"] == "Minnesota/Ramsey County"

    def test_local_file(self):
        rows = ep.apply_county_scope(ep.parse_delimited(LOCAL_FILE, LOCAL_SPEC["parser"]), "Minnesota")
        assert [(r["candidate_name"], r["county"], r["party"], r["office_level"]) for r in rows] == [
            ("John Smith", "Hennepin County", "NP", "Local"), ("Dana Ex", "Ramsey County", "NP", "Local")]
        assert rows[0]["office"] == "Hennepin County: Council Member Ward 3 (Minneapolis)"

    def test_county_numbering_is_minnesotas(self):
        assert len(ep.MN_COUNTIES) == 87
        assert ep.MN_COUNTIES[0] == "Aitkin County" and ep.MN_COUNTIES[26] == "Hennepin County"
        assert ep.MN_COUNTIES[42] == "McLeod County" and ep.MN_COUNTIES[68] == "St. Louis County"
        assert ep.MN_COUNTIES[86] == "Yellow Medicine County"


class TestRunner:
    def fake_fetch(self, seen):
        def fetch(url, items, **kw):
            seen.update(url=url, items=items, **kw)
            return {"federal_state_county": {"content": STATE_FILE, "filename": "CandidateFilings.txt"},
                    "local": {"content": LOCAL_FILE, "filename": "LocalCandidateFilings.txt"}}
        return fetch

    def test_downloads_are_clicked_parsed_and_stamped(self):
        seen = {}
        records = sr.run_browser_downloads("mn", MN, headless=False, fetch_fn=self.fake_fetch(seen))
        assert seen["url"] == "https://candidates.sos.mn.gov/" and seen["headless"] is False
        assert [i["click"] for i in seen["items"]] == ["#ctl00_ContentPlaceHolder1_lbStateMediaFile",
                                                      "#ctl00_ContentPlaceHolder1_lbLocalMediaFile"]
        assert seen["ready_selector"] == "#ctl00_ContentPlaceHolder1_lbStateMediaFile"
        assert len(records) == 5 and all(r["site"] == "mn" and r["state"] == "Minnesota" for r in records)
        assert records[0]["website"] == "https://adaexample.test"
        assert records[0]["source_url"] == "https://candidates.sos.mn.gov/#federal_state_county"

    def test_run_election_spider_takes_the_download_path(self, monkeypatch):
        monkeypatch.setattr(sr, "run_browser_downloads", lambda site, config, headless=True: [{"x": site}])
        assert sr.run_election_spider("mn", project_dir="PoliticalPoller") == [{"x": "mn"}]

    def test_records_fit_the_scrapy_item(self):
        from PoliticalPoller.items import ElectionCandidateItem
        records = sr.run_browser_downloads("mn", MN, fetch_fn=self.fake_fetch({}))
        for record in records:
            ElectionCandidateItem(**record)  # raises on an unknown field

    def test_two_john_smiths_in_two_counties_stay_two_people(self, tmp_path):
        records = sr.run_browser_downloads("mn", MN, fetch_fn=self.fake_fetch({}))
        summary = candidate_store.upsert_candidates("mn", records, store_dir=str(tmp_path))
        assert summary["new_candidates"].count("John Smith") == 2 and summary["collisions"] == []

    def test_an_empty_file_warns(self, capsys):
        def fetch(url, items, **kw):
            return {"federal_state_county": {"content": b"new;layout", "filename": "x.txt"},
                    "local": {"content": LOCAL_FILE, "filename": "y.txt"}}
        records = sr.run_browser_downloads("mn", MN, fetch_fn=fetch)
        assert len(records) == 2 and "layout may have changed" in capsys.readouterr().err


class TestTheRealStartPage:
    html = open(os.path.join(FIXTURES, "mn_search_form.html"), encoding="utf-8").read()

    def test_it_is_a_form_with_layout_tables_and_no_candidates(self):
        sel = Selector(text=self.html)
        assert len(sel.css("table")) >= 10                        # why "table" can't mean "loaded"
        assert ep.parse_table(sel, "colspan_hierarchy", {}) == []
        assert sel.css(MN["ready_selector"])                      # the download link is there
        assert sel.css(LOCAL_SPEC["click"])

    def test_the_check_saves_the_page_when_the_download_fails(self, tmp_path):
        import utils

        def fetch(url, items, **kw):
            raise utils.BrowserFetchError("Clicking did not start a download", html=self.html, url=url)
        result = sc.check_site("mn", None, today=date(2026, 12, 13), save_dir=str(tmp_path),
                               browser_downloads_fn=fetch)
        assert result["status"] == "HTTP_ERROR" and "did not start a download" in result["problems"][0]
        assert os.path.exists(result["pages"][0]["saved_html"])

    def test_the_check_saves_the_downloaded_files(self, tmp_path):
        result = sc.check_site("mn", None, today=date(2026, 12, 13), save_dir=str(tmp_path),
                               browser_downloads_fn=TestRunner().fake_fetch({}))
        assert result["status"] == "OK" and result["records"] == 5
        assert [os.path.basename(p["saved_html"]) for p in result["pages"]] == [
            "mn_00_federal_state_county.txt", "mn_01_local.txt"]
