"""web/build_site.py: the Pyramid app, the static build, and the CLI."""
import os
import sys

import pytest

pytest.importorskip("pyramid", reason="the web builder needs pyramid and pyramid_jinja2 (see build_site.sh)")
pytest.importorskip("pyramid_jinja2")
from pyramid.request import Request  # noqa: E402

from conftest import ROOT, make_record  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "web"))
import build_site  # noqa: E402
import candidate_store  # noqa: E402


@pytest.fixture
def data_dir(tmp_path):
    d = str(tmp_path / "data")
    candidate_store.upsert_candidates("mn", [
        make_record("Jane Doe", "Governor", "DFL", website="https://janedoe.example"),
        make_record("John Roe", "Governor", "GOP", website="javascript:alert(1)"),
        make_record('<script>alert("x")</script> Mallory', "Mayor <b>Bold</b>", "IND"),
    ], store_dir=d)
    candidate_store.upsert_news_articles("cnn", [
        {"title": "Jane Doe leads poll", "url": "https://news.example/a", "published_date": "2026-11-02T10:00:00Z"},
        {"title": "Evil <i>link</i>", "url": "javascript:alert(2)"},
    ], store_dir=d)
    return d


def get(app, path):
    return Request.blank(path).get_response(app)


def candidate_path(data_dir, name="Jane Doe"):
    from site_data import SiteData
    c = next(c for c in SiteData(data_dir).candidates("mn") if c["candidate_name"] == name)
    return f"/candidates/mn/{c['candidate_id']}.html"


# ---------------------------------------------------------------- the app
class TestPages:
    def test_home_lists_the_sites_with_data(self, data_dir):
        r = get(build_site.create_app(data_dir), "/index.html")
        assert r.status_int == 200
        assert "Minnesota" in r.text and 'href="states/mn.html"' in r.text
        # News-only sites (outlets) are summarised in one link, not a row each.
        assert "(cnn)" not in r.text and "News from 1 outlet" in r.text

    def test_root_redirects_to_the_home_page(self, data_dir):
        r = get(build_site.create_app(data_dir), "/")
        assert r.status_int == 302 and r.location.endswith("/index.html")

    def test_state_page_groups_candidates_by_office(self, data_dir):
        r = get(build_site.create_app(data_dir), "/states/mn.html")
        assert r.status_int == 200
        assert "Governor" in r.text and "Jane Doe" in r.text and "John Roe" in r.text
        assert 'href="https://janedoe.example"' in r.text

    def test_candidate_page_shows_the_filing(self, data_dir):
        r = get(build_site.create_app(data_dir), candidate_path(data_dir))
        assert r.status_int == 200
        assert "Jane Doe" in r.text and "Governor" in r.text and "DFL" in r.text
        assert 'href="../../states/mn.html"' in r.text      # links are relative to the page's depth
        assert 'href="../../static/site.css"' in r.text

    def test_news_page_lists_articles(self, data_dir):
        r = get(build_site.create_app(data_dir), "/news.html")
        assert r.status_int == 200 and "Jane Doe leads poll" in r.text
        assert 'href="https://news.example/a"' in r.text

    def test_unknown_pages_are_404_with_the_site_chrome(self, data_dir):
        app = build_site.create_app(data_dir)
        for path in ("/nope", "/states/zz.html", "/candidates/mn/0000000000000000.html", "/candidates/mn/..%2f..%2fx.html"):
            r = get(app, path)
            assert r.status_int == 404, path
        assert "Page not found" in get(app, "/states/zz.html").text

    def test_the_stylesheet_is_served(self, data_dir):
        r = get(build_site.create_app(data_dir), "/static/site.css")
        assert r.status_int == 200 and "text/css" in r.content_type

    def test_an_empty_data_folder_shows_a_helpful_page_not_an_error(self, tmp_path):
        r = get(build_site.create_app(str(tmp_path / "nothing")), "/index.html")
        assert r.status_int == 200 and "No saved data found" in r.text

    def test_a_running_server_picks_up_new_scrapes_without_restart(self, data_dir):
        app = build_site.create_app(data_dir)
        assert "Newcomer" not in get(app, "/states/mn.html").text
        candidate_store.upsert_candidates("mn", [make_record("Newcomer Person", "Auditor")], store_dir=data_dir)
        assert "Newcomer Person" in get(app, "/states/mn.html").text


class TestScrapedTextIsNeverTrusted:
    def test_html_in_scraped_fields_is_escaped(self, data_dir):
        app = build_site.create_app(data_dir)
        for path in ("/states/mn.html", candidate_path(data_dir, '<script>alert("x")</script> Mallory'), "/news.html"):
            body = get(app, path).text
            assert "<script>alert" not in body and "<b>Bold</b>" not in body and "<i>link</i>" not in body
        assert "&lt;script&gt;" in get(app, "/states/mn.html").text

    def test_non_web_links_never_become_hrefs(self, data_dir):
        app = build_site.create_app(data_dir)
        for path in ("/states/mn.html", candidate_path(data_dir, "John Roe"), "/news.html"):
            assert "javascript:" not in get(app, path).text.lower().replace("&lt;", "")


# ---------------------------------------------------------------- the static build
class TestStaticBuild:
    def test_writes_every_page_plus_assets(self, data_dir, tmp_path):
        out = str(tmp_path / "site")
        written = build_site.build_static(data_dir, out)
        for rel in ("index.html", "news.html", "404.html", "states/mn.html", "static/site.css", build_site.BUILD_MARKER):
            assert os.path.exists(os.path.join(out, rel)), rel
        assert len([w for w in written if w.startswith("candidates/")]) == 3
        assert not any(os.path.basename(w).startswith("..") for w in written)

    def test_built_pages_match_what_the_server_returns(self, data_dir, tmp_path):
        out = str(tmp_path / "site")
        build_site.build_static(data_dir, out)
        served = get(build_site.create_app(data_dir), "/states/mn.html").body
        with open(os.path.join(out, "states", "mn.html"), "rb") as f:
            assert f.read() == served

    def test_every_internal_link_in_a_built_site_resolves_to_a_file(self, data_dir, tmp_path):
        import re
        out = str(tmp_path / "site")
        written = [w for w in build_site.build_static(data_dir, out) if w.endswith(".html") and w != "404.html"]
        checked = 0
        for rel in written:
            html = open(os.path.join(out, rel), encoding="utf-8").read()
            for href in re.findall(r'(?:href|src)="([^"#]+)"', html):
                if href.startswith(("http://", "https://")):
                    continue
                target = os.path.normpath(os.path.join(out, os.path.dirname(rel), href))
                assert os.path.exists(target), f"{rel} links to missing {href}"
                checked += 1
        assert checked > 20

    def test_rebuild_removes_pages_for_candidates_that_are_gone(self, data_dir, tmp_path):
        out = str(tmp_path / "site")
        build_site.build_static(data_dir, out)
        stale = os.path.join(out, candidate_path(data_dir, "John Roe").lstrip("/"))
        assert os.path.exists(stale)
        import json
        path = os.path.join(data_dir, "candidates_mn.json")
        store = json.load(open(path))
        for cid in [k for k, v in store.items() if isinstance(v, dict) and v.get("candidate_name") == "John Roe"]:
            del store[cid]
        json.dump(store, open(path, "w"))
        build_site.build_static(data_dir, out)
        assert not os.path.exists(stale)

    def test_refuses_a_non_empty_folder_it_did_not_create(self, data_dir, tmp_path):
        out = tmp_path / "precious"
        out.mkdir()
        (out / "thesis.docx").write_text("do not touch")
        with pytest.raises(FileExistsError, match="Refusing"):
            build_site.build_static(data_dir, str(out))
        assert (out / "thesis.docx").read_text() == "do not touch"

    def test_accepts_an_existing_empty_folder_and_its_own_earlier_output(self, data_dir, tmp_path):
        out = tmp_path / "site"
        out.mkdir()
        build_site.build_static(data_dir, str(out))
        build_site.build_static(data_dir, str(out))

    def test_missing_data_folder_is_a_clear_error(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="Run a spider first"):
            build_site.build_static(str(tmp_path / "nope"), str(tmp_path / "site"))

    def test_an_empty_data_folder_still_builds_a_valid_site(self, tmp_path):
        d = tmp_path / "data"
        d.mkdir()
        written = build_site.build_static(str(d), str(tmp_path / "site"))
        assert "index.html" in written and "news.html" in written


# ---------------------------------------------------------------- the CLI
class TestCli:
    def test_build_command(self, data_dir, tmp_path, capsys):
        out = str(tmp_path / "site")
        assert build_site.main(["--store-dir", data_dir, "build", "-o", out]) == 0
        assert "Wrote" in capsys.readouterr().out and os.path.exists(os.path.join(out, "index.html"))

    def test_build_command_reports_errors_without_a_traceback(self, tmp_path, capsys):
        assert build_site.main(["--store-dir", str(tmp_path / "nope"), "build", "-o", str(tmp_path / "s")]) == 1
        assert capsys.readouterr().err.startswith("error:")

    def test_a_command_is_required(self):
        with pytest.raises(SystemExit):
            build_site.main([])


# ---------------------------------------------------------------- search, review, mentions
class TestNewPages:
    def test_search_page_embeds_a_safe_index(self, data_dir):
        r = get(build_site.create_app(data_dir), "/search.html")
        assert r.status_int == 200 and '"n":"Jane Doe"' in r.text
        # The scraped <script> name is in the JSON as <, never as a raw tag.
        assert "<script>alert" not in r.text and "\\u003cscript>alert" in r.text

    def test_review_page_lists_open_flags(self, data_dir):
        candidate_store.upsert_candidates("mn", [
            make_record("Jane Doe", "Governor", "GOP", website="https://janedoe.example", file_date="05/26/2030")],
            store_dir=data_dir)
        r = get(build_site.create_app(data_dir), "/review.html")
        assert r.status_int == 200 and "party_changed" in r.text

    def test_candidate_page_lists_news_mentions(self, data_dir):
        import news_matcher
        news_matcher.update_mentions(data_dir)
        r = get(build_site.create_app(data_dir), candidate_path(data_dir))
        assert "In the news" in r.text and "Jane Doe leads poll" in r.text and "https://news.example/a" in r.text

    def test_state_page_has_party_filter_and_write_in_tag(self, data_dir):
        rec = make_record("Wanda Write", "Mayor", "IND")
        rec["write_in"] = "Yes"
        candidate_store.upsert_candidates("mn", [rec], store_dir=data_dir)
        r = get(build_site.create_app(data_dir), "/states/mn.html")
        assert 'id="filter-party"' in r.text and '<option value="dfl">DFL</option>' in r.text
        assert "write-in" in r.text

    def test_static_build_includes_the_new_pages(self, data_dir, tmp_path):
        written = build_site.build_static(data_dir, str(tmp_path / "out"))
        assert "search.html" in written and "review.html" in written
