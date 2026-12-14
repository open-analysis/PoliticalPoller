#! /bin/bash
# Crawl a news site or outlet, save it to data/news_<site>.json, and print matching articles.
# A thin wrapper: the options live in PoliticalPoller/cli.py ("news"). Run with -h for them.
source "$(dirname "$0")/common.sh"
run_cli news "$@"
