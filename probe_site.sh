#! /bin/bash
# Check one election-site config against its live page (or a saved HTML file).
# A thin wrapper: the options live in PoliticalPoller/cli.py ("probe"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli probe "$@"
