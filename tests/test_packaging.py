"""Static packaging checks for uniconvert.

These tests validate the declarative packaging inputs (`pyproject.toml`,
`MANIFEST.in`) and their consistency with the shipped source. They do not
build artifacts; the wheel/sdist build and isolated install smoke run
separately.

The suite must not import optional backends, so it stays runnable with only
the core NumPy dependency installed.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PYPROJECT = ROOT / "pyproject.toml"
MANIFEST = ROOT / "MANIFEST.in"
LICENSE = ROOT / "LICENSE"
NOTICE = ROOT / "NOTICE.md"
FIXTURE_README = ROOT / "tests" / "fixtures" / "README.md"


def _section(text: str, header: str) -> str:
    """Return the body of a top-level ``[header]`` TOML section (regex slice).

    The project avoids a TOML parser dependency so these checks run on the
    Python 3.10 floor; sections are simple and one level deep here.
    """
    match = re.search(
        rf"^\[{re.escape(header)}\]\s*\n(.*?)(?=^\[[^\]]+\]\s*\n|\Z)",
        text,
        re.S | re.M,
    )
    return match.group(1) if match else ""


@pytest.fixture(scope="module")
def pyproject_text() -> str:
    assert PYPROJECT.is_file(), "missing pyproject.toml"
    return PYPROJECT.read_text(encoding="utf-8")


# --- Core metadata ------------------------------------------------------------


def test_pyproject_declares_core_project_metadata(pyproject_text: str) -> None:
    assert 'name = "uniconvert"' in pyproject_text
    assert 'version = "0.2.0rc1"' in pyproject_text
    assert 'requires-python = ">=3.10"' in pyproject_text
    # Core dependency: NumPy 1.26+ per the integration contract.
    assert re.search(r"numpy>=1\.26", pyproject_text)


def test_python_floor_is_3_10_not_higher(pyproject_text: str) -> None:
    match = re.search(r'requires-python\s*=\s*"([^"]+)"', pyproject_text)
    assert match is not None
    floor = match.group(1)
    assert floor.startswith(">=3.10"), f"unexpected Python floor: {floor}"
    assert "3.11" not in floor, "core package must stay installable on 3.10"


def test_version_matches_package_runtime(pyproject_text: str) -> None:
    import uniconvert

    match = re.search(r'version\s*=\s*"([^"]+)"', pyproject_text)
    assert match is not None
    assert uniconvert.__version__ == match.group(1), (
        "pyproject.toml version must track uniconvert.__version__"
    )


def test_console_script_registers_cli_entry(pyproject_text: str) -> None:
    scripts = _section(pyproject_text, "project.scripts")
    assert "uniconvert" in scripts
    assert "uniconvert.cli:main" in scripts

    from uniconvert.cli import main

    assert callable(main)


def test_package_uses_src_layout(pyproject_text: str) -> None:
    assert '"" = "src"' in pyproject_text or '"." = "src"' in pyproject_text
    find_section = _section(pyproject_text, "tool.setuptools.packages.find")
    assert "src" in find_section


# --- Optional extras ----------------------------------------------------------


@pytest.fixture(scope="module")
def extras(pyproject_text: str) -> str:
    return _section(pyproject_text, "project.optional-dependencies")


def test_named_extras_are_declared(extras: str) -> None:
    for extra in ("masshunter", "rainbow", "lzf", "validation", "notebook", "ui"):
        assert re.search(rf"^{extra}\s*=\s*\[", extras, re.M), f"missing extra: {extra}"


def test_masshunter_extra_provides_openaraw(extras: str) -> None:
    block = re.search(r"^masshunter\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert block is not None
    assert "openaraw" in block.group(1)


def test_rainbow_extra_is_conditional_on_python_3_11(extras: str) -> None:
    block = re.search(r"^rainbow\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert block is not None
    body = block.group(1)
    assert "rainbow-api" in body
    # rainbow-api 1.10 declares Requires-Python >=3.11; the marker must keep
    # pip from resolving it on the 3.10 core floor.
    assert "python_version >= '3.11'" in body or 'python_version >= "3.11"' in body


def test_lzf_extra_provides_python_lzf(extras: str) -> None:
    block = re.search(r"^lzf\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert block is not None
    assert "python-lzf" in block.group(1)


def test_ui_extra_provides_pyside6(extras: str) -> None:
    block = re.search(r"^ui\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert block is not None
    assert "PySide6-Essentials" in block.group(1)


def test_validation_extra_lists_reference_parsers(extras: str) -> None:
    block = re.search(r"^validation\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert block is not None
    body = block.group(1)
    for pkg in ("pymzml", "pyteomics", "pyabf"):
        assert pkg in body, f"validation extra missing {pkg}"


def test_core_dependency_list_has_no_optional_backends(pyproject_text: str) -> None:
    match = re.search(r"^dependencies\s*=\s*\[(.*?)\]", pyproject_text, re.S | re.M)
    assert match is not None, "core dependencies array missing"
    core_deps = match.group(1)
    # Optional backends must appear only under optional-dependencies.
    for backend in ("openaraw", "rainbow", "python-lzf", "pymzml", "pyteomics", "pyabf"):
        assert backend not in core_deps, f"{backend} must not be a core dependency"


# --- Notices, license and manifest boundaries ---------------------------------


def test_license_and_notice_files_present() -> None:
    assert LICENSE.is_file(), "LICENSE missing"
    assert NOTICE.is_file(), "NOTICE.md missing"
    assert "MIT License" in LICENSE.read_text(encoding="utf-8")


def test_notice_records_every_optional_backend_and_validator() -> None:
    notice = NOTICE.read_text(encoding="utf-8")
    for name in ("OpenARaw", "rainbow", "pymzml", "pyteomics", "pyabf"):
        assert name in notice, f"NOTICE.md missing provenance for {name}"


def test_pyproject_readme_points_at_root_readme(pyproject_text: str) -> None:
    readme_match = re.search(r'^readme\s*=\s*"([^"]+)"', pyproject_text, re.M)
    assert readme_match is not None
    readme_path = ROOT / readme_match.group(1)
    assert readme_path.is_file(), f"readme file missing: {readme_path}"


def test_manifest_includes_notice_and_fixture_readme() -> None:
    assert MANIFEST.is_file(), "missing MANIFEST.in"
    manifest = MANIFEST.read_text(encoding="utf-8")
    assert "include LICENSE" in manifest
    assert "include NOTICE.md" in manifest
    assert "include README.md" in manifest
    assert "tests/fixtures/README.md" in manifest


def test_manifest_excludes_research_tree_and_fixture_blobs() -> None:
    manifest = MANIFEST.read_text(encoding="utf-8")
    assert "prune .research" in manifest
    assert "prune tests/data" in manifest
    assert "recursive-exclude tests/fixtures" in manifest


def test_packaging_inputs_never_graft_research_tree(pyproject_text: str) -> None:
    manifest = MANIFEST.read_text(encoding="utf-8")
    # No include/graft directive may pull .research into a distribution; the
    # only allowed mention is the explicit `prune .research` exclusion.
    for directive in ("graft", "include", "recursive-include", "recursive-exclude"):
        for line in manifest.splitlines():
            if line.strip().startswith(directive) and ".research" in line:
                pytest.fail(f".research must not be packaged: {line}")
    assert ".research" not in pyproject_text


def test_no_vendor_binary_or_shared_object_in_source_package() -> None:
    banned = {".dll", ".so", ".dylib", ".exe", ".bin"}
    offenders = [
        path
        for path in (ROOT / "src").rglob("*")
        if path.is_file() and path.suffix.lower() in banned
    ]
    assert not offenders, f"vendored binaries must not ship: {offenders}"


def test_fixture_provenance_readme_exists() -> None:
    assert FIXTURE_README.is_file()
    text = FIXTURE_README.read_text(encoding="utf-8")
    assert "rainbow" in text and "LGPL" in text
    # The fixture data must not be treated as LGPL by inference: the README
    # records that no separate data license grant was found.
    assert "data" in text.lower()
    assert "no separate" in text.lower() or "not" in text.lower()


def test_release_doc_separates_source_code_license_from_fixture_data() -> None:
    """The provenance note must keep source-code LGPL and data rights apart."""
    release = (ROOT / "docs" / "RELEASE.md").read_text(encoding="utf-8")
    # Upstream source code carries the LGPL attribution.
    assert "source code" in release.lower()
    assert "LGPL" in release
    # No separate data redistribution grant is asserted, and the source
    # license must not be presented as data permission.
    assert "data" in release.lower()
    assert "no separate" in release.lower() or "not" in release.lower()
    # External corpora stay opt-in through the documented runtime override.
    assert "AGILENT_RAW_SAMPLE_ROOT" in release


# --- Linux packaging scripts and assets ---------------------------------------

LINUX_DIR = ROOT / "packaging" / "linux"
LINUX_BUILD = LINUX_DIR / "build_pyinstaller.sh"
LINUX_APPIMAGE = LINUX_DIR / "build_appimage.sh"
MAC_SPEC = ROOT / "packaging" / "UniConvert.spec"
WIN_PS1 = ROOT / "packaging" / "windows" / "build.ps1"


@pytest.fixture(scope="module")
def linux_build_text() -> str:
    assert LINUX_BUILD.is_file(), "missing Linux PyInstaller build script"
    return LINUX_BUILD.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def linux_appimage_text() -> str:
    assert LINUX_APPIMAGE.is_file(), "missing Linux AppImage build script"
    return LINUX_APPIMAGE.read_text(encoding="utf-8")


def _ui_modules(text: str) -> set[str]:
    return set(re.findall(r"uniconvert\.ui\.[a-z_]+", text))


def test_linux_gui_hidden_imports_match_macos_and_windows(
    linux_build_text: str,
) -> None:
    linux = _ui_modules(linux_build_text)
    mac = _ui_modules(MAC_SPEC.read_text(encoding="utf-8"))
    win = _ui_modules(WIN_PS1.read_text(encoding="utf-8"))
    assert linux == mac == win, "Linux/ macOS/ Windows UI hidden lists must align"
    expected = {
        "uniconvert.ui.app",
        "uniconvert.ui.theme",
        "uniconvert.ui.main_window",
        "uniconvert.ui.widgets",
        "uniconvert.ui.tasks",
        "uniconvert.ui.worker",
        "uniconvert.ui.feedback",
        "uniconvert.ui.feedback_dialog",
    }
    assert expected <= linux


def test_linux_gui_and_cli_output_dirs_are_separated(linux_build_text: str) -> None:
    # GUI and CLI share the executable name `UniConvert`, so their dist/build
    # directories must be mode-specific instead of one shared path.
    assert "dist/linux/$MODE" in linux_build_text
    assert "build/linux/$MODE" in linux_build_text
    assert "MODE=cli" in linux_build_text and "MODE=gui" in linux_build_text
    assert "dist/linux/UniConvert" not in linux_build_text


def test_appimage_consumes_gui_bundle_not_cli(linux_appimage_text: str) -> None:
    assert 'GUI_BUNDLE="$ROOT/dist/linux/gui/UniConvert"' in linux_appimage_text
    # The payload copy sources from the GUI bundle variable only.
    assert 'cp -r "$GUI_BUNDLE/."' in linux_appimage_text
    assert "dist/linux/cli/UniConvert" not in linux_appimage_text


def test_appimage_script_copies_icon_source_and_appstream(
    linux_appimage_text: str,
) -> None:
    assert (LINUX_DIR / "uniconvert.svg").is_file()
    assert (LINUX_DIR / "uniconvert.appdata.xml").is_file()
    assert "uniconvert.svg" in linux_appimage_text
    assert "usr/share/metainfo" in linux_appimage_text
    assert "uniconvert.appdata.xml" in linux_appimage_text


def test_icon_and_appdata_are_well_formed_text_assets() -> None:
    import xml.etree.ElementTree as ET

    svg = LINUX_DIR / "uniconvert.svg"
    appdata = LINUX_DIR / "uniconvert.appdata.xml"
    ET.parse(svg)
    tree = ET.parse(appdata)
    assert "<image" not in svg.read_text(encoding="utf-8"), (
        "SVG source must not embed a raster image"
    )
    root = tree.getroot()
    assert root.tag == "component"
    for tag in ("id", "name", "summary", "description"):
        assert root.find(tag) is not None, f"AppStream metadata missing {tag}"
    assert root.find("id").text == "com.uniconvert.app"


def test_no_committed_png_or_binary_blob_in_linux_packaging() -> None:
    banned = {".png", ".xpm", ".so", ".dll", ".exe", ".bin", ".icns"}
    offenders = [
        path
        for path in LINUX_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in banned
    ]
    assert not offenders, f"binary icon/blob must not be committed: {offenders}"


def test_linux_readme_documents_xcb_cursor_and_optional_extras() -> None:
    readme = (LINUX_DIR / "README.md").read_text(encoding="utf-8")
    assert "libxcb-cursor" in readme, "README must document the XCB cursor runtime dep"
    for extra in ("masshunter", "rainbow", "lzf", "validation"):
        assert extra in readme, f"README missing optional backend extra: {extra}"


def test_no_affirmative_fixture_data_license_claim_in_owned_docs() -> None:
    negation = re.compile(r"\b(not|never|must not|no|without|unresolved)\b", re.I)
    claim = re.compile(r"fixture[^.\n]*(data|payload|binaries?)[^.\n]*LGPL", re.I)
    authorized = re.compile(r"fixture data[^.\n]*(authorized|granted|licensed)", re.I)
    for name in ("docs/RELEASE.md", "CHANGELOG.md", "MANIFEST.in"):
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            if negation.search(line):
                continue  # caveat / prohibition line, not an affirmative claim
            assert not claim.search(line), f"{name}: fixture data must not be called LGPL: {line}"
            assert not authorized.search(line), f"{name}: fixture data must not be called authorized: {line}"
