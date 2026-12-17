# Local Path / Leak Audit — public HEAD

- Audited commit: `9a14151e2257ca1e1c17c35ada54c936294737b8`
- Scope: Tracked files at HEAD only; uncommitted working-tree artifacts and other agents' scratch output were excluded.
- Tracked files: 143
- Files with hits: 53
- Total hits: 279
- Hard-coded secret values found: 0

## Summary by category

| Category | Severity | Hits | Meaning |
| --- | --- | --- | --- |
| `privacy_home_path` | high | 122 | Absolute /home checkout/workspace path. Reveals the OS username, the internal session/workspace id and the internal project directory name. |
| `privacy_session_id` | high | 0 | Bare agent session id or agent-mode workspace reference. |
| `privacy_hostname` | medium | 1 | Build/sandbox hostname captured in a committed log. |
| `non_reproducible_temp_artifact` | medium | 50 | A /tmp working script, venv, log, or audit output captured into committed evidence/docs/logs. The path does not exist in a fresh clone and is not reproducible. |
| `non_reproducible_candidate_root` | medium | 34 | A /tmp sample-root fallback baked into a script or doc. |
| `non_reproducible_interpreter` | low | 11 | Build-machine absolute interpreter prefix. |
| `synthetic_test_placeholder` | low | 29 | In-memory fixture path or obviously fake credential URL inside a unit test. Not a real host, user, or secret. |
| `benign_upstream_url` | info | 1 | Third-party reference URL or mailman thread; no local path or credential. |
| `benign_secret_name` | info | 23 | Secret/variable name referenced in CI or docs; no value committed. |
| `benign_platform_metadata` | info | 7 | Generic OS/kernel release string without hostname. |
| `fixture_metadata_record` | info | 1 | Vendor acquisition path / operator recorded as fixture provenance in documentation. Not a build-machine path; redistribution anonymization depends on the fixture data-rights review. |

## High-severity findings

- `INTERFACE_CONTRACT.md:3` — `<repo-root>`
- `artifacts/verification/all_real_samples.json:302` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:302` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:313` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:313` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:324` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:324` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:335` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:335` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:351` — `<repo-root>/src`
- `artifacts/verification/all_real_samples.json:379` — `<repo-root>/tests/fixtures/orange.D`
- `artifacts/verification/all_real_samples.json:1881` — `<repo-root>/tests/fixtures/amber.D`
- `artifacts/verification/all_real_samples.json:3205` — `<repo-root>/tests/fixtures/copper.D`
- `artifacts/verification/all_real_samples.json:3331` — `<repo-root>/tests/fixtures/gold.D`
- `artifacts/verification/all_real_samples.json:5555` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:5555` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:8038` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:8038` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:9378` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:9378` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/all_real_samples.json:10704` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/all_real_samples.json:10704` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/bench_write_latest.json:150` — `<repo-root>/tests/fixtures/orange.D`
- `artifacts/verification/bench_write_latest.json:189` — `<repo-root>/tests/fixtures/orange.D`
- `artifacts/verification/bench_write_latest.json:233` — `<repo-root>/tests/fixtures/amber.D`
- `artifacts/verification/bench_write_latest.json:272` — `<repo-root>/tests/fixtures/amber.D`
- `artifacts/verification/macos_actions.json:6` — `<repo-root>`
- `artifacts/verification/real_output_evidence.json:695` — `<repo-root>/scripts/verify_real_outputs.py`
- `artifacts/verification/real_output_evidence.json:695` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/real_output_evidence.json:695` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/real_output_evidence.json:695` — `<repo-root>/src/agilent_raw/writers/text.py`
- `artifacts/verification/real_output_evidence.json:973` — `<repo-root>/scripts/verify_real_outputs.py`
- `artifacts/verification/real_output_evidence.json:973` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/real_output_evidence.json:973` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/real_output_evidence.json:973` — `<repo-root>/src/agilent_raw/writers/text.py`
- `artifacts/verification/real_output_evidence.json:1246` — `<repo-root>/scripts/verify_real_outputs.py`
- `artifacts/verification/real_output_evidence.json:1246` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/real_output_evidence.json:1246` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/real_output_evidence.json:1246` — `<repo-root>/src/agilent_raw/writers/text.py`
- `artifacts/verification/real_output_evidence.json:2059` — `<repo-root>/scripts/verify_real_outputs.py`
- `artifacts/verification/real_output_evidence.json:2059` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/real_output_evidence.json:2059` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/real_output_evidence.json:2059` — `<repo-root>/src/agilent_raw/writers/text.py`
- `artifacts/verification/real_output_evidence.json:4233` — `<repo-root>/scripts/verify_real_outputs.py`
- `artifacts/verification/real_output_evidence.json:4233` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/real_output_evidence.json:4233` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/real_output_evidence.json:4233` — `<repo-root>/src/agilent_raw/writers/text.py`
- `artifacts/verification/redteam_variant_evidence.json:42` — `<repo-root>/tests/fixtures/amber.D`
- `artifacts/verification/redteam_variant_evidence.json:115` — `<repo-root>/scripts/verify_variant_evidence_redteam.py`
- `artifacts/verification/redteam_variant_evidence.json:115` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/redteam_variant_evidence.json:115` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/redteam_variant_evidence.json:115` — `<repo-root>/src/agilent_raw/writers/abf.py`
- `artifacts/verification/redteam_variant_evidence.json:115` — `<repo-root>/src/agilent_raw/writers/abf.py`
- `artifacts/verification/redteam_variant_evidence.json:125` — `<repo-root>/tests/fixtures/copper.D`
- `artifacts/verification/redteam_variant_evidence.json:198` — `<repo-root>/scripts/verify_variant_evidence_redteam.py`
- `artifacts/verification/redteam_variant_evidence.json:198` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/redteam_variant_evidence.json:198` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/redteam_variant_evidence.json:198` — `<repo-root>/src/agilent_raw/writers/abf.py`
- `artifacts/verification/redteam_variant_evidence.json:198` — `<repo-root>/src/agilent_raw/writers/abf.py`
- `artifacts/verification/redteam_variant_evidence.json:208` — `<repo-root>/tests/fixtures/gold.D`
- `artifacts/verification/redteam_variant_evidence.json:300` — `<repo-root>/tests/fixtures/orange.D`
- `artifacts/verification/redteam_variant_evidence.json:374` — `<repo-root>/scripts/verify_variant_evidence_redteam.py`
- `artifacts/verification/redteam_variant_evidence.json:374` — `<repo-root>/src/agilent_raw/__init__.py`
- `artifacts/verification/redteam_variant_evidence.json:374` — `<repo-root>/src/agilent_raw/convert.py`
- `artifacts/verification/redteam_variant_evidence.json:374` — `<repo-root>/src/agilent_raw/writers/abf.py`
- `artifacts/verification/redteam_variant_evidence.json:374` — `<repo-root>/src/agilent_raw/writers/abf.py`
- `artifacts/verification/redteam_variant_evidence.json:382` — `<external-samples-root>/cyan.D`
- `artifacts/verification/redteam_variant_evidence.json:474` — `<external-samples-root>/magenta.D`
- `artifacts/verification/redteam_variant_evidence.json:566` — `<external-samples-root>/silver.D`
- `artifacts/verification/variant_evidence.json:15` — `<repo-root>/tests/fixtures`
- `artifacts/verification/variant_evidence.json:16` — `<external-samples-root>`
- `artifacts/verification/variant_evidence.json:48` — `<external-samples-root>/cyan.D`
- `artifacts/verification/variant_evidence.json:51` — `<external-samples-root>`
- `artifacts/verification/variant_evidence.json:52` — `<external-samples-root>/cyan.D`
- `artifacts/verification/variant_evidence.json:352` — `<external-samples-root>/magenta.D`
- `artifacts/verification/variant_evidence.json:355` — `<external-samples-root>`
- `artifacts/verification/variant_evidence.json:356` — `<external-samples-root>/magenta.D`
- `artifacts/verification/variant_evidence.json:656` — `<repo-root>/tests/fixtures/gold.D`
- `artifacts/verification/variant_evidence.json:659` — `<repo-root>/tests/fixtures`
- `artifacts/verification/variant_evidence.json:660` — `<repo-root>/tests/fixtures/gold.D`
- `artifacts/verification/variant_evidence.json:674` — `<external-samples-root>`
- `artifacts/verification/variant_evidence.json:675` — `<external-samples-root>/gold.D`
- `artifacts/verification/variant_evidence.json:947` — `<repo-root>/tests/fixtures/copper.D`
- `artifacts/verification/variant_evidence.json:950` — `<repo-root>/tests/fixtures`
- `artifacts/verification/variant_evidence.json:951` — `<repo-root>/tests/fixtures/copper.D`
- `artifacts/verification/variant_evidence.json:965` — `<external-samples-root>`
- `artifacts/verification/variant_evidence.json:966` — `<external-samples-root>/copper.D`
- `artifacts/verification/variant_evidence.json:1240` — `<external-samples-root>/silver.D`
- `artifacts/verification/variant_evidence.json:1243` — `<external-samples-root>`
- `artifacts/verification/variant_evidence.json:1244` — `<external-samples-root>/silver.D`
- `artifacts/verification/variant_evidence.json:1578` — `<external-samples-root>/ground_truth/silver/MSProfile.csv`
- `docs/ALL_REAL_SAMPLES.md:127` — `<repo-root>`
- `docs/CLI_TESTING.md:135` — `<repo-root>`
- `docs/LINUX.md:109` — `<repo-root>`
- `docs/MACOS_EXECUTION.md:5` — `<repo-root>`
- `docs/OKR_EVIDENCE.md:28` — `<repo-root>`
- `docs/PERFORMANCE_AUDIT.md:35` — `<repo-root>`
- `docs/PORTABILITY_AUDIT.md:4` — `<repo-root>`
- `docs/PORTABILITY_AUDIT.md:196` — `<repo-root>`
- `docs/RED_TEAM_BINARY.md:6` — `<workspace-artifact>`
- `docs/RED_TEAM_BINARY.md:238` — `<workspace-artifact>`
- `docs/VALIDATION.md:4` — `<repo-root>`
- `docs/evidence/redteam_auxiliary_probe_20261217.log:26` — `<repo-root>/src/agilent_raw/readers/auxiliary.py`
- `docs/evidence/redteam_auxiliary_probe_20261217.log:28` — `<repo-root>/src/agilent_raw/readers/auxiliary.py`
- `docs/evidence/redteam_auxiliary_probe_20261217.log:42` — `<repo-root>/src/agilent_raw/readers/auxiliary.py`
- `docs/evidence/redteam_auxiliary_probe_20261217.log:44` — `<repo-root>/src/agilent_raw/readers/auxiliary.py`
- `docs/evidence/redteam_auxiliary_suite_20261217.log:4` — `<repo-root>`
- `docs/evidence/redteam_resample_scientific_suite_20261217.log:4` — `<repo-root>`
- `docs/evidence/redteam_text_suite_20261217.log:4` — `<repo-root>`
- `docs/evidence/redteam_text_suite_20261217.log:73` — `<site-packages>/pyteomics/mgf.py`
- `docs/evidence/redteam_writers_suite_20261217.log:4` — `<repo-root>`
- `docs/evidence/validation_real_samples_20261217.log:10` — `<repo-root>`
- `logs/acceptance_full_suite_20261217.log:17` — `<site-packages>/pymzml/spec.py`
- `logs/acceptance_full_suite_20261217.log:21` — `<site-packages>/pyteomics/mgf.py`
- `logs/linux_compat_20261217_174510.log:3` — `<repo-root>`
- `logs/linux_compat_20261217_174510.log:58` — `<repo-root>`
- `logs/public_clean_clone_suite.log:17` — `<site-packages>/pymzml/spec.py`
- `logs/public_clean_clone_suite.log:21` — `<site-packages>/pyteomics/mgf.py`
- `logs/real_fixture_ci_rehearsal.log:4` — `<site-packages>/pymzml/spec.py`
- `notebooks/quickstart.ipynb:38` — `<repo-root>`
- `scripts/write_progress_report.py:372` — `<home>/.doubao/agent_mode/workspace/.sessions/<session-id>/agents`
- `tests/golden_manifest.json:4` — `<external-samples-root>`

## Per-file breakdown

| File | Hits | Categories |
| --- | --- | --- |
| `.github/workflows/ci.yml` | 15 | benign_secret_name=15 |
| `INTERFACE_CONTRACT.md` | 1 | privacy_home_path=1 |
| `artifacts/verification/all_real_samples.json` | 46 | non_reproducible_temp_artifact=10, non_reproducible_candidate_root=14, privacy_home_path=21, benign_platform_metadata=1 |
| `artifacts/verification/amber_evidence.json` | 1 | benign_platform_metadata=1 |
| `artifacts/verification/bench_orange_20261217.json` | 1 | benign_platform_metadata=1 |
| `artifacts/verification/bench_write_latest.json` | 5 | benign_platform_metadata=1, privacy_home_path=4 |
| `artifacts/verification/macos_actions.json` | 2 | privacy_home_path=1, benign_secret_name=1 |
| `artifacts/verification/real_output_evidence.json` | 46 | benign_platform_metadata=1, non_reproducible_temp_artifact=25, privacy_home_path=20 |
| `artifacts/verification/redteam_variant_evidence.json` | 23 | benign_platform_metadata=1, privacy_home_path=22 |
| `artifacts/verification/variant_evidence.json` | 24 | benign_platform_metadata=1, non_reproducible_candidate_root=1, privacy_home_path=22 |
| `docs/ALL_REAL_SAMPLES.md` | 9 | non_reproducible_candidate_root=6, privacy_home_path=1, non_reproducible_temp_artifact=2 |
| `docs/CEO_ACCEPTANCE.md` | 1 | non_reproducible_candidate_root=1 |
| `docs/CI.md` | 3 | benign_secret_name=3 |
| `docs/CLI_TESTING.md` | 1 | privacy_home_path=1 |
| `docs/FIXTURE_DATA_RIGHTS.md` | 4 | fixture_metadata_record=1, benign_secret_name=3 |
| `docs/LINUX.md` | 2 | non_reproducible_interpreter=1, privacy_home_path=1 |
| `docs/MACOS_EXECUTION.md` | 2 | privacy_home_path=1, benign_secret_name=1 |
| `docs/OKR.md` | 1 | non_reproducible_candidate_root=1 |
| `docs/OKR_EVIDENCE.md` | 3 | non_reproducible_interpreter=1, non_reproducible_candidate_root=1, privacy_home_path=1 |
| `docs/PERFORMANCE_AUDIT.md` | 2 | non_reproducible_candidate_root=1, privacy_home_path=1 |
| `docs/PORTABILITY_AUDIT.md` | 6 | privacy_home_path=2, non_reproducible_interpreter=1, non_reproducible_temp_artifact=3 |
| `docs/RED_TEAM_AUXILIARY.md` | 2 | non_reproducible_candidate_root=2 |
| `docs/RED_TEAM_BINARY.md` | 3 | privacy_home_path=2, benign_upstream_url=1 |
| `docs/TEST_ISOLATION.md` | 3 | non_reproducible_temp_artifact=2, non_reproducible_interpreter=1 |
| `docs/VALIDATION.md` | 1 | privacy_home_path=1 |
| `docs/VARIANT_EVIDENCE.md` | 2 | non_reproducible_candidate_root=2 |
| `docs/evidence/chemstation_scientific_audit_20261217.log` | 2 | non_reproducible_temp_artifact=2 |
| `docs/evidence/redteam_auxiliary_probe_20261217.log` | 6 | non_reproducible_temp_artifact=2, privacy_home_path=4 |
| `docs/evidence/redteam_auxiliary_suite_20261217.log` | 2 | non_reproducible_interpreter=1, privacy_home_path=1 |
| `docs/evidence/redteam_resample_scientific_suite_20261217.log` | 2 | non_reproducible_interpreter=1, privacy_home_path=1 |
| `docs/evidence/redteam_text_suite_20261217.log` | 4 | non_reproducible_interpreter=1, privacy_home_path=2, non_reproducible_temp_artifact=1 |
| `docs/evidence/redteam_writers_suite_20261217.log` | 2 | non_reproducible_interpreter=1, privacy_home_path=1 |
| `docs/evidence/validation_real_samples_20261217.log` | 2 | non_reproducible_interpreter=1, privacy_home_path=1 |
| `docs/redteam_run_latest.log` | 1 | non_reproducible_temp_artifact=1 |
| `logs/acceptance_full_suite_20261217.log` | 3 | privacy_home_path=2, non_reproducible_temp_artifact=1 |
| `logs/linux_compat_20261217_174510.log` | 5 | privacy_home_path=2, non_reproducible_interpreter=2, privacy_hostname=1 |
| `logs/public_clean_clone_suite.log` | 7 | privacy_home_path=2, non_reproducible_temp_artifact=1, non_reproducible_candidate_root=4 |
| `logs/real_fixture_ci_rehearsal.log` | 1 | privacy_home_path=1 |
| `notebooks/quickstart.ipynb` | 1 | privacy_home_path=1 |
| `scripts/verify_variant_evidence.py` | 1 | non_reproducible_candidate_root=1 |
| `scripts/write_progress_report.py` | 1 | privacy_home_path=1 |
| `tests/golden_manifest.json` | 1 | privacy_home_path=1 |
| `tests/test_abf_writer.py` | 3 | synthetic_test_placeholder=3 |
| `tests/test_auxiliary.py` | 4 | synthetic_test_placeholder=4 |
| `tests/test_auxiliary_empty_ylabel.py` | 3 | synthetic_test_placeholder=3 |
| `tests/test_chemstation_scientific.py` | 1 | synthetic_test_placeholder=1 |
| `tests/test_core_api.py` | 2 | synthetic_test_placeholder=2 |
| `tests/test_performance_fairness.py` | 1 | synthetic_test_placeholder=1 |
| `tests/test_progress_report.py` | 1 | synthetic_test_placeholder=1 |
| `tests/test_redteam_auxiliary.py` | 8 | synthetic_test_placeholder=8 |
| `tests/test_redteam_core.py` | 1 | synthetic_test_placeholder=1 |
| `tests/test_redteam_writers.py` | 3 | synthetic_test_placeholder=3 |
| `tests/test_standalone_channels.py` | 2 | synthetic_test_placeholder=2 |

## Pre-release minimal cleanup

1. **Home/session paths (high):** scrub `<home>/…/<session-id>/…` from `INTERFACE_CONTRACT.md`, committed evidence JSONs, docs, committed logs, the executed notebook output, `tests/golden_manifest.json` default root, and the agent-workspace fallback in `scripts/write_progress_report.py`. Use repo-relative paths and an env var for any external directory.
2. **Committed scratch evidence:** regenerate evidence and notebook outputs from a clean clone; drop absolute `<scratch>/…` scratch scripts, venvs, logs and audit-output paths, keeping only numeric results. Do not commit `logs/` scratch suites.
3. **Sample-root fallback:** remove `<scratch>/agilent-rainbow-verify/…` from script candidate roots and docs; resolve via `AGILENT_RAW_SAMPLE_ROOT` and `tests/fixtures/`.
4. **Interpreter prefix:** replace `/opt/python3.12/bin/python3` with `python3` plus the recorded version.
5. **Hostname:** redact the sandbox hostname in `logs/linux_compat_20261217_174510.log`; keep generic OS/kernel metadata.
6. **Test placeholders:** `<scratch>/sample.d`-style fake paths and the fake `user:passw0rd@example.com` masking fixture are low priority; convert to `Path(...)`/`tmp_path` opportunistically.

## Notes

- CI references to `secrets.CORPUS_FIXTURE_URL` / `CORPUS_FIXTURE_SHA256` and the `GITHUB_TOKEN` mention are names only; no secret value is committed.
- The `<scratch>/mzML1.1.0_plain.html` string in `src/agilent_raw/writers/mzml.py` is an upstream peptideatlas.org URL path, not a local temp dir.
- This audit did not modify tracked files, push to any remote, or create a commit.
