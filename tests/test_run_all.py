"""run_all.py: the all-states run, with the scrapers replaced by fakes."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

import candidate_store
import run_all
import spider_runner


def rec(name, site, state, office="Governor"):
    return {"site": site, "state": state, "office": office, "candidate_name": name, "party": "IND",
            "website": "", "file_date": "2028-03-01", "source_url": "u", "scraped_at": "t"}


@pytest.fixture
def fakes(monkeypatch):
    calls = {"sync": [], "news": []}

    def fake_sync(site, project_dir=None, store_dir=None, headless=True, timeout=0, verbose=True):
        calls["sync"].append(site)
        if site == "nd":
            raise RuntimeError("scrapy crawl elections -a site=nd failed (exit 1):\nboom")
        records = [rec(f"New Person {site.upper()}", site, site.upper())] if site != "ky" else []
        return candidate_store.upsert_candidates(site, records, store_dir=store_dir)

    def fake_news(site, project_dir=None, timeout=0, store_dir=None, spider_args=None, verbose=True, **kw):
        calls["news"].append((site, spider_args))
        articles = [{"url": f"https://n.test/{site}", "title": "New Person SD wins endorsement",
                     "scope": "state", "states": ["SD"], "outlet": site}] if site == "sd_searchlight" else []
        candidate_store.upsert_news_articles(site, articles, store_dir=store_dir)
        return articles

    monkeypatch.setattr(spider_runner, "sync_election_candidates", fake_sync)
    monkeypatch.setattr(spider_runner, "run_news_spider", fake_news)
    return calls


def args(store_dir, *extra):
    return run_all.build_parser().parse_args(["--store-dir", str(store_dir), "--no-compress", *extra])


class TestRunAll:
    def test_full_run_reports_new_candidates_mentions_and_failures(self, fakes, tmp_path, capsys):
        status, report = run_all.run(args(tmp_path, "--states", "SD", "ND", "KY", "--no-national"))
        assert status == 1  # nd raised, ky returned 0 records
        assert sorted(fakes["sync"]) == ["ky", "nd", "sd"]
        rows = {r["site"]: r for r in report["candidates"]}
        assert rows["sd"]["ok"] and rows["sd"]["new_candidates"] == ["New Person SD"]
        assert not rows["nd"]["ok"] and "boom" in rows["nd"]["error"]
        assert not rows["ky"]["ok"] and "0 records" in rows["ky"]["error"]
        outlets = [k for k, _ in fakes["news"]]
        assert "sd_searchlight" in outlets and "npr" not in outlets
        assert all(a == {"max_age_days": 30} for _, a in fakes["news"])  # first run: 30-day window
        assert [m["name"] for m in report["mentions"]["new_mentions"]] == ["New Person SD"]

        (run_dir,) = [p for p in (tmp_path / "runs").iterdir() if p.is_dir()]
        md = (run_dir / "report.md").read_text()
        assert "- NEW New Person SD" in md and "FAIL" in md and "New Person SD (sd)" in md
        last = json.loads((tmp_path / "runs" / "last_run.json").read_text())
        assert last["last_failed"] is True and last["news_finished"]
        assert not (tmp_path / run_all.LOCK_NAME).exists()

    def test_second_run_narrows_the_news_window_and_finds_nothing_new(self, fakes, tmp_path):
        run_all.run(args(tmp_path, "--states", "SD", "--no-national"))
        fakes["news"].clear()
        status, report = run_all.run(args(tmp_path, "--states", "SD", "--no-national"))
        assert status == 0
        assert report["candidates"][0]["new_candidates"] == []
        assert all(a == {"max_age_days": 2} for _, a in fakes["news"])
        assert report["mentions"]["new_mentions"] == []

    def test_lock_blocks_a_second_run(self, fakes, tmp_path):
        lock = run_all.RunLock(str(tmp_path))
        assert lock.acquire()
        status, _ = run_all.run(args(tmp_path, "--states", "SD"))
        assert status == 2 and fakes["sync"] == []
        lock.release()

    def test_a_stale_lock_is_taken_over(self, tmp_path):
        with open(tmp_path / run_all.LOCK_NAME, "w") as f:
            json.dump({"pid": 999999999, "started": 0}, f)
        assert run_all.RunLock(str(tmp_path)).acquire()

    def test_unknown_states_are_rejected(self, fakes, tmp_path):
        status, _ = run_all.run(args(tmp_path, "--states", "Atlantis"))
        assert status == 2

    def test_skip_browser_sites_leaves_minnesota_out(self):
        sites, _, _, _ = run_all.plan_targets(None, skip_browser_sites=True)
        assert "mn" not in sites and "wa" in sites and "md" in sites
        sites, _, _, _ = run_all.plan_targets(None)
        assert "mn" in sites

    def test_build_site_step(self, fakes, tmp_path):
        pytest.importorskip("pyramid")
        out = tmp_path / "site"
        status, report = run_all.run(args(tmp_path, "--states", "SD", "--no-news", "--build-site",
                                          "--site-dir", str(out)))
        assert status == 0 and (out / "index.html").exists() and (out / "search.html").exists()
        assert "page(s)" in report["site_build"]


class TestNewsWindow:
    def test_window(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        assert run_all.news_window_days({}, now) == 30
        assert run_all.news_window_days({"news_finished": (now - timedelta(days=1)).isoformat()}, now) == 3
        assert run_all.news_window_days({"news_finished": (now - timedelta(days=90)).isoformat()}, now) == 30


class TestCountyStatesInTheRun:
    def test_texas_runs_as_one_site_with_county_coverage(self, fakes, tmp_path):
        import county_runner
        status, report = run_all.run(args(tmp_path, "--states", "TX", "--no-news"))
        (row,) = report["candidates"]
        assert row["site"] == "tx" and row["counties"]["total"] == 254
        assert row["counties"]["configured"] >= 5
        md = next(p for p in (tmp_path / "runs").iterdir() if p.is_dir()).joinpath("report.md").read_text()
        assert "configured of 254 counties" in md
