# 文档 / 架构 / 格式矩阵 / 许可 / fixture 来源 / Git / 打包独立审计

- 审计角色：documentation/license 独立审计（不修改他人业务结论）
- 审计时间：2026-12-17（Asia/Shanghai）
- 仓库快照：HEAD `bcd5199`；工作树仍有未提交/未跟踪条目（见 B27）
- 审计拥有物：`tests/test_docs_license.py`、本报告；CHANGELOG 由发布 Agent 维护，本审计不创建、不修改
- 复核入口：`PYTHONPATH=src python3 -m pytest tests/test_docs_license.py -q`

## 0. 结论（先读）

**总体判定：Alpha 开发快照，不具备发布 / 全平台验证 / 功能完成的声明条件。** 这一点在 README、RELEASE、CEO 验收报告与 CHANGELOG 中口径一致，未发现把 Alpha 说成稳定版的表述。

审计未发现以下夸大：本仓库没有自封的 “100×” 等提速倍数；没有把 macOS 静态配置说成本地实测；没有宣称覆盖 Waters / Thermo / Chromeleon 等清单外厂商格式；ABF 谱图边界在文档、CLI、写入器三层一致。

仍开放、且由本审计登记到 `docs/BLOCKERS.md` 的问题：

| 阻断 | 问题 | 状态 |
| --- | --- | --- |
| B22 | `NOTICE.md` 未登记 `lzf` extra 的 `python-lzf` | Open（审计测试失败） |
| B26 | `.gitignore` 未忽略 `.venv-smoke/`、`.venv-sdist/` 两个冒烟虚拟环境 | Open（审计测试失败） |
| B27 | Git 历史不完整：实现/测试/文档/打包/CI/notebook/benchmark 大量未跟踪，`NOTICE.md`、`.gitignore`、fixture README、本台账改动未提交 | Open（集成负责人处理） |
| B21 | README 曾把夹具数据标为 LGPL | 本地已修正，待集成提交与复跑证据 |
| B23 | RELEASE.md notebook 发货口径陈旧 | 本地已修正，待集成提交与复跑证据 |
| B24 | TROUBLESHOOTING 称 benchmarks 目录为空 | 本地已修正，待集成提交与复跑证据 |
| B25 | RELEASE.md §7 本地验证证据占位 | 本地已回填，待集成提交与独立复跑 |

**核心风险（fixture 数据许可）**：真实采集二进制的上游代码 LGPL 不等于数据授权。当前 NOTICE / fixture README / MANIFEST / RELEASE 已把“代码许可”与“数据许可”分开表述，风险口径准确；但**数据再分发权利尚未取得或书面记录**，公开发布前必须完成来源/范围确权，或替换为已确权的合成样本。在确权完成前，fixture 只用于内部测试与 CI，不进入 sdist/wheel（打包排除规则已落实）。

## 1. 已核验通过的项

### 1.1 许可证与第三方归属

- 根 LICENSE 为 MIT，含版权年份行；`pyproject.toml` 以 `license-files` 携带 LICENSE/NOTICE，MANIFEST 同时 include 两者。
- NOTICE 登记了各可选后端与校验库：OpenARaw（Apache-2.0）、rainbow-api（LGPL-3.0-or-later，指上游源码）、NumPy（BSD-3-Clause）、pymzML（MIT）、pyteomics（Apache-2.0）、pyabf（MIT）。
- 源码树未 vendoring 上游代码：`src/` 下无 `rainbow/`、`openaraw/` 拷贝目录；后端只在函数内懒加载，模块顶层不 import 可选后端；`src/` 内无 `.dll/.so/.dylib/.exe` 编译产物。
- NOTICE 明确不含 Agilent 专有 DLL、SDK、可执行程序或厂商二进制 blob。

### 1.2 许可证兼容性口径

| 组件 | 上游许可 | 与本仓库 MIT 代码的关系 | 结论 |
| --- | --- | --- | --- |
| `agilent_raw` 原创源码 | MIT | 主代码 | — |
| OpenARaw | Apache-2.0 | 可选外部 wheel，经公开 Python API 调用 | 兼容；Apache-2.0 与 MIT 分发不冲突 |
| rainbow-api | LGPL-3.0-or-later | 可选外部后端，经公开 Python API 懒加载，未拷贝源码 | MIT 主程序不被 copyleft 传染；LGPL 义务附着在 rainbow 包自身（源码提供、可替换版本等），不延伸到本仓库源码 |
| NumPy | BSD-3-Clause | 核心运行依赖 | 兼容 |
| pymzML / pyabf | MIT | 校验工具，非运行依赖 | 兼容 |
| pyteomics | Apache-2.0 | 校验工具，非运行依赖 | 兼容 |

边界提醒：LGPL 宽松前提是“作为独立可选依赖、不捆绑修改后的上游产物”。若未来打包阶段把 rainbow wheel 静态捆绑、或分发修改后的 rainbow 代码，需重新评估 LGPL 再分发义务。当前实现不处于该情形。

### 1.3 fixture 来源与数据许可边界（风险口径复核）

- `tests/fixtures/README.md` 记录上游仓库 `github.com/evanyeyeye/rainbow`、版本 1.10.0；`tests/golden_manifest.json` 记录上游 commit（40 位哈希）与覆盖率警示：通过入库夹具不等于覆盖所有仪器/固件变体。
- 现行表述（NOTICE §Real `.D` test fixtures、fixture README、MANIFEST.in、RELEASE §4）已明确：上游**源码**是 LGPL-3.0-or-later；夹具**数据**没有单独的数据许可或再分发授予，不能从源码许可自动推断数据使用权；公开发布前需做再分发审查。该口径与审计判断一致，未把代码许可证自动套到数据上。
- 打包排除：`recursive-exclude tests/fixtures *`，仅保留 fixture README；`.research/`、`tests/data/`、`artifacts/`、`logs/`、benchmarks 在 sdist/wheel 中剔除。
- 遗留风险：fixture 二进制仍保留在 git 跟踪中；即使产物剔除，公开 git 仓库仍会分发这些授权未明的数据。确权前不应公开仓库或制品。

### 1.4 格式覆盖矩阵

- 文档声明的输入（ChemStation `.ms/.ch/MSD1.MS`、MassHunter `.d/AcqData`）与输出（mzML、MS1/MS2/MGF/MSP/CSV、ABF1）与 `registry.py`、`cli.py` FORMATS 一致。
- 未在本仓库文档中宣称 Waters、Thermo、Chromeleon、Clarity、NetCDF、Empower 等清单外厂商格式；上游 rainbow 覆盖的其他厂商容器不在本项目承诺范围内。
- 覆盖率警示在位：入库夹具是缩减切片/质量窗口；未失败不等于全格式覆盖；OKR/验收规则中 skip/blocked/缺样本不计为通过。

### 1.5 ABF 边界

三层一致：

- 文档 `docs/ABF.md`：ABF 不是可变长 m/z–强度谱容器；ABF2 刻意不写；pCLAMP/abffio 回读未在本环境实测；int16 量化有损失。
- CLI：`abf` 格式 kind 标记为 `chromatogram`。
- 写入器 `writers/abf.py`：对携带 `mz_array` 的谱图对象抛 `UnsupportedFormatError`；等间隔 RT 网格不满足时拒绝写出（B19/B20 跟踪端序与网格细节）。

### 1.6 OpenARaw / rainbow 角色

- OpenARaw：MassHunter `AcqData` 加速后端（Apache-2.0 wheel，可选）。
- rainbow：兼容回退后端（LGPL，可选，Python 3.11+ 环境标记）。
- `MassHunterReader` 路由：auto 先 OpenARaw，失败回退 rainbow；已产出谱图后不再回退，避免重复扫描。角色划分在 NOTICE、ARCHITECTURE、RELEASE extras 表中一致。
- 观察项：注册表键名 `masshunter_openaraw` 实际指向含 rainbow 回退的聚合 reader，命名易误解；建议后续改为 `masshunter` 并在注释说明回退链（非阻断）。

### 1.7 平台与性能表述

- 本地证据仅 Linux；macOS/Windows 出范围。`docs/LINUX.md`、`docs/PORTABILITY_AUDIT.md`、`docs/CI.md` 均写明：macOS 仅有 YAML/源码静态检查，本地无 darwin runner，静态配置不计为 macOS 达成。
- 未发现本仓库自封的吞吐倍数；`benchmarks/` 为脚本与方法说明，解码基准可跑、写出基准阻断中；“100×” 只出现在 OKR 远期 stretch 语境，标注未测量、未达成。
- 内存行为：流式逐条读写，有 10 万条记录的驻留内存增量兼容检查；无厂商规模基准。

### 1.8 安装 / CLI / Notebook 与源码一致性

- Console script：`agilent-raw = agilent_raw.cli:main`；`python -m agilent_raw` 经 `__main__.py` 委派到同一 `main`。
- CLI 子命令 `info / convert / formats` 与 parser、`CLI_TESTING.md` 文档一致；输出格式集合与 `cli.py` FORMATS 一致。
- `notebooks/quickstart.ipynb` 只调用核心包导出的 `open_raw / convert / AgilentRawError / UnsupportedFormatError` 等公共 API，未泄漏 reader 私有内部。
- pyproject extras：`masshunter / rainbow / lzf / validation / notebook / all` 与 RELEASE 表、README 安装提示对应。

## 2. 开放问题与具体修正建议

### B22 — NOTICE 缺少 `python-lzf` 登记（Open）

- 现状：`pyproject.toml` `lzf` extra 安装 `python-lzf`（LZF 压缩段解码器依赖），但 NOTICE 未登记该包的来源与许可；RELEASE extras 表只写 “upstream `python-lzf` license”。
- 建议：在 NOTICE 增补一行：包名 `python-lzf`、版本下界、许可（以 wheel metadata classifier 为准；PyPI 标注 BSD，打包时从 `pip show`/wheel METADATA 复核）、上游地址。复核完成前不要在 NOTICE 写死未核实的许可名。
- 对应测试：`test_notice_records_python_lzf_extra`（当前失败）。

### B26 — 冒烟虚拟环境未 gitignore（Open）

- 现状：`.gitignore` 只忽略 `.venv/`；构建/冒烟流程生成的 `.venv-smoke/`、`.venv-sdist/` 仍可被 git 误跟踪；MANIFEST 对 sdist 已 prune，但 git 层未挡。
- 建议：`.gitignore` 增加 `.venv-smoke/`、`.venv-sdist/`（或统一 `.venv-*/`）。
- 对应测试：`test_gitignore_covers_smoke_venv`（当前失败）。

### B27 — Git 历史不完整（Open，集成负责人）

- 现状：6 条集成提交，但 src/tests/docs/CI/packaging/README/notebooks/benchmarks/scripts 大量未跟踪；`NOTICE.md`、`.gitignore`、`tests/fixtures/README.md`、`docs/BLOCKERS.md` 改动未提交。未跟踪工作树不能记为已交付。
- 建议：集成时按方向分批提交（核心/读取器/写入器/CLI/文档/打包/基准/notebook），提交信息可回溯到 OKR KR；工作树除忽略产物外保持干净。
- 复核命令：`git ls-files`、`git status --short`、`git log --oneline`。

### B21 / B23 / B24 / B25 — 本地已修正，待集成提交与复跑证据

- B21：README 许可行已改为指向 NOTICE 的夹具数据未确权口径，不再把数据标为 LGPL。
- B23：RELEASE notebook extra 描述已与入库的 `notebooks/quickstart.ipynb` 对齐。
- B24：TROUBLESHOOTING benchmarks 状态已改为“脚本/方法说明在位，写出基准阻断中”，不再称目录为空。
- B25：RELEASE §7 本地验证证据已回填环境/构建/冒烟/入口/打包检查；按关闭协议需在集成提交上独立复跑并记录计数。

## 3. 文档口径与计数规则

- 状态口径：全仓库标为 **0.1.0 Alpha 开发快照**，非发布候选、不用于生产；未发现稳定版/生产就绪宣称。
- 计数口径：套件通过/失败数量以最终复跑回填的 `logs/integration_latest.log` 为准；README、LINUX、TROUBLESHOOTING、PORTABILITY_AUDIT、OKR KR4.1 已改为引用该 canonical 日志，`logs/*` 与 `docs/evidence/` 下的旧快照仅作追溯，不再表述为当前状态。
- 仍由各 owner 在最终复跑后刷新的历史计数（本审计未改写他人台账）：
  - `docs/CLI_TESTING.md` “CLI 两套测试共 40 项全部通过”；
  - `docs/RED_TEAM_AUXILIARY.md` “30 passed, 3 failed on G1 at review time”；
  - `docs/OKR_EVIDENCE.md` 快照计数（296 passed / 13 failed / 5 skipped 等）；
  - `docs/CEO_ACCEPTANCE.md` §11.1 记录的 HEAD `805e47f`、3 提交、70 跟踪文件、48 脏条目，以及 §0/§12 的 “B01–B18 / 18 行”——当前台账已到 B28，HEAD 与提交数均已变化；验收负责人需在最终复跑后刷新该快照引用。
- `docs/CEO_ACCEPTANCE.md` §0 已声明“计数以当次证据日志为准、复核必须重跑”，上述陈旧引用属于快照待刷新，不构成新的科学结论。

## 4. CEO 易懂性评估

- README 第一段用非术语说明用途（ChemStation/MassHunter 原始采集 → mzML/文本峰表/ABF 色谱通道），有“能做什么 / 不做什么 / 30 秒上手 / 支持格式 / 当前状态”结构，非技术读者可快速定位边界。
- 状态分层（已实现 / 组件测试 / 记录性实测 / CI 待验）避免把“已写代码”说成“已验证”，口径适合向管理层汇报成熟度。
- 待改进：README 的命令行示例对非工程读者仍偏技术；可在 README 顶部补一句“当前为内部开发快照，不建议外部依赖”，并把“未通过项见 TROUBLESHOOTING”保持在首屏。
- CEO 验收报告 `docs/CEO_ACCEPTANCE.md` 结论分级清晰（✅/🟡/🔴/⚪），但快照引用需按 §3 刷新后再用于对外汇报。

## 5. 可执行检查清单

`tests/test_docs_license.py`（无第三方可选后端依赖，只读文本/打包元数据/notebook JSON/git 状态）：

| 分组 | 覆盖检查 |
| --- | --- |
| 许可与通知 | LICENSE MIT 年份；NOTICE 组件/许可齐全；无厂商二进制；未 vendoring 上游源码；无顶层后端 import；src 无编译产物 |
| fixture 来源 | 上游 URL/版本；代码许可与数据许可区分；manifest commit 与覆盖率警示；fixture blob 排除出产物；README 不把数据标为 LGPL |
| 夸大检查 | 无自封提速倍数；macOS 表述带静态/CI 限定；无清单外厂商格式 |
| ABF 边界 | 文档边界；写入器拒绝谱图负载；CLI 标记色谱图 |
| CLI/入口/Notebook | 格式集合与文档一致；子命令与 parser 一致；console script 与模块入口一致；notebook 仅用公共 API |
| 打包 | 元数据文件可解析；版本与运行时一致；extras 齐全；LICENSE/NOTICE 进入产物 |
| 状态与计数 | README 标 Alpha 快照、不宣称稳定；状态文档引用 `integration_latest.log` |
| 证据与 Git | 发布证据占位已填；OKR 证据台账在位；仓库已初始化且有提交 |

本地审计复跑（2026-12-17，auditor 环境，非发布证据）：**31 passed, 2 failed**；失败项对应 B22、B26，均为上表登记的开放阻断。未使用 xfail 遮蔽任何已知失败；开放项以普通断言失败 + BLOCKERS 台账双记录。

## 6. 未覆盖 / 不确定项

- `python-lzf` 的精确许可未能从受限网络复核到上游 classifier；B22 修正时以 wheel METADATA 为准。
- fixture 数据的版权主体、授权链与可再分发范围未在上游仓库单独声明；本审计只能确认“未找到单独授予”，不能判定其数据公共领域或可自由分发。
- macOS / Windows 实际安装、测试、构建、wheel 安装与 CLI 行为均无真实运行记录；CI macOS job 是否在 Actions 成功触发/通过，当前无证据。
- 基准方法学：解码基准为单次 warm-cache 结果，写出基准阻断中；本审计未复核基准统计设计（重复次数、方差、样本规模），建议基准 owner 按 OKR KR5.3 补充。
- 本审计只读核对，未运行真实样本端到端转换；真实样本比对结论以 `tests/test_real_samples.py` 与独立红队复核为准。
