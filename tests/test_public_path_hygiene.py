"""Public path hygiene for external-sample configuration defaults.

The manifest must stay repo-relative and configurable through environment
variables; no checkout, session, home, or temporary directory is built into the
public source tree. Historical progress-report guards live with the internal
acceptance archive.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

MANIFEST_PATH = ROOT / "tests" / "golden_manifest.json"

#: Match path classes generically without embedding a concrete user session.
_LEAK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"/home/"),
    re.compile(r"\.sessions(?:/[\w.-]+)*"),
    re.compile(r"agent_mode"),
    re.compile(r"/tmp/"),
)


def _load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _assert_no_leak(value: str, where: str) -> None:
    for pattern in _LEAK_PATTERNS:
        assert not pattern.search(value), f"{where}: leaked path pattern {pattern.pattern}"


def test_manifest_default_sample_root_is_repo_relative() -> None:
    manifest = _load_manifest()
    default = manifest["sample_root_default"]
    assert default == "tests/fixtures"
    assert not Path(default).is_absolute()
    assert manifest["sample_root_default_resolution"] == "relative_to_repo_root"


def test_manifest_defaults_contain_no_home_session_or_tmp_path() -> None:
    manifest = _load_manifest()
    for key, value in manifest.items():
        if isinstance(value, str):
            _assert_no_leak(value, f"manifest top-level {key}")
    for sample in manifest["samples"]:
        _assert_no_leak(sample["directory"], f"manifest sample {sample['id']}")


def test_external_corpus_remains_env_configurable() -> None:
    manifest = _load_manifest()
    assert manifest["sample_root_env"] == "AGILENT_RAW_SAMPLE_ROOT"
    assert manifest["per_sample_env_prefix"] == "AGILENT_RAW_SAMPLE_"
    assert manifest["cache_dir_env"] == "AGILENT_RAW_SAMPLE_CACHE"
