# Worktree 提交完整性审查报告（最终）

- 生成时间：2026-12-17T21:36:18+08:00（Asia/Shanghai）
- HEAD：`2c149cd7f47f2cf599c0838e1da550796ab1bae1`（分支 `main`）
- HEAD 已跟踪文件：265；残留未跟踪：24；已修改跟踪文件：29
- 匹配 HEAD 的 detached clean worktree：`无`
- 范围：最新 HEAD 现场复核；仅定向复测，未跑全套，未 commit/push，未扫描旧历史。

## 1. 原重点项复核（DARWIN / L1·ABF / atomic D4 / linked worktree）

| 路径 | 是否已入 HEAD |
| --- | --- |
| `docs/DARWIN_BINARY_AUDIT.md` | 是 |
| `docs/LZF_CHANNEL_REDTEAM.md` | 是 |
| `tests/test_lzf_channel_redteam.py` | 是 |
| `docs/AUXILIARY_ABF_METADATA_REDTEAM.md` | 是 |
| `tests/test_auxiliary_abf_metadata_redteam.py` | 是 |
| `tests/test_auxiliary_abf_metadata_adversarial.py` | 是 |
| `docs/ATOMIC_OUTPUT_REDTEAM.md` | 是 |
| `tests/test_atomic_output_redteam.py` | 是 |
| `tests/test_atomic_output_concurrency.py` | 是 |
| `tests/test_explicit_profile_semantics_redteam.py` | 是 |
| `tests/test_openaraw_centroid_default.py` | 是 |
| `src/agilent_raw/convert.py` | 是 |
| `src/agilent_raw/writers/abf.py` | 是 |

定向复测（非全套）：上述已提交套件合计 **199 passed, 0 failed**；其中 `test_docs_license.py` 含 linked-git-worktree 探针 `test_git_repository_probe_supports_linked_worktree`（单独 1 passed）。

## 2. 残留未跟踪文件分级

- **A 级**：被 HEAD 已跟踪的文档 / 证据 JSON 点名；均为文档/证据级引用，无跟踪测试加载或断言其存在。引用性质见末列（状态快照 / 证据链 / 交叉引用 / 缺席说明）。
- **B 级**：与其他未跟踪文件同组配对；无 HEAD 强引用。
- **C 级**：独立未跟踪，HEAD 内无强引用、无同组配对。
- 处置类别：`later_wave_test` 新波次测试、`report_doc` 报告、`evidence_artifact/log` 证据、`helper_script` 辅助脚本、`ci_helper_artifact` CI 辅助产物、`transient_work_product` 临时产物（不应提交）。

| 路径 | 类别 | 处置 | 级别 | HEAD 强引用 | 引用性质 |
| --- | --- | --- | --- | --- | --- |
| `artifacts/ci/generate_current_head_suite_json.py` | ci_helper | ci_helper_artifact | C | — | — |
| `artifacts/ci/run_current_head_suite.sh` | ci_helper | ci_helper_artifact | C | — | — |
| `artifacts/verification/d4_full_latest.log` | evidence | evidence_log | C | — | — |
| `artifacts/verification/d4_gate_recheck.log` | evidence | evidence_log | C | — | — |
| `artifacts/verification/d4_targeted_extra.log` | evidence | evidence_log | C | — | — |
| `artifacts/verification/d4_targeted_latest.log` | evidence | evidence_log | C | — | — |
| `artifacts/verification/distribution_artifact_audit.json` | evidence | evidence_artifact | B | — | — |
| `artifacts/verification/evidence_time_claim_redteam.json` | evidence | evidence_artifact | B | — | — |
| `artifacts/verification/integration_manifest.json` | evidence | evidence_artifact | A | docs/EVIDENCE_SANITIZER_ADVERSARIAL.md | scope_note: committed sanitizer-adversarial doc lists it as out-of-scope untracked scratch; not loaded by a test. |
| `artifacts/verification/provenance_adjacent_latest.log` | evidence | evidence_log | A | docs/AUXILIARY_ABF_METADATA_REDTEAM.md | evidence_link: committed AUX metadata red-team doc cites this rerun log; no tracked test asserts its existence. |
| `docs/CURRENT_RELEASE_BLOCKERS.md` | doc | report_doc | C | — | — |
| `docs/DISTRIBUTION_ARTIFACT_AUDIT.md` | doc | report_doc | B | — | — |
| `docs/EVIDENCE_TIME_CLAIM_REDTEAM.md` | doc | report_doc | B | — | — |
| `docs/INTEGRATION_MANIFEST.md` | doc | report_doc | B | — | — |
| `docs/MS2_PRECURSOR_GAP.md` | doc | report_doc | A | docs/WALL_CLOCK_SCOPE_REDTEAM.md | cross_link: committed WALL_CLOCK_SCOPE_REDTEAM.md points to this gap write-up; not loaded by a test. |
| `docs/REAL_FIXTURE_LZF_PROFILE_ADVERSARIAL.md` | doc | report_doc | A | docs/LZF_MACOS_WHEEL_AVAILABILITY.md | cross_link: committed macOS-wheel availability doc cross-references this report section. |
| `docs/REAL_FIXTURE_PARSER_ADVERSARIAL.md` | doc | report_doc | C | — | — |
| `scripts/check_evidence_freshness.py` | script | helper_script | C | — | — |
| `scripts/download_public_samples.py` | script | helper_script | A | artifacts/ci/current_head_full_suite.log, artifacts/verification/current_head_full_suite.json | absence_note: tracked evidence explicitly records that no such script exists at this HEAD; not a dependency. |
| `tests/test_distribution_path_hygiene.py` | test | later_wave_test | C | — | — |
| `tests/test_evidence_freshness.py` | test | later_wave_test | C | — | — |
| `tests/test_ms2_precursor_claims_guard.py` | test | later_wave_test | C | — | — |
| `tests/test_ms2_precursor_contract_redteam.py` | test | later_wave_test | A | docs/WALL_CLOCK_SCOPE_REDTEAM.md | cross_link: committed WALL_CLOCK_SCOPE_REDTEAM.md lists its nine gap cases; the failing test_gap_* cases are documented open gaps. |
| `tests/test_real_fixture_log_parser_adversarial.py` | test | later_wave_test | C | — | — |

## 3. 残留未跟踪测试定向实测

| 测试文件 | 通过 | 失败 | 跳过 | 错误 | 结果 |
| --- | ---: | ---: | ---: | ---: | --- |
| `tests/test_distribution_path_hygiene.py` | 83 | 0 | 0 | 0 | green |
| `tests/test_evidence_freshness.py` | 16 | 1 | 0 | 0 | red |
| `tests/test_ms2_precursor_claims_guard.py` | 15 | 0 | 0 | 0 | green |
| `tests/test_ms2_precursor_contract_redteam.py` | 14 | 9 | 0 | 0 | red |
| `tests/test_real_fixture_log_parser_adversarial.py` | 24 | 0 | 0 | 0 | green |

## 4. 已修改的跟踪文件（未提交）

以下文件相对 HEAD 被修改；clean detached checkout 回退到 HEAD 已提交版本。`src/` 本轮无未提交源码改动。

| 路径 | 类别 |
| --- | --- |
| `.github/workflows/real-fixtures.yml` | ci |
| `README.md` | doc |
| `docs/AGENT_ROTATION_ROSTER.md` | doc |
| `docs/ALL_REAL_SAMPLES.md` | doc |
| `docs/ARCHITECTURE.md` | doc |
| `docs/CEO_ACCEPTANCE.md` | doc |
| `docs/CI.md` | doc |
| `docs/CLI_TESTING.md` | doc |
| `docs/FORMAT_SUPPORT.md` | doc |
| `docs/GREEN_FULL_MZML_READBACK.md` | doc |
| `docs/HOURLY_RELEASE_EVIDENCE.md` | doc |
| `docs/LINUX.md` | doc |
| `docs/MACOS_CI_REDTEAM.md` | doc |
| `docs/MOONSHOT.md` | doc |
| `docs/OKR.md` | doc |
| `docs/PERFORMANCE_AUDIT.md` | doc |
| `docs/PORTABILITY_AUDIT.md` | doc |
| `docs/REAL_FIXTURE_SKIP_GUARD.md` | doc |
| `docs/RED_TEAM_AUXILIARY.md` | doc |
| `docs/RED_TEAM_TEXT.md` | doc |
| `docs/RED_TEAM_WRITERS.md` | doc |
| `docs/TEST_ISOLATION.md` | doc |
| `docs/VALIDATION.md` | doc |
| `docs/VARIANT_EVIDENCE.md` | doc |
| `logs/real_fixture_ci_rehearsal.log` | log |
| `scripts/check_real_fixture_log.py` | script |
| `tests/test_real_fixture_log_guard.py` | test |
| `tests/test_real_fixture_workflow.py` | test |
| `tests/test_real_samples.py` | test |

## 5. 结论

1. 首轮标记的 DARWIN 静态审计、LZF/L1 通道、ABF 元数据红队、atomic 输出（D4）报告与测试，以及 flock 提升/配对锁源码，均已入 HEAD；定向复测全绿（199 passed）。
2. 未发现跟踪测试或 CI 加载/断言残留未跟踪文件（已对 HEAD 的 `tests/`、`.github/` 检索）；clean detached checkout 只含 HEAD 树、可执行。早先 detached clean worktree 在旧 HEAD 上跑过关键跟踪套件全绿。
3. 残留缺口：后一波次的新红队/对抗测试、配套报告与证据日志/JSON 尚未提交；提交前例行 CI 的 `pytest tests/` 不会收集它们。
4. `green_full_mzml_work/`（大体积 mzML + 提升锁）已被 gitignore，不进入未跟踪清单；属临时工作产物，不应提交。
5. 残留红队失败用例为普通断言（未 xfail），属待修缺口；完整性与全绿是两件事。

