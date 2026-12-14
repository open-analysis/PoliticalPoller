#! /bin/bash
# Walk every state and check that its spider still works against the live site.
# Calls PoliticalPoller/state_check.py. Writes data/state_check/<time>/report.md
# (plus report.json and a copy of every page fetched).
usage() {
    cat << USAGE
Usage: $0 [state ...] [options]
  state ...             Site keys (wa), postal codes (WA) or names ("New Mexico")  [default: every state]
  --max-urls N          Check only the first N start URLs per site       [default: all]
  --browser-fallback    Retry pages with no tables / a CAPTCHA in the Playwright browser
  --headed              Show the browser window (solve CAPTCHAs, e.g. mn)
  --skip-browser-sites  Skip sites that always need the browser (mn)
  --configured-only     Don't fetch landing pages of states with no scraper yet
  --delay SECONDS       Wait between requests to one host               [default: 2]
  --no-save             Don't keep copies of the fetched pages
  --json                Also print the full JSON report
  --news                Also check the news outlets for those states (feeds load, recent entries)
  --news-only           Check only the news outlets
Exit status: 0 when every configured state is OK, 1 otherwise.

Examples:
  $0                                  # everything (takes a while: WA and KY have ~30-40 URLs each)
  $0 --max-urls 1 --skip-browser-sites   # quick smoke test, one page per state
  $0 wa ky sd                         # just these
  $0 mn --headed                      # Minnesota, solving its CAPTCHA by hand
  $0 --news-only MN WA                # the news outlets for two states (plus national)
USAGE
}
case "$1" in -h|--help) usage; exit 0;; esac

source "$(dirname "$0")/common.sh"
run_cli check-states "$@"
