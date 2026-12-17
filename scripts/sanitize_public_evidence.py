#!/usr/bin/env python3
"""Sanitize local absolute paths in committed public evidence and logs.

The public archive must not carry the build machine's home directory, agent
session id, sandbox hostname, or ``/tmp`` scratch paths. This script rewrites
those paths in the in-scope evidence artifacts to deterministic,
repo-relative placeholders. Numeric values, booleans, test conclusions and
JSON structure are preserved; only path substrings change.

In scope (tracked branch tip only):

* ``artifacts/verification/*.json``
* ``logs/**``
* ``docs/evidence/**``

Out of scope: ``src/``, ``docs/*.md``, ``tests/``,
``tests/golden_manifest.json``, ``scripts/write_progress_report.py``,
historical log numeric values, Git history and remotes.

Usage::

    python scripts/sanitize_public_evidence.py          # rewrite in place
    python scripts/sanitize_public_evidence.py --check  # report leaks, do not write

The replacement is idempotent: running it a second time changes nothing.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

IN_SCOPE_DIRS = ("artifacts/verification", "logs", "docs/evidence")
JSON_SUFFIX = ".json"

#: Forbidden markers a sanitized in-scope file must no longer contain.
FORBIDDEN_MARKERS = (
    "38461044007572994",  # agent session id
    "/home/user",  # build-machine home checkout / site-packages
    "vefaas-",  # sandbox hostname prefix
    "/tmp/",  # scratch working directory
)

#: Literal prefix replacements, longest/most specific first. Placeholders are
#: plain ASCII with no quotes or backslashes, so JSON strings stay valid.
LITERAL_RULES: list[tuple[str, str]] = [
    (
        "/home/user/Doubao/chats/38461044007572994/artifacts/samples",
        "<external-samples-root>",
    ),
    (
        "/home/user/Doubao/chats/38461044007572994/artifacts/reverse_engineering.md",
        "<workspace-artifact>",
    ),
    (
        "/home/user/Doubao/chats/38461044007572994/agilent-raw",
        "<repo-root>",
    ),
    (
        "/home/user/Doubao/chats/38461044007572994",
        "<workspace-root>",
    ),
    (
        "/home/user/.local/lib/python3.12/site-packages",
        "<site-packages>",
    ),
    ("/home/user", "<home>"),
    ("38461044007572994", "<session-id>"),
]

#: Regex replacements applied after the literal prefix rules.
REGEX_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"vefaas-[a-z0-9-]+sandbox"), "<sandbox-host>"),
    (
        re.compile(r"/tmp/agilent-rainbow-verify/tests/inputs"),
        "<rainbow-corpus-root>",
    ),
    (
        re.compile(r"/tmp/agilent_real_audit_hit5xert"),
        "<audit-workdir>",
    ),
    (re.compile(r"/tmp/pytest-of-user"), "<pytest-tmp>"),
    # Any other scratch path keeps its first-level name and remainder under a
    # generic placeholder, e.g. /tmp/audit_venv/bin/python ->
    # <scratch>/audit_venv/bin/python.
    (re.compile(r"/tmp/([^\s\"'`,:)]+)"), r"<scratch>/\1"),
]


def sanitize_text(text: str) -> tuple[str, int]:
    """Return ``(sanitized_text, replacement_count)``.

    The count counts rule applications, not distinct matches; idempotence is
    verified by the hygiene test.
    """
    count = 0
    for source, placeholder in LITERAL_RULES:
        if source in text:
            count += text.count(source)
            text = text.replace(source, placeholder)
    for pattern, placeholder in REGEX_RULES:
        text, n = pattern.subn(placeholder, text)
        count += n
    return text, count


def _git_ls_files() -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return []
    return [line for line in proc.stdout.splitlines() if line]


def iter_in_scope_files() -> list[Path]:
    """Tracked files under the in-scope directories.

    Falls back to a directory walk when git is unavailable; untracked scratch
    artifacts are never picked up from ``artifacts/verification``.
    """
    tracked = _git_ls_files()
    if tracked:
        rels = [
            rel
            for rel in tracked
            if any(rel.startswith(d + "/") for d in IN_SCOPE_DIRS)
        ]
    else:
        rels = []
        for directory in IN_SCOPE_DIRS:
            base = ROOT / directory
            if not base.is_dir():
                continue
            for path in base.rglob("*"):
                if path.is_file():
                    rels.append(str(path.relative_to(ROOT)))
    return [ROOT / rel for rel in sorted(rels)]


def _is_json(path: Path) -> bool:
    return path.suffix == JSON_SUFFIX


def sanitize_file(path: Path, *, validate_json: bool) -> tuple[bool, int]:
    original = path.read_text(encoding="utf-8")
    sanitized, count = sanitize_text(original)
    if sanitized == original:
        return False, 0
    if validate_json:
        # Parse before and after: structure and values must survive untouched.
        json.loads(original)
        json.loads(sanitized)
    path.write_text(sanitized, encoding="utf-8")
    return True, count


def find_forbidden(text: str) -> list[str]:
    return [marker for marker in FORBIDDEN_MARKERS if marker in text]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Do not write; report any in-scope file still carrying forbidden markers.",
    )
    args = parser.parse_args(argv)

    changed: list[str] = []
    leaks: dict[str, list[str]] = {}
    total_replacements = 0

    for path in iter_in_scope_files():
        rel = str(path.relative_to(ROOT))
        text = path.read_text(encoding="utf-8")
        forbidden = find_forbidden(text)
        if forbidden:
            leaks[rel] = forbidden
        if args.check:
            continue
        did_change, count = sanitize_file(path, validate_json=_is_json(path))
        if did_change:
            changed.append(rel)
            total_replacements += count
        after = path.read_text(encoding="utf-8")
        remaining = find_forbidden(after)
        if remaining:
            leaks[rel] = remaining
        else:
            leaks.pop(rel, None)

    if args.check:
        if leaks:
            print("Forbidden markers still present:")
            for rel, markers in sorted(leaks.items()):
                print(f"  {rel}: {', '.join(markers)}")
            return 1
        print("No forbidden markers in in-scope evidence/logs.")
        return 0

    print(f"Sanitized {len(changed)} file(s); {total_replacements} replacement(s).")
    for rel in changed:
        print(f"  {rel}")
    if leaks:
        print(f"Note: {len(leaks)} file(s) still carry markers after rewrite:")
        for rel, markers in sorted(leaks.items()):
            print(f"  {rel}: {', '.join(markers)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
