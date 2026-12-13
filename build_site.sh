#! /bin/bash
# Builds web site based on saved data from spiders (the JSON files in data/),
# or serves it locally. Calls web/build_site.py.
usage() {
    cat << USAGE
Usage: $0 [--store-dir <dir>] [build|serve] [options]
  build   Render the site to plain HTML files                 [default]
  serve   Run the site locally and re-read the data on every request

  --store-dir <dir>    Folder with the spiders' saved JSON    [default: data in the repo root]
Options for build:
  -o, --output <dir>   Folder to write the site into          [default: site in the repo root]
Options for serve:
      --host <host>    Address to listen on                   [default: 127.0.0.1]
      --port <port>    Port to listen on                      [default: 6543]

Examples:
  $0                                  # build into <repo>/site
  $0 -o public                        # build into ./public (relative to where you ran this)
  $0 serve --port 8080                # browse at http://127.0.0.1:8080/
USAGE
}
case "$1" in -h|--help) usage; exit 0;; esac

# Resolve relative paths against where the user ran the script (not the repo root).
abs() { [[ "$1" == /* ]] && printf '%s' "$1" || printf '%s' "$(pwd)/$1"; }

GLOBAL_ARGS=()
case "$1" in
    --store-dir) [ $# -ge 2 ] || { usage >&2; exit 1; }; GLOBAL_ARGS=(--store-dir "$(abs "$2")"); shift 2;;
    --store-dir=*) GLOBAL_ARGS=(--store-dir "$(abs "${1#--store-dir=}")"); shift;;
esac

# Bare options (e.g. `-o public`) or nothing at all mean "build".
if [ $# -eq 0 ] || [[ "$1" == -* ]]; then
    set -- build "$@"
fi

ARGS=()
while [ $# -gt 0 ]; do
    case "$1" in
        -o|--output) [ $# -ge 2 ] || { usage >&2; exit 1; }; ARGS+=("$1" "$(abs "$2")"); shift 2;;
        --output=*)  ARGS+=("--output=$(abs "${1#--output=}")"); shift;;
        *) ARGS+=("$1"); shift;;
    esac
done

source "$(dirname "$0")/common.sh"
venv_setup

pip3 install -q pyramid pyramid_jinja2 || exit 1

# The spiders save to ./data relative to the repo root (see pp_setup in
# common.sh), so run from there for the default --store-dir to find it.
cd "${ROOT_DIR}"

python3 "${WEBSITE_DIR}/build_site.py" ${GLOBAL_ARGS[@]+"${GLOBAL_ARGS[@]}"} "${ARGS[@]}"
