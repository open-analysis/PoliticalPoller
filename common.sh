#! /bin/bash
# Shared setup for the PoliticalPoller run scripts. Source this; don't run it.
#
#   - creates ./venv if it doesn't exist (same venv location as run.sh)
#   - activates it and installs the pip modules / Chromium (once; delete
#     venv/.deps_installed to force a reinstall)

ROOT_DIR=$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel 2>/dev/null || (cd "$(dirname "${BASH_SOURCE[0]}")" && pwd))
# Where the user ran the script from; the CLI resolves relative -o paths against it.
export PP_CALLER_CWD="${PP_CALLER_CWD:-$(pwd)}"
SCRAPER_DIR="${ROOT_DIR}/PoliticalPoller"
VENV_DIR="${ROOT_DIR}/venv"
DEPS_MARKER="${VENV_DIR}/.deps_installed"
WEBSITE_DIR="${ROOT_DIR}/web"

venv_setup() {
    # Create python virtual env
    if [ ! -d "${VENV_DIR}" ]; then
        python3 -m venv "${VENV_DIR}" || { echo "Failed to create venv" >&2; exit 1; }
    fi

    # Activate VENV
    source "${VENV_DIR}/bin/activate"

    trap 'deactivate 2>/dev/null' EXIT
}

pp_setup() {
    # Install pip modules + browser (first run only)
    if [ ! -f "${DEPS_MARKER}" ]; then
        pip3 install -r "${ROOT_DIR}/requirements.txt" || exit 1
        if playwright install chromium; then
            touch "${DEPS_MARKER}"
        else
            echo "WARNING: 'playwright install chromium' failed; browser-based sites (e.g. mn) won't work." >&2
        fi
    fi

    # Outputs (data/, candidate_results_*.json, playwright_profile/)
    # land in the repo root.
    cd "${ROOT_DIR}"
}

# Run a PoliticalPoller CLI command (PoliticalPoller/cli.py) with the venv set up.
run_cli() {
    venv_setup
    pp_setup
    python3 "${SCRAPER_DIR}/cli.py" "$@"
}
