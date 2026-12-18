#!/usr/bin/env bash
#
# Freeze UniConvert into a macOS windowed ``.app`` with PyInstaller.
#
# Runs on macOS only. PyInstaller is not a cross-compiler: a macOS ``.app``
# must be produced on a macOS machine. This script refuses to run on
# Linux/Windows, and no artifact built elsewhere can be treated as a macOS
# build.
#
# v1 scope: arm64-native onedir ``.app`` only. Universal2 and an Intel
# native package are out of scope; see packaging/macos/README.md and
# docs/PLATFORMS.md for the wheel/arch gaps.
#
# Usage (from a repository checkout, on an Apple Silicon Mac):
#
#   ./packaging/macos/build_app.sh
#
# Optional environment variables:
#
#   UC_BACKENDS=openaraw,rainbow,lzf   # install optional backends before
#                                      # freezing; absent by default.
#   UC_CODESIGN_IDENTITY="Developer ID Application: <Name> (<TeamID>)"
#                                      # sign with this identity. Leave
#                                      # empty for an ad-hoc local build,
#                                      # which cannot pass Gatekeeper on
#                                      # another Mac.
#   PYTHON=python3.13                  # interpreter used to bootstrap the
#                                      # build venv (environment override); the
#                                      # internal PY variable below is the venv
#                                      # python, not this override.
#   UC_FRESH_VENV=1                   # delete an existing .venv and rebuild it
#                                      # from scratch; off by default.
#
# Output: dist/macos/UniConvert.app
#
# This is a GUI-only build: the ``ui`` extra and PySide6 Essentials are
# required. There is no core-only or CLI fallback artifact. If the UI
# package or its Qt dependency cannot be installed/imported, the script
# aborts before freezing instead of producing a broken bundle that looks
# like a successful build.
#
# Honesty note: this script was authored in a Linux environment. No macOS
# ``.app`` has been built, launched, signed, or notarized there. Smoke-test
# the result on a real macOS arm64 host before distributing anything.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SPEC_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ROOT="$(cd "${SPEC_DIR}/.." && pwd)"
VENV="${ROOT}/.venv"
PY="${VENV}/bin/python"
DIST_DIR="${ROOT}/dist/macos"
BUILD_DIR="${ROOT}/build/macos"
ENTITLEMENTS="${SCRIPT_DIR}/UniConvert.entitlements"

die() { echo "error: $*" >&2; exit 1; }

# --- 1. Platform guard -------------------------------------------------------

if [[ "$(uname -s)" != "Darwin" ]]; then
  die "UniConvert.app must be built on macOS. Detected: $(uname -s). " \
      "PyInstaller does not cross-compile; do not package on Linux/Windows."
fi
if [[ "$(uname -m)" != "arm64" ]]; then
  die "v1 macOS packaging targets arm64 only (detected $(uname -m)). " \
      "An Intel/x86_64 package is not built by this script; see README.md."
fi

command -v python3 >/dev/null 2>&1 || die "python3 (3.10+) was not found"
# BOOTSTRAP_PY creates the venv; PY (below) is the resulting venv interpreter.
# The environment override is PYTHON, kept distinct from the internal PY.
BOOTSTRAP_PY="${PYTHON:-python3}"

cd "${ROOT}"

# --- 2. Clean, isolated build environment ------------------------------------

# Remove previous freeze outputs so the build is reproducible from a clean
# state. The venv is reused if it already exists; set UC_FRESH_VENV=1 to delete
# it and rebuild the interpreter environment from scratch (recommended for
# validation builds so stale transitive wheels cannot leak into the bundle).
rm -rf "${BUILD_DIR}" "${DIST_DIR}"
if [[ "${UC_FRESH_VENV:-0}" == "1" ]]; then
  rm -rf "${VENV}"
fi
if [[ ! -x "${PY}" ]]; then
  "${BOOTSTRAP_PY}" -m venv "${VENV}"
fi
[[ -x "${PY}" ]] || die "virtual environment python not found at ${PY}"

"${PY}" -m pip install --upgrade pip

# --- 3. Dependencies (GUI required; no core-only/CLI fallback) ---------------

# The macOS artifact is the windowed desktop app. The ui extra must resolve;
# a failure here stops the build rather than silently freezing a CLI/core
# bundle.
"${PY}" -m pip install '.[ui]' \
  || die "installing the project with the ui extra failed. Resolve the" \
         "dependency installation before freezing; no CLI fallback bundle" \
         "is produced."
"${PY}" -m pip install 'pyinstaller>=6.0,<7'

# Pre-flight import gate. If the UI entry or PySide6 cannot be imported in
# this venv, abort before PyInstaller runs: a frozen bundle missing the
# window layer would be a broken artifact that appears to build cleanly.
"${PY}" -c "import uniconvert.ui.app" \
  || die "uniconvert.ui.app is not importable. Check the ui extra install" \
         "and the checkout; the macOS .app cannot be built without it."
"${PY}" -c "import PySide6" \
  || die "PySide6 is not importable. Install PySide6-Essentials before" \
         "freezing the macOS .app."

# Optional backends are opt-in. Each is lazy-imported by its reader; if it is
# absent at runtime the reader raises DependencyError instead of breaking
# import uniconvert.
if [[ -n "${UC_BACKENDS:-}" ]]; then
  IFS=',' read -ra BACKEND_LIST <<< "${UC_BACKENDS}"
  for backend in "${BACKEND_LIST[@]}"; do
    backend="${backend// /}"
    case "${backend}" in
      openaraw) "${PY}" -m pip install 'openaraw>=2.0' ;;
      rainbow)  "${PY}" -m pip install 'rainbow-api>=1.10; python_version >= "3.11"' ;;
      lzf)      "${PY}" -m pip install 'python-lzf' ;;
      *) die "unknown backend '${backend}'; expected openaraw, rainbow, or lzf" ;;
    esac
  done
fi

# --- 4. Freeze ---------------------------------------------------------------

PYI_ARGS=(
  -m PyInstaller
  --clean
  --noconfirm
  --distpath "${DIST_DIR}"
  --workpath "${BUILD_DIR}"
  --specpath "${SPEC_DIR}"
)

if [[ -n "${UC_CODESIGN_IDENTITY:-}" ]]; then
  PYI_ARGS+=(
    --codesign-identity "${UC_CODESIGN_IDENTITY}"
    --osx-entitlements-file "${ENTITLEMENTS}"
  )
else
  echo "note: no UC_CODESIGN_IDENTITY set; PyInstaller ad-hoc re-signs inner" >&2
  echo "      binaries. The resulting .app runs on this machine only and will" >&2
  echo "      be blocked by Gatekeeper when copied to another Mac." >&2
fi

PYI_ARGS+=("${SPEC_DIR}/UniConvert.spec")

echo "Building UniConvert (windowed .app, arm64) ..."
"${PY}" "${PYI_ARGS[@]}"

# --- 5. Record the resolved environment for reproducibility -------------------

mkdir -p "${DIST_DIR}"
{
  echo "UniConvert macOS build manifest"
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "host: $(uname -a)"
  echo "arch: $(uname -m)"
  echo "python: $("${PY}" --version 2>&1)"
  echo
  "${PY}" -m pip freeze
} > "${DIST_DIR}/version-manifest.txt"

APP="${DIST_DIR}/UniConvert.app"
if [[ -d "${APP}" ]]; then
  echo
  echo "Build finished: ${APP}"
  echo "Executable arch:"
  lipo -info "${APP}/Contents/MacOS/UniConvert" 2>/dev/null || true
else
  die "expected ${APP} but it was not produced"
fi

echo
echo "This artifact has not been launched or verified from the authoring"
echo "environment. Run it on a macOS arm64 host and confirm the window opens,"
echo "files can be picked, and a sample conversion completes before sharing it."
