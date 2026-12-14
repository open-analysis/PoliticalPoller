# -*- coding: utf-8 -*-

"""
Description: Keeps the data folder small (README TODO "Compress").

    What grows without bound is the raw output, not the merged stores:
      - data/feeds/*.jsonl      a copy of every Scrapy crawl's output
      - data/state_check/<run>/ saved pages from every state check
      - data/runs/<run>/        all-states run reports
    compress_data() gzips feed files and saved pages older than
    `older_than_days` (they stay readable with zcat / gzip.open), and deletes
    whole state-check and run folders older than `delete_after_days` (0 =
    never). The merged candidates_/news_/mentions_ stores are left as plain
    JSON: they are read on every run and by the website, and they are small
    next to the raw output.

    The stores themselves can be written compactly (no indentation) by
    setting PP_COMPACT_JSON=1; see candidate_store.save_candidate_store().
LLM: claude-opus-5.5
"""

import argparse
import gzip
import os
import shutil
import sys
import time

DEFAULT_STORE_DIR = "data"


def _gzip_file(path: str) -> int:
    """Gzips path to path.gz (keeping its mtime) and removes the original.
    Returns the bytes saved."""
    before = os.path.getsize(path)
    stat = os.stat(path)
    with open(path, "rb") as src, gzip.open(path + ".gz", "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst)
    os.utime(path + ".gz", (stat.st_atime, stat.st_mtime))
    os.remove(path)
    return before - os.path.getsize(path + ".gz")


"""
Description: Gzips old raw output and removes old run folders.
Param[in] store_dir:          The data folder
Param[in] older_than_days:    Gzip files not modified for this many days
Param[in] delete_after_days:  Delete state_check/ and runs/ folders older than
    this (0 = never delete)
Param[in] now:                Override the clock (tests)
Param[out] summary:           {"compressed": n files, "bytes_saved": n,
    "deleted_dirs": [paths]}
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def compress_data(store_dir: str = DEFAULT_STORE_DIR, older_than_days: float = 7,
                  delete_after_days: float = 0, now: float = None) -> dict:
    now = now or time.time()
    cutoff = now - older_than_days * 86400
    compressed, saved, deleted = 0, 0, []
    targets = [(os.path.join(store_dir, "feeds"), (".jsonl", ".json"))]
    for root_name in ("state_check", "runs"):
        targets.append((os.path.join(store_dir, root_name), (".html", ".json", ".pdf", ".csv", ".xlsx", ".md")))
    for root, exts in targets:
        if not os.path.isdir(root):
            continue
        for dirpath, _, files in os.walk(root):
            for name in files:
                path = os.path.join(dirpath, name)
                if name.endswith(exts) and os.path.getmtime(path) < cutoff:
                    saved += _gzip_file(path)
                    compressed += 1
    if delete_after_days:
        old = now - delete_after_days * 86400
        for root_name in ("state_check", "runs"):
            root = os.path.join(store_dir, root_name)
            if not os.path.isdir(root):
                continue
            for name in sorted(os.listdir(root)):
                path = os.path.join(root, name)
                if os.path.isdir(path) and os.path.getmtime(path) < old:
                    shutil.rmtree(path)
                    deleted.append(path)
    return {"compressed": compressed, "bytes_saved": saved, "deleted_dirs": deleted}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Gzip old raw output in the data folder.")
    ap.add_argument("--store-dir", default=DEFAULT_STORE_DIR)
    ap.add_argument("--older-than-days", type=float, default=7)
    ap.add_argument("--delete-after-days", type=float, default=0)
    args = ap.parse_args(argv)
    summary = compress_data(args.store_dir, args.older_than_days, args.delete_after_days)
    print(f"Compressed {summary['compressed']} file(s), saved {summary['bytes_saved'] / 1e6:.1f} MB; "
          f"deleted {len(summary['deleted_dirs'])} old folder(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
