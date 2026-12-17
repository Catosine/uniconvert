"""Path hygiene for committed public evidence and logs.

The sanitizer (``scripts/sanitize_public_evidence.py``) replaces build-machine
home/session/hostname/``/tmp`` absolute paths in in-scope evidence artifacts
with reproducible placeholders. These tests guard that:

1. every in-scope evidence JSON still parses;
2. no session id, ``/home/user`` path, sandbox hostname, or ``/tmp`` path
   remains in an in-scope file;
3. sanitization preserved all numeric values, booleans, key paths and list
   lengths relative to the HEAD baseline; test conclusions did not change;
4. the sanitizer is idempotent — running it again rewrites nothing.

Out of scope by design: ``src/``, ``docs/*.md``, the golden manifest,
``scripts/write_progress_report.py`` and historical log numeric values.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _load_sanitizer() -> Any:
    spec = importlib.util.spec_from_file_location(
        "sanitize_public_evidence", SCRIPTS_DIR / "sanitize_public_evidence.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


san = _load_sanitizer()


def _head_text(rel: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"HEAD:{rel}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def _compare_structure(left: Any, right: Any, path: str, failures: list[str]) -> None:
    """Recursively assert types, key sets, lengths and scalar values match."""
    if isinstance(left, dict) and isinstance(right, dict):
        left_keys, right_keys = set(left), set(right)
        if left_keys != right_keys:
            failures.append(f"{path}: key set differs {left_keys ^ right_keys}")
            return
        for key in left_keys:
            _compare_structure(left[key], right[key], f"{path}.{key}", failures)
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            failures.append(f"{path}: list length {len(left)} != {len(right)}")
            return
        for index, (item_l, item_r) in enumerate(zip(left, right)):
            _compare_structure(item_l, item_r, f"{path}[{index}]", failures)
    elif isinstance(left, bool) or isinstance(right, bool):
        if left != right:
            failures.append(f"{path}: boolean {left!r} != {right!r}")
    elif isinstance(left, (int, float)) and isinstance(right, (int, float)):
        if left != right:
            failures.append(f"{path}: number {left!r} != {right!r}")
    elif type(left) is not type(right):
        failures.append(f"{path}: type {type(left).__name__} != {type(right).__name__}")
    # Strings are allowed to differ: only path substrings were placeholderized.


def _in_scope_paths() -> list[Path]:
    return san.iter_in_scope_files()


# --------------------------------------------------------------------------- #
# Parseability and marker absence
# --------------------------------------------------------------------------- #


def test_in_scope_files_listed_within_three_directories() -> None:
    for path in _in_scope_paths():
        rel = path.relative_to(ROOT).as_posix()
        assert any(rel.startswith(d + "/") for d in san.IN_SCOPE_DIRS)
        assert not rel.startswith("src/")
        assert not rel.endswith(".md")
        assert rel != "tests/golden_manifest.json"
        assert rel != "scripts/write_progress_report.py"


def test_evidence_json_files_parse() -> None:
    for path in _in_scope_paths():
        if path.suffix != ".json":
            continue
        json.loads(path.read_text(encoding="utf-8"))


def test_no_home_session_hostname_or_tmp_path_leaks() -> None:
    for path in _in_scope_paths():
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT).as_posix()
        for marker in san.FORBIDDEN_MARKERS:
            assert marker not in text, f"{rel}: leaked marker {marker!r}"


# --------------------------------------------------------------------------- #
# Baseline fidelity
# --------------------------------------------------------------------------- #


def test_numeric_values_and_conclusions_match_head_baseline() -> None:
    failures: list[str] = []
    compared = 0
    for path in _in_scope_paths():
        if path.suffix != ".json":
            continue
        rel = path.relative_to(ROOT).as_posix()
        head_text = _head_text(rel)
        if head_text is None:
            # Untracked-at-HEAD evidence: nothing to diff against.
            continue
        head_obj = json.loads(head_text)
        current_obj = json.loads(path.read_text(encoding="utf-8"))
        _compare_structure(head_obj, current_obj, rel, failures)
        compared += 1
    assert compared > 0, "no tracked evidence JSON was compared against HEAD"
    assert failures == []


def test_sanitizer_is_idempotent() -> None:
    for path in _in_scope_paths():
        text = path.read_text(encoding="utf-8")
        sanitized, _ = san.sanitize_text(text)
        assert sanitized == text, f"{path.relative_to(ROOT)}: sanitizer not idempotent"


def test_sanitizer_preserves_numeric_literals_around_paths() -> None:
    # Unit guard: a sample mixed string with counts must keep its numbers.
    sample = (
        'scan_count=4 peak_count=112 root=/home/user/Doubao/chats/'
        '38461044007572994/agilent-raw/tests/fixtures/copper.D tmp=/tmp/audit_orange.csv'
    )
    sanitized, _ = san.sanitize_text(sample)
    assert "scan_count=4" in sanitized
    assert "peak_count=112" in sanitized
    assert "38461044007572994" not in sanitized
    assert "/home/user" not in sanitized
    assert "/tmp/" not in sanitized
