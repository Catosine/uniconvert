#!/usr/bin/env bash
# Acceptance orchestration: run the full suite to a temporary log, place the
# completed log atomically, then run the evidence checks in a separate process
# against that stable log.
#
# Why this exists
# ---------------
# The evidence test compares the CEO report's suite counts against a pytest
# summary. Reading a suite log while the same invocation (or a concurrent
# wrapper) is rewriting it races a half-written file. This wrapper:
#
#   1. runs the full suite to a per-run temporary log;
#   2. only after the suite finishes, atomically renames the temp log into the
#      stable acceptance log (POSIX `mv` on the same directory is atomic);
#   3. launches the evidence tests in a separate process with
#      AGILENT_ACCEPTANCE_LOG pointing at the completed stable log.
#
# Usage (from the repository root):
#     bash scripts/run_acceptance.sh
#
# Exit code: the full-suite pytest exit code is preserved; the evidence run
# cannot mask a product-suite failure.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

mkdir -p logs
TMP_LOG="logs/.acceptance_full_suite.tmp.$$.log"
STABLE_LOG="logs/acceptance_full_suite_20261217.log"

cleanup() {
    rm -f "$TMP_LOG"
}
trap cleanup EXIT

echo "[acceptance] running full suite -> $TMP_LOG"
set +e
PYTHONPATH=src python3 -m pytest -q -p no:cacheprovider >"$TMP_LOG" 2>&1
SUITE_RC=$?
set -e

# Atomic placement: readers either see the previous stable log or the complete
# new one, never a partial write.
mv -f "$TMP_LOG" "$STABLE_LOG"
trap - EXIT

echo "[acceptance] stable log placed: $STABLE_LOG"
tail -n 1 "$STABLE_LOG" || true

echo "[acceptance] running evidence checks against stable log"
AGILENT_ACCEPTANCE_LOG="$STABLE_LOG" \
  PYTHONPATH=src \
  python3 -m pytest tests/test_acceptance_evidence.py -q

exit "$SUITE_RC"
