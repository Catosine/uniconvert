"""Documentation claim guard for MS2 / precursor wording.

This suite only audits prose: it pins the corrected release boundary after
the MS2/precursor gap audit, so support claims cannot drift back to
overstatement. It does not exercise reader/writer behavior, does not
implement any model extension, and does not hide a failing anchor.

The nine synthetic contract behaviors live in
`tests/test_ms2_precursor_contract_redteam.py`. This file verifies those
contracts remain explicit, ordinary tests and are not misrepresented as real
MS/MS sample validation.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
DOCS_DIR = REPO_ROOT / "docs"
CONTRACT_FILE = TESTS_DIR / "test_ms2_precursor_contract_redteam.py"
GAP_DOC = DOCS_DIR / "MS2_PRECURSOR_GAP.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Boundary statements that must be present
# ---------------------------------------------------------------------------


def test_gap_doc_exists_and_is_linked_from_format_support() -> None:
    assert GAP_DOC.exists(), f"gap doc missing: {GAP_DOC}"
    format_support = _read(DOCS_DIR / "FORMAT_SUPPORT.md")
    assert "MS2_PRECURSOR_GAP.md" in format_support


def test_format_support_states_real_msms_scope_and_remaining_gaps() -> None:
    text = _read(DOCS_DIR / "FORMAT_SUPPORT.md")
    assert "PRIDE PXD030293 Sample19" in text
    assert "500 MS2" in text
    assert "charge" in text and "macOS" in text
    # Matrix legend must point to the measured sample-specific scope rather
    # than turning a checkmark into format-wide or cross-platform coverage.
    assert "不代表所有 Agilent MS/MS 变体" in text


def test_ceo_acceptance_qualifies_silver_and_scopes_real_qtof_msms() -> None:
    text = _read(DOCS_DIR / "CEO_ACCEPTANCE.md")
    # Silver is described as an ICP-MS monitoring acquisition, not MS/MS.
    assert "ICP-MS" in text
    assert "不构成 MS/MS 前体链路验证" in text
    assert "PXD030293" in text
    assert "500" in text and "40,250" in text
    assert "charge" in text and "macOS" in text
    # The old unqualified sentence must be gone.
    assert "silver 的 MS2 由 pyteomics.ms2 独立读回" not in text


def test_readme_links_to_detailed_msms_scope_without_acceptance_narrative() -> None:
    """The homepage is a concise user guide; the detailed matrix owns evidence.

    Keeping the sample-specific scope in FORMAT_SUPPORT preserves the scientific
    boundary without turning README into an internal acceptance report.
    """
    text = _read(REPO_ROOT / "README.md")
    assert "docs/FORMAT_SUPPORT.md" in text
    assert "MS2 output is available only" in text
    assert "PRIDE PXD030293 Sample19" not in text
    assert "CEO_ACCEPTANCE.md" not in text


@pytest.mark.parametrize(
    "doc",
    [
        "ALL_REAL_SAMPLES.md",
        "VARIANT_EVIDENCE.md",
        "RED_TEAM_WRITERS.md",
    ],
)
def test_real_variant_docs_qualify_silver_as_monitoring(doc: str) -> None:
    text = _read(DOCS_DIR / doc)
    silver_paragraphs = [
        block for block in re.split(r"\n\s*\n", text) if "silver" in block.lower()
    ]
    assert silver_paragraphs, f"no silver entry found in {doc}"
    for block in silver_paragraphs:
        lowered = block.lower()
        discusses_level = any(
            token in lowered
            for token in ("ms2", "mslevel=2", "ms_level 2", "ms_level=2")
        )
        if not discusses_level:
            # Other silver mentions (negative intensity, CSV reference) do
            # not carry an MS2 label and need no monitoring qualifier.
            continue
        # The level-2 label must be qualified as monitoring / ICP-MS, not
        # presented as a fragmentation MS/MS run.
        assert any(
            token in block
            for token in ("ICP-MS", "monitoring", "监测", "level=2", "MSLevel=2")
        ), f"silver entry in {doc} lacks the monitoring qualifier"
        assert any(
            token in block
            for token in (
                "非碎裂 MS/MS",
                "不是碎裂 MS/MS",
                "非 MS/MS",
                "not a fragmentation MS/MS",
                "monitoring",
            )
        ), f"silver MS2 label in {doc} is not disambiguated from MS/MS"


def test_redteam_writers_marks_precursor_roundtrip_synthetic() -> None:
    text = re.sub(r"\s+", " ", _read(DOCS_DIR / "RED_TEAM_WRITERS.md"))
    assert "synthetic fixtures only" in text
    assert "no precursor-bearing MS/MS scan" in text


# ---------------------------------------------------------------------------
# Forbidden overclaim phrasing
# ---------------------------------------------------------------------------

#: Claim-shaped phrases that must never appear in user-facing prose. Negated
#: or gap-context wording ("无 MS/MS 录制样本", "不构成 MS/MS 验证") is not
#: listed here; keep this list to unambiguous positive claims.
FORBIDDEN_CLAIMS = [
    "MS/MS 前体链路已验证",
    "前体定性已验证",
    "precursor 已实测",
    "已实现 MS/MS 解析",
]


@pytest.mark.parametrize("phrase", FORBIDDEN_CLAIMS)
def test_no_unqualified_msms_claim_in_docs(phrase: str) -> None:
    # The gap audit doc quotes prohibition wording ("不能宣称已支持 MS/MS
    # 解析"); it is the audit itself, not a user-facing support claim, so it
    # is excluded from the positive-claim scan.
    docs = [REPO_ROOT / "README.md"] + [
        path
        for path in sorted(DOCS_DIR.glob("*.md"))
        if path.name != GAP_DOC.name
    ]
    for path in docs:
        text = re.sub(r"\s+", " ", _read(path))
        assert phrase not in text, (
            f"overclaim phrase {phrase!r} in {path.name}"
        )


def test_silver_entry_never_asserts_precursor_identity() -> None:
    docs = [REPO_ROOT / "README.md"] + sorted(DOCS_DIR.glob("*.md"))
    for path in docs:
        for block in re.split(r"\n\s*\n", _read(path)):
            if "silver" not in block.lower():
                continue
            assert "precursor_mz=" not in block or "None" in block, (
                f"silver block in {path.name} appears to carry a precursor"
            )
            assert "前体 m/z 非空" not in block


# ---------------------------------------------------------------------------
# Anchor accounting: gap failures stay plain and out of green claims
# ---------------------------------------------------------------------------


def test_contract_file_behavior_anchors_are_not_hidden() -> None:
    source = _read(CONTRACT_FILE)
    assert "pytest.mark.xfail" not in source
    assert "pytest.skip" not in source
    assert "skipif" not in source
    contract_tests = {
        "test_model_has_first_class_isolation_window",
        "test_model_has_first_class_collision_energy_and_activation",
        "test_rainbow_reader_maps_precursor_semantics",
        "test_openaraw_reader_promotes_isolation_and_collision_energy",
        "test_isolation_window_is_emitted_in_mzml",
        "test_ms2_without_precursor_mz_is_rejected_loudly",
        "test_mgf_carries_isolation_window_and_collision_energy",
        "test_cli_info_reports_ms_level_and_precursor_summary",
        "test_manifest_captures_ms_level_and_precursor_reference",
    }
    discovered = set(re.findall(r"def\s+(test_\w+)", source))
    missing = contract_tests - discovered
    assert not missing, f"missing positive MS2 contracts: {sorted(missing)}"


def test_synthetic_contract_file_is_not_cited_as_real_msms_evidence() -> None:
    """Synthetic contract tests must not be quoted as real-corpus validation."""
    for doc_name in ("CEO_ACCEPTANCE.md", "OKR.md", "README.md"):
        path = DOCS_DIR / doc_name
        if not path.exists():
            path = REPO_ROOT / doc_name
        if not path.exists():
            continue
        text = _read(path)
        assert CONTRACT_FILE.name not in text, (
            f"{doc_name} references the failing anchor file in a green claim"
        )
