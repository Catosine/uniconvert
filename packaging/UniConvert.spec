# -*- coding: utf-8 -*-
"""PyInstaller spec for the UniConvert macOS desktop app.

Scope (this workstream): ``packaging/UniConvert.spec`` and
``packaging/macos/**`` only. Windows/Linux packaging is owned by other
workstreams; ``pyproject.toml`` is not modified here.

Build facts, kept conservative on purpose:

* PyInstaller is **not a cross-compiler**. This spec must be executed on a
  real macOS host; no ``.app`` or ``.dmg`` can be produced or validated on
  Linux, and this repository does not claim otherwise.
* v1 ships an **arm64-native** onedir ``.app`` only. Universal2 is out of
  scope for v1. See ``packaging/macos/README.md`` and
  ``docs/PLATFORMS.md`` for the wheel/arch gaps behind that decision.
* The bundle carries the core reader/writer path, NumPy, ``filelock`` and
  PySide6 Essentials. Optional backends (``openaraw`` / ``rainbow`` /
  ``lzf``) are collected only when installed in the build environment; a
  missing backend must remain a clean ``DependencyError`` at runtime.
* Reference software, vendor SDKs/binaries, sample fixtures, converted
  outputs and logs are never added to the bundle.
"""
from __future__ import annotations

import importlib.util
import os
import sys

# --- Paths -------------------------------------------------------------------
SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))
REPO_ROOT = os.path.dirname(SPEC_DIR)
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

APP_NAME = "UniConvert"
# Reverse-DNS bundle identifier. Placeholder: replace with the registered
# bundle ID before Developer ID signing / notarization.
BUNDLE_IDENTIFIER = "com.uniconvert.app"

# --- Hidden imports ----------------------------------------------------------
# ``registry`` and ``convert`` load readers/writers lazily through
# ``importlib``, so PyInstaller's static analysis misses them. List the
# modules explicitly.
READER_WRITER_MODULES = [
    "uniconvert.readers.chemstation_ms",
    "uniconvert.readers.masshunter_openaraw",
    "uniconvert.readers.masshunter_rainbow",
    "uniconvert.readers.auxiliary",
    "uniconvert.writers.mzml",
    "uniconvert.writers.text",
    "uniconvert.writers.abf",
]

# UI package modules. The build script verifies ``uniconvert.ui.app``
# imports before freezing; keep this list in step with src/uniconvert/ui/.
UI_MODULES = [
    "uniconvert.ui.app",
    "uniconvert.ui.theme",
    "uniconvert.ui.main_window",
    "uniconvert.ui.widgets",
    "uniconvert.ui.tasks",
    "uniconvert.ui.worker",
    "uniconvert.ui.feedback",
    "uniconvert.ui.feedback_dialog",
]

# Core runtime dependency of the locked output path.
CORE_MODULES = ["filelock"]


def _available(module_names):
    """Return the subset of *module_names* importable in this build env."""
    return [name for name in module_names if importlib.util.find_spec(name) is not None]


# The macOS build is GUI-only: the build script gates on the ui extra and
# PySide6 before freezing, so the reader/writer and UI modules are listed
# unconditionally here.
hiddenimports = list(READER_WRITER_MODULES)
hiddenimports += list(UI_MODULES)
hiddenimports += list(CORE_MODULES)

# Optional backends: collect only what the build environment actually
# installed. See docs/PLATFORMS.md for their per-arch availability limits.
hiddenimports += _available(["openaraw", "rainbow", "lzf"])

# --- Exclusions --------------------------------------------------------------
# Validation/notebook toolchain and test dependencies are not runtime
# requirements of the desktop app. Qt WebEngine is explicitly excluded: the
# UI is Qt Widgets only and no web runtime is bundled.
excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineView",
    "PySide6.QtWebChannel",
    "pymzml",
    "pyteomics",
    "pyabf",
    "psims",
    # Note: lxml is kept collectible because the optional rainbow backend
    # depends on it; it is not pulled in by the core path.
    "matplotlib",
    "jupyter",
    "notebook",
    "nbconvert",
    "pytest",
]

# --- Data files --------------------------------------------------------------
# License and third-party notices travel inside the bundle. No fixtures,
# samples, logs, notebooks, tests or reference binaries are added here.
datas = []
for notice in ("LICENSE", "NOTICE.md"):
    notice_path = os.path.join(REPO_ROOT, notice)
    if os.path.exists(notice_path):
        datas.append((notice_path, "uniconvert_notices"))

# --- Analysis ----------------------------------------------------------------
a = Analysis(
    [os.path.join(SPEC_DIR, "macos", "launcher_gui.py")],
    pathex=[SRC_DIR],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed .app: no console terminal is attached.
    target_arch="arm64",  # v1 arm64 native only; universal2 is out of scope.
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

app = BUNDLE(
    coll,
    name=APP_NAME + ".app",
    # Drop a .icns under packaging/macos/ and reference it here once an icon
    # asset exists. No icon is shipped in v1.
    icon=None,
    bundle_identifier=BUNDLE_IDENTIFIER,
    info_plist=os.path.join(SPEC_DIR, "macos", "Info.plist"),
)
