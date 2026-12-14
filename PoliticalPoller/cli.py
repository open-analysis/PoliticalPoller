# -*- coding: utf-8 -*-

"""
Description: One argparse command line for every PoliticalPoller task
    (README TODO "replace the bash heredocs with a proper Python CLI").
    The ./*.sh scripts are thin wrappers that set up the venv and call
    this, so their options are defined in exactly one place.

        python3 PoliticalPoller/cli.py <command> [options]

    Commands:
      run-all       check every state for new candidates, read the news,
                    update everything (run_all.py)
      check-states  check every state's spider against the live site
                    (state_check.py)
      sync          scrape one state and merge into its candidate store
      election      scrape one state and print/write the records
      news          crawl one news site/outlet
      outlets       list the configured news outlets
      states        list every state and how it is covered
      counties      county states (TX, OH): coverage, per-county status,
                    discovery of county election websites
      find          look a candidate up (store first, then live)
      read-page     legacy one-page fetch and parse
      probe         check one site config against one page
      check-links   check / fix candidates' website links
      review        list or dismiss candidate review flags
      manual-import read hand-saved download files (Minnesota) into the store;
                    prints the manual download steps when files are missing
      compress      gzip old raw output in data/

    Relative output paths are resolved against PP_CALLER_CWD (set by the
    wrapper scripts to where you ran them), else the current directory.
LLM: claude-opus-5.5
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _out_path(path: str) -> str:
    if not path or os.path.isabs(path):
        return path
    return os.path.join(os.environ.get("PP_CALLER_CWD") or os.getcwd(), path)


def _emit(data, output: str = None) -> None:
    text = json.dumps(data, indent=2, default=str)
    if output:
        path = _out_path(output)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Wrote {len(data) if isinstance(data, list) else 1} record(s) to {path}")
    else:
        print(text)


def _browser_flags(parser, default_headless: bool):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--headless", dest="headless", action="store_true", help="run the browser without a window")
    group.add_argument("--headed", dest="headless", action="store_false",
                       help="show the browser window (needed to solve a CAPTCHA)")
    parser.set_defaults(headless=default_headless)


def cmd_sync(args) -> int:
    from spider_runner import sync_election_candidates
    sync_election_candidates(args.site, project_dir=HERE, headless=args.headless, store_dir=args.store_dir)
    return 0


def cmd_election(args) -> int:
    from spider_runner import run_election_spider
    _emit(run_election_spider(args.site, project_dir=HERE, headless=args.headless), args.output)
    return 0


def cmd_news(args) -> int:
    from spider_runner import run_news_spider
    extra = {"max_age_days": args.days} if args.days else None
    articles = run_news_spider(args.site, candidate=args.candidate, election=args.election,
                               location=args.location, project_dir=HERE, save=not args.no_save,
                               spider_args=extra)
    _emit(articles, args.output)
    return 0


def cmd_outlets(args) -> int:
    import news_outlets
    keys = news_outlets.outlets_for_states(args.states or None, include_national=not args.no_national)
    for key in keys:
        o = news_outlets.NEWS_OUTLETS[key]
        feeds = ", ".join(o["feeds"]) if o["feeds"] else f"(discovered from {o['homepage']})"
        print(f"{key:<26} {o['scope']:<8} {','.join(o['states']) or '-':<9} {o['name']:<36} {feeds}")
    print(f"\n{len(keys)} outlet(s)")
    return 0


def cmd_states(args) -> int:
    import state_registry
    for abbr, s in sorted(state_registry.STATES.items()):
        scraper = state_registry.scraper_key(s) or "-"
        kind = ("html" if s.get("election_site") else "document" if s.get("document_site")
                else "county" if s.get("county_site") else "none")
        print(f"{abbr}  {s['name']:<22} source={s['source_type']:<9} scraper={kind:<9} site={scraper}")
    print(f"\n{len(state_registry.available_states())} of {len(state_registry.STATES)} available")
    return 0


def cmd_find(args) -> int:
    from site_reader import find_politician
    find_politician(args.name, site=args.site, project_dir=HERE, headless=args.headless,
                    force_refresh=args.refresh)
    return 0


def cmd_read_page(args) -> int:
    from site_reader import read_page
    read_page(args.url, method=args.method, headless=args.headless)
    return 0


def cmd_counties(args) -> int:
    import county_runner
    import county_site_configs as csc
    if args.state not in csc.COUNTY_STATES:
        print(f"Not a county state: {args.state!r}. County states: {sorted(csc.COUNTY_STATES)}", file=sys.stderr)
        return 2
    if args.discover:
        import county_discovery
        from state_check import Fetcher
        results = county_discovery.discover(args.state, Fetcher(delay=args.delay).fetch, limit=args.limit,
                                            only_unconfigured=not args.all)
        path = county_discovery.write_suggestions(args.state, results, os.path.join(args.store_dir, "county_discovery"))
        found = sum(1 for r in results if r["website"])
        docs = sum(1 for r in results if r["suggestion"] == "document")
        print(f"{len(results)} county(ies): website found for {found}, candidate documents linked on {docs}.")
        print(f"Suggestions: {path}")
        if args.apply or args.apply_kind:
            changed = county_discovery.apply_results(args.state, results, set_kind=args.apply_kind)
            print(f"Updated {len(changed)} row(s) in county_data/{csc.COUNTY_STATES[args.state]['csv']}"
                  + (f": {', '.join(changed[:20])}" if changed else ""))
        return 0
    cov = csc.coverage(args.state)
    status = county_runner.load_status(args.state, args.store_dir)
    print(f"{csc.COUNTY_STATES[args.state]['state']}: {cov['configured']} of {cov['counties']} counties configured"
          + (" + statewide list" if cov["statewide"] else "") + f"  {cov['by_verification']}")
    for source in csc.sources(args.state):
        if not source["kind"] and not args.all:
            continue
        st = status.get(source["key"]) or {}
        last = "never run" if not st else (f"ok, {st.get('records')} rec" if st.get("ok") else f"FAIL {st.get('error')}")
        print(f"  {source['key']:<24} {(source['county'] or '(statewide)'):<22} {source['kind'] or '-':<9} "
              f"{(source['config'] or {}).get('verification', ''):<16} {last}")
    return 0


def cmd_manual_import(args) -> int:
    import candidate_store
    from election_site_configs import get_election_site_config
    from spider_runner import manual_download_dir, run_browser_downloads
    config = get_election_site_config(args.site)
    if not config.get("browser_downloads"):
        print(f"{args.site!r} has no download-only files (browser_downloads); nothing to import.", file=sys.stderr)
        return 2
    folder = manual_download_dir(args.site, args.store_dir)
    try:
        records = run_browser_downloads(args.site, config, store_dir=args.store_dir, manual_only=True)
    except FileNotFoundError as e:
        from utils import manual_download_instructions
        print(manual_download_instructions(args.site, config["start_urls"][0], config["browser_downloads"], folder))
        print(str(e), file=sys.stderr)
        return 1
    print(f"Read {len(records)} candidate row(s) from {os.path.abspath(folder)}")
    if args.dry_run:
        for r in records[:10]:
            print(f"  {r['candidate_name']} -- {r['office']} ({r['party'] or 'no party'})")
        return 0 if records else 1
    summary = candidate_store.upsert_candidates(args.site, records, store_dir=args.store_dir)
    print(f"Synced {args.site!r}: {len(summary['new_candidates'])} new candidates, "
          f"{len(summary['new_offices'])} new offices, {len(summary['updated_offices'])} updated, "
          f"{summary['unchanged']} unchanged.")
    return 0 if records else 1


def cmd_review(args) -> int:
    import candidate_store
    if args.dismiss:
        ok = candidate_store.dismiss_review_flag(args.site, args.dismiss, args.note, store_dir=args.store_dir)
        print("dismissed" if ok else "no such open flag")
        return 0 if ok else 1
    status = None if args.status == "all" else args.status
    for flag in candidate_store.list_review_flags(args.site, status=status, store_dir=args.store_dir):
        print(f"{flag['flag_id']}  [{flag['kind']}] {flag['detail']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pp", description="PoliticalPoller command line.")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("run-all", help="all-states run (see run_all.py)", add_help=False)
    sub.add_parser("check-states", help="check every state's spider (see state_check.py)", add_help=False)
    sub.add_parser("probe", help="check one site config against one page (see probe_site.py)", add_help=False)
    sub.add_parser("check-links", help="check / fix candidate website links (see link_checker.py)",
                   add_help=False)
    sub.add_parser("compress", help="gzip old raw output (see compress.py)", add_help=False)

    p = sub.add_parser("sync", help="scrape a state and merge it into its candidate store")
    p.add_argument("-s", "--site", default="mn")
    p.add_argument("--store-dir", default=None)
    _browser_flags(p, default_headless=True)
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("election", help="scrape a state and print the records (nothing saved)")
    p.add_argument("-s", "--site", default="mn")
    p.add_argument("-o", "--output")
    _browser_flags(p, default_headless=True)
    p.set_defaults(func=cmd_election)

    p = sub.add_parser("news", help="crawl a news site or outlet and print matching articles")
    p.add_argument("-s", "--site", default="cnn", help="site_configs.py key or news_outlets.py key")
    p.add_argument("--candidate")
    p.add_argument("--election")
    p.add_argument("--location")
    p.add_argument("--days", type=int, help="feed outlets: only articles this recent (default 30)")
    p.add_argument("--no-save", action="store_true", help="don't merge into data/news_<site>.json")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_news)

    p = sub.add_parser("outlets", help="list news outlets (local, state, national)")
    p.add_argument("states", nargs="*", help="postal codes (default: all)")
    p.add_argument("--no-national", action="store_true")
    p.set_defaults(func=cmd_outlets)

    p = sub.add_parser("states", help="list every state and how it is covered")
    p.set_defaults(func=cmd_states)

    p = sub.add_parser("counties", help="county states (TX, OH): coverage, status, discovery")
    p.add_argument("state", help="tx or oh")
    p.add_argument("--all", action="store_true", help="list every county (default: configured only); "
                                                      "with --discover, also re-check configured ones")
    p.add_argument("--discover", action="store_true",
                   help="find county election websites and their candidate-list links")
    p.add_argument("--apply", action="store_true", help="with --discover: save found websites as landing_url")
    p.add_argument("--apply-kind", action="store_true",
                   help="with --discover: also configure counties whose site links a candidate document")
    p.add_argument("--limit", type=int, help="with --discover: fetch at most N county websites")
    p.add_argument("--delay", type=float, default=2.0)
    p.add_argument("--store-dir", default="data")
    p.set_defaults(func=cmd_counties)

    p = sub.add_parser("manual-import", help="read hand-saved download files (e.g. Minnesota's) into the store")
    p.add_argument("site", help="site key, e.g. mn")
    p.add_argument("--dry-run", action="store_true", help="parse and show a sample; don't save")
    p.add_argument("--store-dir", default="data")
    p.set_defaults(func=cmd_manual_import)

    p = sub.add_parser("find", help="look up a candidate by name")
    p.add_argument("-n", "--name", required=True)
    p.add_argument("-s", "--site", default="mn")
    p.add_argument("-r", "--refresh", action="store_true", help="skip the saved store and scrape live")
    _browser_flags(p, default_headless=False)
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("read-page", help="legacy one-page fetch")
    p.add_argument("-u", "--url", required=True)
    p.add_argument("-m", "--method", default="persistent_browser",
                   choices=["persistent_browser", "playwright", "requests"])
    _browser_flags(p, default_headless=True)
    p.set_defaults(func=cmd_read_page)

    p = sub.add_parser("review", help="list or dismiss review flags")
    p.add_argument("-s", "--site", required=True)
    p.add_argument("--status", default="open", choices=["open", "dismissed", "all"])
    p.add_argument("--dismiss", metavar="FLAG_ID")
    p.add_argument("--note")
    p.add_argument("--store-dir", default="data")
    p.set_defaults(func=cmd_review)
    return ap


_DELEGATED = {
    "run-all": "run_all", "check-states": "state_check", "probe": "probe_site",
    "check-links": "link_checker", "compress": "compress",
}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in _DELEGATED:  # these modules own their full option sets
        import importlib
        return importlib.import_module(_DELEGATED[argv[0]]).main(argv[1:])
    args = build_parser().parse_args(argv)
    if getattr(args, "store_dir", "unset") is None:
        args.store_dir = "data"
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
