#!/usr/bin/env python3
"""Sanitize local absolute paths in committed public evidence and logs.

The public archive must not carry the build machine's home directory, agent
session id, sandbox hostname, or ``/tmp`` scratch paths. This script rewrites
those paths in the in-scope evidence artifacts to deterministic,
repo-relative placeholders. Numeric values, booleans, nulls, test conclusions
and JSON structure are preserved; only path substrings inside JSON string
values or plain-text logs may change.

Fidelity rules (red-team contract)::

* The 17-digit session id is replaced only at a path token boundary. It must
  not be split inside a bare integer, a hex literal or a scientific-notation
  mantissa, and a JSON number field is never touched because the JSON pass
  only rewrites string values.
* Home prefix matching respects the username boundary: ``/home/user2/...``
  must not be spliced into ``<home>2/...``.
* macOS ``/Users/<name>``, Windows ``<drive>:\\Users\\<name>`` /
  ``<drive>:/Users/<name>`` and UNC ``\\\\<host>\\<share>`` forms are covered.
* ``/tmp/`` scratch matching excludes URL authority/host context, so a URL
  path segment named ``tmp`` (e.g. ``http://example.com/tmp/foo``) is left
  alone.
* Hostnames match case-insensitively (RFC 952 hostnames are case-insensitive).
* A corrupt in-scope JSON raises :class:`EvidenceSanitizeError` with a clean
  message instead of being rewritten into invalid JSON.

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

SESSION_ID = "38461044007572994"


class EvidenceSanitizeError(Exception):
    """Raised when an in-scope artifact cannot be sanitized cleanly.

    Used for corrupt JSON so the CLI reports a clean diagnostic instead of
    dumping a raw traceback or writing an invalid JSON file.
    """


#: Longest/most specific POSIX prefix rules, applied in order. Placeholders
#: are plain ASCII with no quotes or backslashes, so JSON strings stay valid.
_PREFIX_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            rf"/home/user/Doubao/chats/{re.escape(SESSION_ID)}/artifacts/samples"
        ),
        "<external-samples-root>",
    ),
    (
        re.compile(
            rf"/home/user/Doubao/chats/{re.escape(SESSION_ID)}"
            r"/artifacts/reverse_engineering.md"
        ),
        "<workspace-artifact>",
    ),
    (
        re.compile(
            rf"/home/user/Doubao/chats/{re.escape(SESSION_ID)}/agilent-raw"
        ),
        "<repo-root>",
    ),
    (
        re.compile(rf"/home/user/Doubao/chats/{re.escape(SESSION_ID)}"),
        "<workspace-root>",
    ),
    (
        re.compile(r"/home/user/\.local/lib/python3\.12/site-packages"),
        "<site-packages>",
    ),
    # Username boundary: the next character must not continue the identifier
    # (so ``/home/user2`` is not turned into ``<home>2``).
    (re.compile(r"/home/user(?![A-Za-z0-9-])"), "<home>"),
]

#: Session id as a path token only. Lookbehind/lookahead block digits, hex
#: letters, underscore, dot and numeric-context punctuation so a mantissa,
#: bare integer or hex literal survives untouched.
_SESSION_ID_RE = re.compile(
    rf"(?<![0-9A-Za-z_.:=#@]){re.escape(SESSION_ID)}(?![0-9A-Za-z_.:])"
)

#: Character class for a single non-separator path segment.
_SEGMENT = r"[^\s/\"'\\,):]"

#: Regex replacements applied after the prefix rules, on decoded string
#: values (or on whole plain-text logs when the artifact is not JSON).
_REGEX_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"vefaas-[A-Za-z0-9-]+sandbox", re.IGNORECASE),
        "<sandbox-host>",
    ),
    # `/tmp/` rules: the lookbehind prevents a URL host/authority segment
    # from being mistaken for a scratch directory (e.g.
    # ``http://example.com/tmp/foo``).
    (
        re.compile(rf"(?<![A-Za-z0-9.-])/tmp/agilent-rainbow-verify/tests/inputs"),
        "<rainbow-corpus-root>",
    ),
    (
        re.compile(rf"(?<![A-Za-z0-9.-])/tmp/agilent_real_audit_hit5xert"),
        "<audit-workdir>",
    ),
    (
        re.compile(rf"(?<![A-Za-z0-9.-])/tmp/pytest-of-user"),
        "<pytest-tmp>",
    ),
    (
        re.compile(rf"(?<![A-Za-z0-9.-])/tmp/({_SEGMENT}+)"),
        r"<scratch>/\1",
    ),
    # Windows user profile, backslash and forward-slash (file URI) forms.
    # These run before the macOS `/Users/` rule so a drive-letter profile is
    # not claimed by the macOS matcher.
    (
        re.compile(rf"[A-Za-z]:\\Users\\{_SEGMENT}+"),
        "<win-home>",
    ),
    (
        re.compile(rf"[A-Za-z]:/Users/{_SEGMENT}+"),
        "<win-home>",
    ),
    # macOS private home: `/Users/<name>/...`.
    (
        re.compile(rf"/Users/{_SEGMENT}+"),
        "<macos-home>",
    ),
    # UNC share: `\\<host>\<share>\...`; host and share are scrubbed.
    (
        re.compile(rf"\\\\{_SEGMENT}+(?:\\{_SEGMENT}+)?"),
        "<unc-share>",
    ),
]

#: JSON string literal: a quoted string with escaped characters skipped.
_STRING_LITERAL_RE = re.compile(r'"(?:\\.|[^"\\])*"')


def _sanitize_raw_str(text: str) -> tuple[str, int]:
    """Apply the path rules to a decoded plain string.

    Returns ``(sanitized_text, replacement_count)``. The count counts rule
    applications, not distinct matches; idempotence is verified by the
    hygiene test.
    """
    count = 0
    for pattern, placeholder in _PREFIX_RULES:
        text, n = pattern.subn(placeholder, text)
        count += n
    text, n = _SESSION_ID_RE.subn("<session-id>", text)
    count += n
    for pattern, placeholder in _REGEX_RULES:
        text, n = pattern.subn(placeholder, text)
        count += n
    return text, count


def _sanitize_json_text(text: str) -> tuple[str, int]:
    """Rewrite only JSON string values; numbers, booleans and nulls stay raw.

    Each string literal is decoded, sanitized as plain text, and re-encoded
    only when it actually changed. Non-string JSON tokens are never matched,
    so numeric scalars (including a field equal to the session id) are
    preserved byte-for-byte.
    """
    total = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal total
        literal = match.group(0)
        try:
            decoded = json.loads(literal)
        except json.JSONDecodeError:
            return literal
        if not isinstance(decoded, str):
            return literal
        sanitized, n = _sanitize_raw_str(decoded)
        if n == 0 or sanitized == decoded:
            return literal
        total += n
        return json.dumps(sanitized, ensure_ascii=False)

    return _STRING_LITERAL_RE.sub(_replace, text), total


def sanitize_text(text: str) -> tuple[str, int]:
    """Return ``(sanitized_text, replacement_count)``.

    Parseable JSON goes through the string-value-aware pass so escaped
    (``\\u002f``, ``\\/``) and double-encoded paths are matched after
    decoding; anything else (plain logs, fragments) goes through the raw
    text pass.
    """
    try:
        json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return _sanitize_raw_str(text)
    return _sanitize_json_text(text)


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
    """Sanitize one file. Returns ``(changed, replacement_count)``.

    JSON is validated before and after. A corrupt input JSON, or a result that
    would not parse, raises :class:`EvidenceSanitizeError`; the file is left
    untouched in that case.
    """
    original = path.read_text(encoding="utf-8")
    if validate_json:
        try:
            json.loads(original)
        except json.JSONDecodeError as exc:
            raise EvidenceSanitizeError(
                f"{path.name}: invalid JSON before sanitization: {exc.msg} "
                f"(line {exc.lineno}, column {exc.colno})"
            ) from exc

    sanitized, count = sanitize_text(original)

    if validate_json and sanitized != original:
        try:
            json.loads(sanitized)
        except json.JSONDecodeError as exc:
            raise EvidenceSanitizeError(
                f"{path.name}: sanitization produced invalid JSON: {exc.msg} "
                f"(line {exc.lineno}, column {exc.colno})"
            ) from exc

    if sanitized == original:
        return False, 0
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
        try:
            did_change, count = sanitize_file(
                path, validate_json=_is_json(path)
            )
        except EvidenceSanitizeError as exc:
            print(f"error: {rel}: {exc}")
            return 2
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
