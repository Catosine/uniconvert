# agilent-raw OKR 证据台账（OKR Evidence Ledger）

- 配套目标书：`docs/OKR.md`。本台账只登记**可核实的事实、命令、产物与缺口**；目标/愿景只出现在 OKR.md，不写进本台账的"已达成"结论。
- 负责人：独立 OKR / Moonshot 负责人；不修改 `src/`、`tests/`、`benchmarks/`、`.github/` 或其他 worker 的文档。
- 重要前提：本仓库在并行开发中，评审窗口内文件、测试与计数持续变化。下文每条证据都标注捕获时间；复核时必须重跑命令并覆盖旧计数，不得沿用过期数字。

## 1. 快照环境（本人评审当次实测）

| 项 | 值 | 来源 |
| --- | --- | --- |
| 捕获时间 | 2026-12-17 17:53 (+0800)，后一次捕获 17:55 前后 | 会话命令 `date` |
| 操作系统 | Linux 6.6.95.bck.4-rc6-amd64 x86_64，glibc 2.35 | `logs/linux_compat_*.log`；`artifacts/verification/bench_orange_20261217.json` |
| Python | 3.12.11（`/opt/python3.12/bin/python3`） | `python3 -V` |
| numpy | 1.26.4（合同要求 ≥1.26，满足） | `pip list` |
| pytest | 9.2.0；psutil 7.2.2；PyYAML 6.0.3；lxml 6.1.3 | `pip list` |
| 可选后端 | openaraw 2.0.0；rainbow-api 1.10.0；python-lzf 0.2.6 | `pip list` |
| 可选解析/分析库 | pymzml 2.6.1；pyteomics 5.0.2；scipy 1.17.1；pandas 2.2.3 | `pip list` |
| 外部语料挂载 | `<rainbow-corpus-root>`（42 项，rainbow 公开测试语料） | 目录列举 |
| 已提交 fixture | `tests/fixtures/{orange,copper,gold,amber}.D`（rainbow LGPL-3.0-or-later 切片，见 `tests/fixtures/README.md`） | 文件树 |

## 2. 测试运行登记

### 2.1 当次可收集套件的最后一次干净全量运行（2026-12-17 17:53）

命令：

```bash
cd <repo-root>
PYTHONPATH=src python3 -m pytest -q
```

结果：**296 passed, 13 failed, 5 skipped**（17.83 s）。失败清单：

| 编号 | 失败用例 | 归属方向 | 对应 blocker（`docs/BLOCKERS.md`） |
| --- | --- | --- | --- |
| F-1 | `test_core_api.py::test_convert_is_lazy_delegation` | core API / 懒加载委派 | B01 |
| F-2 | `test_masshunter_rainbow.py::test_real_copper_centroid_bundle` | MassHunter 解码 | B02（7 vs 4 双通道选择） |
| F-3 | `test_masshunter_rainbow.py::test_real_gold_centroid_bundle` | MassHunter 解码 | B03（6 vs 3） |
| F-4 | `test_real_samples.py::...[orange-chemstation-ms:MSD1.MS]` | ChemStation 数值 | B08（首峰 m/z 1000 vs 150；轴降序） |
| F-5 | `test_real_samples.py::...[yellow-chemstation-gc-ms:data.ms]` | ChemStation 通道语义 | B09（2616 = 1307 Scan + 1309 SIM 交织） |
| F-6 | `test_real_samples.py::...[yellow-chemstation-gc-ms:dataSim.ms]` | ChemStation 通道语义 | B10（SIM 通道过滤） |
| F-7 | `test_real_samples.py::...[amber-masshunter-profile:MSProfile.bin]` | golden 测试生命周期 | B11（close 后读色谱图） |
| F-8 | `test_real_samples.py::...[cyan-masshunter-profile:MSProfile.bin]` | golden 测试生命周期 | B12 |
| F-9 | `test_real_samples.py::...[magenta-masshunter-profile:MSProfile.bin]` | golden 测试生命周期 | B13 |
| F-10 | `test_real_samples.py::...[silver-masshunter-icpms:MSProfile.bin]` | 数值/基线判定 | B14（原生强度 -1，基线校正 vs 解码错误待定） |
| F-11 | `test_redteam_binary.py::test_bad_magic_tag_is_rejected` | 二进制红队 | B16（坏 magic 被放行） |
| F-12 | `test_redteam_binary.py::test_truncated_mspeak_bin_raises` | 二进制红队 | B17（截断被放行） |
| F-13 | `test_redteam_binary.py::test_adapter_rejects_mismatched_array_lengths` | 二进制红队 | B18（错误文案不符合同一长度约定） |

补充观察：

- F-7（amber）在**单独运行**时通过（`1 passed in 1.35s`），说明失败与测试顺序/ reader 生命周期相关，属 B11–B13 范畴；不能据此把 amber 数值一致性判为通过或失败，需在全量顺序下复核。
- 5 个 skip：非默认样本、缺参考值或缺可选依赖等显式跳过；skip 不计入通过。

### 2.2 后续捕获：收集阶段被语法错误阻断

约 17:55 的再次运行在**收集阶段中断**，未产生全量计数：

- `tests/test_redteam_writers.py:571`：`closing parenthesis ')' does not match opening parenthesis '['`（括号不匹配，SyntaxError）。
- 该文件在本次评审窗口内新增；修复前任何全量计数都不可信。本台账 2.1 的计数是最后一次干净收集结果。

### 2.3 归档历史基线（更早快照，仅作趋势参照，不代表当前状态）

| 日志 / 产物 | 登记计数 | 说明 |
| --- | --- | --- |
| `logs/linux_compat_20261217_174510.log` | Linux 兼容套件 PASS（18 passed） | POSIX/fd/mmap/流式内存/语法/依赖诊断 |
| `docs/evidence/baseline_full_20261217.log` | 236 passed | 早期全量基线 |
| `docs/evidence/baseline_regression_20261217.log` | 219 passed, 4 failed | 早期回归基线（auxiliary 1、text writer 3） |
| `logs/full_suite_20261217_174406.log` | 125 passed, 8 failed | `docs/LINUX.md` §3 引用的早期快照 |
| `logs/acceptance_full_suite_20261217.log` | 不完整（仅点号，无汇总行） | 运行被中断，不能作为通过证据 |

评审窗口内本人还观察到计数依次为 156p/18f、176p/19f、239p/8f、271p/15f、295p/14f、296p/13f——波动来自并行新增/修复测试与源码，复核时以当次重跑为准。

## 3. 后端 × 已提交 fixture 探针（本人实跑）

| Fixture | 格式族 | openaraw 2.0.0 | rainbow 1.10.0 | 本项目 `open_raw` 观察 |
| --- | --- | --- | --- | --- |
| `orange.D` | legacy ChemStation `MSD1.MS` + `.ch` | `AcqData directory not found`（格式范围不匹配，非性能结论） | 可读：`MSD1.MS` MS 469 扫描；`ADC1A.CH` ELSD 1787 点 | 自研解码器打开，469 扫描，格式名 `agilent_chemstation_ms`，派生 TIC；首扫描 RT 1.42 s ≈ 参考 0.0236667 min × 60；首峰数值不符（F-4/B08） |
| `copper.D` | MassHunter centroid | `Cannot determine record stride for payload len 1024` | 显式 `backend="auto", centroid=True` 时可读，4 扫描 | **默认选项下两后端均失败**；显式选项可开；双通道选择计数异常（F-2/B02） |
| `gold.D` | MassHunter centroid | `Cannot determine record stride for payload len 768` | 显式选项可读，3 扫描 | 同 copper（F-3/B03） |
| `amber.D` | MassHunter profile | `Cannot determine record stride for payload len 96000` | 可读，500 扫描，负极性，profile | 经 rainbow 后端打开 500 扫描；全量顺序下色谱图生命周期断言失败（F-7/B11）；单独运行通过 |

探针命令示例：

```bash
PYTHONPATH=src python3 -c "from agilent_raw import open_raw; \
r=open_raw('tests/fixtures/copper.D'); list(r.iter_spectra())"
PYTHONPATH=src python3 -c "from agilent_raw import open_raw; \
r=open_raw('tests/fixtures/copper.D', backend='auto', centroid=True); \
print(len(list(r.iter_spectra())))"
```

## 4. 证据产物登记（其他 worker 产出；本台账登记其存在与自述结论，未由本人独立复算）

| 产物 | 自述内容 | 边界 / 待核 |
| --- | --- | --- |
| `artifacts/verification/amber_evidence.json` | `all_checks_passed: true`；500 扫描 / 103000 峰；`adapter_equals_direct_rainbow_for_every_point: true`；独立回读解析器 `pyteomics`；mzML 往返逐点相等；记录 MSScan/载荷/mzML 的 sha256；用时 2.857 s | `scope_note` 自述：仅证明 fixture 身份、适配器透明性与无损转换，**不证明对所有 Agilent 变体的科学正确性**；与 F-7 全量顺序失败存在张力，需在 B11 关闭后复核 |
| `artifacts/verification/amber.mzML` | 2,141,378 字节，500 谱图 | 由上述 JSON 指向；回读一致性以 JSON 自述为准 |
| `artifacts/verification/bench_orange_20261217.json` | orange.D：agilent e2e 0.110 s（469 扫描 / 282,512 峰，peak RSS 25.1 MB，warm cache，`stage_separable: true`）；rainbow e2e 0.140 s（469 扫描 / 248,409 峰，`stage_separable: false`）；openaraw 因 legacy 格式范围 blocked；合成 smoke 120 扫描 / 12,598 峰 | 单一小 fixture、warm cache、2 vCPU；peak 口径不同（raw-pairs vs binned-grid），吞吐比不可逐点外推；等价性字段 `not_comparable` |
| `benchmarks/README.md` §4 | 记录 agilent ≈2.7× e2e（0.232 s vs 0.627 s，另一轮读数）；明确 100× 为 stretch；写出基准在 writer 回读闭环前阻断 | README 数字与 JSON 读数来自不同轮次，存在波动；不得合并成单一性能结论 |
| `dist/agilent_raw-0.1.0-py3-none-any.whl`、`dist/agilent_raw-0.1.0.tar.gz` | 本地构建产物存在 | `dist/` 在 `.gitignore` 中；未登记隔离 venv 安装冒烟成功记录；构建是否在 CI 通过无证据 |
| `notebooks/quickstart.ipynb` | 24 单元：打开采集、TIC/谱图检查、mzML/MS1/ABF 转换、pymzml/pyteomics 回读、matplotlib 概览、执行摘要表 | 未在本台账中执行 notebook；其"本轮执行摘要"数字需以实际 kernel 运行为准 |
| `tests/golden_manifest.json` | 13 样本；参考后端 rainbow 1.10.0 @ `64d45b0`；容差 `mz_atol_da`/`mz_rtol`/`intensity_rtol`/`rt_sec_atol`；openaraw 失败状态登记为 fails/unsupported | 快照漂移：copper/gold 在清单中 rainbow=`blocked_dependency`，本地 rainbow 1.10.0 + python-lzf 0.2.6 显式选项可开，需刷新清单状态 |
| `docs/BLOCKERS.md` | B01–B18 发布阻断项，含归属方向、独立评审、待补证据 | 阻断项未关闭前，对应 KR 不得记为达成 |

## 5. 逐 KR 证据与状态对照

> 状态口径同 `docs/OKR.md` §0。"证据"列只列仓库内可核对的文件/命令；"缺口"列是阻断升级到 ✅ 的具体事项。

### O1 跨平台开放基础设施

| KR | 状态 | 证据 | 已观测事实 | 缺口 / 阻断 |
| --- | --- | --- | --- | --- |
| KR1.1 契约模型与协议锁定 | 🟡 | `models.py`、`base.py`、`exceptions.py`、`registry.py`；`test_core_api.py` | 模型校验、秒单位、异常类型、上下文/可迭代协议骨架在位 | F-1（B01）懒加载委派/包属性与子模块冲突；全量顺序下 reader 生命周期断言未全绿 |
| KR1.2 后端注册与自动回退可观测 | 🟡 | `registry.py`；三个 reader；`test_redteam_binary.py` | 路由键与懒加载在位；openaraw/rainbow/自研分层可见；探针见 §3 | 默认路径 copper/gold 双后端失败；回退决策与实际后端标识未在所有路径暴露；B02/B03 双通道选择计数错误；B16/B17/B18 拒绝路径不牢 |
| KR1.3 无厂商二进制、依赖诊断 fail-loud | 🟡 | readers 懒加载；`test_linux_compat.py`；`NOTICE.md` | 后端懒加载；缺可选包走 `DependencyError` 提示；源码无 Windows-only 导入 | 缺依赖诊断断言随套件波动，需复核全绿；需确认未出现下载/执行 vendor exe 的路径 |

### O2 真实样本覆盖

| KR | 状态 | 证据 | 已观测事实 | 缺口 / 阻断 |
| --- | --- | --- | --- | --- |
| KR2.1 已提交 fixture 默认端到端可读 | 🔴 | `tests/fixtures/*`；`test_real_samples.py`、`test_masshunter_rainbow.py`、`test_redteam_binary.py` | orange/amber 可开；copper/gold 仅显式选项可开；4 fixture 不变量未在默认入口全绿 | F-2…F-10；B02/B03/B08/B11–B13；默认路径失败项未关闭 |
| KR2.2 Manifest 外部矩阵可复现可校验 | 🟡 | `golden_manifest.json`；`test_real_samples.py` 定位/sha256/size/分级/下载开关 | 清单结构、哈希校验、default/全量分级、下载默认关闭机制在位；外部语料已挂载 | yellow Scan/SIM 语义过滤未闭环（B09/B10）；清单后端状态漂移需刷新；非默认样本本地多为 skip |
| KR2.3 覆盖广度与局限如实登记 | 🟡 | manifest `caveats`；`fixtures/README.md`；`docs/FORMAT_SUPPORT.md` | 已声明切片非完整运行、非全格式覆盖 | GC-MS/SIM、ICP-MS、DAD、CAD/ELSD/RID 等变体缺真实样本闭环；覆盖矩阵待补 |

### O3 逐点一致性、独立回读与红队

| KR | 状态 | 证据 | 已观测事实 | 缺口 / 阻断 |
| --- | --- | --- | --- | --- |
| KR3.1 逐点数值一致 | 🟡 | manifest tolerances；`test_real_samples.py::_assert_against_reference`；B08/B09/B10/B14 | 现有断言覆盖扫描数、RT 首尾、首非零峰、TIC 极值/总和/索引；amber 产物自述逐点相等（§4，待复核） | 全谱 m/z/强度数组逐点 `allclose` 未在自动化套件中普适化；orange 首峰不符；yellow 通道语义；silver 负强度判定未定 |
| KR3.2 独立回读 | 🔴→🟡 | `amber_evidence.json`（pyteomics）；`test_real_samples.py::_read_mzml_summary`（stdlib 自实现）；`test_mzml_writer.py::_decode`（仓内 helper） | 环境内 pymzml/pyteomics 可用；amber 产物用 pyteomics 回读自述通过 | 自动化套件回读断言仍以仓内自实现为主；文本格式未经参考读法对拍；写出基准在回读闭环前阻断；amber 回读结论需在 B11 关闭后于全量顺序复核 |
| KR3.3 畸形输入 fail-loud 不超时不 OOM | 🔴 | `test_redteam_binary.py`（5 s 拒绝上限） | 攻击面用例已建立（坏 magic、截断、空容器、越界长度、数组不等长、非有限、负 m/z、顺序） | F-11/F-12/F-13（B16/B17/B18）；越界长度字段的内存上限断言需逐项核对 |
| KR3.4 反薄封装五要素 | 🟡 | `chemstation_ms.py` 偏移证据注释；`mzml.py` 逐谱循环；`test_linux_compat.py` 流式内存 | 自研 legacy 解码器在位；逐谱写出循环在位；回退分层在位 | 字节偏移单测不全；RSS 大样本回归阈值未建立；MS2 前体/电荷/碰撞能字段级一致性待补；性能证据见 O4 |

### O4 平台实测与公平性能

| KR | 状态 | 证据 | 已观测事实 | 缺口 / 阻断 |
| --- | --- | --- | --- | --- |
| KR4.1 Linux 实跑归档 | 🟡 | `scripts/test_linux.sh`；`logs/linux_compat_*.log`；`docs/LINUX.md` | 兼容套件 18 passed 有日志；本台账 §1 环境快照 | 全量套件仍有失败项；失败需归类到所属方向，不冒充平台问题 |
| KR4.2 macOS 真实执行 | 🔴 | `.github/workflows/ci.yml`；`test_ci_workflow.py`；`test_platform_static.py`；`docs/CI.md` | 仅 YAML/元数据静态断言；本地无 darwin runner | 无任何 macOS 真实运行记录；CI macOS job 是否成功触发/通过无证据；静态配置不得记为 macOS 达成 |
| KR4.3 公平可复现基准方法学 | 🟡 | `benchmarks/bench_decode.py`、`bench_write.py`、`test_benchmarks.py`；`benchmarks/README.md`；`bench_orange_20261217.json` | 公平规则在位（不丢峰、不降精度、不跳校验、合成/真实分段、blocked 记原因、缺数记 null）；已有一份 orange 解码 JSON 报告 | 仓库内基准结果样本仍少；写出基准阻断中；冷缓存未测；历史基线机器/后端登记需持续完整 |
| KR4.4 Stretch 100× | ⚪ | 无测量；仓库内无 100× 宣称（已核对） | 单 fixture e2e 约 2.7×（README 口径），远非 100× | 100× 须先定义基线对象/版本/样本/指标，在 KR4.3 方法学下复测；此前材料不得出现 100× 承诺 |

### O5 CLI 与 Notebook

| KR | 状态 | 证据 | 已观测事实 | 缺口 / 阻断 |
| --- | --- | --- | --- | --- |
| KR5.1 CLI 端到端 | 🟡 | `cli.py`、`__main__.py`；`test_cli.py`、`test_cli_e2e.py`；`docs/CLI_TESTING.md` | `formats` 列出 mzml/ms1/ms2/mgf/msp/csv/abf；`info` 可读 orange 元数据 | 早期快照记录 option 转发/help/overwrite 断言失败，需以最新套件复核；console script 接线待 wheel 冒烟复验 |
| KR5.2 可执行 Notebook | 🟡 | `notebooks/quickstart.ipynb` | notebook 已存在，含真实 fixture 演示与第三方回读单元 | 本台账未执行 kernel；notebook 作为示例，不替代测试正确性证据；需可在 CI/文档构建中执行 |
| KR5.3 文档与实际表面一致 | 🟡 | `README.md`、`docs/RELEASE.md`、`docs/CI.md`、`docs/ABF.md`、`docs/FORMAT_SUPPORT.md` | 打包配置与专项文档已补 | 文档命令/格式名/extra 依赖需与代码逐项核对；根 README 出现时间晚于早期评审，需复核其链接与命令可跑通 |

### O6 Git / 开源 / 可复现

| KR | 状态 | 证据 | 已观测事实 | 缺口 / 阻断 |
| --- | --- | --- | --- | --- |
| KR6.1 版本控制可追溯 | 🔴 | `git ls-files`（64 个跟踪文件）；单提交 `97728e1` | 契约与部分 fixture 已跟踪；`src/`、`tests/`、`benchmarks/`、`docs/`、`notebooks/`、`artifacts/` 多数仍未跟踪 | 未跟踪工作区文件不能记为已交付；证据日志需随提交或归档可回溯 |
| KR6.2 开源合规 | 🟡 | `LICENSE`（MIT）、`NOTICE.md`、`fixtures/README.md`、reader 证据 URL | 主许可与第三方通知在位；fixture 上游 LGPL 归属已声明 | 新增后端/样本/对拍库需持续核对归属；第三方数据不得按 MIT 重许可 |
| KR6.3 可复现打包 | 🟡 | `pyproject.toml`、`MANIFEST.in`；`test_packaging.py`；CI build/wheel/CLI smoke 步骤；`dist/` 本地产物 | PEP 517 src-layout 配置在位；本地已产出 wheel 与 sdist | 隔离 venv 安装冒烟成功记录未归档；CI 构建步骤通过与否无证据；B06/B07 打包扫描误报待闭环 |
| KR6.4 发布与引用 | ⚪ | 无 tag / CHANGELOG / CITATION.cff 观察到 | `.research/` 已 gitignore，仅本地参考 | 版本、变更记录、引用方式与发布物校验和待补 |

## 6. 明确未主张 / 未测量清单（防止把愿景写成事实）

以下事项在本快照下**不得**在任何对外材料中表述为已达成：

1. **macOS 支持已验证**——仅有静态 YAML/元数据检查，无 darwin 真实执行记录（KR4.2 🔴）。
2. **100× 吞吐**——无测量、无基线定义；现有唯一对比是单小 fixture warm cache 下约 2.7× e2e，且 peak 口径不同（KR4.4 ⚪）。
3. **写出吞吐**——writer 回读未闭环前，`bench_write.py` 阻断，任何写吞吐数字不得引用。
4. **全谱逐点科学一致**——自动化套件以聚合统计 + 首峰为主；全数组逐点比对未普适化；amber 逐点结论来自单份自述证据，待全量顺序复核。
5. **第三方独立回读已入 CI 断言**——pymzml/pyteomics 已装且在 notebook/amber 产物中使用，但套件回读主路径仍是仓内自实现 helper。
6. **wheel 已在隔离环境安装成功**——`dist/` 本地产物存在，但无隔离 venv 冒烟通过记录；CI 构建通过与否无证据。
7. **全部 Agilent 格式覆盖**——fixture 为缩减切片；GC-MS/SIM、ICP-MS、DAD、CAD/ELSD/RID 等变体未闭环。
8. **历史基线数字**——§2.3 归档日志与 README/JSON 不同轮次读数不得混用；性能结论以最新一份可复跑报告为准。
9. **未跟踪文件即交付**——`git status` 中未跟踪的实现、测试、文档、产物不算入库交付。
10. **openaraw 后端在已提交 fixture 上可用**——三台 MassHunter fixture 均报 stride 解析错误；其 blocked 状态不得记为本项目解码失败，也不得记为后端可用。

## 7. 已知偏差、张力与风险

- **测试顺序/生命周期依赖**：amber 单独运行通过、全量顺序失败（B11–B13）；评审时必须跑全量默认顺序，不能只用单测绿度判断。
- **清单快照漂移**：manifest 的后端状态与本地实际依赖/可开路径不一致，刷新前 KR2.2 的状态以实跑为准。
- **双通道选择缺陷**：copper/gold 同时选取 profile 与 centroid 通道导致扫描数翻倍（B02/B03）；默认入口尤其需要验证通道选择。
- **数值语义未定项**：silver 原生强度 -1 是基线校正信号还是解码错误，尚无证据结论；B14 关闭前不得裁剪或强制取正。
- **语法错误阻断收集**：`test_redteam_writers.py:571` 括号不匹配；在修复并重新收集前，任何新计数都应标注"收集不可用"。
- **并行开发不稳定**：评审窗口内源码、测试、文档、基准、产物持续新增；本台账每条结论应能回溯到当次命令与产物路径。

## 8. 复核与修订规则

1. 每次合入后重跑：`PYTHONPATH=src python3 -m pytest -q`、`bash scripts/test_linux.sh`、基准脚本（按 `benchmarks/README.md` §3），把新计数、环境快照、失败清单追加到 §2。
2. 阻断项关闭时：在 `docs/BLOCKERS.md` 记修复提交与复跑证据后，再在本台账升级对应 KR 状态；无复跑通过记录不得升级。
3. 新增证据产物（报告、回读文件、构建产物）登记到 §4，注明自述结论与边界。
4. 发现台账事实与代码/测试不符时，以当次实测为准并修订本台账；愿景类表述只留在 `docs/OKR.md`。

## 9. 本轮新增证据登记（2026-12-17 20:35 +0800，本地 HEAD `9a14151`）

> 范围：只登记本轮新增方向的可核实事实与产物；历史全量 / 干净克隆 / 扩展语料测试计数属于上一轮验收工作，不在本节复述，相关基线以 `docs/CEO_ACCEPTANCE.md` 与 `docs/BLOCKERS.md` 为准。本节未重跑旧套件；下列产物路径与计数均引用文件内自述，边界随条目注明。

### 9.1 阻断项状态核对

| 阻断项 | 当前状态 | 依据产物 / 文件 | 本轮边界 |
| --- | --- | --- | --- |
| B34 | **Closed** | `docs/BLOCKERS.md` 行 B34（修复提交 `ffad345`）；`artifacts/verification/public_history_scan.json`；`scripts/fetch_rainbow_fixtures.py`；`docs/FIXTURE_DATA_RIGHTS.md` | 公开树与历史扫描无权利未决 fixture / 派生信号 / 内嵌真实 PNG；样本走 opt-in 固定 commit + 逐文件 SHA-256 下载。数据权利边界仍以 `FIXTURE_DATA_RIGHTS.md` 为准 |
| B36 | **Open** | `docs/BLOCKERS.md` 行 B36（fix commit pending）；`artifacts/verification/macos_actions.json`；`docs/MACOS_EXECUTION.md` | 无可见 macOS run / job / 日志；关闭条件为可见提交上实跑 macOS Actions 并留存日志与计数 |

### 9.2 GitHub 远端匿名状态（未授权）

来源：`artifacts/verification/github_remote_state.json`，生成 2026-12-17T20:28:29+08:00。

- 凭据：`gh` CLI 已安装但未登录；`GITHUB_TOKEN` 环境变量为空；anonymous-only；匿名 REST 核心端点 60 次额度已耗尽（remaining 0，403）。
- 探针要点：账号 `Catosine` web 200；`Catosine/uniconvert` 仓库主页、`/actions`、`tree/main|master|develop|dev`、`commits/main.atom`、本地 HEAD commit URL、raw `ci.yml`、状态徽章与备选名 `uniconvert-public` 均 404；匿名 `git ls-remote origin` 为 401-equivalent（要求用户名）。
- 本地状态（探针快照时）：HEAD `b4f7b385…`，62 提交，工作区干净；0 个 remote tracking ref，0 tag；从未 fetch；认证前无法计算 ahead/behind。本轮本地 HEAD 已推进到 `9a14151`，仍无 remote tracking ref，未推送。
- 不可区分情形：私有被隐藏 / 不存在 / 删除改名 / 从未推送；不得据此断言远端私有、不存在或已推送。
- 边界：本轮未创建登录会话、未配置凭据、未 push、未改远端 URL / 分支 / ref / 工作流文件。

### 9.3 macOS Actions 探针（B36）

来源：`artifacts/verification/macos_actions.json`，2026-12-17T18:23:44+08:00；`docs/MACOS_EXECUTION.md`。

- `macos_runs.observed = false`，`run_count = 0`；runner OS / 架构、Python 版本 / 架构、通过 / 失败 / 跳过计数、失败明细与日志全部 `null` / 不可得。
- `.github/workflows/ci.yml` 本地副本声明 ubuntu + macos × 3.10/3.12/3.13；`tests/test_ci_workflow.py` 为 YAML 解析静态检查，不是 macOS 执行证据；远端 workflow 文件 raw 404，无法与本地副本比对远端状态。
- dispatch：未尝试；`workflow_dispatch` 需带 `workflow` 作用域的已认证 token + 写权限，匿名请求将被 401/403 拒绝。
- 手动 `large-corpus` job 仅 `ubuntu-latest`、secrets/vars 绑定，从不覆盖 macOS。

### 9.4 real-fixtures workflow（本轮新增，未推送）

- 文件：`.github/workflows/real-fixtures.yml`；静态契约：`tests/test_real_fixture_workflow.py`。
- 结构：`real-fixtures` job，矩阵 `ubuntu-latest` / `macos-latest` × Python 3.12，`fail-fast: false`；触发 push / PR / `workflow_dispatch`；`permissions: contents: read`；无 `secrets.` 引用。
- 步骤：安装 `.[rainbow,lzf,validation]` extras → `scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold`（固定 commit + 逐文件 SHA-256）→ 运行 `test_integration_regressions.py`、`test_masshunter_rainbow.py`、`test_real_samples.py`、`test_real_output_readback.py`、`test_standalone_channels.py`，日志 tee 到 `artifacts/ci/` → `actions/upload-artifact@v4`（`always()`）。
- 本地彩排：`logs/real_fixture_ci_rehearsal.log` — 58 passed / 4 skipped（4 个 skip 为 opt-in 大样本 green 用例）。**边界**：Linux 沙箱本地彩排，不是 hosted runner 证据；workflow 与静态测试已随本地提交 `9a14151` 入库，但尚未推送，远端无对应 run。
- Darwin 静态可移植性：`tests/test_darwin_static_portability.py` + `docs/DARWIN_BINARY_AUDIT.md` 本轮新增；检查为源码/AST 静态检查 + Linux 沙箱内合成 POSIX 原语，不构成 macOS 真机或 hosted runner 执行证据。

### 9.5 性能实测登记

| 产物 | 实测内容 | 口径与边界 |
| --- | --- | --- |
| `artifacts/verification/bench_orange_20261217.json` | orange.D：agilent 469 扫描 / 282,512 raw-pairs，e2e 0.110 s；rainbow 469 / 248,409 binned-grid-nonzero，e2e 0.140 s；openaraw blocked（`AcqData directory not found`） | warm cache、单轮、2 vCPU；rainbow 1 Da 分箱峰数与 raw-pairs 不可逐点比较；synthetic 120 扫描 / 12,598 峰为 provisional 管线测量 |
| `artifacts/verification/bench_write_latest.json`；`benchmarks/WRITE_RESULTS.md` | mzML 写阶段实验性 opt-in：orange 469/469 扫描、282,512/282,512 峰，e2e 1.43782 s、326.3 scans/s；amber 500/500、103,000/103,000 峰，e2e 0.42985 s、1,163.8 scans/s；pyteomics 回读 match，逐点 allclose rtol 1e-9 / atol 1e-12 | `WRITER_SUSPENDED` 默认阻断；结果 provisional，不进发布汇总；RSS 为整进程合并口径；fixture decode 单独记账不计入写 e2e；cold cache 未测（无 root drop_caches）；runs=1，warm 波动；msconvert 不在 PATH 且合同禁止下载厂商二进制，记 blocked |
| `artifacts/verification/green_streaming_performance.json`；`docs/GREEN_STREAMING_PERFORMANCE.md` | green.D 约 39 MB，4 条 MS 通道 + DAD1.UV；解码 587,680 扫描 / 587,680 峰，与 manifest 标定总数一致；单遍流式 e2e 20.185 s（打开 1.260 + 遍历 18.925），留存遍 e2e 15.759 s；留存负载代理 8.97 MiB；RSS 采样 188.0 / 407.1 MiB，`ru_maxrss` 回退 425.0 MiB | 单遍 warm、2 vCPU 区间读数；无跨后端倍率（`cross_backend_ratio_reported=false`）；无头条提速宣称（`headline_speedup_claim=false`）；DAD1.UV 辅助通道不由 MS reader 解码；TEMPDIR 为采集临时文件不计入 MS payload |
| `artifacts/verification/clean_clone_writer.json` | 干净克隆发布树内 2 个 fixture，42/42 检查通过；pymzml 2.6.1 / pyteomics 5.0.2 / pyabf 2.3.8 | 本台账未独立复算；结论以产物自述为准 |
| `artifacts/verification/performance_redteam_hourly.json`；`docs/PERFORMANCE_REDTEAM_HOURLY.md` | 独立性能红队本轮复核：五项公平性守卫基本成立；登记 3 处轻微/潜伏缺口 D1–D3（delegate 身份比较未归一化、write 侧 RSS 无来源字段且瞬时样本填 peak 别名、write 冷缓存标签约定与 decode 不一致）与 5 条观察 O1–O5（entry 层跨口径速率仍发布、write 回读仅比计数未做逐点容差、RSS 注释口径矛盾、旧 schema 报告不可引用、green 为 SIM 单峰样本） | 本轮未重跑既有公平性测试与全套件；D1–D3 当前语料不触发；write 回读逐点容差比对尚未补；归档报告中无跨后端倍率被发布 |

未测 / 阻断项：冷缓存、重复轮次中位数、msconvert 对比、跨后端吞吐倍率；100× 仍为 stretch，无测量、无基线定义。

### 9.6 科学真值缺口登记

| 样本 / 主题 | 现状 | 缺口与边界 |
| --- | --- | --- |
| 独立真值盘点（`artifacts/verification/independent_truth_audit.json`，20:34） | 厂商导出 CSV 参考覆盖 `ground_truth/` 下 orange、yellow、silver；brown 目录仅 `info.json`，无数值导出；方法边界：与厂商导出一致只证明解码器值保持，不建立仪器测量准确度 | 其余 bundle（amber、bronze、brown、copper、cyan、gold、green、magenta、navy、NIST、olive、pink、red）无厂商导出数值参考 |
| yellow Scan/SIM/FID | 本轮审计 `compared_match`：data.csv Scan 1307 行、dataSim.csv SIM、FID1A.csv；RT 最大差 1.78e-15 min 量级，强度差 0，越容差 bin 0 | 单一样本通道的保持性证据，不外推到其他变体 |
| orange MSD1.csv | 本轮审计 `compared_mismatch`：RT 对齐（4.44e-16 min），TIC 最大相对差 0；但 0.5 Da 分箱容差内 8,786 个 bin 越限，最大绝对强度差 22,632；同目录 ADC1A 辅助通道 `compared_match` | 分箱/标签口径分歧未闭环；不得据此宣告 MS 通道逐点一致，也不得直接判为解码错误；需在容差与分箱方法上复核 |
| silver | 厂商 `MSProfile.csv` 参考在盘；既有验收记录三 scan（174/177/178）m/z 12.0 / 强度 -1.0 原样保留、与厂商导出一致；本轮独立真值审计未逐条回填 silver MS 通道比对结果 | -1 是否缺失码无厂商规范证据；若后续证实为缺失码，需回退修订判断与断言 |
| copper.D / gold.D | 适配器-rainbow 同后端透明度 + mzML 回读通过；无厂商导出参考 | 无独立数值真值；不得外推为仪器科学正确性 |
| cyan / magenta / gold / copper / silver 适配器对照 | same-backend 一致性记录 | 非双解码器互证 |
| magenta | LZF invalid back reference（scanId 195402），解码失败 | 记录为后端 / 样本状态，不记为本项目通过 |
| OpenARaw 2.0.0 | 现有 MassHunter 变体 stride 无法确定 / LZF 错误；ChemStation 目录属不支持格式 | 仅作后端状态对照，不计为项目读器通过或失败 |
| 覆盖广度 | 样本多为真实采集切片 / m/z 窗口；GC-MS/SIM、ICP-MS、DAD、CAD/ELSD/RID 等变体闭环不全 | 不表述为全格式覆盖 |

### 9.7 下一小时轮换（小时级快照）

- 入口：`bash scripts/hourly_validation.sh`；收集 / 渲染：`scripts/write_progress_report.py`；策略测试：`tests/test_progress_report.py`；名册：`docs/AGENT_ROTATION_ROSTER.md`。
- 本轮时点：起点 2026-12-17 20:25 (+0800)，下一小时报告目标 21:25 (+0800)；脚本内 `WINDOW_END`（2026-12-18 09:00）为既有代码常数，本轮不改动；每份快照记录窗口内/外状态与下一建议小时边界。
- 调度探测（setup 时观察）：cron 二进制在位但无守护进程；无用户 crontab；PID1 为 dumb-init（非 systemd）；`at` 未安装；无聊天推送通道。无人值守轮换未实现，无自动推送；装 cron / systemd / daemon 不在本 worker 范围。
- 活跃 agent 数：自动快照 `active_count` 恒为 `null`，来源标注 `conversation-layer input required`；时点 working/idle/done/terminated 状态以对话层回报为准；工作区目录列表仅为带标注的文件系统代理；不得填默认值（如 20）。
- 本轮状态：`artifacts/progress/` 目录不存在，尚未产出本轮快照；快照产物本身 gitignore，属本地审计材料。

### 9.8 并发槽位上下文（编排事实，不计入交付证据）

- 时点 2026-12-17 20:25 (+0800)，对话层回报：累计登记 55；工作槽 = 恢复旧槽 17 + 本轮新建 3 = 20；状态 working 20 / idle 35 / done 35 / terminated 0；平台硬并发上限 20。明细与方向双人槽、Q1–Q5 排队见 `docs/AGENT_ROTATION_ROSTER.md`。
- `idle` / `done` 为历史波次归类，不与 `working` 按互斥当前状态求和；当前并发只认 working=20。VM 进程列表无法可靠映射 agent 身份，实时活跃数以对话层提供为准；本台账不按槽位上限推算并发数，不虚报 22/40 路并发。

### 9.9 未授权 / 等待项清单

| 事项 | 当前状态 | 等待对象 | 解除等待所需动作 | 禁止主张 |
| --- | --- | --- | --- | --- |
| GitHub 远端可见性 | 匿名 404 / 403 / 401-equivalent；未 fetch；ahead/behind 未知 | 仓库所有者 / 维护者 | 公开仓库，或提供带 scoped 权限的 token；认证后 `ls-remote` + `fetch` 只读核对，回填可见性与 HEAD SHA | 不得断言私有 / 不存在 / 已推送 |
| workflow_dispatch 触发 | 未尝试；匿名将被 401/403 | 有写权限的认证操作者 | 提供带 `workflow` 作用域的 token，或在 Actions 页面手动 Run workflow | 不得声称 CI 已在远端触发 |
| macOS 实跑（B36） | 0 observed run；本地 Mac 离线 | 同上 + 可见远端 | 在可见提交上跑 `macos-latest` job，留存 runner 镜像、Python 版本 / 架构、测试计数与 job 日志 | 静态 YAML / Linux 结果不得记为 macOS 通过 |
| real-fixtures hosted run | workflow 已本地提交 `9a14151`，未推送；仅本地 Linux 彩排 | 推送授权 + 远端可见 | 推送后核对 ubuntu / macOS 两端 run 与上传日志 | 本地彩排不得记为 hosted 证据 |
| 推送与发布 | 本轮未 push；runbook 为 plan-only | 负责人授权 | 按 `docs/GITHUB_RELEASE_RUNBOOK.md` §3–§5 认证、只读核对、非强制推送；diverged 先协商基线 | 禁止 force-push main；未授权不执行远端写 |

队列编号与方向归属见 `docs/AGENT_ROTATION_ROSTER.md` §3：Q1 认证 push、Q2 Actions macOS、Q3 本地 Mac、Q4 独立真值、Q5 完整 green 导出；Q3 离线、Q4 真值缺口、Q5 导出 deferred 分别对应 §9.6 与 §9.5。

### 9.10 本轮边界声明

- 本节未修改 `src/`、`tests/`、`benchmarks/`、`.github/` 或其他 worker 文档；本轮新增名册 `docs/AGENT_ROTATION_ROSTER.md`；未执行 push 或 remote 写操作。
- 引用的产物计数与结论以产物文件自述为准；本台账未对本轮新产物逐一独立复算，复核时按 §8 规则重跑并覆盖旧读数。
- 旧一轮套件计数（开发检出全量、干净克隆、扩展语料）不在本节复述；如需引用，回到 `docs/CEO_ACCEPTANCE.md` 与对应归档日志核对，不得与本轮读数混用。

## 10. 修订记录

| 日期 | 修订人 | 内容 |
| --- | --- | --- |
| 2026-12-17 17:53 (+0800) | OKR 负责人 | 初版：登记快照环境、296p/13f/5s 全量基线、后端探针、证据产物、逐 KR 状态、未主张清单与风险 |
| 2026-12-17 20:35 (+0800) | OKR 负责人 | 增补 §9 与 OKR.md O7：B34 Closed / B36 Open 核对、GitHub 匿名状态、macOS Actions 探针、real-fixtures workflow 与本地彩排、性能实测登记、科学真值缺口、下一小时轮换、20 槽编排上下文与未授权等待项；不复述旧一轮套件计数 |
| 2026-12-17 20:25 (+0800) 时点 | OKR 负责人 | 新建 `docs/AGENT_ROTATION_ROSTER.md`：累计 55、恢复旧 17 + 新建 3 = 20 工作槽、working20/idle35/done35/terminated0、cap20、四方向双人槽与 OKR/Moonshot/红队角色、Q1–Q5 排队；同步修正 O7/KR7.4 与 §9.7/§9.8 的本轮时点（起点 20:25、下次报告 21:25）与 active=null 口径 |
