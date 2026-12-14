#! /bin/bash
# Fetch one page, parse the candidate table, and print candidates grouped by office (legacy).
# A thin wrapper: the options live in PoliticalPoller/cli.py ("read-page"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli read-page "$@"
