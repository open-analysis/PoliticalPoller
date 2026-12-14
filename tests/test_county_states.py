"""County states (Texas, Ohio): registry, office scope, the county runner, the store's
county-scoped identity, the state check, discovery, and the website. No network."""
import csv
import json
import os
import shutil

import pytest

import candidate_store
import county_discovery
import county_runner
import county_site_configs as csc
import spider_runner
import state_check as sc


def rec(name, office, party="IND", **extra):
    return {"office": office, "candidate_name": name, "party": party, "website": "", "file_date": "2028-01-02",
            "source_url": "https://src.test/", "scraped_at": "t", "site": "x", "state": "x", **extra}


# ---------------------------------------------------------------- registry
class TestRegistry:
    def test_every_county_is_listed_once(self):
        tx, oh = csc.load_counties("tx"), csc.load_counties("oh")
        assert len(tx) == 254 and len(oh) == 88
        for rows, prefix in ((tx, "48"), (oh, "39")):
            assert len({r["county_key"] for r in rows}) == len(rows)
            assert all(r["fips"].startswith(prefix) and len(r["fips"]) == 5 for r in rows)
            assert all(r["county"].endswith("County") for r in rows)
        assert {"harris", "fort_bend", "el_paso"} <= {r["county_key"] for r in tx}

    def test_sub_sites_resolve_through_the_normal_getters(self):
        from document_site_configs import get_document_site_config
        from election_site_configs import get_election_site_config
        assert get_document_site_config("tx_harris")["county"] == "Harris County"
        assert get_document_site_config("oh_franklin")["state"] == "Ohio"
        assert get_election_site_config("tx_statewide")["state"] == "Texas"
        assert csc.find_source("tx_anderson") is None  # listed, not configured
        with pytest.raises(ValueError, match="county state"):
            get_election_site_config("tx")

    def test_overrides_merge_over_the_csv(self, monkeypatch):
        monkeypatch.setitem(csc.COUNTY_OVERRIDES, "tx_harris", {"table_parser_config": {"name_first_line": True}})
        cfg = csc.find_source("tx_harris")["config"]
        assert cfg["table_parser_config"] == {"group_rows": "office", "name_first_line": True}

    def test_coverage(self):
        cov = csc.coverage("tx")
        assert cov["counties"] == 254 and cov["configured"] >= 5 and cov["statewide"] is True
        assert csc.coverage("oh")["statewide"] is False


# ---------------------------------------------------------------- office scope
@pytest.mark.parametrize("state,office,expected", [
    ("tx", "Governor", ("multi", "State")),
    ("tx", "U.S. Representative, District 7", ("multi", "Federal")),
    ("tx", "Railroad Commissioner", ("multi", "State")),
    ("tx", "Justice, 1st Court of Appeals District, Place 3", ("multi", "State")),
    ("tx", "State Representative, District 134", ("multi", "State")),
    ("tx", "County Judge", ("county", "County")),
    ("tx", "Justice of the Peace, Precinct 1, Place 2", ("county", "County")),
    ("tx", "Constable, Precinct 4", ("county", "County")),
    ("oh", "Auditor of State", ("multi", "State")),
    ("oh", "County Auditor", ("county", "County")),
    ("oh", "Judge of the Court of Common Pleas", ("county", "County")),
    ("oh", "Justice of the Supreme Court", ("multi", "State")),
])
def test_classify_office(state, office, expected):
    assert county_runner.classify_office(office, state) == expected


class TestLocalize:
    source = {"key": "tx_harris", "county": "Harris County"}

    def test_county_races_are_prefixed_and_scoped(self):
        (r,) = county_runner.localize_records([rec("Ada", "Constable, Precinct 1")], "tx", self.source)
        assert r["office"] == "Harris County: Constable, Precinct 1" and r["county"] == "Harris County"
        assert r["identity_scope"] == "Texas/Harris County" and r["site"] == "tx" and r["state"] == "Texas"
        assert r["source_site"] == "tx_harris" and r["office_level"] == "County"

    def test_no_double_prefix_and_shared_races_untouched(self):
        a, b = county_runner.localize_records([rec("Ada", "Harris County Judge"), rec("Ben", "Governor")],
                                              "tx", self.source)
        assert a["office"] == "Harris County Judge"
        assert b["office"] == "Governor" and b["county"] is None and b["identity_scope"] is None


# ---------------------------------------------------------------- runner
def fake_runners(calls, fail=()):
    pages = {
        "tx_statewide": [rec("Gov Person", "Governor", "REP")],
        "tx_harris": [rec("Gov Person", "Governor", "REP"), rec("John Smith", "Constable, Precinct 1")],
        "tx_dallas": [rec("Gov Person", "Governor", "REP"), rec("John Smith", "Constable, Precinct 1", "DEM")],
    }

    def html(key, headless, timeout):
        calls.append(key)
        if key in fail:
            raise RuntimeError("boom\nlast line")
        return pages.get(key, [])

    def document(key):
        calls.append(key)
        if key in fail:
            raise RuntimeError("doc failed")
        return pages.get(key, [])
    return html, document


class TestRunCountyState:
    def test_merges_dedupes_and_records_status(self, tmp_path):
        calls = []
        html, doc = fake_runners(calls)
        records, report = county_runner.run_county_state("tx", counties=["statewide", "Harris", "dallas"],
                                                         store_dir=str(tmp_path), html_runner=html,
                                                         document_runner=doc)
        assert calls == ["tx_statewide", "tx_dallas", "tx_harris"]  # statewide first, then CSV order
        offices = sorted((r["candidate_name"], r["office"]) for r in records)
        assert offices == [("Gov Person", "Governor"), ("John Smith", "Dallas County: Constable, Precinct 1"),
                           ("John Smith", "Harris County: Constable, Precinct 1")]
        assert report["listings"] == 5 and report["records"] == 3 and report["ok"] == 3
        gov = next(r for r in records if r["office"] == "Governor")
        assert gov["source_site"] == "tx_statewide"
        status = county_runner.load_status("tx", str(tmp_path))
        assert status["tx_harris"]["ok"] and status["tx_harris"]["records"] == 2

    def test_a_failing_county_is_isolated_and_keeps_its_last_success(self, tmp_path):
        calls = []
        html, doc = fake_runners(calls)
        county_runner.run_county_state("tx", counties=["harris"], store_dir=str(tmp_path),
                                       html_runner=html, document_runner=doc)
        first_ok = county_runner.load_status("tx", str(tmp_path))["tx_harris"]["last_success"]
        html, doc = fake_runners(calls, fail={"tx_harris"})
        records, report = county_runner.run_county_state("tx", counties=["harris", "dallas"], store_dir=str(tmp_path),
                                                         html_runner=html, document_runner=doc)
        assert [k for k, _ in report["failed"]] == ["tx_harris"] and report["ok"] == 1 and records
        st = county_runner.load_status("tx", str(tmp_path))["tx_harris"]
        assert st["ok"] is False and "doc failed" in st["error"] and st["last_success"] == first_ok


class TestStoreIdentity:
    def test_same_name_in_two_counties_stays_two_people_but_shared_races_merge(self, tmp_path):
        calls = []
        html, doc = fake_runners(calls)
        records, _ = county_runner.run_county_state("tx", counties=["statewide", "harris", "dallas"],
                                                    store_dir=str(tmp_path), html_runner=html, document_runner=doc)
        summary = candidate_store.upsert_candidates("tx", records, store_dir=str(tmp_path))
        assert sorted(summary["new_candidates"]) == ["Gov Person", "John Smith", "John Smith"]
        assert summary["collisions"] == []  # different counties: not a same-scrape name collision
        store = candidate_store.load_candidate_store("tx", str(tmp_path))
        smiths = [c for c in store.values() if isinstance(c, dict) and c.get("candidate_name") == "John Smith"]
        assert sorted(c["county"] for c in smiths) == ["Dallas County", "Harris County"]
        again = candidate_store.upsert_candidates("tx", records, store_dir=str(tmp_path))
        assert again["new_candidates"] == [] and again["updated_offices"] == []

    def test_run_election_spider_dispatches_county_states(self, monkeypatch, tmp_path):
        seen = {}

        def fake(state_key, store_dir=None, headless=True, timeout=0, **kw):
            seen.update(state=state_key, store_dir=store_dir, timeout=timeout)
            return [rec("A B", "Governor")], {"failed": [], "sources": 1, "counties": 254}
        monkeypatch.setattr(county_runner, "run_county_state", fake)
        out = spider_runner.run_election_spider("tx", project_dir="PoliticalPoller", store_dir=str(tmp_path))
        assert out[0]["candidate_name"] == "A B" and seen == {"state": "tx", "store_dir": str(tmp_path), "timeout": 900}


# ---------------------------------------------------------------- state check
GOOD = ("<html><title>2028 General Election</title><table><tr><th>Office</th><th>Candidate</th><th>Party</th></tr>"
        "<tr><td>County Judge</td><td>Ada Example</td><td>DEM</td></tr></table></html>")


class TestCountyCheck:
    def test_rolls_up_counties_with_coverage(self, monkeypatch):
        sources = [
            {"key": "tx_statewide", "county": None, "county_key": "statewide", "fips": None, "kind": "html",
             "config": {"state": "Texas", "start_urls": ["https://s.test/1"], "allowed_domains": ["s.test"],
                        "requires_browser": False, "table_parser": "header_table", "table_parser_config": {}}},
            {"key": "tx_harris", "county": "Harris County", "county_key": "harris", "fips": "48201", "kind": "html",
             "config": {"state": "Texas", "county": "Harris County", "start_urls": ["https://h.test/1"],
                        "allowed_domains": ["h.test"], "requires_browser": False, "table_parser": "header_table",
                        "table_parser_config": {}}},
        ]
        monkeypatch.setattr(csc, "configured_sources", lambda key: sources)
        monkeypatch.setattr(csc, "find_source", lambda key: next((s for s in sources if s["key"] == key), None))

        class Fetch:
            def fetch(self, url):
                ok = url == "https://s.test/1"
                return {"status": 200 if ok else 404, "url": url, "text": GOOD if ok else "", "content": b"",
                        "content_type": "", "error": None if ok else "HTTP 404", "robots_blocked": False}
        result = sc.check_county_state("tx", Fetch())
        assert result["kind"] == "county" and result["status"] == "PARTIAL" and result["records"] == 1
        assert [(r["county"], r["status"]) for r in result["counties"]] == [
            ("(statewide)", "OK"), ("Harris County", "HTTP_ERROR")]
        assert "of 254 counties configured" in result["problems"][0]
        assert any(p.startswith("Harris County (tx_harris)") for p in result["problems"])


# ---------------------------------------------------------------- discovery
DIRECTORY = """
<table>
<tr><td>Anderson County</td><td><a href="https://www.co.anderson.tx.us/elections">Website</a></td></tr>
<tr><td>Fort Bend County</td><td><a href="https://www.fortbendvotes.org/">Fort Bend Elections</a></td></tr>
<tr><td>Hill County</td><td><a href="https://www.co.hill.tx.us/">Website</a></td></tr>
<tr><td>Help</td><td><a href="/elections/help.shtml">Help</a></td></tr>
</table>"""


class TestDiscovery:
    def test_directory_matching(self):
        counties = [{"county_key": k, "county": n} for k, n in
                    (("anderson", "Anderson County"), ("fort_bend", "Fort Bend County"), ("hill", "Hill County"),
                     ("hidalgo", "Hidalgo County"))]
        found = county_discovery.match_directory(DIRECTORY, "https://www.sos.state.tx.us/elections/voter/county.shtml",
                                                 counties)
        assert found == {"anderson": "https://www.co.anderson.tx.us/elections",
                         "fort_bend": "https://www.fortbendvotes.org/", "hill": "https://www.co.hill.tx.us/"}

    def test_discover_and_apply(self, tmp_path, monkeypatch):
        data = tmp_path / "county_data"
        shutil.copytree(csc.COUNTY_DATA_DIR, data)
        monkeypatch.setattr(csc, "COUNTY_DATA_DIR", str(data))
        pages = {
            csc.COUNTY_STATES["tx"]["directory_url"]: DIRECTORY,
            "https://www.co.anderson.tx.us/elections": "<a href='/files/2028-candidates.pdf'>Candidate List</a>",
            "https://www.fortbendvotes.org/": "<a href='/candidates'>Candidates</a>",
            "https://www.co.hill.tx.us/": "<p>Nothing here</p>",
        }

        def fetch(url):
            text = pages.get(url)
            return {"status": 200 if text is not None else 404, "url": url, "text": text or "",
                    "content": b"", "error": None if text is not None else "HTTP 404", "robots_blocked": False}
        results = county_discovery.discover("tx", fetch)
        by_key = {r["county_key"]: r for r in results}
        assert by_key["anderson"]["suggestion"] == "document"
        assert by_key["fort_bend"]["suggestion"] == "page"
        assert by_key["hill"]["suggestion"] == "none" and by_key["hidalgo"]["error"]
        assert "harris" not in by_key  # already configured
        changed = county_discovery.apply_results("tx", results, set_kind=True)
        assert sorted(changed) == ["anderson", "fort_bend", "hill"]
        rows = {r["county_key"]: r for r in csv.DictReader(open(data / "tx.csv"))}
        assert rows["anderson"]["kind"] == "document" and rows["anderson"]["verification"] == "discovered"
        assert rows["fort_bend"]["kind"] == "" and rows["fort_bend"]["landing_url"] == "https://www.fortbendvotes.org/"
        assert len(rows) == 254
        assert csc.find_source("tx_anderson")["config"]["landing_url"] == "https://www.co.anderson.tx.us/elections"

        path = county_discovery.write_suggestions("tx", results, str(tmp_path / "out"))
        assert "2028-candidates.pdf" in open(path).read()


# ---------------------------------------------------------------- website
class TestWebsite:
    def test_texas_page_has_county_filter_and_coverage(self, tmp_path):
        pytest.importorskip("pyramid")
        import sys
        from conftest import ROOT
        sys.path.insert(0, os.path.join(ROOT, "web"))
        import build_site
        from pyramid.request import Request
        calls = []
        html, doc = fake_runners(calls, fail={"tx_dallas"})
        records, _ = county_runner.run_county_state("tx", counties=["statewide", "harris", "dallas"],
                                                    store_dir=str(tmp_path), html_runner=html, document_runner=doc)
        candidate_store.upsert_candidates("tx", records, store_dir=str(tmp_path))
        page = Request.blank("/states/tx.html").get_response(build_site.create_app(str(tmp_path))).text
        assert 'id="filter-county"' in page and '<option value="harris county">Harris County</option>' in page
        assert "of 254 counties are covered" in page and "Dallas County" in page
        assert 'data-county="-"' in page and 'data-county="harris county"' in page
