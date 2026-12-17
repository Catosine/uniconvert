#!/usr/bin/env python3
"""Pinned public-sample downloader — canonical entry point for CI.

This is the stable path the ``real-fixtures`` workflow and its static guard
pin to. The SHA-256-verified manifest implementation lives in
``fetch_rainbow_fixtures.py``; this wrapper keeps a single source of truth
while giving the workflow a fixed, reviewable entry point.

Usage (contract with the workflow / test agents)::

    python scripts/download_public_samples.py --fixtures amber orange copper gold

Only the Python standard library is used. See ``fetch_rainbow_fixtures.py``
for the pinned upstream commit, per-file SHA-256 manifest, and atomic staging
behavior.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fetch_rainbow_fixtures import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
