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

    def test_downloads_are_clicked_parsed_and_stamped(self, tmp_path):
        seen = {}
        records = sr.run_browser_downloads("mn", MN, headless=False, fetch_fn=self.fake_fetch(seen), store_dir=str(tmp_path))
        assert seen["url"] == "https://candidates.sos.mn.gov/" and seen["headless"] is False
        assert [i["click"] for i in seen["items"]] == ["#ctl00_ContentPlaceHolder1_lbStateMediaFile",
                                                      "#ctl00_ContentPlaceHolder1_lbLocalMediaFile"]
        assert seen["ready_selector"] == "#ctl00_ContentPlaceHolder1_lbStateMediaFile"
        assert len(records) == 5 and all(r["site"] == "mn" and r["state"] == "Minnesota" for r in records)
        assert records[0]["website"] == "https://adaexample.test"
        assert records[0]["source_url"] == "https://candidates.sos.mn.gov/#federal_state_county"

    def test_run_election_spider_takes_the_download_path(self, monkeypatch):
        monkeypatch.setattr(sr, "run_browser_downloads", lambda site, config, headless=True, store_dir=None: [{"x": site}])
        assert sr.run_election_spider("mn", project_dir="PoliticalPoller") == [{"x": "mn"}]

    def test_records_fit_the_scrapy_item(self, tmp_path):
        from PoliticalPoller.items import ElectionCandidateItem
        records = sr.run_browser_downloads("mn", MN, fetch_fn=self.fake_fetch({}), store_dir=str(tmp_path))
        for record in records:
            ElectionCandidateItem(**record)  # raises on an unknown field

    def test_two_john_smiths_in_two_counties_stay_two_people(self, tmp_path):
        records = sr.run_browser_downloads("mn", MN, fetch_fn=self.fake_fetch({}), store_dir=str(tmp_path))
        summary = candidate_store.upsert_candidates("mn", records, store_dir=str(tmp_path))
        assert summary["new_candidates"].count("John Smith") == 2 and summary["collisions"] == []

    def test_an_empty_file_warns(self, capsys, tmp_path):
        def fetch(url, items, **kw):
            return {"federal_state_county": {"content": b"new;layout", "filename": "x.txt"},
                    "local": {"content": LOCAL_FILE, "filename": "y.txt"}}
        records = sr.run_browser_downloads("mn", MN, fetch_fn=fetch, store_dir=str(tmp_path))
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


class TestManualProcess:
    """When the automatic download gets stuck on CandidateFilingTextView.aspx?download=false."""

    def _stuck_browser(self, monkeypatch, tmp_path, save_after=None):
        import utils
        from tests.test_utils import TestBrowserDownloads
        harness = TestBrowserDownloads()
        viewer = "https://candidates.sos.mn.gov/CandidateFilingTextView.aspx?download=false"

        def click(page, selector):
            page.url, page.html = viewer, "<html><p>Your file is ready</p></html>"
        context, _, _ = harness.make(monkeypatch, tmp_path, click,
                                     lambda url, **kw: harness.Resp(url, b"<html>still a page</html>",
                                                                    ctype="text/html"))
        manual_dir = tmp_path / "manual_downloads" / "mn"
        ticks = {"n": 0}

        def sleep(_):
            ticks["n"] += 1
            if save_after and ticks["n"] == save_after:
                manual_dir.mkdir(parents=True, exist_ok=True)
                for name, body in (("federal_state_county", STATE_FILE), ("local", LOCAL_FILE)):
                    path = manual_dir / f"{name}.txt"
                    path.write_bytes(body)
        monkeypatch.setattr(utils.time, "sleep", sleep)
        return utils, manual_dir

    def test_headed_run_prints_the_steps_and_picks_up_hand_saved_files(self, monkeypatch, tmp_path, capsys):
        utils, manual_dir = self._stuck_browser(monkeypatch, tmp_path, save_after=60)
        items = [{k: d[k] for k in ("name", "click", "label")} for d in MN["browser_downloads"]]
        files = utils.fetch_downloads_persistent_browser(
            MN["start_urls"][0], items, headless=False, ready_selector="#state", settle_seconds=1,
            download_timeout=2, manual_dir=str(manual_dir), site_name="mn")
        out = capsys.readouterr().out
        assert "MANUAL DOWNLOAD NEEDED -- mn" in out
        assert "Candidate Filings - Federal, State, and County Offices" in out
        assert str(manual_dir / "federal_state_county.txt") in out and "Ctrl+A" in out
        assert files["federal_state_county"]["via"] == "manual file" and files["local"]["content"] == LOCAL_FILE
        assert (manual_dir / "HOW_TO.txt").exists()

    def test_headless_run_prints_the_steps_and_fails(self, monkeypatch, tmp_path, capsys):
        import pytest as _pytest
        utils, manual_dir = self._stuck_browser(monkeypatch, tmp_path)
        items = [{"name": "federal_state_county", "click": "#state", "label": "Federal file"}]
        with _pytest.raises(utils.BrowserFetchError, match="manual download steps"):
            utils.fetch_downloads_persistent_browser(MN["start_urls"][0], items, headless=True,
                                                     ready_selector="#state", settle_seconds=1,
                                                     download_timeout=2, manual_dir=str(manual_dir), site_name="mn")
        assert "MANUAL DOWNLOAD NEEDED" in capsys.readouterr().out

    def test_hand_saved_html_is_reduced_to_its_text(self, tmp_path):
        import utils
        (tmp_path / "federal_state_county.html").write_text(
            "<html><body><textarea>" + STATE_FILE.decode("cp1252") + "</textarea></body></html>")
        (tmp_path / "local.txt").write_bytes(LOCAL_FILE)
        files = utils.read_manual_downloads(str(tmp_path), MN["browser_downloads"])
        rows = ep.parse_delimited(files["federal_state_county"]["content"], STATE_SPEC["parser"])
        assert [r["candidate_name"] for r in rows] == ["Ada Example", "John Smith", "Cleo Test"]

    def test_missing_files_are_named(self, tmp_path):
        import pytest as _pytest
        import utils
        with _pytest.raises(FileNotFoundError, match="federal_state_county.txt.*local.txt"):
            utils.read_manual_downloads(str(tmp_path), MN["browser_downloads"])

    def test_cli_manual_import(self, tmp_path, capsys):
        import cli
        folder = tmp_path / "manual_downloads" / "mn"
        assert cli.main(["manual-import", "mn", "--store-dir", str(tmp_path)]) == 1
        assert "MANUAL DOWNLOAD NEEDED" in capsys.readouterr().out
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "federal_state_county.txt").write_bytes(STATE_FILE)
        (folder / "local.txt").write_bytes(LOCAL_FILE)
        assert cli.main(["manual-import", "mn", "--store-dir", str(tmp_path), "--dry-run"]) == 0
        assert "Read 5 candidate row(s)" in capsys.readouterr().out
        assert cli.main(["manual-import", "mn", "--store-dir", str(tmp_path)]) == 0
        assert "5 new candidates" in capsys.readouterr().out
        assert (tmp_path / "candidates_mn.json").exists()

    def test_state_check_with_manual_files(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        folder = tmp_path / "data" / "manual_downloads" / "mn"
        folder.mkdir(parents=True)
        (folder / "federal_state_county.txt").write_bytes(STATE_FILE)
        (folder / "local.txt").write_bytes(LOCAL_FILE)
        result = sc.check_site("mn", None, today=date(2026, 12, 13), manual_files=True)
        assert result["status"] == "OK" and result["records"] == 5
        assert {p["delivered_via"] for p in result["pages"]} == {"manual file"}

    def test_a_leftover_file_from_an_earlier_run_is_not_taken(self, tmp_path):
        import os as _os
        import time as _time
        import utils
        path = tmp_path / "local.txt"
        path.write_bytes(LOCAL_FILE)
        old = _time.time() - 3600
        _os.utime(path, (old, old))
        seen = {}
        assert utils._read_manual_file(str(path), _time.time(), seen) is None     # saved before this run
        path.write_bytes(LOCAL_FILE)                                              # saved again now
        assert utils._read_manual_file(str(path), _time.time() - 5, seen) is None  # first look: size noted
        assert utils._read_manual_file(str(path), _time.time() - 5, seen) == LOCAL_FILE


class TestFallbackAndRunAll:
    """run_all.sh with Minnesota: hand-saved files as a fallback, the steps in the report, --headed."""

    def _save_manual(self, store_dir, age_days=0):
        import os as _os
        import time as _time
        folder = store_dir / "manual_downloads" / "mn"
        folder.mkdir(parents=True, exist_ok=True)
        for name, body in (("federal_state_county", STATE_FILE), ("local", LOCAL_FILE)):
            path = folder / f"{name}.txt"
            path.write_bytes(body)
            when = _time.time() - age_days * 86400
            _os.utime(path, (when, when))
        return folder

    @staticmethod
    def failing_fetch(url, items, **kw):
        import utils
        raise utils.BrowserFetchError("Clicking '#x' delivered no file within 120s")

    def test_recent_hand_saved_files_stand_in(self, tmp_path, capsys):
        self._save_manual(tmp_path, age_days=2)
        records = sr.run_browser_downloads("mn", MN, fetch_fn=self.failing_fetch, store_dir=str(tmp_path))
        assert len(records) == 5
        assert "using the hand-saved files" in capsys.readouterr().err
        status = sr.load_download_status("mn", str(tmp_path))
        assert status["via"] == "hand-saved files (fallback)" and "delivered no file" in status["error"]

    def test_old_or_missing_files_fail_with_the_steps(self, tmp_path, monkeypatch):
        import pytest as _pytest
        with _pytest.raises(RuntimeError, match="no hand-saved files from the last 7 day.*HOW_TO.txt"):
            sr.run_browser_downloads("mn", MN, fetch_fn=self.failing_fetch, store_dir=str(tmp_path))
        assert (tmp_path / "manual_downloads" / "mn" / "HOW_TO.txt").exists()
        self._save_manual(tmp_path, age_days=10)
        with _pytest.raises(RuntimeError):
            sr.run_browser_downloads("mn", MN, fetch_fn=self.failing_fetch, store_dir=str(tmp_path))
        monkeypatch.setenv("PP_MANUAL_FALLBACK_DAYS", "14")
        assert len(sr.run_browser_downloads("mn", MN, fetch_fn=self.failing_fetch, store_dir=str(tmp_path))) == 5
        monkeypatch.setenv("PP_MANUAL_FALLBACK_DAYS", "0")
        with _pytest.raises(RuntimeError):
            sr.run_browser_downloads("mn", MN, fetch_fn=self.failing_fetch, store_dir=str(tmp_path))

    def test_a_live_download_records_how_it_arrived(self, tmp_path):
        sr.run_browser_downloads("mn", MN, fetch_fn=TestRunner().fake_fetch({}), store_dir=str(tmp_path))
        assert sr.load_download_status("mn", str(tmp_path)) ["via"] == "download"

    def _run_all(self, tmp_path, monkeypatch, *extra, saved_days=None):
        import run_all
        seen = {}

        def fake_sync(site, project_dir=None, store_dir=None, headless=True, timeout=0, verbose=True):
            seen[site] = headless
            records = sr.run_browser_downloads(site, MN, headless=headless, fetch_fn=self.failing_fetch,
                                               store_dir=store_dir)
            return candidate_store.upsert_candidates(site, records, store_dir=store_dir)
        monkeypatch.setattr(sr, "sync_election_candidates", fake_sync)
        if saved_days is not None:
            self._save_manual(tmp_path, age_days=saved_days)
        args = run_all.build_parser().parse_args(["--store-dir", str(tmp_path), "--states", "MN", "--no-news",
                                                  "--no-compress", *extra])
        status, report = run_all.run(args)
        run_dir = next(p for p in (tmp_path / "runs").iterdir() if p.is_dir())
        return status, report["candidates"][0], (run_dir / "report.md").read_text(), seen

    def test_run_all_uses_the_fallback_and_says_so(self, tmp_path, monkeypatch):
        status, row, md, seen = self._run_all(tmp_path, monkeypatch, saved_days=1)
        assert status == 0 and row["ok"] and seen == {"mn": True}
        assert "used hand-saved files from" in row["download_note"] and "used hand-saved files from" in md

    def test_run_all_puts_the_manual_steps_in_the_report(self, tmp_path, monkeypatch):
        status, row, md, _ = self._run_all(tmp_path, monkeypatch)
        assert status == 1 and not row["ok"]
        assert "## Manual download needed: mn" in md and "MANUAL DOWNLOAD NEEDED -- mn" in md
        assert "cli.py manual-import mn" in md

    def test_run_all_headed_shows_the_browser_for_browser_states_only(self, tmp_path, monkeypatch):
        _, _, _, seen = self._run_all(tmp_path, monkeypatch, "--headed", saved_days=1)
        assert seen == {"mn": False}

    def test_manual_max_age_flag(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PP_MANUAL_FALLBACK_DAYS", raising=False)
        status, row, _, _ = self._run_all(tmp_path, monkeypatch, "--manual-max-age-days", "0", saved_days=1)
        assert status == 1 and "manual_steps" in row
        import os as _os
        _os.environ.pop("PP_MANUAL_FALLBACK_DAYS", None)
