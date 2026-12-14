#! /bin/bash
# Scrape an election site and merge the results into data/candidates_<site>.json.
# A thin wrapper: the options live in PoliticalPoller/cli.py ("sync"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli sync "$@"
