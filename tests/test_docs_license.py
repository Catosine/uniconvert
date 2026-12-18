"""Independent documentation / license / provenance audit checks.

Ownership: this file belongs to the documentation-and-license auditor. It
does not import any optional vendor backend and does not modify other
workers' files. Every check reads repository text, packaging metadata,
notebook JSON or git state only; failures here surface documentation,
provenance or packaging inconsistencies instead of decoder behaviour.

Masking policy
--------------
Known gaps are **not** hidden behind ``xfail``. An open gap either fails its
plain assertion here, or is recorded in ``docs/BLOCKERS.md`` (B21–B27) with
the failing test referenced in the blocker row. Once the owner fixes the
gap, the corresponding assertion stays as a plain regression test — no
marker removal ceremony is required.

Coverage mirrors ``docs/DOCUMENTATION_AUDIT.md``:

* MIT code license vs third-party notices (OpenARaw / rainbow / validators).
* Fixture provenance and the code-license vs data-license boundary.
* No self-asserted headline speed-up multiple; platform claims are qualified.
* ABF boundary (chromatogram carrier, not an m/z spectrum container).
* CLI surface, console entry point and notebook API match the source.
* Packaging inputs resolve; research tree and fixture blobs are excluded.
* Documentation statements match what is actually on disk.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

LICENSE = ROOT / "LICENSE"
NOTICE = ROOT / "NOTICE.md"
PYPROJECT = ROOT / "pyproject.toml"
MANIFEST = ROOT / "MANIFEST.in"
README = ROOT / "README.md"
RELEASE_DOC = ROOT / "docs" / "RELEASE.md"
TROUBLESHOOTING = ROOT / "docs" / "TROUBLESHOOTING.md"
OKR_DOC = ROOT / "docs" / "OKR.md"
OKR_EVIDENCE = ROOT / "docs" / "OKR_EVIDENCE.md"
FIXTURE_README = ROOT / "tests" / "fixtures" / "README.md"
MANIFEST_JSON = ROOT / "tests" / "golden_manifest.json"
CLI_DOC = ROOT / "docs" / "CLI_TESTING.md"
ABF_DOC = ROOT / "docs" / "ABF.md"
LINUX_DOC = ROOT / "docs" / "LINUX.md"
CI_DOC = ROOT / "docs" / "CI.md"
MAIN_MODULE = SRC / "uniconvert" / "__main__.py"
ABF_WRITER = SRC / "uniconvert" / "writers" / "abf.py"
NOTEBOOK = ROOT / "notebooks" / "quickstart.ipynb"
GITIGNORE = ROOT / ".gitignore"

# Documents scanned for overclaim / consistency patterns. Generated
# evidence, logs, caches and the local research clones are excluded.
DOC_GLOBS = ["*.md", "docs/*.md"]
EXCLUDE_DIRS = {".research", ".pytest_cache", "logs", "artifacts", "__pycache__"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _project_docs() -> list[Path]:
    files: list[Path] = []
    for pattern in DOC_GLOBS:
        files.extend(ROOT.glob(pattern))
    out: list[Path] = []
    for p in files:
        if any(part in EXCLUDE_DIRS for part in p.parts):
            continue
        # This audit report lists excluded vendor names and speed-up context
        # descriptively; it must not be scanned as a product claim.
        if p.name == "DOCUMENTATION_AUDIT.md":
            continue
        out.append(p)
    return out


# --------------------------------------------------------------------------- #
# 1. Code license and third-party notices
# --------------------------------------------------------------------------- #


def test_license_file_is_mit_with_current_year() -> None:
    assert LICENSE.is_file(), "LICENSE missing"
    text = _read(LICENSE)
    assert "MIT License" in text
    assert re.search(r"Copyright \(c\)\s*20\d{2}", text), "copyright line missing"


def test_notice_records_every_runtime_and_validation_component() -> None:
    assert NOTICE.is_file(), "NOTICE.md missing"
    notice = _read(NOTICE)
    expected = {
        "OpenARaw": "Apache",
        "rainbow": "LGPL",
        "NumPy": "BSD",
        "pymzml": None,
        "pyteomics": "Apache",
        "pyabf": None,
    }
    for name, license_kind in expected.items():
        assert name in notice, f"NOTICE.md missing provenance for {name}"
        if license_kind is not None:
            assert license_kind in notice, f"NOTICE.md missing license for {name}"


def test_notice_states_no_vendor_binary_is_shipped() -> None:
    notice = _read(NOTICE)
    assert re.search(r"no Agilent proprietary DLL|vendor binary blob", notice), (
        "NOTICE.md should state that no vendor DLL/SDK/executable/blob ships"
    )


# Blocker B22: NOTICE.md does not list the `lzf` extra's python-lzf (BSD),
# though pyproject.toml declares it. Fails until the notice entry is added.
def test_notice_records_python_lzf_extra() -> None:
    notice = _read(NOTICE)
    assert "python-lzf" in notice or "lzf" in notice.lower(), (
        "NOTICE.md must record python-lzf (BSD), the `lzf` optional extra"
    )


def test_mit_source_tree_does_not_vendor_third_party_code() -> None:
    """Upstream packages are consumed lazily via their public Python API; no
    upstream source tree or copied module lives under ``src/``."""
    offenders: list[Path] = []
    for path in SRC.rglob("*"):
        if not path.is_file() or path.suffix in {".pyc"}:
            continue
        if path.name.lower() in {"rainbow", "openaraw"}:
            offenders.append(path)
    assert not offenders, f"vendored upstream source suspected: {offenders}"

    for path in (SRC / "uniconvert").rglob("*.py"):
        for lineno, line in enumerate(_read(path).splitlines(), start=1):
            # Optional backend imports are allowed only lazily, inside a
            # function (indented). A column-0 ``import rainbow/openaraw`` would
            # pull the optional dependency into core import time.
            if re.match(r"^(import|from)\s+(rainbow|openaraw)\b", line):
                pytest.fail(
                    f"{path.name}:{lineno}: backend imported at module top "
                    "level; optional backends must be imported lazily"
                )


def test_no_compiled_binary_in_source_package() -> None:
    banned = {".dll", ".so", ".dylib", ".exe"}
    offenders = [
        path
        for path in SRC.rglob("*")
        if path.is_file() and path.suffix.lower() in banned
    ]
    assert not offenders, f"compiled binaries must not ship in src/: {offenders}"


# --------------------------------------------------------------------------- #
# 2. Fixture provenance and the data-license boundary
# --------------------------------------------------------------------------- #


def test_fixture_readme_records_upstream_provenance() -> None:
    assert FIXTURE_README.is_file()
    text = _read(FIXTURE_README)
    assert "github.com/evanyeyeye/rainbow" in text, "upstream repository URL missing"
    assert "1.10.0" in text, "upstream rainbow version missing"


def test_fixture_docs_distinguish_code_license_from_data_license() -> None:
    """The code license (LGPL) must not be written onto the measurement data.

    Every fixture notice must state that the upstream *source code* is LGPL,
    while the fixture *data* carry no separately documented license grant and
    require redistribution review before a public release.
    """
    for path in (NOTICE, FIXTURE_README, MANIFEST, RELEASE_DOC):
        text = _read(path)
        assert re.search(r"source[- ]?code", text, re.I), (
            f"{path.name}: must attribute LGPL to upstream source code"
        )
        assert re.search(
            r"no separate (data )?license|not .* inferred|redistribution review",
            text,
            re.I,
        ), f"{path.name}: must state fixture-data license is not granted/clear"


def test_golden_manifest_records_commit_and_coverage_caveat() -> None:
    manifest = json.loads(_read(MANIFEST_JSON))
    provenance = manifest["provenance"]
    assert provenance["repo_url"].startswith("https://github.com/evanyeyeye/rainbow")
    assert re.fullmatch(r"[0-9a-f]{40}", provenance["commit"]), "upstream commit missing"
    caveats = " ".join(provenance.get("caveats", []))
    assert "coverage" in caveats.lower() or "variant" in caveats.lower(), (
        "manifest must warn that passing on checked fixtures is not "
        "format-wide coverage"
    )


# Blocker B21: README.md still parenthesizes the fixtures as LGPL-3.0-or-later,
# which contradicts the NOTICE/fixture-README/MANIFEST/RELEASE data-license
# caveat. Fails until the README line is reworded to point at NOTICE.
def test_readme_fixture_license_wording_matches_notice() -> None:
    readme = _read(README)
    assert not re.search(r"测试夹具（LGPL", readme), (
        "README must not label fixture data as LGPL; the data-license status "
        "is recorded in NOTICE.md, not settled under the upstream code license"
    )


def test_fixture_blobs_are_excluded_from_built_distribution() -> None:
    manifest = _read(MANIFEST)
    assert "recursive-exclude tests/fixtures" in manifest
    assert "tests/fixtures/README.md" in manifest
    assert "prune .research" in manifest


# --------------------------------------------------------------------------- #
# 3. Overclaim checks: speed-up multiples, platform claims, format coverage
# --------------------------------------------------------------------------- #


def test_no_self_asserted_speedup_multiple_in_docs() -> None:
    """This project must not publish a headline 'Nx faster' claim. Stretch
    goals labelled as unmeasured are allowed; a committed throughput ratio
    is not."""
    speedup = re.compile(
        r"\b\d+(?:\.\d+)?\s*[×xX]\s*(?:faster|times faster|倍速|提速)"
    )
    for path in _project_docs():
        text = _read(path)
        assert not speedup.search(text), f"{path.name}: self-asserted speed-up ratio"


def test_macos_claims_are_qualified_as_ci_or_static_not_local_run() -> None:
    """Local evidence is Linux-only. Any macOS mention in docs must carry the
    qualification that macOS execution is covered by the CI matrix / static
    check, not by a local run."""
    qualifier = re.compile(
        r"static|CI|matrix|GitHub Actions|out of scope|not (?:executed|verified|run)|POSIX",
        re.I,
    )
    for path in (CI_DOC, TROUBLESHOOTING):
        text = _read(path)
        if re.search(r"macos|darwin|mac OS", text, re.I):
            assert qualifier.search(text), f"{path.name}: macOS claim lacks qualification"


def test_docs_do_not_claim_other_vendor_formats() -> None:
    foreign = ["waters", "thermo", "chromeleon", "clarity", ".cdf", "empower"]
    for path in _project_docs():
        text = _read(path).lower()
        for vendor in foreign:
            assert vendor not in text, (
                f"{path.name}: mentions foreign vendor format {vendor!r}; "
                "this repository only covers Agilent containers"
            )


# --------------------------------------------------------------------------- #
# 4. ABF boundary
# --------------------------------------------------------------------------- #


def test_abf_boundary_is_documented() -> None:
    text = _read(ABF_DOC)
    assert re.search(r"not an m/z|no variable-length m/z", text), (
        "ABF doc must state ABF is not an m/z spectrum container"
    )
    assert "ABF2 is deliberately not written" in text
    assert re.search(r"not verified|Not verified", text), (
        "ABF doc must disclose what was not verified (pCLAMP/abffio)"
    )


def test_abf_writer_rejects_spectrum_payload() -> None:
    text = _read(ABF_WRITER)
    assert "UnsupportedFormatError" in text
    assert "mz_array" in text


def test_cli_labels_abf_as_chromatogram_only() -> None:
    from uniconvert import cli

    abf = cli.FORMATS["abf"]
    assert abf["kind"] == "chromatogram"
    assert "spectra" in abf["description"].lower()


# --------------------------------------------------------------------------- #
# 5. CLI surface, entry point and notebook consistency with source
# --------------------------------------------------------------------------- #


def test_cli_formats_match_documented_list() -> None:
    from uniconvert import cli

    documented = _read(CLI_DOC)
    for fmt in cli.FORMATS:
        assert fmt in documented, f"CLI format {fmt} missing from CLI_TESTING.md"


def test_cli_subcommands_match_parser() -> None:
    from uniconvert import cli

    parser = cli.build_parser()
    subactions = [
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    assert subactions, "parser defines no subcommands"
    choices = set(subactions[0].choices)
    assert {"info", "convert", "formats"} <= choices


def test_console_script_matches_module_entrypoint() -> None:
    pyproject = _read(PYPROJECT)
    assert re.search(r'uniconvert\s*=\s*"uniconvert\.cli:main"', pyproject), (
        "console script must map to uniconvert.cli:main"
    )
    main_text = _read(MAIN_MODULE)
    assert "from uniconvert.cli import main" in main_text


def test_notebook_uses_only_public_api_names() -> None:
    """The shipped notebook may only call names exported from the core
    package; private reader internals must not leak into the example."""
    assert NOTEBOOK.is_file(), "quickstart notebook missing"
    notebook = json.loads(_read(NOTEBOOK))
    code = "\n".join(
        "".join(cell["source"])
        for cell in notebook["cells"]
        if cell["cell_type"] == "code"
    )
    import uniconvert

    referenced = set(
        re.findall(
            r"\b(open_raw|convert|UniConvertError|UnsupportedFormatError|"
            r"Spectrum|Chromatogram|RunMetadata|ConversionResult|RawReader)\b",
            code,
        )
    )
    for name in referenced:
        assert name in uniconvert.__all__, f"notebook references non-exported {name}"


# Blocker B23: a notebook is checked in and packaged in the sdist, but
# RELEASE.md still states no notebook is shipped. Fails until the release
# note (and any other stale "no notebook" statement) is reconciled.
def test_notebook_shipping_statement_consistent() -> None:
    notebook_present = NOTEBOOK.is_file()
    release = _read(RELEASE_DOC)
    if notebook_present:
        assert not re.search(r"no notebook is shipped|no notebook shipped", release, re.I), (
            "RELEASE.md claims no notebook ships while notebooks/quickstart.ipynb "
            "is present; reconcile the notebook extra description"
        )


# Blocker B24: TROUBLESHOOTING says the benchmarks directory is empty, but
# benchmark scripts and their README are checked in.
def test_benchmark_dir_statement_consistent() -> None:
    has_benchmarks = any((ROOT / "benchmarks").glob("bench_*.py"))
    troubleshooting = _read(TROUBLESHOOTING)
    if has_benchmarks:
        assert "目录当前为空" not in troubleshooting, (
            "TROUBLESHOOTING states benchmarks/ is empty while bench_*.py exist"
        )


# --------------------------------------------------------------------------- #
# 6. Packaging inputs
# --------------------------------------------------------------------------- #


def test_packaging_metadata_files_resolve() -> None:
    assert PYPROJECT.is_file(), "pyproject.toml missing"
    assert MANIFEST.is_file(), "MANIFEST.in missing"
    pyproject = _read(PYPROJECT)
    assert 'name = "uniconvert"' in pyproject
    assert "numpy>=1.26" in pyproject
    readme_match = re.search(r'^readme\s*=\s*"([^"]+)"', pyproject, re.M)
    assert readme_match is not None
    assert (ROOT / readme_match.group(1)).is_file(), "readme target does not exist"


def test_pyproject_version_matches_package_runtime() -> None:
    import uniconvert

    pyproject = _read(PYPROJECT)
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M)
    assert match is not None
    assert uniconvert.__version__ == match.group(1)


def test_declared_extras_present() -> None:
    pyproject = _read(PYPROJECT)
    for extra in ("masshunter", "rainbow", "lzf", "validation", "notebook"):
        assert re.search(rf"^{extra}\s*=\s*\[", pyproject, re.M), f"missing extra: {extra}"


def test_license_and_notice_ship_in_distribution() -> None:
    pyproject = _read(PYPROJECT)
    manifest = _read(MANIFEST)
    assert "LICENSE" in pyproject and "NOTICE.md" in pyproject
    assert "include LICENSE" in manifest
    assert "include NOTICE.md" in manifest


# Blocker B26: .gitignore does not exclude the isolated smoke virtualenvs
# (`.venv-smoke/`, `.venv-sdist/`) that the build/release procedure creates;
# MANIFEST prunes them for the sdist, but git can still stage them by accident.
def test_gitignore_covers_smoke_venv() -> None:
    gitignore = _read(GITIGNORE)
    for venv in (".venv-smoke", ".venv-sdist"):
        assert venv in gitignore, (
            f".gitignore must ignore {venv}/ created by the smoke checks"
        )


# --------------------------------------------------------------------------- #
# 7. Evidence documentation
# --------------------------------------------------------------------------- #


# Blocker B25: release evidence placeholders are still blank. The OKR
# evidence ledger referenced by OKR.md now exists; this covers RELEASE.md §7.
def test_release_evidence_section_is_filled() -> None:
    text = _read(RELEASE_DOC)
    placeholders = re.findall(
        r"^-\s*(Environment|`python -m build` result|Wheel install smoke|"
        r"Console entry point|`tests/test_packaging.py` result|"
        r"sdist/wheel contents check|Git status and commit record):\s*$",
        text,
        re.M,
    )
    assert not placeholders, f"unfilled release-evidence placeholders: {placeholders}"


def test_internal_planning_documents_are_not_shipped() -> None:
    for rel in (
        "docs/OKR.md",
        "docs/MOONSHOT.md",
        "docs/CEO_ACCEPTANCE.md",
        "docs/AGENT_ROTATION_ROSTER.md",
    ):
        assert not (ROOT / rel).exists(), f"internal planning document shipped: {rel}"


# --------------------------------------------------------------------------- #
# 8. Release status and count provenance
# --------------------------------------------------------------------------- #


def test_top_level_readme_declares_alpha_snapshot_not_stable() -> None:
    readme = _read(README)
    assert "Alpha" in readme, "README must state the pre-release Alpha status"
    assert re.search(r"开发快照|非稳定|非发布|pre-release|alpha", readme, re.I), (
        "README must label the build an Alpha development snapshot, not a stable release"
    )
    assert not re.search(r"stable release|production-ready|ready for production", readme, re.I), (
        "README must not claim a stable / production-ready release"
    )


def test_readme_is_a_user_guide_not_an_internal_acceptance_log() -> None:
    text = _read(README)
    for heading in (
        "## Installation",
        "## Quick start",
        "## Documentation",
        "## License and notices",
    ):
        assert heading in text
    for internal_marker in (
        "CEO_ACCEPTANCE.md",
        "acceptance_full_suite_",
        "docs/OKR.md",
        "docs/MOONSHOT.md",
        "Organizer",
        "Agent ID",
    ):
        assert internal_marker not in text
    assert not re.search(r"\b\d+ passed\b", text), (
        "README must not freeze transient suite counts into the project homepage"
    )


def test_public_guides_do_not_depend_on_internal_acceptance_logs() -> None:
    for path in (TROUBLESHOOTING, RELEASE_DOC):
        text = _read(path)
        for marker in ("acceptance_full_suite_", "CEO_ACCEPTANCE.md", "docs/OKR.md"):
            assert marker not in text, f"{path.name}: internal evidence reference {marker}"


# --------------------------------------------------------------------------- #
# 9. Git baseline
# --------------------------------------------------------------------------- #


def _assert_git_repository_with_commit(root: Path) -> None:
    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert inside.stdout.strip() == "true", "not a git worktree"
    git_dir = subprocess.run(
        ["git", "rev-parse", "--git-dir"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert git_dir.stdout.strip(), "git directory was not resolved"
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert head.stdout.strip()
    count = subprocess.run(
        ["git", "rev-list", "--count", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert int(count.stdout.strip()) >= 1


def test_git_repository_initialized_with_a_commit() -> None:
    _assert_git_repository_with_commit(ROOT)


def test_git_repository_probe_supports_linked_worktree(tmp_path: Path) -> None:
    """A linked worktree has a .git file, not a .git directory."""
    linked = tmp_path / "linked-worktree"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(linked), "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    try:
        assert (linked / ".git").is_file()
        _assert_git_repository_with_commit(linked)
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(linked)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
