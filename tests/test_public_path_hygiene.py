"""Public path hygiene for owned defaults: no session/home/tmp path leakage.

This suite guards the defaults in:

* ``tests/golden_manifest.json`` — the default sample root is repo-relative
  (``tests/fixtures``); the external corpus stays configurable through
  ``AGILENT_RAW_SAMPLE_ROOT`` or a per-sample override.
* ``scripts/write_progress_report.py`` — the agent-workspace proxy resolves
  only from the explicit ``AGENT_WORKSPACE_DIR`` environment variable; no
  absolute workspace, session, or home path is built into the script.

The tests audit source constants and defaults, not values captured at
runtime. They do not read repository secrets and do not require any mounted
external corpus.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

MANIFEST_PATH = ROOT / "tests" / "golden_manifest.json"
REPORT_SCRIPT = ROOT / "scripts" / "write_progress_report.py"

#: Patterns that must never appear in owned defaults or source constants.
#: The session/workspace reference is matched generically (``.sessions/…``) so
#: this test file does not itself embed a concrete session identifier.
_LEAK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"/home/"),
    re.compile(r"\.sessions(?:/[\w.-]+)*"),
    re.compile(r"agent_mode"),
    re.compile(r"/tmp/"),
)


def _load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _load_report_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "write_progress_report", REPORT_SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _assert_no_leak(value: str, where: str) -> None:
    for pattern in _LEAK_PATTERNS:
        assert not pattern.search(value), f"{where}: leaked path pattern {pattern.pattern}"


# --------------------------------------------------------------------------- #
# Manifest defaults
# --------------------------------------------------------------------------- #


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


# --------------------------------------------------------------------------- #
# Progress report script
# --------------------------------------------------------------------------- #


def test_report_script_source_has_no_hardcoded_workspace_root() -> None:
    source = REPORT_SCRIPT.read_text(encoding="utf-8")
    _assert_no_leak(source, "write_progress_report.py source")


def test_agent_dir_proxy_requires_explicit_env(monkeypatch: Any) -> None:
    module = _load_report_module()
    monkeypatch.delenv("AGENT_WORKSPACE_DIR", raising=False)
    assert module._default_agent_dir() is None

    report = module.snapshot_active_agents()
    assert report["workspace_proxy"]["agent_dir"] is None
    assert report["active_count"] is None


def test_agent_dir_proxy_uses_env_when_set(monkeypatch: Any, tmp_path: Path) -> None:
    module = _load_report_module()
    monkeypatch.setenv("AGENT_WORKSPACE_DIR", str(tmp_path))
    assert module._default_agent_dir() == tmp_path

    # A missing directory resolves to None rather than a built-in fallback.
    monkeypatch.setenv("AGENT_WORKSPACE_DIR", str(tmp_path / "does-not-exist"))
    assert module._default_agent_dir() is None


def test_report_cli_agent_dir_defaults_to_none() -> None:
    module = _load_report_module()
    args = module.parse_args([])
    assert args.agent_dir is None
