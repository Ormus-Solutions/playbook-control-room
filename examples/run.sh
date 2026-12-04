#!/usr/bin/env bash
# run.sh: see the whole round on synthetic data in a temp folder, with no setup
# and no Claude Code. The output must match examples/expected-output.txt
# (a test checks it). It never touches your own settings.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 src/cr_profiles.py --demo
