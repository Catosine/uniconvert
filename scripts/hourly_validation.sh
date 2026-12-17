#!/usr/bin/env bash
# Hourly auditable validation entry point for agilent-raw.
#
# This runner performs one snapshot: environment/git state, the full pytest
# suite, real-fixture smoke, an available benchmark summary, blockers, and
# next-hour suggestions. A timestamped JSON + Markdown briefing is written to
# artifacts/progress/; raw command output lives in artifacts/progress/raw/ and
# is git-ignored (see artifacts/progress/.gitignore).
#
# The script is designed to be invoked manually, once per hour. It does NOT
# install a cron entry, systemd unit, background daemon, or any persistent
# service. Scheduling feasibility is probed and recorded inside the report;
# unattended hourly execution is not claimed unless the report shows an
# active persistent scheduler.
#
# Usage:
#   bash scripts/hourly_validation.sh            # full snapshot
#   SKIP_BENCH=1 bash scripts/hourly_validation.sh
#
# Environment:
#   PYTHON_BIN   Python interpreter (default: python3)
#   SKIP_BENCH   Set to 1 to skip the benchmark pass (recorded as blocked)
#
# Exit code: forwarded from write_progress_report.py
#   0 = report written and checked signals green
#   1 = report written, but a checked signal failed
#   2 = infrastructure failure, report not written
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

PYTHON_BIN="${PYTHON_BIN:-python3}"
OUT_DIR="${REPO_ROOT}/artifacts/progress"
RAW_DIR="${OUT_DIR}/raw"
mkdir -p "${RAW_DIR}"

STAMP="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="${RAW_DIR}/hourly_run_${STAMP}.log"

PY_ARGS=(scripts/write_progress_report.py --repo-root "${REPO_ROOT}" --out-dir "artifacts/progress")
if [ "${SKIP_BENCH:-0}" = "1" ]; then
  PY_ARGS+=(--skip-bench)
fi

{
  echo "=== agilent-raw hourly validation ==="
  echo "timestamp: $(date -Is)"
  echo "repo root: ${REPO_ROOT}"
  echo "python: $(${PYTHON_BIN} -V 2>&1)"
  echo "host: $(uname -a)"
  echo "skip_bench: ${SKIP_BENCH:-0}"
  echo
} | tee "${RUN_LOG}"

# Run the report collector. Its real exit code is preserved: do not mask
# failures with pipefail-only tee.
set +e
"${PYTHON_BIN}" "${PY_ARGS[@]}" 2>&1 | tee -a "${RUN_LOG}"
REPORT_RC=${PIPESTATUS[0]}
set -e

echo "" | tee -a "${RUN_LOG}"
if [ "${REPORT_RC}" -eq 0 ]; then
  echo "hourly validation: green (report written)." | tee -a "${RUN_LOG}"
elif [ "${REPORT_RC}" -eq 1 ]; then
  echo "hourly validation: checked signal failed (report still written; see briefing)." \
    | tee -a "${RUN_LOG}"
else
  echo "hourly validation: infrastructure failure (exit ${REPORT_RC}); no report written." \
    | tee -a "${RUN_LOG}"
fi

exit "${REPORT_RC}"
