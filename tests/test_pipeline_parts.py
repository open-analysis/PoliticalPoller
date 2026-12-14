"""The pieces of the all-states run: document reader, news outlets and feed mode, news
matching, link checking, compression, the file readers and the CLI. No network: every
fetch is a fake."""
import gzip
import io
import json
import os
import sys
import time

import pytest
from scrapy.http import Request, TextResponse

import candidate_store
import document_reader as dr
import news_matcher as nm
import news_outlets
import state_registry
from PoliticalPoller.spiders.news_spider import NewsSpider

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "file_manipulation"))


def fetched(body, url="https://d.test/x", status=200):
    data = body if isinstance(body, bytes) else body.encode()
    return {"status": status, "url": url, "text": data.decode("utf-8", "replace"), "content": data,
            "content_type": "", "error": None, "robots_blocked": False}


# ---------------------------------------------------------------- document reader
class TestDocumentReader:
    def test_kinds(self):
        assert dr.document_kind(b"%PDF-1.7", "x") == "pdf"
        assert dr.document_kind(b"PK\x03\x04", "x") == "xlsx"
        assert dr.document_kind(b"a,b", "https://s/list.csv") == "csv"

    def test_csv_with_cp1252(self):
        body = "Name,Office,Party\nJos\xe9 Example,Mayor,DEM\n".encode("cp1252")
        rows = dr.parse_document(body, "https://s/l.csv", {})
        assert rows[0]["candidate_name"] == "José Example"

    def test_xlsx(self):
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(["Office", "Candidate", "Party"])
        sheet.append(["Governor", None, None])
        sheet.append([None, "Ada Example", "IND"])
        buf = io.BytesIO()
        book.save(buf)
        rows = dr.parse_document(buf.getvalue(), "https://s/l.xlsx", {"table_parser_config": {"group_rows": "office"}})
        assert [(r["candidate_name"], r["office"]) for r in rows] == [("Ada Example", "Governor")]

    def test_locate_prefers_words_then_newest_year_then_newest_date(self):
        landing = ("<a href='cands-primary-2028.pdf'>Primary</a>"
                   "<a href='cands-general-2026.pdf'>General 2026</a>"
                   "<a href='cands-general-2028-3-10-28.pdf'>General</a>"
                   "<a href='cands-general-2028-6-29-28.pdf'>General</a>")
        pages = {"https://s.test/c": fetched(landing, "https://s.test/c")}
        fetch = lambda url: pages.get(url, fetched(b"%PDF", url))
        found = dr.locate_document({"landing_url": "https://s.test/c", "link_pattern": r"\.pdf$",
                                    "prefer": ["general"]}, fetch)
        assert found["url"] == "https://s.test/cands-general-2028-6-29-28.pdf"
        assert len(found["choices"]) == 3

    def test_no_matching_link_is_an_error(self):
        with pytest.raises(RuntimeError, match="no link"):
            dr.locate_document({"landing_url": "https://s/", "link_pattern": "x"}, lambda u: fetched("<p>", u))

    def test_run_document_site_stamps_records(self, monkeypatch):
        import document_site_configs as dsc
        monkeypatch.setitem(dsc.DOCUMENT_SITE_CONFIGS, "zz", {
            "state": "Zedland", "document_url": "https://z.test/l.csv", "table_parser_config": {}})
        records = dr.run_document_site("zz", fetch=lambda u: fetched("Name,Office\nAda Example,Mayor\n", u))
        assert records[0]["site"] == "zz" and records[0]["state"] == "Zedland"
        assert records[0]["source_url"] == "https://z.test/l.csv"


# ---------------------------------------------------------------- registries
class TestRegistries:
    def test_every_state_has_a_statehouse_outlet(self):
        covered = {s for o in news_outlets.NEWS_OUTLETS.values() if o["scope"] != "national" for s in o["states"]}
        assert set(state_registry.STATES) - {"DC"} <= covered

    def test_outlets_are_ordered_local_state_national(self):
        keys = news_outlets.outlets_for_states(["MN"])
        scopes = [news_outlets.NEWS_OUTLETS[k]["scope"] for k in keys]
        assert scopes == sorted(scopes, key=news_outlets.SCOPE_ORDER.get)
        assert "mn_reformer" in keys and "mn_startribune" in keys and "npr" in keys and "wa_seattletimes" not in keys

    def test_outlet_config_is_a_feed_site(self):
        from site_configs import get_site_config
        cfg = get_site_config("npr")
        assert cfg["mode"] == "feed" and "npr.org" in cfg["allowed_domains"] and cfg["feeds"]

    def test_available_states_have_a_scraper(self):
        avail = state_registry.available_states()
        assert all(state_registry.scraper_key(s) for s in avail)
        assert {"TX", "OH"} <= {s["abbr"] for s in avail}
        assert {"MN", "WA", "MD", "ME"} <= {s["abbr"] for s in avail}

    def test_registry_points_at_real_configs(self):
        import document_site_configs as dsc
        import election_site_configs as esc
        for s in state_registry.STATES.values():
            assert s["election_site"] is None or s["election_site"] in esc.ELECTION_SITE_CONFIGS
            assert s["document_site"] is None or s["document_site"] in dsc.DOCUMENT_SITE_CONFIGS


# ---------------------------------------------------------------- news spider feed mode
RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Ada Example files for governor</title><link>https://n.test/a</link>
  <pubDate>{recent}</pubDate><description>&lt;p&gt;Ada &amp;amp; Ben&lt;/p&gt;</description></item>
<item><title>Old story</title><link>https://n.test/old</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
</channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom story</title>
<link rel="alternate" href="https://n.test/atom"/><published>{iso}</published><summary>s</summary></entry></feed>"""
SITEMAP_INDEX = """<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://n.test/news-1.xml</loc><lastmod>2026-12-01</lastmod></sitemap>
<sitemap><loc>https://n.test/news-2.xml</loc><lastmod>2026-12-10</lastmod></sitemap></sitemapindex>"""
NEWS_SITEMAP = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
 xmlns:news="http://www.google.com/schemas/sitemap-news/0.9"><url><loc>https://n.test/s</loc>
 <news:news><news:publication_date>{iso}</news:publication_date><news:title>Sitemap story</news:title></news:news></url></urlset>"""


def feed_response(url, body):
    return TextResponse(url=url, body=body.encode(), encoding="utf-8", request=Request(url))


class TestNewsFeedMode:
    def spider(self):
        return NewsSpider(site="mn_reformer")

    def test_rss_items_are_recent_and_cleaned(self):
        from email.utils import format_datetime
        from datetime import datetime, timezone
        recent = format_datetime(datetime.now(timezone.utc))
        items = list(self.spider().parse_feed(feed_response("https://minnesotareformer.com/feed/", RSS.format(recent=recent))))
        assert [i["title"] for i in items] == ["Ada Example files for governor"]
        assert items[0]["summary"] == "Ada & Ben" and items[0]["outlet"] == "Minnesota Reformer"
        assert items[0]["scope"] == "state" and items[0]["states"] == ["MN"]

    def test_atom_and_news_sitemaps(self):
        from datetime import datetime, timezone
        iso = datetime.now(timezone.utc).isoformat()
        sp = self.spider()
        assert [i["url"] for i in sp.parse_feed(feed_response("https://n.test/a", ATOM.format(iso=iso)))] == ["https://n.test/atom"]
        assert [i["title"] for i in sp.parse_feed(feed_response("https://n.test/s", NEWS_SITEMAP.format(iso=iso)))] == ["Sitemap story"]

    def test_sitemap_index_follows_newest_children(self):
        reqs = list(self.spider().parse_feed(feed_response("https://n.test/idx", SITEMAP_INDEX)))
        assert [r.url for r in reqs] == ["https://n.test/news-2.xml", "https://n.test/news-1.xml"]

    def test_discovery_from_homepage_and_robots(self):
        sp = NewsSpider(site="mn_startribune")
        starts = [r.url for r in sp.start_requests()]
        assert starts == ["https://www.startribune.com/", "https://www.startribune.com/robots.txt"]
        home = TextResponse(url=starts[0], encoding="utf-8", request=Request(starts[0]), body=(
            b"<link rel='alternate' type='application/rss+xml' href='/rss/all'>"
            b"<link rel='alternate' type='application/rss+xml' title='Politics' href='/rss/politics'>"))
        assert [r.url for r in sp.discover_feeds(home)][0] == "https://www.startribune.com/rss/politics"
        robots = TextResponse(url=starts[1], encoding="utf-8", request=Request(starts[1]),
                              body=b"Sitemap: https://www.startribune.com/sitemap.xml\nSitemap: https://www.startribune.com/news-sitemap.xml\n")
        assert [r.url for r in sp.discover_sitemaps(robots)] == ["https://www.startribune.com/news-sitemap.xml"]


# ---------------------------------------------------------------- news matching
def write_store(store_dir, site, records):
    os.makedirs(store_dir, exist_ok=True)
    candidate_store.upsert_candidates(site, records, store_dir=store_dir)


def rec(name, state, site):
    return {"site": site, "state": state, "office": "Governor", "candidate_name": name, "party": "X",
            "website": "", "file_date": "2026-05-01", "source_url": "u", "scraped_at": "t"}


class TestNewsMatcher:
    def test_name_forms(self):
        assert nm.name_forms("Moody, Ashley") == ["ashley moody"]
        assert "mike katz" in nm.name_forms('Michael "Dr. Mike" Katz')
        assert nm.name_forms("Cher") == []

    def test_matching_respects_outlet_states_and_flags_ambiguity(self, tmp_path):
        d = str(tmp_path)
        write_store(d, "mn", [rec("Ada Example", "Minnesota", "mn"), rec("Ben Sample", "Minnesota", "mn")])
        write_store(d, "wa", [rec("Ada Example", "Washington", "wa")])
        candidate_store.upsert_news_articles("mn_reformer", [
            {"url": "https://n/1", "title": "Ada Example launches bid", "states": ["MN"], "scope": "state",
             "outlet": "Minnesota Reformer"},
            {"url": "https://n/2", "title": "Budget", "summary": "Ben J. Sample said", "states": ["MN"], "scope": "state"},
            {"url": "https://n/3", "title": "Adam Examples is not Ada", "states": ["MN"], "scope": "state"},
        ], store_dir=d)
        candidate_store.upsert_news_articles("npr", [
            {"url": "https://n/4", "title": "Ada Example in the news", "scope": "national", "states": []}], store_dir=d)
        summary = nm.update_mentions(d)
        got = sorted((m["site"], m["name"], m["url"], m["ambiguous"]) for m in summary["new_mentions"])
        assert got == [("mn", "Ada Example", "https://n/1", False), ("mn", "Ada Example", "https://n/4", True),
                       ("wa", "Ada Example", "https://n/4", True)]
        # "Ben J. Sample" is not "Ben Sample" (that list form has no middle initial): no match.
        again = nm.update_mentions(d)
        assert again["new_mentions"] == [] and again["total"] == 3
        mn = json.load(open(os.path.join(d, "mentions_mn.json")))
        assert sum(len(v) for v in mn.values()) == 2


# ---------------------------------------------------------------- link checker
class TestLinkChecker:
    def test_classifies_and_removes_after_two_failures(self, tmp_path):
        import link_checker
        d = str(tmp_path)
        recs = [dict(rec("Ada Example", "Minnesota", "mn"), website="https://adaexample.test"),
                dict(rec("Ben Sample", "Minnesota", "mn"), website="https://parked.test"),
                dict(rec("Cleo Test", "Minnesota", "mn"), website="https://gone.test"),
                dict(rec("Dev Mock", "Minnesota", "mn"), website="javascript:alert(1)")]
        write_store(d, "mn", recs)
        pages = {"https://adaexample.test": fetched("<title>Home</title>", "https://adaexample.test/"),
                 "https://parked.test": fetched("<title>This domain is for sale</title>", "https://parked.test/"),
                 "https://gone.test": fetched("", "https://gone.test", status=404)}
        fetch = lambda url: {**pages[url], "error": None if pages[url]["status"] < 400 else "HTTP 404"}
        first = link_checker.check_site_links("mn", fetch=fetch, store_dir=d, apply=True)
        assert (first["ok"], first["mismatch"], first["dead"], first["unsafe"]) == (1, 1, 1, 1)
        assert len(first["removed"]) == 1  # unsafe goes at once; the others need a second failure
        second = link_checker.check_site_links("mn", fetch=fetch, store_dir=d, apply=True)
        assert len(second["removed"]) == 2
        store = candidate_store.load_candidate_store("mn", d)
        cleo = next(c for c in store.values() if isinstance(c, dict) and c.get("candidate_name") == "Cleo Test")
        entry = cleo["offices"]["Governor"]
        assert entry["website"] == "" and entry["removed_links"][0]["reason"] == "dead"


# ---------------------------------------------------------------- compress
class TestCompress:
    def test_old_feeds_are_gzipped_and_old_runs_removed(self, tmp_path):
        import compress
        feeds = tmp_path / "feeds"
        feeds.mkdir()
        old, new = feeds / "old.jsonl", feeds / "new.jsonl"
        old.write_text('{"a": 1}\n' * 100)
        new.write_text("{}\n")
        week_ago = time.time() - 8 * 86400
        os.utime(old, (week_ago, week_ago))
        run = tmp_path / "runs" / "20260101T000000Z"
        run.mkdir(parents=True)
        os.utime(run, (time.time() - 100 * 86400,) * 2)
        summary = compress.compress_data(str(tmp_path), older_than_days=7, delete_after_days=90)
        assert summary["compressed"] == 1 and not old.exists() and new.exists()
        assert gzip.open(str(old) + ".gz", "rt").read().startswith('{"a": 1}')
        assert summary["deleted_dirs"] == [str(run)]


# ---------------------------------------------------------------- file readers
class TestFileReader:
    def test_sites_files(self, tmp_path):
        import file_reader
        txt = tmp_path / "s.txt"
        txt.write_text("# comment\nmn\n\nhttps://x.test/\nmn\n")
        assert file_reader.read_sites_file(str(txt)) == [{"site": "mn"}, {"site": "https://x.test/", "url": "https://x.test/"}]
        js = tmp_path / "s.json"
        js.write_text(json.dumps({"wa": {"note": "n"}, "ky": {}}))
        assert [e["site"] for e in file_reader.read_sites_file(str(js))] == ["wa", "ky"]
        csvf = tmp_path / "s.csv"
        csvf.write_text("Site,Priority\nsd,1\n")
        assert file_reader.read_sites_file(str(csvf)) == [{"site": "sd", "priority": "1"}]

    def test_politician_file_from_a_store(self, tmp_path):
        import file_reader
        write_store(str(tmp_path), "mn", [rec("Ada Example", "Minnesota", "mn")])
        rows = file_reader.read_politician_file(str(tmp_path / "candidates_mn.json"))
        assert rows[0]["candidate_name"] == "Ada Example" and rows[0]["office"] == "Governor"


# ---------------------------------------------------------------- political associations
class TestFindPoliticalAssoc:
    def test_offices_parties_and_mentions(self, tmp_path):
        import site_reader
        d = str(tmp_path)
        write_store(d, "mn", [dict(rec("Ada Example", "Minnesota", "mn"), office="State Senator (6th)", party="DFL")])
        (person,) = site_reader.find_political_assoc("ada", store_dir=d)
        assert person["offices"][0]["district"] == "6th" and person["parties"] == ["DFL"]
        assert person["groups"] == [] and person["news_mentions"] == 0


# ---------------------------------------------------------------- CLI
class TestCli:
    def test_states_and_outlets_listings(self, capsys):
        import cli
        assert cli.main(["states"]) == 0
        out = capsys.readouterr().out
        assert "MN  Minnesota" in out and "available" in out
        assert cli.main(["outlets", "MT", "--no-national"]) == 0
        assert "mt_dailymontanan" in capsys.readouterr().out

    def test_delegated_commands(self, monkeypatch):
        import cli
        import state_check
        seen = {}
        monkeypatch.setattr(state_check, "main", lambda argv: seen.setdefault("argv", argv) and 0)
        cli.main(["check-states", "wa", "--max-urls", "1"])
        assert seen["argv"] == ["wa", "--max-urls", "1"]

    def test_output_paths_resolve_against_the_callers_folder(self, monkeypatch, tmp_path):
        import cli
        monkeypatch.setenv("PP_CALLER_CWD", str(tmp_path))
        assert cli._out_path("x.json") == str(tmp_path / "x.json")
        assert cli._out_path("/abs.json") == "/abs.json"


class TestScrapyEntryPoint:
    def test_async_start_yields_the_feed_requests(self):
        # Scrapy >= 2.13 calls start(), not start_requests(); an empty start
        # would make every feed crawl silently fetch nothing.
        import asyncio

        async def collect(spider):
            return [r.url async for r in spider.start()]

        assert asyncio.run(collect(NewsSpider(site="npr"))) == ["https://feeds.npr.org/1014/rss.xml"]
        assert asyncio.run(collect(NewsSpider(site="cnn"))) == ["https://www.cnn.com/sitemap.html"]
