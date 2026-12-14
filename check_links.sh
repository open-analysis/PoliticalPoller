#! /bin/bash
# Check candidates' campaign website links; --apply removes dead or wrong ones.
# A thin wrapper: the options live in PoliticalPoller/cli.py ("check-links"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli check-links "$@"
