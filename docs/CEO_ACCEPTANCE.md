# CEO 验收报告 — agilent-raw

- 报告版本：0.1.0（**Alpha 开发快照**，非发布候选）
- 验收时间：2026-12-17（Asia/Shanghai）
- 验收环境：Linux x86_64，内核 6.6.95.bck.4-rc6-amd64，glibc 2.35；Python 3.12.11；NumPy 1.26.4；pytest 9.2.0
- 报告性质：独立验收结论。本报告只依据仓库内可复核的源码、测试、fixtures、日志、基准产物与文档；未在本环境执行的事项一律标注「未执行」，不以愿景、静态配置或打包占位替代实测证据。
- 适用边界：本报告覆盖当前工作树快照；并行开发期间源码与测试持续变动，所有计数以对应证据日志/产物的当次捕获为准，复核时必须重跑并更新。

---

## 0. 验收结论

**结论：不予通过发布/完成声明。** 当前为 Alpha 并行开发快照，测试套件未全绿，存在 18 项登记的开放阻断项（见 [§12](#12-开放阻断项与下一步)）；任一项开放阻断未关闭前，不具备「功能完成」「可发布」「跨平台验证通过」的声明条件。

已核实的事实分级：

| 维度 | 结论 | 证据 |
| --- | --- | --- |
| 公共数据模型、异常分类、读取/写入协议骨架 | 部分具备；核心懒加载委派用例当次失败 | [tests/test_core_api.py](../tests/test_core_api.py)、[src/agilent_raw/models.py](../src/agilent_raw/models.py)、[INTERFACE_CONTRACT.md](../INTERFACE_CONTRACT.md) |
| 三类读取路径（自研 ChemStation、OpenARaw 适配、rainbow 适配）与 `.ch` 辅助通道 | 代码在位；默认路由、通道选择与拒绝路径存在未关闭失败 | [src/agilent_raw/registry.py](../src/agilent_raw/registry.py)、[src/agilent_raw/readers/](../src/agilent_raw/readers/)、[docs/BLOCKERS.md](../docs/BLOCKERS.md) |
| 写出格式（mzML、MS1/MS2/MGF/MSP/CSV、ABF1） | 写入器组件测试大体在位；当次有 1 条 mzML writer 用例失败，部分红队 writer 用例仍 xfail/xpass 待清标记 | [src/agilent_raw/writers/](../src/agilent_raw/writers/)、[docs/FORMAT_SUPPORT.md](FORMAT_SUPPORT.md) |
| 真实样本逐点一致性 | 仅 `amber.D` 单变体有独立回读证据；其余 fixture 的 golden 比对当次未通过 | [artifacts/verification/amber_evidence.json](../artifacts/verification/amber_evidence.json)、[tests/test_real_samples.py](../tests/test_real_samples.py) |
| Linux 实跑 | 兼容套件 18 passed 有日志；全量套件仍有失败项 | [logs/linux_compat_20261217_174510.log](../logs/linux_compat_20261217_174510.log)、[logs/acceptance_full_suite_20261217.log](../logs/acceptance_full_suite_20261217.log) |
| macOS 执行 | **未执行**；仅有 YAML/源码静态检查，无任何 darwin 真实运行记录 | [docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md)、[docs/CI.md](CI.md)、[tests/test_ci_workflow.py](../tests/test_ci_workflow.py) |
| 性能 | 有一份 orange.D 单次 warm-cache 解码基准；写出基准阻断中；**100× 吞吐未测量、未达成** | [artifacts/verification/bench_orange_20261217.json](../artifacts/verification/bench_orange_20261217.json)、[benchmarks/bench_decode.py](../benchmarks/bench_decode.py) |
| 打包 | PEP 517 配置与本地构建/隔离冒烟曾在 `/tmp` 副本中验证；仓库内无归档的冒烟通过记录 | [pyproject.toml](../pyproject.toml)、[MANIFEST.in](../MANIFEST.in)、[docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md) §2.2 |
| 版本控制 | HEAD `805e47f`，3 个提交；工作树仍有未跟踪/已修改条目，未跟踪文件不能记为已交付 | [§11 Git 与许可证](#11-git-与许可证) |

---

## 1. 验收依据与仓库内证据索引

| 类别 | 位置 |
| --- | --- |
| 集成契约 | [INTERFACE_CONTRACT.md](../INTERFACE_CONTRACT.md) v0.1 |
| 目标与判定规则 | [docs/OKR.md](OKR.md)；证据台账 [docs/OKR_EVIDENCE.md](OKR_EVIDENCE.md) |
| 开放阻断项 | [docs/BLOCKERS.md](BLOCKERS.md)（B01–B18） |
| 格式覆盖边界 | [docs/FORMAT_SUPPORT.md](FORMAT_SUPPORT.md) |
| 平台/CI 审计 | [docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md)、[docs/CI.md](CI.md) |
| Linux 兼容说明 | [docs/LINUX.md](LINUX.md) |
| CLI 测试说明 | [docs/CLI_TESTING.md](CLI_TESTING.md) |
| ABF 写出说明 | [docs/ABF.md](ABF.md) |
| 架构 | [docs/ARCHITECTURE.md](ARCHITECTURE.md) |
| 故障排查与已知未通过项 | [docs/TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| 源码 | [src/agilent_raw/](../src/agilent_raw/) |
| 测试 | [tests/](../tests/) |
| 基准 | [benchmarks/](../benchmarks/) |
| 已提交 fixtures | [tests/fixtures/](../tests/fixtures/)（来源说明 [tests/fixtures/README.md](../tests/fixtures/README.md)） |
| 实测证据产物 | [artifacts/verification/](../artifacts/verification/)、[logs/](../logs/)、[docs/evidence/](evidence/) |

---

## 2. 已验证能力（逐项证据与边界）

> 状态口径沿用 [docs/OKR.md](OKR.md) §0：✅ 当次证据满足判定；🟡 骨架/局部路径有证据但存在未关闭失败；🔴 当次实测失败或无证据；⚪ 未启动。

### 2.1 公共数据模型与读取/写入协议 — 🟡

- **已核实**：`Spectrum`、`Chromatogram`、`RunMetadata`、`ConversionResult` 四个数据类在位；RT 字段按秒约定；m/z 与强度为一维 float64 等长数组；异常类型 `AgilentRawError` / `UnsupportedFormatError` / `FormatError` / `DependencyError` 在位；读取器实现 `metadata` / `iter_spectra` / `iter_chromatograms` / `close` 与上下文管理器、可迭代协议。
- 证据：[src/agilent_raw/models.py](../src/agilent_raw/models.py)、[src/agilent_raw/base.py](../src/agilent_raw/base.py)、[src/agilent_raw/exceptions.py](../src/agilent_raw/exceptions.py)、[tests/test_core_api.py](../tests/test_core_api.py)；契约字段表见 [INTERFACE_CONTRACT.md](../INTERFACE_CONTRACT.md)。
- **未关闭边界**：当次全量套件中 `tests/test_core_api.py::test_convert_is_lazy_delegation` 失败（核心包懒加载委派/包属性与子模块冲突，对应阻断 B01）。详见 [logs/acceptance_full_suite_20261217.log](../logs/acceptance_full_suite_20261217.log)。

### 2.2 读取路径分层与后端回退 — 🟡

- **已核实**：`open_raw` 按容器布局探测、惰性注册读取器；三条 MS 读取路径与辅助通道读取器均有源码与组件测试：
  - 自研 legacy ChemStation `.ms` / `MSD1.MS`：[src/agilent_raw/readers/chemstation_ms.py](../src/agilent_raw/readers/chemstation_ms.py)、[tests/test_chemstation_ms.py](../tests/test_chemstation_ms.py)
  - OpenARaw 适配：[src/agilent_raw/readers/masshunter_openaraw.py](../src/agilent_raw/readers/masshunter_openaraw.py)
  - rainbow-api 适配：[src/agilent_raw/readers/masshunter_rainbow.py](../src/agilent_raw/readers/masshunter_rainbow.py)、[tests/test_masshunter_rainbow.py](../tests/test_masshunter_rainbow.py)
  - `.ch` / `.uv` 辅助通道：[src/agilent_raw/readers/auxiliary.py](../src/agilent_raw/readers/auxiliary.py)、[tests/test_auxiliary.py](../tests/test_auxiliary.py)
  - 注册表与路由：[src/agilent_raw/registry.py](../src/agilent_raw/registry.py)、[tests/test_integration_regressions.py](../tests/test_integration_regressions.py)
- **未关闭边界**：默认 `open_raw` 在 copper/gold 上的双通道选择计数错误（B02/B03）；坏 magic、截断 `MSPeak.bin`、数组不等长等拒绝路径用例当次失败（B16/B17/B18）；回退决策与实际后端标识在所有路径上尚未完全可观测。清单与探针观察见 [docs/OKR_EVIDENCE.md](OKR_EVIDENCE.md) §3、[docs/BLOCKERS.md](BLOCKERS.md)。

### 2.3 写出格式 — 🟡

- **已核实（组件层）**：mzML 流式逐条写出并携带 PSI-MS CV 术语；文本峰表 MS1 / MS2 / MGF / MSP / CSV；ABF1 多通道色谱导出。写入器源码：[src/agilent_raw/writers/mzml.py](../src/agilent_raw/writers/mzml.py)、[src/agilent_raw/writers/text.py](../src/agilent_raw/writers/text.py)、[src/agilent_raw/writers/abf.py](../src/agilent_raw/writers/abf.py)；组件测试：[tests/test_mzml_writer.py](../tests/test_mzml_writer.py)、[tests/test_text_writers.py](../tests/test_text_writers.py)、[tests/test_abf_writer.py](../tests/test_abf_writer.py)。
- ABF 边界（仅 ABF1、最多 16 通道、谱图转 ABF 明确拒绝、非等间隔网格拒绝）：[docs/ABF.md](ABF.md)、[docs/FORMAT_SUPPORT.md](FORMAT_SUPPORT.md)。
- **未关闭边界**：当次日志中 `test_mzml_writer.py::test_empty_spectrum_arrays` 失败；红队 writer F1（非有限/负 m/z）、F3（scanList 组合术语）、F4（空谱图二进制数组）、F5（MS2 activation）当次记为 XPASS（行为已放行，但 xfail 标记尚未移除，不计为正式闭环），F2（不可 seek 流计数）仍为 XFAIL；pymzml 独立逐点回读尚未进入套件主路径；文本格式未经独立参考读法对拍。详见 [tests/test_redteam_writers.py](../tests/test_redteam_writers.py)、[logs/acceptance_full_suite_20261217.log](../logs/acceptance_full_suite_20261217.log)。

### 2.4 CLI 表面 — 🟡

- **已核实**：`info` / `convert` / `formats` 子命令在位；退出码与 stdout/stderr 分流、缺输入不产半成品、未授权覆盖不截断原文件等约定有测试锁定；模块入口 `python -m agilent_raw` 与打包控制台脚本 `agilent-raw` 均在元数据中声明。
- 证据：[src/agilent_raw/cli.py](../src/agilent_raw/cli.py)、[src/agilent_raw/__main__.py](../src/agilent_raw/__main__.py)、[tests/test_cli.py](../tests/test_cli.py)、[tests/test_cli_e2e.py](../tests/test_cli_e2e.py)、[docs/CLI_TESTING.md](CLI_TESTING.md) §3 退出码表。
- **未关闭边界**：当次套件中存在文档/解析器子命令一致性用例失败（`test_docs_license.py::test_cli_subcommands_match_parser`）；控制台脚本接线的最终复验以 wheel 冒烟为准（见 §2.5）。早期快照记录过 option 转发/help/overwrite 断言失败，复核以最新套件为准。

### 2.5 打包与可复现构建 — 🟡

- **已核实**：PEP 517 / PEP 621 src-layout 配置在位；核心依赖 `numpy>=1.26,<3`；可选 extras（`masshunter` / `rainbow` / `lzf` / `validation` / `notebook` / `all`）与 Python 版本标记在位；setuptools 发现规则、license-files、sdist/wheel 排除规则在位。
- 证据：[pyproject.toml](../pyproject.toml)、[MANIFEST.in](../MANIFEST.in)、[tests/test_packaging.py](../tests/test_packaging.py)。
- **实测记录**：Linux 沙箱的 `/tmp` 副本中曾完成 wheel/sdist 构建、隔离 venv 安装、`import agilent_raw` 与两条 CLI 入口冒烟（退出码 0），记录于 [docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md) §2.2。仓库内 `dist/` 当前为空，**未归档本次验收的隔离环境冒烟通过记录**；CI 构建步骤是否在 Actions 通过，无证据。

### 2.6 CI 静态配置 — 🟡（仅静态，非实跑）

- **已核实**：工作流 YAML 声明 `ubuntu-latest` + `macos-latest` 矩阵、Python 3.10/3.12/3.13；常规 push/PR 不下载样本、不引用 secrets；大语料作业仅 `workflow_dispatch` 手动触发。静态结构由 [tests/test_ci_workflow.py](../tests/test_ci_workflow.py) 用 PyYAML 解析断言。
- 证据：[.github/workflows/ci.yml](../.github/workflows/ci.yml)、[docs/CI.md](CI.md)。
- **边界**：本地环境无法启动 macOS runner；本项是静态配置核查，**不构成任何平台的 CI 实跑通过证据**（见 §8）。

---

## 3. 真实样本：数量、scans 与 peaks

### 3.1 已提交仓库的受控 fixtures（4 个）

来源：rainbow-api 公开测试语料上游提交 `64d45b034f74b3f004f6419ca54057178a37a2f2`，LGPL-3.0-or-later；数据是否可再分发尚未单独取得授权，仅作内部测试，不进入 sdist/wheel。来源说明：[tests/fixtures/README.md](../tests/fixtures/README.md)。

| Fixture | 格式族 | 扫描数（证据口径） | 峰数（证据口径） | 当次状态 | 证据 |
| --- | --- | --- | --- | --- | --- |
| `amber.D` | MassHunter profile（Q-TOF 切片） | 500 scans | 103000 peaks | 单变体独立回读证据通过；全量顺序下 golden 生命周期用例失败（B11） | [artifacts/verification/amber_evidence.json](../artifacts/verification/amber_evidence.json) |
| `orange.D` | ChemStation legacy LC-MS `MSD1.MS` + ELSD `.ch` | 469 scans | 282512 peaks（agilent raw-pairs 口径）；rainbow 二值化网格口径 248409，两者峰口径不可逐点比较 | 自研解码器可开；首非零峰 m/z 与参考不符（B08）；mzML roundtrip 当次失败 | [artifacts/verification/bench_orange_20261217.json](../artifacts/verification/bench_orange_20261217.json)、[tests/golden_manifest.json](../tests/golden_manifest.json) |
| `copper.D` | MassHunter centroid | 清单未捕获参考扫描数（rainbow 状态记 `blocked_dependency`） | 未捕获 | 默认路由双通道选择计数错误（B02）；golden/回归用例当次失败 | [tests/golden_manifest.json](../tests/golden_manifest.json)、[docs/OKR_EVIDENCE.md](OKR_EVIDENCE.md) §3 |
| `gold.D` | MassHunter centroid | 清单未捕获参考扫描数 | 未捕获 | 同 copper（B03） | 同上 |

### 3.2 Manifest 外部样本矩阵

- [tests/golden_manifest.json](../tests/golden_manifest.json) 登记 13 个样本条目；参考后端 rainbow 1.10.0 @ `64d45b0`；每条记录 RT 范围、TIC 极值/总和、首非零峰与容差（`mz_atol_da` / `mz_rtol` / `intensity_rtol` / `rt_sec_atol`）。
- 定位、sha256/size 校验、default/全量分级、下载开关默认关闭等机制由 [tests/test_real_samples.py](../tests/test_real_samples.py) 实现。
- **边界**：仓库内只提交 §3.1 的 4 个切片；清单中其余条目（yellow GC-MS Scan/SIM、green 大包、cyan/magenta/silver、bronze/brown/pink/red 等）依赖仓库外挂载语料，本次验收环境挂载于 `/tmp/agilent-rainbow-verify/tests/inputs`，**不在版本控制内**。yellow Scan/SIM 通道语义过滤未闭环（B09/B10）；silver 出现原生强度 -1，基线校正与解码错误的判定待定（B14）。
- fixtures 均为真实采集的缩减切片 / m/z 窗口，不是完整原始运行；通过这些切片不等于覆盖所有仪器与固件变体（[tests/golden_manifest.json](../tests/golden_manifest.json) `provenance.caveats`、[docs/FORMAT_SUPPORT.md](FORMAT_SUPPORT.md) 读取侧限制）。

### 3.3 amber.D 单变体记录性证据（可复跑）

复跑命令：

```bash
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
PYTHONPATH=src python3 scripts/verify_amber_evidence.py
```

- 脚本：[scripts/verify_amber_evidence.py](../scripts/verify_amber_evidence.py)；产物：[artifacts/verification/amber_evidence.json](../artifacts/verification/amber_evidence.json)、[artifacts/verification/amber.mzML](../artifacts/verification/amber.mzML)。
- JSON 记录（本次验收已复跑复核，`all_checks_passed: true`）：
  - 扫描数 `scan_count = 500`；峰数 `peak_count = 103000`。
  - 适配器与直接 rainbow 读取逐点相等：`adapter_equals_direct_rainbow_for_every_point = true`。
  - 独立回读解析器：`pyteomics`；mzML 往返逐点相等：`mzml_roundtrip_equals_source_for_every_point = true`。
  - 科学载荷 SHA-256：`ee55fe7682dcf30e52a1f0028614223c6eebe2178d823a1903e84ed5b52d941f`。
  - `MSScan.bin` SHA-256：`f60c1647469b64fb5f241fa4ae69002f8d9476f8b2751a803054e542df100859`。
  - 回写 mzML：写出谱图 500、回读谱图 500、回读峰 103000；mzML 文件字节数与文件 SHA-256 以 JSON 当次记录为准（文件含写出时元数据，逐轮重建后文件哈希可能变化；科学载荷摘要 `scientific_payload_sha256` 稳定）。
  - 用时见 JSON 内 `elapsed_seconds`，随机器与负载波动，不作为吞吐结论。
- **适用边界（脚本 `scope_note` 原文要点）**：该证据只证明该 fixture 上的样本身份、适配器透明性与无损 mzML 转换；**不证明对所有 Agilent 变体的科学正确性**，也不替代 Agilent BioConfirm 级别的真值考核。该结论为单变体证据，不能外推到 copper/gold/orange 或其他仪器/固件。

---

## 4. 数值一致性

### 4.1 已验证

- **amber.D 单变体**：适配器数组与直接 rainbow `scan(i)` 在每条谱图的 m/z、强度、RT 上逐点相等；导出 mzML 后经 pyteomics 独立回读，数组与 RT 逐点相等；载荷摘要 SHA-256 前后一致。证据：[artifacts/verification/amber_evidence.json](../artifacts/verification/amber_evidence.json)。
- **清单参考口径**：golden 断言覆盖扫描数、RT 首/尾、首非零峰、TIC 最大值/总和/极值索引，容差出处见 [tests/golden_manifest.json](../tests/golden_manifest.json)。
- **rainbow 快照漂移检查**：`test_rainbow_oracle_matches_manifest_snapshot` 对挂载语料中 rainbow 可解析条目复核扫描数与首尾 RT，当次通过（见 [tests/test_real_samples.py](../tests/test_real_samples.py)）。
- **ChemStation 探针对拍**：[docs/evidence/chemstation_scientific_audit_20261217.log](evidence/chemstation_scientific_audit_20261217.log) 记录 orange 469、yellow Scan 1307 / SIM 1309、green MSD1 147192 的扫描数、RT、TIC 与 rainbow 参考逐名义 bin 对拍，`rel>5%=0`；该探针不替代自动化 golden 套件，yellow 交织通道语义的正式断言仍属开放阻断 B09/B10。

### 4.2 未验证 / 当次失败

- **全谱逐点 `allclose` 尚未在自动化套件中普适化**：现有断言以扫描数、RT、首峰与 TIC 聚合为主；MS2 前体 m/z、电荷、碰撞能、activation/analyzer 字段级一致性未闭环。证据与缺口：[docs/OKR_EVIDENCE.md](OKR_EVIDENCE.md) §5 KR3.1。
- **orange.D**：首非零峰 m/z 150.2 vs 参考 150.0，超出 `mz_atol_da = 0.002`；原生 ChemStation 扫描轴为降序，排序与强度配对问题在修（B08）。
- **yellow.D**：`data.ms` / `dataSim.ms` 把 2616 条交织记录（1307 Scan + 1309 SIM）与单一通道参考比对，通道语义过滤未闭环（B09/B10）。
- **silver.D**：谱图 174 出现强度 -1，是基线校正信号还是解码错误尚无证据结论；未允许裁剪或强制取正（B14）。
- **copper/gold**：profile 与 centroid 通道被同时选取，扫描计数与独立逐扫描 m/z 轴参考不符（B02/B03）。

---

## 5. 独立回读

### 5.1 已验证

- amber.D 的 mzML 产物经 **pyteomics**（非本仓 writer）回读：500 谱图 / 103000 峰，m/z、强度、RT 与源数组逐点相等。证据：[artifacts/verification/amber_evidence.json](../artifacts/verification/amber_evidence.json)、[scripts/verify_amber_evidence.py](../scripts/verify_amber_evidence.py)。

### 5.2 未闭环边界

- 自动化套件的 mzML 回读主路径仍是仓内自实现 XML/二进制 helper（[tests/test_real_samples.py](../tests/test_real_samples.py) `_read_mzml_summary`、[tests/test_mzml_writer.py](../tests/test_mzml_writer.py)）；pymzml / pyteomics 尚未进入套件主回读断言。
- 更早快照曾出现 mzML 经 pymzml 逐点回读（zlib-32 / zlib-64 / none-32 / none-64）失败；当次验收日志中该组未再列为失败用例，但独立回读仍未纳入主路径断言，状态以重跑日志为准。
- 文本格式（MS1/MS2/MGF/MSP/CSV）尚未经独立参考读法对拍。
- 按基准规则，writer 回读未闭环前不发布写出吞吐（[benchmarks/README.md](../benchmarks/README.md) §Current status）。

---

## 6. 性能实测与 100× 边界

### 6.1 已执行的解码基准（单次、warm cache、单 fixture）

产物：[artifacts/verification/bench_orange_20261217.json](../artifacts/verification/bench_orange_20261217.json)；脚本：[benchmarks/bench_decode.py](../benchmarks/bench_decode.py)。环境：Python 3.12.11、Linux x86_64、NumPy 1.26.4、2 vCPU、warm cache、`--runs 1`。

| 后端 | 状态 | scans | peaks | open_s | decode_s | spectra/s | peaks/s | peak RSS | 峰口径 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `agilent`（本项目契约读取器） | ok | 469 | 282512 | 0.0432 | 0.0669 | 7006.7 | 4,220,662.6 | 25.15 MB | raw-pairs |
| `rainbow`（参考读取器） | ok | 469 | 248409 | 0.1281 | 0.0119 | 39450.2 | 20,895,088.3 | 28.01 MB | binned-grid-nonzero |
| `openaraw` | blocked | — | — | — | — | — | — | — | 原因：`AcqData directory not found`（orange 为 legacy ChemStation，非其覆盖范围） |

- 合成 smoke：120 scans / 12598 peaks，`provisional: true`，只测管线装配，**不得引用为厂商文件吞吐**（基准公平规则见 [benchmarks/bench_decode.py](../benchmarks/bench_decode.py) 头部注释）。
- 对比口径限制：rainbow 默认把 m/z 归入 1 Da 网格，峰数与 raw-pairs 不可逐点比较；上表为单 fixture、单次、warm-cache 读数，不能外推为跨样本吞吐结论。
- 写出基准 [benchmarks/bench_write.py](../benchmarks/bench_write.py) 在 writer 回读闭环前记录各写出后端 `blocked`，不产生写出文件、不发布写吞吐。

### 6.2 100× 吞吐：未测量、未达成

- 仓库内不存在 100× speedup 的宣称或历史基线（已核对 [docs/OKR.md](OKR.md) KR4.4、[docs/TROUBLESHOOTING.md](TROUBLESHOOTING.md) 性能节）。
- **100× 仅为远期 stretch，不是承诺 KR**：在写明基线对象（后端、版本、样本、指标）并按 §6.1 方法学复测之前，任何材料不得出现 100× 承诺。本次验收未观察到相对参考后端的 100× 领先；上表单轮读数中本项目解码阶段慢于 rainbow 参考后端，且峰口径不同，不构成倍率结论。
- 冷缓存吞吐未测（需要 root 丢弃页缓存）；无历史机器/后端版本登记的吞吐基线。

---

## 7. Linux 实测

- 兼容套件：[scripts/test_linux.sh](../scripts/test_linux.sh)、[tests/test_linux_compat.py](../tests/test_linux_compat.py)；日志 [logs/linux_compat_20261217_174510.log](../logs/linux_compat_20261217_174510.log)：**18 passed**（0 failed，0 skipped，1.90 s）。覆盖 POSIX 平台/版本、大小写与路径分隔符、pathlib、fd 释放、mmap 读写与私有映射、流式读取/写入内存边界、3.10 语法、无 Windows-only 导入、NumPy 版本与可选依赖诊断。
- 环境快照：内核 `6.6.95.bck.4-rc6-amd64`、Python 3.12.11、numpy 1.26.4、pytest 9.2.0、psutil 7.2.2；见 [docs/LINUX.md](LINUX.md) §3 与上述日志。
- 全量套件在同一 Linux 环境的当次结果见 §10；失败项归类到所属 reader/writer/CLI/红队方向，**不记为 Linux 平台兼容问题**。
- 未覆盖：Linux arm64 未实跑；NumPy 2.x 下全套行为未复跑（新鲜 venv 曾解析到 numpy 2.5.5，仅做导入/CLI 冒烟）。证据：[docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md) §2.4、R-5。

---

## 8. macOS 与 CI 边界（静态配置，非实跑）

- **macOS：未执行。** 本地开发环境无法启动 darwin runner；无任何 macOS 真实运行记录（安装、测试、构建、wheel 安装、CLI 行为、mmap/fd 一致性、大小写敏感卷探测）。证据分级与待回填清单：[docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md) §1、§5；[docs/CI.md](CI.md) §Static verification boundary。
- CI 工作流中 `macos-latest` 仅是 YAML 矩阵条目；静态断言见 [tests/test_ci_workflow.py](../tests/test_ci_workflow.py)。**没有证据表明 Actions 上的 macOS job 已成功跑过**；不得仅凭矩阵条目宣称 macOS 支持。
- 静态审计发现的跨平台风险（未在真机验证）：ABF1 写入侧 struct 格式串缺小端前缀（R-1，中）；rainbow-api 1.10.0 无 macOS x86_64 / Linux aarch64 wheel，python-lzf 全平台仅 sdist（R-2，中）；注册表与读者 `AcqData` 大小写复查不一致（R-3，低）；常规 CI 不装后端 extra（R-4，低）。见 [docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md) §3、§4。
- Windows 不在契约目标平台内，未做适配与测试（[docs/FORMAT_SUPPORT.md](FORMAT_SUPPORT.md) 明确不支持项）。

---

## 9. 限制与未覆盖清单

1. **样本为缩减切片**：已提交 fixtures 是真实采集的子集 / m/z 窗口；GC-MS/SIM、ICP-MS、DAD、CAD/ELSD/RID 等变体缺真实样本闭环。
2. **逐点科学一致性**：除 amber 单变体外，未取得全谱数组逐点对拍证据；MS2 前体/电荷/碰撞能字段未对拍。
3. **独立回读未入套件主路径**：套件回读以仓内 helper 为主；pymzml/pyteomics 独立读法尚未进入主路径断言；文本格式未对拍。
4. **红队拒绝路径未全绿**：坏 magic、截断载荷、数组不等长、非有限/负 m/z、越界长度字段的内存上限等用例仍有失败或 xfail。
5. **平台覆盖**：仅 Linux x86_64 实跑；macOS 未执行；Windows 不在范围；Linux arm64、NumPy 2.x 未复跑。
6. **性能证据有限**：单 fixture、单次、warm-cache；无冷缓存、无历史基线；写出吞吐按规则未发布；100× 未测量。
7. **打包证据不完整**：仓库内无归档的隔离 venv 冒烟通过记录；CI 构建/CLI 冒烟在 Actions 的通过情况无证据。
8. **Notebook**：[notebooks/quickstart.ipynb](../notebooks/quickstart.ipynb) 文件存在；本次验收**未执行其 kernel 复核**，不作为测试正确性证据。
9. **定时/推送自动化未实现**：小时级校验脚本为手动入口；VM 内无 cron 守护进程、无用户 crontab、无推送通道配置；无人值守循环或群消息推送未实现。证据：[docs/HOURLY_OPERATIONS.md](HOURLY_OPERATIONS.md) §Scheduling feasibility。
10. **外部大语料**：`large-corpus` 作业仅 `workflow_dispatch` 手动触发；夹具 URL/校验和来自运行时 secrets/vars，常规 CI 不下载样本。

---

## 10. 测试命令与结果

### 10.1 本次验收执行的命令

```bash
# 全量套件（src/ 布局，未安装）
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
PYTHONPATH=src python3 -m pytest -q

# Linux 兼容套件
bash scripts/test_linux.sh
# 等价：PYTHONPATH=src python3 -m pytest -v tests/test_linux_compat.py

# amber 单变体独立证据复跑
PYTHONPATH=src python3 scripts/verify_amber_evidence.py

# 解码基准（orange.D）
PYTHONPATH=src python3 benchmarks/bench_decode.py \
  --fixture tests/fixtures/orange.D --runs 1 \
  --json-out artifacts/verification/bench_orange_20261217.json
```

### 10.2 当次结果登记

| 运行 | 结果 | 日志 / 产物 |
| --- | --- | --- |
| 全量套件（2026-12-17 当次捕获） | **578 passed / 26 failed / 4 skipped**；7 xfailed，6 xpassed；1 warning；用时 105.24 s | [logs/acceptance_full_suite_20261217.log](../logs/acceptance_full_suite_20261217.log) |
| Linux 兼容套件 | **18 passed**（0 failed，0 skipped） | [logs/linux_compat_20261217_174510.log](../logs/linux_compat_20261217_174510.log) |
| amber 证据脚本 | `all_checks_passed: true`；500 谱 / 103000 峰 | [artifacts/verification/amber_evidence.json](../artifacts/verification/amber_evidence.json) |
| orange 解码基准 | agilent / rainbow ok；openaraw blocked（格式范围不匹配） | [artifacts/verification/bench_orange_20261217.json](../artifacts/verification/bench_orange_20261217.json) |

### 10.3 全量套件失败清单（当次，26 项）

失败用例与阻断项对应关系见 [docs/BLOCKERS.md](BLOCKERS.md) 与 [docs/OKR_EVIDENCE.md](OKR_EVIDENCE.md) §2.1；摘要：

- 核心/懒加载委派：`test_core_api.py::test_convert_is_lazy_delegation`（B01）。
- MassHunter 解码与回退：`test_masshunter_rainbow.py::test_missing_backend_raises_dependency_error`、`test_real_amber_profile_bundle`；`test_redteam_binary.py` 两条 real bundle 打开、copper 回退、元数据扫描数；`test_redteam_core.py` copper/amber 回退、reader option 转发、ABF 派生 TIC 缺 RT。
- 真实样本 golden：yellow `data.ms` / `dataSim.ms`（B09/B10）；amber/cyan/magenta 生命周期（B11/B12/B13）；orange/amber mzML roundtrip 当次失败。
- 辅助通道：`test_redteam_auxiliary.py` 三条通道回归（空 ylabel、orange ELSD、yellow FID）。
- writer / 文档：`test_mzml_writer.py::test_empty_spectrum_arrays`；`test_redteam_text.py` 调用方流不关闭、空迭代返回 0；`test_docs_license.py` 两条 fixture 归属与 CLI 子命令一致性。
- 说明：当次日志中 `test_redteam_writers.py` 无失败用例；pymzml 逐点回读缺口在更早快照出现过，复核以最新日志为准。

> 计数随并行修复变动；复核时以重跑后的日志为准，不得沿用本快照数字宣称套件通过。

### 10.4 归档历史基线（仅趋势参照，不代表当前状态）

| 日志 / 产物 | 登记计数 | 说明 |
| --- | --- | --- |
| [logs/full_suite_20261217_174406.log](../logs/full_suite_20261217_174406.log) | 125 passed, 8 failed | [docs/LINUX.md](LINUX.md) §3 引用的早期快照 |
| [docs/evidence/chemstation_scientific_audit_20261217.log](evidence/chemstation_scientific_audit_20261217.log) | orange 469 scans、yellow Scan 1307 / SIM 1309、green MSD1 147192 与 rainbow 参考逐名义 bin 对拍，`rel>5%=0` | 独立探针记录；不替代自动化 golden 套件 |
| [docs/evidence/redteam_auxiliary_suite_20261217.log](evidence/redteam_auxiliary_suite_20261217.log) | 30 passed, 3 failed | 辅助通道红队回归（空 ylabel / orange ELSD / yellow FID） |
| [docs/evidence/redteam_text_suite_20261217.log](evidence/redteam_text_suite_20261217.log) | 58 passed, 4 xfailed | 文本写出红队；4 项登记为已知缺口 |
| [docs/evidence/redteam_auxiliary_probe_20261217.log](evidence/redteam_auxiliary_probe_20261217.log) | brown/pink 216/112 通道无 mismatch；orange/yellow 辅助通道空 ylabel 报错 | 辅助通道探针记录 |

---

## 11. Git 与许可证

### 11.1 版本控制状态（本次观察）

- HEAD：`805e47f`；提交历史 3 条：
  - `805e47f fix: preserve lazy convert delegation and add ABF resampling CLI`
  - `d975fd9 fix: stabilize public convert and reader contracts`
  - `97728e1 chore: establish integration contract and real validation corpus`
- 跟踪文件 70 个；工作树有 48 个已修改/未跟踪条目（含新增 `src/`、`tests/`、`benchmarks/`、`docs/`、`notebooks/`、`artifacts/`、`scripts/`、`.github/` 等）。
- **边界**：未跟踪的工作区文件不能记为已交付；远程配置、推送与入库整理由发布/集成负责人处理，本报告不操作远端。证据：`git ls-files`、`git status --short`、`git log --oneline`（复核命令在仓库根执行）。

### 11.2 许可证与归属

- 本项目源码：MIT License，见 [LICENSE](../LICENSE)（Copyright 2026 agilent-raw contributors）。
- 第三方归属：[NOTICE.md](../NOTICE.md) — OpenARaw（Apache-2.0）、rainbow-api（LGPL-3.0-or-later，经公共 Python API 使用，未 vendoring Rust 代码）、验证库 pymzml（MIT）/ pyteomics（Apache-2.0）/ pyabf（MIT）。
- fixtures：来自 rainbow 公开语料，LGPL-3.0-or-later 代码归属；**数据本身的再分发授权未单独厘清**，仅作内部测试并排除出 sdist/wheel（[tests/fixtures/README.md](../tests/fixtures/README.md)、[MANIFEST.in](../MANIFEST.in)）。公开发布前需完成样本许可审查或替换为已清理的合成样本。
- 仓库不含 Agilent 专有 DLL、SDK、可执行程序或厂商二进制 blob；`.research/` 已 gitignore，仅作本地参考，不构成发布物。
- 已知归属缺口：`python-lzf` extra 在 NOTICE 中未单列条目（登记为 xfail，见 [tests/test_docs_license.py](../tests/test_docs_license.py)）。

---

## 12. 开放阻断项与下一步

### 12.1 开放阻断项（[docs/BLOCKERS.md](BLOCKERS.md)）

B01–B18 共 18 行；关闭协议：在集成提交上复现 → 最小科学正确修复 → 聚焦测试 + 独立红队 + 真实样本端到端 + 全量套件通过 → 登记提交哈希与计数。**任一行未关闭，均阻止完成声明。**

| 阻断 | 问题摘要 | 归属方向 | 状态 |
| --- | --- | --- | --- |
| B01 | `convert` 包属性/子模块懒加载委派冲突 | Integrator | 修复已应用，回归待复跑 |
| B02 | copper.D 双通道选择，扫描数应为 4 | MassHunter 加固 | Open |
| B03 | gold.D 双通道选择，扫描数应为 3 | MassHunter 加固 | Open |
| B04 | mzML 非有限校验停在模型构造层 | mzML writer | Open |
| B05 | mzML 畸形长度校验停在模型层 | mzML writer | Open |
| B06 | 打包依赖扫描被文本提及误触发 | 发布工程 | Open |
| B07 | 打包归档扫描被 `.research` 文本误触发 | 发布工程 | Open |
| B08 | orange.D 首峰 m/z 与轴降序排序 | ChemStation 实现 | 参数排序已应用，回归待复跑 |
| B09 | yellow `data.ms` Scan/SIM 交织通道语义 | ChemStation 实现 | Open |
| B10 | yellow `dataSim.ms` SIM 通道过滤 | ChemStation 实现 | Open |
| B11 | amber 色谱图在 `close()` 后读取 | Golden 测试生命周期 | Open |
| B12 | cyan 同生命周期问题 | Golden 测试生命周期 | Open |
| B13 | magenta 同生命周期问题 | Golden 测试生命周期 | Open |
| B14 | silver 原生强度 -1 基线/解码判定 | Golden 测试 / 格式专家 | Open |
| B15 | amber mzML 转换 `'module' object is not callable` | Integrator | 修复已应用，回归待复跑 |
| B16 | 损坏 `MSScan.bin` magic 被放行 | MassHunter 加固 | Open |
| B17 | 截断 `MSPeak.bin` 被放行 | MassHunter 加固 | Open |
| B18 | 数组长度错误文案不符合同一长度约定 | MassHunter 加固 | Open |

### 12.2 建议的下一步（按优先级）

1. 关闭 B01/B15 后在全量默认顺序下复跑核心与 amber 端到端，确认懒加载委派与 convert 调用恢复。
2. 修复 B02/B03 双通道选择，使 copper/gold 扫描数与独立 rainbow `scan(i)` 逐点对上。
3. 修复 B08 轴排序与强度配对，使 orange golden 首峰/全谱通过；闭环 B09/B10 Scan/SIM 过滤。
4. 闭环 B11–B13 reader 生命周期（色谱图在 close 前读取）；对 B14 取得基线校正或解码错误的证据结论，不裁剪数据。
5. 加固 B16/B17/B18 二进制拒绝路径；补齐越界长度字段的内存上限断言。
6. 将 pymzml/pyteomics 独立回读纳入套件主路径；文本格式接参考读法对拍；回读闭环前保持写出基准阻断。
7. 在 GitHub Actions 取得至少一次 macOS 矩阵真实运行记录并回填 [docs/PORTABILITY_AUDIT.md](PORTABILITY_AUDIT.md) §5。
8. 补齐打包隔离冒烟归档记录；完成 fixtures 数据再分发许可审查；未跟踪实现/测试/证据随提交入库。
9. 100× stretch：先定义基线对象/版本/样本/指标，再在公平基准方法学下复测；在此之前不写入任何倍率承诺。

### 12.3 本次验收未执行的事项（明确登记）

- macOS / Windows 任何真实执行；Actions 上的 CI 实跑结果。
- 冷缓存性能基准、写出吞吐基准、跨样本倍率对比。
- Notebook kernel 执行复核；CHANGELOG / 版本 tag / CITATION（由发布负责人负责）。
- 远程仓库配置、推送与发布（由集成/发布负责人处理）。
- Agilent BioConfirm 级别真值考核；其他仪器/固件变体的科学正确性验证。

---

## 附：证据可复跑性说明

本报告引用的每条仓库内证据均可在仓库根目录按 §10.1 命令复跑；外部挂载语料与 `/tmp` 构建副本不计入仓库证据。若复跑结果与本报告快照不一致，以当次重跑日志为准，并应同步修订本报告与 [docs/OKR_EVIDENCE.md](OKR_EVIDENCE.md)。
