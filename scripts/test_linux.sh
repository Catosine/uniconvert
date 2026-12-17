#!/usr/bin/env bash
# Linux compatibility validation runner for agilent-raw.
#
# Owned by the Linux runtime worker. This script only installs lightweight
# test helpers (pytest, psutil) when they are missing; it never edits
# integrator-owned source modules.
#
# Usage:
#   bash scripts/test_linux.sh
#
# Environment:
#   PYTHON_BIN   Python interpreter to use (default: python3)
#
# Exit code: pytest exit status (0 = pass, non-zero = failure). A full,
# reproducible run log is written to logs/linux_compat_<timestamp>.log.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

TEST_FILE="tests/test_linux_compat.py"
LOG_DIR="${REPO_ROOT}/logs"
mkdir -p "${LOG_DIR}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/linux_compat_${TIMESTAMP}.log"

PYTHON_BIN="${PYTHON_BIN:-python3}"

# --- 1. Environment snapshot ---------------------------------------------
{
  echo "=== agilent-raw Linux compat run ==="
  echo "timestamp: $(date -Is)"
  echo "repo root: ${REPO_ROOT}"
  echo "python: $(${PYTHON_BIN} -V 2>&1)"
  echo "executable: $(${PYTHON_BIN} -c 'import sys; print(sys.executable)')"
  echo "--- uname ---"
  uname -a
  echo "--- locale ---"
  locale 2>/dev/null || true
  echo "--- resource limits ---"
  ulimit -a 2>/dev/null || true
  echo "--- relevant packages ---"
  ${PYTHON_BIN} -m pip list 2>/dev/null \
    | grep -iE 'numpy|pytest|psutil|scipy|pandas|h5py|pyteomics|pymzml' \
    || true
} | tee "${LOG_FILE}"

# --- 2. Lightweight dependency check --------------------------------------
echo "" | tee -a "${LOG_FILE}"
echo "=== dependency check ===" | tee -a "${LOG_FILE}"
if ! ${PYTHON_BIN} -c "import pytest, psutil" >>"${LOG_FILE}" 2>&1; then
  echo "pytest/psutil missing; installing lightweight test dependencies..." \
    | tee -a "${LOG_FILE}"
  ${PYTHON_BIN} -m pip install --quiet pytest psutil 2>&1 | tee -a "${LOG_FILE}"
else
  echo "pytest and psutil already available." | tee -a "${LOG_FILE}"
fi

# --- 3. Run the compatibility suite ---------------------------------------
echo "" | tee -a "${LOG_FILE}"
echo "=== pytest run: ${TEST_FILE} ===" | tee -a "${LOG_FILE}"
set +e
${PYTHON_BIN} -m pytest -v "${TEST_FILE}" 2>&1 | tee -a "${LOG_FILE}"
PYTEST_RC=${PIPESTATUS[0]}
set -e

# --- 4. Result summary -----------------------------------------------------
echo "" | tee -a "${LOG_FILE}"
echo "=== result ===" | tee -a "${LOG_FILE}"
if [ "${PYTEST_RC}" -eq 0 ]; then
  echo "PASS: Linux compatibility checks succeeded." | tee -a "${LOG_FILE}"
else
  echo "FAIL: pytest exited with status ${PYTEST_RC}." | tee -a "${LOG_FILE}"
  echo "Reproduce with:" | tee -a "${LOG_FILE}"
  echo "  cd ${REPO_ROOT} && ${PYTHON_BIN} -m pytest -v ${TEST_FILE}" \
    | tee -a "${LOG_FILE}"
  echo "Full log: ${LOG_FILE}" | tee -a "${LOG_FILE}"
fi

exit "${PYTEST_RC}"
