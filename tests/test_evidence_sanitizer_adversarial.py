"""Adversarial red-team for the public-evidence sanitizer.

Independent review of ``scripts/sanitize_public_evidence.py`` and the
path-hygiene boundary. This module probes the sanitizer along attack axes the
existing hygiene suite (``test_evidence_path_hygiene.py``) does not cover:

* **JSON numeric fidelity** — integers, negative integers, floats, scientific
  notation, booleans and nulls must survive placeholderization untouched; only
  path substrings in strings may change.
* **home / session paths** — POSIX build-machine home, workspace and agent
  session ids; prefix matching must respect path boundaries.
* **file URIs** — ``file:///...`` forms on POSIX, macOS and Windows.
* **Windows / macOS native paths** — drive letters, UNC shares, ``/Users/``.
* **Escaped Unicode** — ``\\u002f`` slash escapes, ``\\/`` solidus escapes and
  double-encoded JSON strings.
* **Numeric false positives** — digit runs inside scientific-notation
  mantissas, bare integer scalars and hex literals must not be rewritten.
* **Scope** — only tracked working-tree evidence is audited; the sanitizer must
  not rescans Git history, and untracked scratch files stay excluded.

Boundary notes:

* This file owns only red-team regressions. It does **not** modify ``src/``,
  the sanitizer script or owner tests. Gaps surface as plain failing asserts
  (no ``xfail``, no ``skip``). See ``docs/EVIDENCE_SANITIZER_ADVERSARIAL.md``
  for the current pass/fail status.
* Crafted samples embed the concrete session-id digit run so the literal
  rules can be exercised; ``tests/`` is explicitly out of sanitizer scope.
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

SESSION_ID = "38461044007572994"
HOME_PREFIX = "/home/user"
WORKSPACE = f"{HOME_PREFIX}/Doubao/chats/{SESSION_ID}"


def _run(text: str) -> str:
    sanitized, _ = san.sanitize_text(text)
    return sanitized


def _compare_scalars(left: Any, right: Any, path: str, failures: list[str]) -> None:
    """Recursively assert structure and non-string scalar equality.

    Strings are allowed to differ: only path substrings may be placeholderized.
    """
    if isinstance(left, dict) and isinstance(right, dict):
        if set(left) != set(right):
            failures.append(f"{path}: key set differs {set(left) ^ set(right)}")
            return
        for key in left:
            _compare_scalars(left[key], right[key], f"{path}.{key}", failures)
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            failures.append(f"{path}: list length {len(left)} != {len(right)}")
            return
        for index, (item_l, item_r) in enumerate(zip(left, right)):
            _compare_scalars(item_l, item_r, f"{path}[{index}]", failures)
    elif isinstance(left, str) or isinstance(right, str):
        return
    elif type(left) is not type(right) or left != right:
        failures.append(f"{path}: scalar {left!r} != {right!r}")


def _forbidden(text: str) -> list[str]:
    return [marker for marker in san.FORBIDDEN_MARKERS if marker in text]


# --------------------------------------------------------------------------- #
# A. JSON numeric fidelity
# --------------------------------------------------------------------------- #


def test_json_scalar_values_round_trip_unchanged() -> None:
    payload = {
        "schema": "fidelity-probe",
        "count": 112,
        "negative": -7,
        "ratio": 0.987654321,
        "sci": 3.14159265358979e-10,
        "flag": True,
        "empty": None,
        "nested": {"a": [1, 2, 3], "b": False},
        "source": f"{WORKSPACE}/agilent-raw/tests/fixtures/copper.D",
        "note": "scan_count=4 peak_count=112",
    }
    original = json.dumps(payload, ensure_ascii=False, indent=2)
    sanitized = _run(original)

    left = json.loads(original)
    right = json.loads(sanitized)
    failures: list[str] = []
    _compare_scalars(left, right, "$", failures)
    assert failures == []
    assert right["source"].startswith("<repo-root>")
    # String scalars carrying plain numbers keep their digits.
    assert right["note"] == "scan_count=4 peak_count=112"


def test_sanitize_file_on_disk_preserves_json_scalars(tmp_path: Path) -> None:
    target = tmp_path / "evidence.json"
    payload = {
        "scan_count": 4,
        "peak_count": 112,
        "ratio": 0.5,
        "sci": 1.23456789e-8,
        "ok": True,
        "source": f"{WORKSPACE}/agilent-raw/x.D",
    }
    target.write_text(json.dumps(payload), encoding="utf-8")

    changed, _ = san.sanitize_file(target, validate_json=True)
    assert changed is True

    reloaded = json.loads(target.read_text(encoding="utf-8"))
    assert reloaded["scan_count"] == 4
    assert reloaded["peak_count"] == 112
    assert reloaded["ratio"] == 0.5
    assert reloaded["sci"] == 1.23456789e-8
    assert reloaded["ok"] is True
    assert _forbidden(reloaded["source"]) == []


def test_plain_numbers_and_booleans_adjacent_to_paths_preserved() -> None:
    sample = (
        f"root={WORKSPACE}/agilent-raw/x.D n=42 ratio=0.987 ok=true "
        f"tmp=/tmp/audit_orange.csv"
    )
    sanitized = _run(sample)
    assert "n=42" in sanitized
    assert "ratio=0.987" in sanitized
    assert "ok=true" in sanitized
    assert _forbidden(sanitized) == []


# --------------------------------------------------------------------------- #
# B. home / session POSIX paths
# --------------------------------------------------------------------------- #


def test_posix_home_workspace_session_paths_placeholderized() -> None:
    sample = (
        f"root={WORKSPACE}/agilent-raw/tests/fixtures/copper.D "
        f"work={HOME_PREFIX}/.doubao/agent_mode/workspace/.sessions/"
        f"{SESSION_ID}/agents/s_000z"
    )
    sanitized = _run(sample)
    assert "<repo-root>/tests/fixtures/copper.D" in sanitized
    assert "<session-id>" in sanitized
    assert _forbidden(sanitized) == []


def test_site_packages_path_mapped_to_placeholder() -> None:
    sample = f"{HOME_PREFIX}/.local/lib/python3.12/site-packages/numpy/fft.py"
    sanitized = _run(sample)
    assert sanitized == "<site-packages>/numpy/fft.py"


def test_home_prefix_boundary_does_not_swallow_sibling_username() -> None:
    """``/home/user2/...`` must not splice the placeholder mid-identifier.

    The build-machine home is ``/home/user``; a sibling ``/home/user2`` path is
    a different username. Prefix matching must stop at a path boundary, not
    rewrite ``user2`` into ``<home>2``.
    """
    sample = "/home/user2/Documents/notes.txt"
    sanitized = _run(sample)
    assert "<home>2" not in sanitized


def test_session_id_removed_from_sessions_path() -> None:
    sample = (
        f"{HOME_PREFIX}/.doubao/agent_mode/workspace/.sessions/"
        f"{SESSION_ID}/agents/s_000z"
    )
    sanitized = _run(sample)
    assert SESSION_ID not in sanitized
    assert "/home/user" not in sanitized


# --------------------------------------------------------------------------- #
# C. file URIs
# --------------------------------------------------------------------------- #


def test_file_uri_posix_home_scrubbed() -> None:
    sample = f"file://{WORKSPACE}/agilent-raw/x.D"
    sanitized = _run(sample)
    assert sanitized.startswith("file://")
    assert _forbidden(sanitized) == []


def test_file_uri_macos_home_scrubbed() -> None:
    sample = "file:///Users/analyst/Projects/x.D"
    sanitized = _run(sample)
    assert "/Users/analyst" not in sanitized


def test_file_uri_windows_drive_scrubbed() -> None:
    sample = "file:///C:/Users/analyst/x.D"
    sanitized = _run(sample)
    assert "Users/analyst" not in sanitized


# --------------------------------------------------------------------------- #
# D. Windows / macOS native paths
# --------------------------------------------------------------------------- #


def test_macos_home_path_scrubbed() -> None:
    sample = "/Users/analyst/Projects/x.D"
    sanitized = _run(sample)
    assert "/Users/analyst" not in sanitized


def test_windows_drive_and_unc_paths_scrubbed() -> None:
    sample = (
        r"C:\Users\analyst\Documents\x.D"
        " and \\\\corp-share\\group\\x.D"
    )
    sanitized = _run(sample)
    assert r"Users\analyst" not in sanitized
    assert "corp-share" not in sanitized


# --------------------------------------------------------------------------- #
# E. Escaped Unicode / double-encoded JSON
# --------------------------------------------------------------------------- #


def test_double_encoded_json_inner_path_scrubbed() -> None:
    inner = json.dumps({"path": f"{WORKSPACE}/x.D"})
    outer = json.dumps({"inner": inner})
    sanitized = _run(outer)

    decoded_outer = json.loads(sanitized)
    decoded_inner = json.loads(decoded_outer["inner"])
    assert _forbidden(decoded_inner["path"]) == []


def test_unicode_escape_slash_home_path_scrubbed() -> None:
    """A JSON string that escapes slashes as ``\\u002f`` must not leak after decode."""
    raw = json.dumps({"path": f"{HOME_PREFIX}/.doubao/workspace/.sessions/{SESSION_ID}/x"})
    escaped = raw.replace("/", "\\u002f")

    sanitized = _run(escaped)
    decoded = json.loads(sanitized)["path"]
    assert "/home/user" not in decoded
    assert SESSION_ID not in decoded


def test_solidus_escaped_path_scrubbed() -> None:
    """``\\/``-escaped forward slashes must still be recognized as path separators."""
    sample = '{"path": "/home\\/user\\/Doubao\\/x.D"}'
    sanitized = _run(sample)
    decoded = json.loads(sanitized)["path"]
    assert "/home/user" not in decoded
    assert "user/Doubao" not in decoded


# --------------------------------------------------------------------------- #
# F. Numeric / identifier false-positive replacement risk
# --------------------------------------------------------------------------- #


def test_scientific_mantissa_with_session_digits_preserved() -> None:
    """A mantissa carrying the 17-digit run must not be split by replacement."""
    sample = "peak=9.38461044007572994e2"
    sanitized = _run(sample)
    assert "9.38461044007572994e2" in sanitized


def test_bare_integer_scalar_with_session_digits_preserved() -> None:
    sample = f"count={SESSION_ID}"
    sanitized = _run(sample)
    assert f"count={SESSION_ID}" in sanitized


def test_hex_literal_with_session_digits_preserved() -> None:
    sample = f"ref=0x{SESSION_ID}"
    sanitized = _run(sample)
    assert f"0x{SESSION_ID}" in sanitized


def test_numeric_json_field_equal_to_session_id_keeps_valid_json() -> None:
    original = json.dumps({"sample_id": int(SESSION_ID), "name": "x"})
    sanitized = _run(original)
    reloaded = json.loads(sanitized)  # must not raise JSONDecodeError
    assert reloaded["sample_id"] == int(SESSION_ID)


# --------------------------------------------------------------------------- #
# G. Scope: tracked working-tree evidence only, no history scan
# --------------------------------------------------------------------------- #


def _tracked_files() -> set[str]:
    proc = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return {line for line in proc.stdout.splitlines() if line}


def _untracked_files() -> set[str]:
    proc = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return {line for line in proc.stdout.splitlines() if line}


def test_in_scope_files_are_all_git_tracked() -> None:
    tracked = _tracked_files()
    for path in san.iter_in_scope_files():
        assert path.relative_to(ROOT).as_posix() in tracked


def test_untracked_in_scope_file_excluded_from_audit() -> None:
    untracked = _untracked_files()
    in_scope_untracked = {
        rel
        for rel in untracked
        if any(rel.startswith(d + "/") for d in san.IN_SCOPE_DIRS)
    }
    listed = {str(p.relative_to(ROOT)) for p in san.iter_in_scope_files()}
    assert in_scope_untracked.isdisjoint(listed)


def test_sanitizer_iteration_does_not_scan_git_history() -> None:
    source = (SCRIPTS_DIR / "sanitize_public_evidence.py").read_text(encoding="utf-8")
    for history_command in ("git log", "rev-list", "--all", "git show"):
        assert history_command not in source, f"history scan command found: {history_command}"


def test_tracked_in_scope_evidence_clean_and_parseable() -> None:
    for path in san.iter_in_scope_files():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            json.loads(text)
        leaks = _forbidden(text)
        assert leaks == [], f"{rel}: leaked markers {leaks}"


# --------------------------------------------------------------------------- #
# H. Other regex probes
# --------------------------------------------------------------------------- #


def test_tmp_scratch_path_placeholderized() -> None:
    sample = "/tmp/audit_venv/bin/python"
    sanitized = _run(sample)
    assert sanitized == "<scratch>/audit_venv/bin/python"


def test_tmp_regex_does_not_rewrite_url_path_segment() -> None:
    """A URL path segment named ``tmp`` must not be taken for a scratch dir."""
    sample = "see http://example.com/tmp/foo report"
    sanitized = _run(sample)
    assert "example.com/tmp/foo" in sanitized


def test_lowercase_sandbox_hostname_placeholderized() -> None:
    sample = "host=vefaas-ab12cd34-sandbox"
    sanitized = _run(sample)
    assert "<sandbox-host>" in sanitized
    assert "vefaas-" not in sanitized


def test_sandbox_hostname_case_insensitive_match() -> None:
    """Hostnames are case-insensitive; an uppercase capture must be scrubbed too."""
    sample = "host=VEFAAS-AB12CD34-SANDBOX"
    sanitized = _run(sample)
    assert "VEFAAS-" not in sanitized
