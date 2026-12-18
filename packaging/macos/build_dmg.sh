#!/usr/bin/env bash
#
# Optional: wrap the already-built UniConvert .app in a UDZO-compressed
# .dmg on macOS.
#
# Runs on macOS only; hdiutil is a macOS built-in. PyInstaller/hdiutil are
# not cross-compilers, so this script refuses to run elsewhere.
#
# Prerequisite: build_app.sh must have produced dist/macos/UniConvert.app
# first. For public distribution the .app must be signed (and ideally
# notarized) before being placed in the image; the .dmg itself can then be
# signed and notarized as well. An unsigned image stays Gatekeeper-blocked
# on other Macs.
#
# Usage:
#
#   ./packaging/macos/build_dmg.sh
#
# Output: dist/macos/UniConvert.dmg
#
# This script uses the built-in hdiutil flow only. A polished Finder layout
# (background image, icon coordinates) would need create-dmg or dmgbuild,
# which are out of scope for v1.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DIST_DIR="${ROOT}/dist/macos"
APP_NAME="UniConvert"
APP="${DIST_DIR}/${APP_NAME}.app"
STAGING="${DIST_DIR}/dmg-staging"
DMG="${DIST_DIR}/${APP_NAME}.dmg"

die() { echo "error: $*" >&2; exit 1; }

if [[ "$(uname -s)" != "Darwin" ]]; then
  die ".dmg packaging is macOS-only (hdiutil). Detected: $(uname -s)."
fi
[[ -d "${APP}" ]] || die "${APP} not found; run build_app.sh first."

rm -rf "${STAGING}" "${DMG}"
mkdir -p "${STAGING}"

# Copy the signed/built app and an Applications symlink for drag-install.
# Use ditto (not cp -R): it preserves framework version symlinks, extended
# attributes, resource forks and file flags that a PyInstaller bundle relies on.
ditto "${APP}" "${STAGING}/${APP_NAME}.app"
ln -s /Applications "${STAGING}/Applications"

hdiutil create \
  -volname "${APP_NAME}" \
  -srcfolder "${STAGING}" \
  -ov \
  -format UDZO \
  "${DMG}"

rm -rf "${STAGING}"

echo "Built: ${DMG}"
echo "Note: an unsigned or ad-hoc image cannot pass Gatekeeper on another"
echo "Mac. Signing/notarization steps are documented in packaging/macos/README.md."
