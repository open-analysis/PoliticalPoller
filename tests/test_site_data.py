"""web/site_data.py: reading the saved store files into page-ready shapes (no web framework)."""
import json
import os
import sys

import pytest

from conftest import ROOT, make_record

sys.path.insert(0, os.path.join(ROOT, "web"))
import candidate_store  # noqa: E402
from site_data import SiteData, safe_url  # noqa: E402


@pytest.fixture
def data_dir(tmp_path):
    d = str(tmp_path / "data")
    candidate_store.upsert_candidates("mn", [
        make_record("Zed Last", "Governor", "GOP", website="https://zed.example"),
        make_record("Amy First", "Governor", "DFL", website="javascript:alert(1)"),
    ], store_dir=d)
    # A second scrape: the same person filing for another office. (Two offices under
    # one name in a single scrape are deliberately treated as two different people.)
    candidate_store.upsert_candidates("mn", [make_record("Amy First", "U.S. Senator", "DFL", website="")], store_dir=d)
    candidate_store.upsert_news_articles("cnn", [
        {"title": "Older", "url": "https://n.example/1", "published_date": "2026-01-01T00:00:00Z"},
        {"title": "Newer", "url": "https://n.example/2", "published_date": "2026-06-01T00:00:00Z"},
        {"title": "No link", "url": "ftp://n.example/3", "published_date": None},
    ], store_dir=d)
    return d


class TestSafeUrl:
    @pytest.mark.parametrize("url", ["https://a.example/x", "http://a.example", "  https://a.example  "])
    def test_web_links_pass(self, url):
        assert safe_url(url) == url.strip()

    @pytest.mark.parametrize("url", [None, "", "javascript:alert(1)", "JAVASCRIPT:alert(1)", "data:text/html,x",
                                     "mailto:a@b.c", "//evil.example", "https://", "ftp://a.example", "janedoe.com"])
    def test_everything_else_is_dropped(self, url):
        assert safe_url(url) == ""


class TestCandidates:
    def test_sites_with_data_are_listed(self, data_dir):
        data = SiteData(data_dir)
        assert data.candidate_sites() == ["mn"] and data.news_sites() == ["cnn"]

    def test_candidates_are_sorted_and_reserved_keys_skipped(self, data_dir):
        names = [c["candidate_name"] for c in SiteData(data_dir).candidates("mn")]
        assert names == sorted(names, key=str.lower)
        assert not any(c["candidate_id"].startswith("_") for c in SiteData(data_dir).candidates("mn"))

    def test_offices_group_candidates_and_drop_unsafe_websites(self, data_dir):
        offices = {g["office"]: g for g in SiteData(data_dir).offices("mn")}
        assert set(offices) == {"Governor", "U.S. Senator"}
        governor = {c["candidate_name"]: c for c in offices["Governor"]["candidates"]}
        assert governor["Amy First"]["website"] == ""
        assert governor["Zed Last"]["website"] == "https://zed.example"
        assert [g["office"] for g in SiteData(data_dir).offices("mn")] == ["Governor", "U.S. Senator"]

    def test_a_candidate_is_found_by_id_and_shows_their_offices(self, data_dir):
        data = SiteData(data_dir)
        amy = next(c for c in data.candidates("mn") if c["candidate_name"] == "Amy First")
        found = data.candidate("mn", amy["candidate_id"])
        assert found is not None
        assert {o["office"] for o in data.candidate_offices(found)} == {"Governor", "U.S. Senator"}

    def test_unknown_or_malformed_lookups_return_nothing(self, data_dir):
        data = SiteData(data_dir)
        assert data.candidate("mn", "nope") is None
        assert data.candidate("mn", "../etc/passwd") is None
        assert data.candidates("../data") == [] and data.candidates("nosuchsite") == []

    def test_state_name_comes_from_the_records(self, data_dir):
        assert SiteData(data_dir).state_name("mn") == "Minnesota"
        assert SiteData(data_dir).state_name("zz") == "ZZ"


class TestNews:
    def test_newest_first_and_unsafe_links_dropped(self, data_dir):
        articles = SiteData(data_dir).news("cnn")
        # Undated articles sort by when they were first saved (just now), so they lead.
        assert [a["title"] for a in articles] == ["No link", "Newer", "Older"]
        assert next(a for a in articles if a["title"] == "No link")["url"] == ""
        assert next(a for a in articles if a["title"] == "Newer")["url"] == "https://n.example/2"


class TestSummaries:
    def test_one_row_per_site_with_counts(self, data_dir):
        rows = {r["site"]: r for r in SiteData(data_dir).site_summaries()}
        assert rows["mn"]["state"] == "Minnesota" and rows["mn"]["offices"] == 2 and rows["mn"]["news"] == 0
        assert rows["cnn"]["news"] == 3 and rows["cnn"]["candidates"] == 0


class TestBadFiles:
    def test_missing_directory_means_no_data(self, tmp_path):
        data = SiteData(str(tmp_path / "nope"))
        assert data.site_summaries() == [] and data.candidate_sites() == []

    def test_malformed_files_are_ignored_not_fatal(self, tmp_path):
        (tmp_path / "candidates_xx.json").write_text("{not json")
        (tmp_path / "candidates_yy.json").write_text(json.dumps(["a", "list"]))
        (tmp_path / "news_zz.json").write_text(json.dumps({"u": "not a dict", "v": {"title": "ok"}}))
        data = SiteData(str(tmp_path))
        assert data.candidate_sites() == [] and [a["title"] for a in data.news("zz")] == ["ok"]

    def test_odd_file_names_are_not_treated_as_sites(self, tmp_path):
        (tmp_path / "candidates_Bad-Name.json").write_text("{}")
        assert SiteData(str(tmp_path))._site_keys("candidates") == []
