#! /bin/bash
# Look up a candidate by name (checks the saved store first, then the live site).
# A thin wrapper: the options live in PoliticalPoller/cli.py ("find"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli find "$@"
