# -*- coding: utf-8 -*-

"""
Description: The all-states run. One command that:

      1. candidates  syncs every available state's candidate list (HTML
                     election sites and document states) into
                     data/candidates_<site>.json, and collects who is NEW
                     (new people, and known people filing for a new office)
      2. news        reads every news outlet for those states (local and
                     state outlets first, then national; news_outlets.py)
                     into data/news_<outlet>.json, only articles newer than
                     the last run (with a margin)
      3. mentions    links articles to the candidates they name
                     (news_matcher.py) into data/mentions_<site>.json
      4. links       (optional, --check-links) checks candidates' website
                     links and, with --fix-links, removes dead/wrong ones
      5. site        (optional, --build-site) rebuilds the static website
      6. compress    gzips raw crawl output older than a week

    Each state and each outlet runs in its own subprocess, isolated: one
    that fails or times out is reported and the run goes on. Different
    sites are fetched in parallel (--workers, default 3) because each is
    on its own host; within a site the spider stays polite (robots.txt,
    1-3 s delays, one request at a time to government hosts).

    Bot-protected states (requires_browser, i.e. Minnesota) are tried
    headless with the saved browser profile; if the profile's CAPTCHA
    solve has expired they fail with a message to run
    ./sync_candidates.sh -s mn --headed once. --skip-browser-sites leaves
    them out (useful for cron).

    Every run writes data/runs/<UTC time>/report.md and report.json, and
    updates data/runs/last_run.json. A lock file stops two runs at once.
    Exit status: 0 when every step succeeded, 1 when anything failed (the
    rest still ran), 2 for bad arguments or another run in progress.

    Run:  ./run_all.sh                          everything
          ./run_all.sh --states MN WA --no-news just two states' candidates
          ./run_all.sh --skip-browser-sites --build-site    (cron)
LLM: claude-opus-5.5
"""

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import candidate_store  # noqa: E402
import news_outlets  # noqa: E402
import state_registry  # noqa: E402
from election_site_configs import ELECTION_SITE_CONFIGS  # noqa: E402

RUNS_DIRNAME = "runs"
LOCK_NAME = ".run_all.lock"
LOCK_STALE_SECONDS = 12 * 3600


"""
Description: A lock file holding the running process's pid and start time.
    A lock older than LOCK_STALE_SECONDS, or whose pid is gone, is taken
    over (a crashed run must not block cron forever).
Owner: @open-analysis
LLM: claude-opus-5.5
"""
class RunLock:
    def __init__(self, store_dir: str):
        self.path = os.path.join(store_dir, LOCK_NAME)
        self.held = False

    def _stale(self) -> bool:
        try:
            with open(self.path, encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, ValueError):
            return True
        if time.time() - info.get("started", 0) > LOCK_STALE_SECONDS:
            return True
        try:
            os.kill(int(info.get("pid", 0)), 0)
        except (OSError, ValueError):
            return True
        return False

    def acquire(self) -> bool:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        if os.path.exists(self.path) and not self._stale():
            return False
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "started": time.time()}, f)
        self.held = True
        return True

    def release(self) -> None:
        if self.held and os.path.exists(self.path):
            os.remove(self.path)
        self.held = False


"""
Description: Works out which candidate sites and news outlets a run covers.
Param[in] states:    Postal codes / names / site keys; empty = every
    available state
Param[in] outlets:   Outlet keys to use instead of the per-state list
Param[in] include_national:  Add national outlets
Param[in] skip_browser_sites:  Leave out requires_browser sites
Param[out] (sites, outlet_keys, postal_codes, unknown)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def plan_targets(states=None, outlets=None, include_national=True, skip_browser_sites=False):
    from document_site_configs import DOCUMENT_SITE_CONFIGS
    unknown, entries = [], []
    if states:
        for name in states:
            entry = state_registry.find_state(name)
            if entry is None and name.lower() in DOCUMENT_SITE_CONFIGS:
                entry = next((e for e in state_registry.STATES.values() if e.get("document_site") == name.lower()), None)
            if entry is None:
                unknown.append(name)
            else:
                entries.append(entry)
    else:
        entries = state_registry.available_states()
    sites = []
    for entry in entries:
        site = state_registry.scraper_key(entry)
        if not site:
            continue
        if skip_browser_sites and ELECTION_SITE_CONFIGS.get(site, {}).get("requires_browser"):
            continue
        sites.append(site)
    postal = [e["abbr"] for e in entries]
    if outlets:
        outlet_keys = [o for o in outlets if o in news_outlets.NEWS_OUTLETS]
        unknown += [o for o in outlets if o not in news_outlets.NEWS_OUTLETS]
    else:
        outlet_keys = news_outlets.outlets_for_states(postal if states else None, include_national)
    return sites, outlet_keys, postal, unknown


def _sync_one(site: str, project_dir: str, store_dir: str, timeout: int, headless: bool = True) -> dict:
    """One state's sync, as a report row. Never raises. headless=False
    (run_all.sh --headed) lets a browser site open a window and wait for a
    human (CAPTCHA, or Minnesota's manual download steps)."""
    from spider_runner import sync_election_candidates
    started = time.time()
    row = {"site": site, "ok": False, "new_candidates": [], "new_offices": [], "updated": 0,
           "unchanged": 0, "review": [], "collisions": [], "records": 0, "error": None}
    until = state_registry.off_cycle_until(site)
    if until:
        # Nothing new can appear before the next filing period; don't hit the site.
        row.update(ok=True, skipped=f"off cycle until {until}", seconds=0.0)
        return row
    try:
        summary = sync_election_candidates(site, project_dir=project_dir, store_dir=store_dir,
                                           headless=headless, timeout=timeout, verbose=False)
        row.update(ok=True, new_candidates=summary["new_candidates"], new_offices=summary["new_offices"],
                   updated=len(summary["updated_offices"]), unchanged=summary["unchanged"],
                   review=[f"[{f['kind']}] {f['detail']}" for f in summary.get("review", [])],
                   collisions=summary.get("collisions", []),
                   records=len(summary["new_candidates"]) + len(summary["new_offices"])
                   + len(summary["updated_offices"]) + summary["unchanged"])
        if row["records"] == 0:
            row["ok"] = False
            row["error"] = "0 records (see ./check_states.sh " + site + ")"
    except Exception as e:
        row["error"] = f"{type(e).__name__}: {str(e).strip().splitlines()[-1] if str(e).strip() else ''}"[:400]
        row["traceback"] = traceback.format_exc()[-2000:]
    _add_download_outcome(row, site, store_dir, started)
    import county_site_configs
    if site in county_site_configs.COUNTY_STATES:
        import county_runner
        status = county_runner.load_status(site, store_dir)
        cov = county_site_configs.coverage(site)
        failing = sorted(k for k, v in status.items() if not v.get("ok"))
        row["counties"] = {"configured": cov["configured"], "total": cov["counties"],
                           "ok": sum(1 for v in status.values() if v.get("ok")), "failing": failing}
        # Some counties failing is normal on a big state; only all of them failing fails the state.
        if row["ok"] is False and row.get("error", "").startswith("0 records") and cov["configured"] == 0:
            row["error"] = f"no county sources configured yet (0 of {cov['counties']} counties)"
    row["seconds"] = round(time.time() - started, 1)
    return row


def _add_download_outcome(row: dict, site: str, store_dir: str, started: float) -> None:
    """For download-only sites (Minnesota): note on the report row how this
    run got the files -- live, or hand-saved files used as a fallback (with
    their date) -- and, when it got none, the manual steps for the report."""
    config = state_registry.site_config(site) or {}
    if not config.get("browser_downloads"):
        return
    from spider_runner import load_download_status
    status = load_download_status(site, store_dir)
    try:
        from datetime import datetime
        fresh = datetime.fromisoformat(status.get("at", "")).timestamp() >= started - 1
    except ValueError:
        fresh = False
    if not fresh:
        return   # this run didn't reach the download step (an earlier error)
    row["download"] = status
    if status.get("via") == "hand-saved files (fallback)":
        row["download_note"] = (f"live download failed; used hand-saved files from "
                                f"{status.get('saved_at', '')[:10]}")
    if not status.get("ok") and status.get("how_to"):
        try:
            with open(status["how_to"], encoding="utf-8") as f:
                row["manual_steps"] = f.read()
        except OSError:
            row["manual_steps"] = f"See {status['how_to']}"


def _news_one(key: str, project_dir: str, store_dir: str, timeout: int, max_age_days: int) -> dict:
    """One outlet's crawl, as a report row. Never raises."""
    from spider_runner import run_news_spider
    started = time.time()
    row = {"outlet": key, "name": news_outlets.NEWS_OUTLETS[key]["name"], "ok": False, "articles": 0,
           "new_articles": 0, "error": None}
    try:
        before = len(candidate_store.load_news_store(key, store_dir))
        articles = run_news_spider(key, project_dir=project_dir, timeout=timeout, store_dir=store_dir,
                                   spider_args={"max_age_days": max_age_days}, verbose=False)
        after = len(candidate_store.load_news_store(key, store_dir))
        row.update(ok=True, articles=len(articles), new_articles=after - before)
        if not articles:
            row["error"] = "no articles (feed not found, empty, or all older than the window)"
    except Exception as e:
        row["error"] = f"{type(e).__name__}: {str(e).strip().splitlines()[-1] if str(e).strip() else ''}"[:400]
    row["seconds"] = round(time.time() - started, 1)
    return row


def _parallel(fn, items, workers: int, label: str, serial=()):
    """Runs fn(item) for every item, `workers` at a time; items in `serial`
    run one by one afterwards (browser sites share one browser profile)."""
    results = []
    parallel_items = [i for i in items if i not in serial]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(fn, item): item for item in parallel_items}
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            _progress(label, result)
    for item in items:
        if item in serial:
            result = fn(item)
            results.append(result)
            _progress(label, result)
    return results


def _progress(label: str, row: dict) -> None:
    name = row.get("site") or row.get("outlet")
    if row.get("skipped"):
        print(f"  [{label}] {name:<24} skip {row['skipped']}", flush=True)
        return
    if row.get("download_note"):
        print(f"  [{label}] {name:<24} note {row['download_note']}", flush=True)
    if row.get("manual_steps"):
        print(f"  [{label}] {name:<24} manual download needed: the steps are in the run report", flush=True)
    if row.get("ok") and not row.get("error"):
        extra = (f"{len(row['new_candidates'])} new, {len(row['new_offices'])} new offices, {row['records']} rows"
                 if "new_candidates" in row else f"{row['articles']} articles, {row['new_articles']} new")
        print(f"  [{label}] {name:<24} ok   {extra} ({row['seconds']}s)", flush=True)
    else:
        print(f"  [{label}] {name:<24} FAIL {row.get('error')} ({row.get('seconds')}s)", flush=True)


def _load_last_run(store_dir: str) -> dict:
    path = os.path.join(store_dir, RUNS_DIRNAME, "last_run.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


"""
Description: Picks the news window: everything since the last successful
    news step, plus a 2-day margin (feeds backdate), clamped to 2..30 days.
Param[in] last_run:  The last_run.json dict
Param[in] now:       Current UTC time
Param[out] days:     int
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def news_window_days(last_run: dict, now: datetime) -> int:
    finished = last_run.get("news_finished")
    if not finished:
        return 30
    try:
        then = datetime.fromisoformat(finished)
    except ValueError:
        return 30
    days = (now - then).days + 2
    return max(2, min(30, days))


"""
Description: Writes report.md / report.json for a run.
Param[in] report:   The run's report dict (see run())
Param[in] run_dir:  Folder to write into
Param[out] md_path
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def write_report(report: dict, run_dir: str) -> str:
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    lines = [f"# PoliticalPoller run, {report['started'][:16].replace('T', ' ')} UTC", ""]
    cands = report.get("candidates") or []
    if cands:
        new_total = sum(len(r["new_candidates"]) for r in cands)
        office_total = sum(len(r["new_offices"]) for r in cands)
        lines += [f"## Candidates: {new_total} new people, {office_total} new filings by known people", "",
                  "| Site | Status | New | New offices | Updated | Rows | Time |", "|---|---|---|---|---|---|---|"]
        for r in sorted(cands, key=lambda r: r["site"]):
            status = (r["skipped"] if r.get("skipped") else "ok") if r["ok"] else f"FAIL: {r['error']}"
            if r.get("download_note"):
                status += f" ({r['download_note']})"
            lines.append(f"| {r['site']} | {status} | {len(r['new_candidates'])} | {len(r['new_offices'])} | "
                         f"{r['updated']} | {r['records']} | {r.get('seconds')}s |")
        lines.append("")
        for r in sorted(cands, key=lambda r: r["site"]):
            if r.get("counties"):
                c = r["counties"]
                lines.append(f"- {r['site']}: {c['ok']} county source(s) ok, {c['configured']} configured of "
                             f"{c['total']} counties" + (f"; failing: {', '.join(c['failing'][:20])}" if c["failing"] else ""))
        lines.append("")
        for r in sorted(cands, key=lambda r: r["site"]):
            if r["new_candidates"] or r["new_offices"] or r["review"]:
                lines.append(f"### {r['site']}")
                lines += [f"- NEW {name}" for name in r["new_candidates"][:200]]
                if len(r["new_candidates"]) > 200:
                    lines.append(f"- ... and {len(r['new_candidates']) - 200} more")
                lines += [f"- new office: {label}" for label in r["new_offices"][:100]]
                lines += [f"- review: {flag}" for flag in r["review"][:50]]
                lines.append("")
    for r in sorted(cands, key=lambda r: r["site"]):
        if r.get("manual_steps"):
            lines += [f"## Manual download needed: {r['site']}", "",
                      f"The automatic download failed and there were no recent hand-saved files. Save the files "
                      f"by hand as below, then run `python3 PoliticalPoller/cli.py manual-import {r['site']}` (or "
                      f"re-run with `./run_all.sh --headed --states {r['site'].upper()}` to be walked through it).",
                      "", "```", r["manual_steps"].strip(), "```", ""]
    news = report.get("news") or []
    if news:
        ok = [r for r in news if r["ok"] and not r["error"]]
        lines += [f"## News: {sum(r['new_articles'] for r in news)} new articles from {len(ok)}/{len(news)} outlets "
                  f"(window {report.get('news_window_days')} days)", ""]
        failed = [r for r in news if not r["ok"] or r["error"]]
        if failed:
            lines.append("Outlets with problems:")
            lines += [f"- {r['outlet']} ({r['name']}): {r['error']}" for r in failed]
            lines.append("")
    mentions = report.get("mentions")
    if mentions:
        lines += [f"## Mentions: {len(mentions['new_mentions'])} new "
                  f"({mentions['articles_checked']} articles x {mentions['candidates_indexed']} candidates)", ""]
        for m in mentions["new_mentions"][:100]:
            flag = " (ambiguous: same name in another state)" if m["ambiguous"] else ""
            lines.append(f"- {m['name']} ({m['site']}): [{m['title']}]({m['url']}) - {m['outlet']}{flag}")
        lines.append("")
    if report.get("links"):
        lines += ["## Website links", ""]
        for site, s in report["links"].items():
            lines.append(f"- {site}: {s.get('checked', 0)} checked, {s.get('ok', 0)} ok, {s.get('dead', 0)} dead, "
                         f"{s.get('mismatch', 0)} mismatch, {len(s.get('removed', []))} removed"
                         + (f" -- error {s['error']}" if s.get("error") else ""))
        lines.append("")
    for key in ("site_build", "compress"):
        if report.get(key):
            lines.append(f"- {key}: {report[key]}")
    if report.get("errors"):
        lines += ["", "## Errors", ""] + [f"- {e}" for e in report["errors"]]
    path = os.path.join(run_dir, "report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


"""
Description: Runs the pipeline; see the module docstring.
Param[in] args:  Parsed CLI arguments (see main())
Param[out] (exit_status, report)
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def run(args) -> tuple:
    store_dir = os.path.abspath(args.store_dir)
    project_dir = HERE
    started = datetime.now(timezone.utc)
    sites, outlet_keys, postal, unknown = plan_targets(
        args.states, args.outlets, include_national=not args.no_national,
        skip_browser_sites=args.skip_browser_sites)
    if unknown:
        print(f"Unknown state/site/outlet: {unknown}", file=sys.stderr)
        return 2, {}

    lock = RunLock(store_dir)
    if not lock.acquire():
        print(f"Another run is in progress ({lock.path}); exiting.", file=sys.stderr)
        return 2, {}

    report = {"started": started.isoformat(), "states": postal or "all", "sites": sites,
              "outlets": outlet_keys, "errors": []}
    run_dir = os.path.join(store_dir, RUNS_DIRNAME, started.strftime("%Y%m%dT%H%M%SZ"))
    last_run = _load_last_run(store_dir)
    failed = False
    try:
        if not args.no_candidates and sites:
            print(f"Syncing candidates for {len(sites)} site(s)...", flush=True)
            browser_sites = {s for s in sites if ELECTION_SITE_CONFIGS.get(s, {}).get("requires_browser")}
            if args.manual_max_age_days is not None:
                os.environ["PP_MANUAL_FALLBACK_DAYS"] = str(args.manual_max_age_days)
            report["candidates"] = _parallel(
                lambda s: _sync_one(s, project_dir, store_dir, args.site_timeout,
                                    headless=not (args.headed and s in browser_sites)),
                sites, args.workers, "candidates", serial=browser_sites)
            failed |= any(not r["ok"] for r in report["candidates"])
            last_run["candidates_finished"] = datetime.now(timezone.utc).isoformat()

        if not args.no_news and outlet_keys:
            window = args.news_days or news_window_days(last_run, started)
            report["news_window_days"] = window
            print(f"Reading {len(outlet_keys)} news outlet(s), last {window} day(s)...", flush=True)
            report["news"] = _parallel(
                lambda k: _news_one(k, project_dir, store_dir, args.news_timeout, window),
                outlet_keys, args.workers, "news")
            # A missing or empty feed is a config problem to fix, not a failed run.
            failed |= any(not r["ok"] for r in report["news"])
            last_run["news_finished"] = datetime.now(timezone.utc).isoformat()

        if not args.no_mentions:
            import news_matcher
            print("Matching news to candidates...", flush=True)
            try:
                report["mentions"] = news_matcher.update_mentions(store_dir)
                print(f"  {len(report['mentions']['new_mentions'])} new mention(s)", flush=True)
            except Exception as e:
                failed = True
                report["errors"].append(f"mentions: {e!r}")

        if args.check_links:
            import link_checker
            print("Checking candidate website links...", flush=True)
            report["links"] = {}
            for site in sites:
                try:
                    report["links"][site] = link_checker.check_site_links(
                        site, store_dir=store_dir, apply=args.fix_links)
                    report["links"][site].pop("problems", None)
                except Exception as e:
                    report["links"][site] = {"error": repr(e)}

        if args.build_site:
            print("Building the website...", flush=True)
            try:
                sys.path.insert(0, os.path.join(os.path.dirname(HERE), "web"))
                from build_site import build_static
                out = os.path.abspath(args.site_dir)
                pages = build_static(store_dir, out)
                report["site_build"] = f"{len(pages)} page(s) in {out}"
            except Exception as e:
                failed = True
                report["errors"].append(f"site build: {e!r}")

        if not args.no_compress:
            import compress
            summary = compress.compress_data(store_dir, older_than_days=7,
                                             delete_after_days=args.keep_runs_days)
            report["compress"] = (f"{summary['compressed']} file(s) gzipped, "
                                  f"{summary['bytes_saved'] / 1e6:.1f} MB saved, "
                                  f"{len(summary['deleted_dirs'])} old folder(s) removed")
    finally:
        report["finished"] = datetime.now(timezone.utc).isoformat()
        md_path = write_report(report, run_dir)
        last_run.update(last_started=started.isoformat(), last_finished=report["finished"],
                        last_report=md_path, last_failed=failed)
        os.makedirs(os.path.join(store_dir, RUNS_DIRNAME), exist_ok=True)
        with open(os.path.join(store_dir, RUNS_DIRNAME, "last_run.json"), "w", encoding="utf-8") as f:
            json.dump(last_run, f, indent=2)
        lock.release()

    new_people = sum(len(r["new_candidates"]) for r in report.get("candidates") or [])
    print(f"\nDone: {new_people} new candidate(s). Report: {md_path}")
    return (1 if failed else 0), report


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Check every available state for new candidates, read the news, and update everything.")
    ap.add_argument("--states", nargs="*", help="postal codes / names / site keys (default: every available state)")
    ap.add_argument("--outlets", nargs="*", help="news outlet keys to use instead of the per-state list")
    ap.add_argument("--no-national", action="store_true", help="skip national news outlets")
    ap.add_argument("--no-candidates", action="store_true", help="skip the candidate sync")
    ap.add_argument("--no-news", action="store_true", help="skip the news crawl")
    ap.add_argument("--no-mentions", action="store_true", help="skip matching news to candidates")
    ap.add_argument("--check-links", action="store_true", help="check candidates' website links")
    ap.add_argument("--fix-links", action="store_true",
                    help="with --check-links: remove links that failed on two runs (kept under removed_links)")
    ap.add_argument("--build-site", action="store_true", help="rebuild the static website at the end")
    ap.add_argument("--site-dir", default="site", help="where --build-site writes")
    ap.add_argument("--no-compress", action="store_true", help="don't gzip old raw output")
    ap.add_argument("--keep-runs-days", type=float, default=90,
                    help="delete run/state-check folders older than this (0 = keep forever)")
    ap.add_argument("--skip-browser-sites", action="store_true",
                    help="leave out bot-protected states (mn) that may need a manual CAPTCHA")
    ap.add_argument("--headed", action="store_true",
                    help="show the browser for bot-protected states (mn) and wait for you: solve a CAPTCHA, or "
                         "follow the printed manual download steps. Don't use for unattended runs")
    ap.add_argument("--manual-max-age-days", type=float, default=None,
                    help="when a download-only state's live download fails, use files saved by hand in "
                         "data/manual_downloads/<site>/ up to this old (default 7; 0 = never)")
    ap.add_argument("--workers", type=int, default=3, help="sites fetched in parallel")
    ap.add_argument("--news-days", type=int, default=None,
                    help="news window in days (default: since the last run + 2, max 30)")
    ap.add_argument("--site-timeout", type=int, default=1800, help="seconds per state")
    ap.add_argument("--news-timeout", type=int, default=300, help="seconds per news outlet")
    ap.add_argument("--store-dir", default=candidate_store.DEFAULT_STORE_DIR)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    status, _ = run(args)
    return status


if __name__ == "__main__":
    sys.exit(main())
