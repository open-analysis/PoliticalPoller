#! /bin/bash
# Builds web site based on saved data from spiders
usage() {
    cat << USAGE
Usage: $0 
Builds web site based on saved data from spiders
USAGE
}

source "$(dirname "$0")/common.sh"
venv_setup

pip3 install pyramid pyramid_jinja2

python3 "${WEBSITE_DIR}/build_site.py"
