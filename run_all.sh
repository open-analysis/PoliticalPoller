#! /bin/bash
# Check every available state for new candidates, read the news, and update everything.
# A thin wrapper: the options live in PoliticalPoller/cli.py ("run-all"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli run-all "$@"
