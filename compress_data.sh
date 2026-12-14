#! /bin/bash
# Gzip old raw crawl output in data/ to keep it small.
# A thin wrapper: the options live in PoliticalPoller/cli.py ("compress"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli compress "$@"
