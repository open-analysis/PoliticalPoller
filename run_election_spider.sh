#! /bin/bash
# Scrape an election site and print the candidates as JSON (nothing is saved to the store).
# A thin wrapper: the options live in PoliticalPoller/cli.py ("election"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli election "$@"
