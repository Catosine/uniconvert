# agilent-raw OKR / Moonshot 目标书

- 负责人角色：独立 OKR / Moonshot 负责人（只制定目标、判定标准与证据要求，不改代码与他人文件）。
- 归属文件：本文件 `docs/OKR.md` 与证据台账 `docs/OKR_EVIDENCE.md`。除此之外不修改 `src/`、`tests/`、`scripts/`、`.github/`、`benchmarks/` 或其他 worker 的文档。
- 快照基线：2026-12-17 17:53 (+0800)，Linux x86_64，Python 3.12.11。仓库处于并行开发中，测试计数随提交变化；所有"当前状态"以 `docs/OKR_EVIDENCE.md` 中登记的当次实测为准，复核时必须重跑并更新台账。
- 本轮增补：O7（2026-12-17 晚，HEAD `9a14151`）登记 real-fixtures Actions、性能实测、科学真值缺口、下一小时轮换与未授权等待项；与本节历史快照冲突时，以台账 §9 当次登记为准。
- 契约基线：`INTERFACE_CONTRACT.md` v0.1（公共数据模型、读取/写入协议、异常分类、秒单位、Linux/macOS、Python 3.10+、不执行厂商二进制）。

## 0. 状态图例与判定规则

| 状态 | 含义 |
| --- | --- |
| ✅ 达成 | 有当次可复跑测试/日志/文件证据，判定条件全部满足 |
| 🟡 部分 | 骨架或局部路径有证据，但存在未关闭的失败、缺口或未覆盖场景 |
| 🔴 未达成 | 无证据，或当次实测失败；不得用愿景、静态配置或打包占位替代 |
| ⚪ 未启动 | 仓库中尚无对应实现、脚本或证据产物 |

判定规则：

1. **事实与愿景分离**：目标（KR）写想达成的状态；"当前状态"只写当次实测或文件可核实的事实。未测量的性能、未在真实 runner 上执行的平台、未被独立解析器回读的输出，一律记为未达成。
2. **失败 / 跳过 / 缺样本不得记为达成**：`skip`、`blocked`、缺依赖、缺样本都不是通过；参考后端本身失败的条目只能记为后端状态，不能记为本项目通过。
3. **证据可复跑**：每条 KR 指向具体测试文件、脚本、基准产物或日志；判定时重跑同一命令，结果记入证据台账。
4. **大胆但可验证**：目标可以激进（全谱逐点一致、跨平台实测、独立回读、公平基准），但每条 KR 必须有明确的通过/不通过判据，不接受"基本可用""较快"这类不可验证表述。
5. **100× 仅为 stretch**：吞吐 100× 是远期 stretch，不是承诺 KR；承诺性性能 KR 只覆盖方法学透明与可测量区间（见 O4）。

---

## O1 跨平台开放的 Agilent 数据基础设施：契约优先、后端可插拔、无厂商二进制

> 目标：让 `open_raw` / `convert` 成为稳定的公共入口；容器探测与后端路由可观测；自研解码器与可选后端分层清晰；全程不调用厂商 DLL/EXE。

### KR1.1 公共数据模型与读取/转换契约被测试锁定

- **负责方向**：integrator / core API（模型、基类、异常、工厂）。
- **证据（测试 / 文件）**：
  - `src/agilent_raw/models.py`、`base.py`、`exceptions.py`、`registry.py`、`convert.py`
  - `tests/test_core_api.py`（模型校验、协议、容器探测、路由）
  - `INTERFACE_CONTRACT.md` §Public data model / Readers / Writers / Errors
- **当前状态（2026-12-17 快照）**：🟡 模型字段、秒单位、异常类型、上下文管理器/可迭代协议骨架在位；当次全量套件中 `test_core_api.py::test_convert_is_lazy_delegation` 失败（核心包导入隔离/懒加载委派断言不符）。
- **达成判定**：
  - 契约列出的 `Spectrum` / `Chromatogram` / `RunMetadata` / `ConversionResult` 每个字段都有对应校验或协议测试；
  - 协议测试（上下文管理器、可迭代、`metadata` / `iter_spectra` / `iter_chromatograms` / `close`）全绿；
  - 单位断言：RT 与色谱时间为秒，分钟来源在边界转换；数组为 float64 一维等长。
- **未达成判定**：任一协议/单位/校验用例失败；存在静默空采集；字段与契约不一致且无测试锁定。

### KR1.2 后端可插拔注册与自动回退，路由决策可观测

- **负责方向**：registry / readers 编排。
- **证据（测试 / 文件）**：
  - `src/agilent_raw/registry.py`（`READER_ENTRY_POINTS`、`detect_reader`、`load_reader_class`）
  - `src/agilent_raw/readers/masshunter_openaraw.py`、`masshunter_rainbow.py`、`chemstation_ms.py`、`auxiliary.py`
  - `tests/test_redteam_binary.py`（回退、强制后端、聚合错误、顺序/扫描数）
  - `tests/test_integration_regressions.py`
- **当前状态**：🟡🔴 三类读取路径（自研 legacy `.ms`、openaraw 适配器、rainbow 适配器）与 `.ch` 辅助通道在位；但默认 `open_raw` 在 `copper.D` / `gold.D` 上两后端均失败（openaraw 2.0.0 报 `Cannot determine record stride`；rainbow 路径在缺 `python-lzf` 时按依赖处理），仅在显式 `backend="auto", centroid=True` 时 rainbow 可打开。红队回退/顺序/扫描数/数组长度拒绝用例当次仍有失败（见证据台账 F-RED-*）。
- **达成判定**：
  - 已提交 fixture 在**默认选项**下经 auto 路由成功打开；主后端拒绝后自动尝试次后端；
  - 强制指定后端时不静默切换；全部失败时聚合 `AgilentRawError`，错误信息分别列出各后端原因；
  - 每次打开可查询实际服务后端（reader 暴露 backend 标识或 metadata 证据字段）。
- **未达成判定**：默认路径返回空结果/静默跳过；后端切换无记录；强制后端被偷偷回退；聚合错误只给笼统信息。

### KR1.3 不执行厂商二进制，可选依赖诊断 fail-loud

- **负责方向**：readers / exceptions。
- **证据**：readers 中懒加载与 `DependencyError` 安装提示；`tests/test_linux_compat.py`（不导入 Windows-only 模块）；`tests/test_auxiliary.py` 缺依赖用例；`NOTICE.md`。
- **当前状态**：🟡 后端懒加载与安装提示在位；可选依赖缺失路径的诊断断言随并行套件波动，需在复核时确认全绿。
- **达成判定**：缺可选包时在真正调用点抛 `DependencyError` 并给出可执行安装提示；`import agilent_raw` 不拉入可选后端；源码无 `msvcrt` / `winreg` / `ntpath` 等 Windows-only 导入；仓库不下载、不执行任何厂商可执行程序。
- **未达成判定**：模块导入期因缺可选包崩溃；或测试中出现执行 vendor 二进制的路径。

---

## O2 真实样本覆盖：跨格式族的受控样本、外部语料与可追溯清单

> 目标：用真实 Agilent 采集（而非合成谱图）覆盖 legacy ChemStation 与 MassHunter 两大族、profile/centroid、MS 与辅助通道；样本定位、校验、分级与局限全部登记。

### KR2.1 已提交受控 fixture 在默认入口下端到端可读并通过不变量

- **负责方向**：readers / 集成回归。
- **证据**：
  - `tests/fixtures/`：`orange.D`（legacy LC-MS `MSD1.MS` + ELSD `.ch`）、`copper.D` / `gold.D`（centroid MassHunter）、`amber.D`（profile MassHunter）
  - `tests/test_real_samples.py`、`tests/test_masshunter_rainbow.py`、`tests/test_redteam_binary.py`
  - `tests/fixtures/README.md`（上游 rainbow LGPL 语料归属）
- **当前状态**：🔴 当次实测：`orange.D` 自研解码器打开 469 次扫描，但首非零峰数值与 manifest 参考不符（F-REAL-orange）；`amber.D` profile 不变量与 mzML roundtrip 失败；`copper.D` / `gold.D` 默认路径失败；红队 MassHunter / ChemStation bundle 打开用例失败。
- **达成判定**：4 个已提交 fixture 在默认 `open_raw`（无特殊 option）下全部打开，通过形状、有限性、非负强度、极性/MS 级词汇、采集顺序、RT 单调与秒单位断言。
- **未达成判定**：任一 fixture 默认路径打不开；不变量失败被 `skip` 掩盖；用合成数据冒充真实采集。

### KR2.2 Manifest 驱动的外部样本矩阵可复现、可校验、分级运行

- **负责方向**：真实样本验收（manifest + 测试夹具）。
- **证据**：`tests/golden_manifest.json`（13 条目、参考后端 rainbow 1.10.0 @ `64d45b0`、容差、provenance、caveats）；`tests/test_real_samples.py`（环境变量定位、sha256/size 校验、缓存、默认/全量分级、可选下载）。
- **当前状态**：🟡 清单结构、定位/哈希/分级机制在位；外部语料挂载于 `<rainbow-corpus-root>`（42 项），部分条目真实参与比对；`yellow` GC-MS 扫描数 2616 vs 参考 1307 等不一致当次失败。manifest 中 `copper` / `gold` 的 rainbow 状态记为 `blocked_dependency`，与本地 rainbow 1.10.0 + `python-lzf 0.2.6` 实际可开存在快照漂移，需要刷新。
- **达成判定**：在配置样本根的环境中 default 子集全部通过；文件 sha256/size 不匹配为硬失败；非默认样本需显式开关；缺样本显式 skip 并给原因；下载路径默认关闭且不入库 URL/凭证。
- **未达成判定**：样本被合成记录替代；哈希缺失或不校验；把快照中后端失败记为本项目通过。

### KR2.3 覆盖广度与局限如实登记，不把切片样本表述为全格式覆盖

- **负责方向**：文档 / 样本治理。
- **证据**：manifest `provenance.caveats`；`tests/fixtures/README.md`；各 reader 头部证据注释。
- **当前状态**：🟡 已声明 fixture 为真实采集的切片/m/z 窗口、非完整运行；仪器/固件变体覆盖矩阵仍不完整（GC-MS、ICP-MS、DAD、CAD/ELSD/RID 等条目待真实样本闭环）。
- **达成判定**：每个样本记录格式族、扫描模式、MS 级、极性、参考后端与版本、已知局限；覆盖缺口显式列出；文档不宣称"支持全部 Agilent 格式"。
- **未达成判定**：以少量切片推断全格式兼容；局限未登记。

---

## O3 逐点科学一致性、独立回读与红队：证明这不是薄封装

> 目标：数值结论由参考 oracle 逐点约束；导出产物由独立解析器回读；畸形输入被坚决拒绝；自研解码、流式写入、后端回退与性能优化都有实质性证据。本目标是红队重点。

### KR3.1 逐点数值一致性（不只是扫描数与 TIC 聚合）

- **负责方向**：readers / 数值验收。
- **证据**：manifest `tolerances`（`mz_atol_da`、`mz_rtol`、`intensity_rtol`、`rt_sec_atol`）；`tests/test_real_samples.py::_assert_against_reference`。
- **当前状态**：🟡 现有断言覆盖扫描数、RT 首尾、首非零峰、TIC 最大值/总和/极值索引；**全谱 m/z 与强度数组逐点 `allclose` 尚未实现**；orange 首峰已不匹配，说明现有聚合口径不足以暴露问题。
- **达成判定**：每个已解析样本至少在首扫描、中间扫描、末扫描、TIC-max 扫描上完成全峰数组逐点比对；MS2 的 precursor m/z、charge、碰撞能、activation/analyzer 字段级一致；容差出处可追溯到 manifest；profile/centroid 标志与极性词汇一致。
- **未达成判定**：仅用扫描数、TIC 等聚合统计宣称数值一致；容差无依据或随手放宽。

### KR3.2 独立回读：导出产物经非本仓 writer 的解析器校验

- **负责方向**：writers / 回读验收。
- **证据**：当前 `tests/test_real_samples.py::_read_mzml_summary` 与 `tests/test_mzml_writer.py::_decode` 均为本仓自实现的 XML/二进制解码 helper；环境内已装 `pymzml 2.6.1`、`pyteomics 5.0.2` 但未参与回读断言。
- **当前状态**：🔴 回读解析器与 writer 同仓自研，未构成独立第三方校验；mzML roundtrip 用例当次在 amber 上失败。
- **达成判定**：mzML 回读至少经过一个独立解析器（pymzml/pyteomics 或独立 XML 实现），比对谱图数、RT、TIC 与数组；文本格式（ms1/mgf/msp/csv）经参考读法对拍；回读失败的 writer 不得发布吞吐数字（与 `benchmarks/bench_write.py` 的阻断规则一致）。
- **未达成判定**：用 writer 自带解码器自证自洽；或回读只检查文件存在与谱图计数。

### KR3.3 红队二进制攻击面：畸形输入 fail-loud 且不超时、不 OOM

- **负责方向**：独立红队回归。
- **证据**：`tests/test_redteam_binary.py`（坏 magic、截断 payload、空文件/目录、缺索引、越界长度字段、数组长度不一致、非有限值、负 m/z、采集顺序；`PROMPT_BOUND_SECONDS = 5.0`）。
- **当前状态**：🔴 当次失败含 `test_bad_magic_tag_is_rejected`、`test_truncated_mspeak_bin_raises`、`test_adapter_rejects_mismatched_array_lengths`（错误文案/类型不符断言）等；其余畸形用例需在复核时逐项核对。
- **达成判定**：红队套件全绿；每个畸形输入在 5 s 内拒绝并抛合同定义异常；越界长度字段不得触发大块内存分配；不产生半写入输出文件。
- **未达成判定**：畸形输入被吞掉返回空结果；或崩溃为未分类 traceback；或长度字段驱动无上限分配。

### KR3.4 反薄封装实质性要求（红队专项）

> 红队问题："这个项目是不是只是把 openaraw / rainbow 的 Python 调用包了一层？" 下列五项是回答该问题必须拿出的实质证据；任一项缺位都应在台账中记为薄封装风险未排除。

1. **自主 ChemStation 二进制解码**
   - 要求：legacy `.ms`（LC/GC）由纯 Python + NumPy 解析文件头、大/小端字段、footer/stride、段头—成对数据—段尾；头部字段歧义以真实 fixture 与参考实现双向核对并记录分歧；关键偏移有字节级单元测试；不加载任何 vendor DLL。
   - 证据：`src/agilent_raw/readers/chemstation_ms.py`（头部证据注释与偏移表）；`tests/test_chemstation_ms.py`。
   - 当前：🟡 自研解码器在位并带格式证据注释；`test_intensity_eight_power_and_mz_boundaries` 当次失败；GC-MS 扫描数与参考不一致；字节偏移/边界用例覆盖不足。
2. **数值验证**：见 KR3.1。当前聚合口径为主，逐点数组比对缺位。
3. **流式 writer**
   - 要求：逐谱写出，不在内存整批缓冲；大样本 RSS 增量有回归阈值；不关闭调用方传入的流；mzML 发 PSI-MS CV 术语，文本格式对齐参考读法。
   - 证据：`src/agilent_raw/writers/mzml.py`（逐谱循环）、`text.py`、`abf.py`；`tests/test_linux_compat.py` 流式内存用例；`tests/test_mzml_writer.py`、`test_text_writers.py`、`test_abf_writer.py`。
   - 当前：🟡 逐谱循环与不关闭调用方流的约定在位；大样本 RSS 阈值回归未建立；文本 writer 当次有 MSP/CSV 格式对拍失败（归档基线记录）；mzML 回读未独立闭环。
4. **后端回退**：见 KR1.2。回退决策、实际后端与各后端错误必须可观测。
5. **性能优化**：见 O4。任何优化结论必须由可复现基准支撑，禁止以"原生 Rust 后端所以快"作为无测量结论。

---

## O4 Linux/macOS 实测与公平性能基线（100× 仅 stretch）

> 目标：平台支持由真实执行证据背书；性能比较方法学透明、可复现、不做假提速；100× 只作为远期 stretch，不进入承诺 KR。

### KR4.1 Linux 实跑证据归档

- **负责方向**：平台兼容验证。
- **证据**：`scripts/test_linux.sh`、`logs/linux_compat_*.log`、`docs/LINUX.md`；本台账环境快照。
- **当前状态**：🟡 Linux 兼容套件与全量套件的通过 / 失败计数以最终复跑回填的 `logs/integration_latest.log` 为准；历史快照见 `logs/linux_compat_*.log` 与 `docs/evidence/`。环境快照（内核、解释器、包版本、locale、fd 上限）由脚本归集。
- **达成判定**：兼容套件 + 全量套件在记录的 Linux 环境下可复跑，结果落日志；失败项归类到所属方向，不记为平台兼容问题。
- **未达成判定**：只在本地偶然跑过、无日志归档；或把其他模块失败误判为 Linux 问题。

### KR4.2 macOS 真实执行通过（静态配置不算达成）

- **负责方向**：CI / 平台矩阵。
- **证据**：`.github/workflows/ci.yml`（`ubuntu-latest` + `macos-latest`，Python 3.10/3.12/3.13）；`tests/test_ci_workflow.py`（YAML 静态断言）；`docs/CI.md` §Static verification boundary。
- **当前状态**：🔴 本地开发环境无法启动 macOS runner；macOS 覆盖仅由静态 YAML 检查背书，**没有任何 darwin 真实执行记录**，也没有证据表明 Actions 上的 macOS job 已成功跑过。
- **达成判定**：至少一次 `macos-latest` × 3.10/3.12/3.13 矩阵有成功运行记录（CI 日志或 artifact）；平台相关路径在 darwin 上实测通过。
- **未达成判定**：仅凭 ci.yml 中存在 `macos-latest` 条目就宣称 macOS 支持；或 macOS job 失败/未触发却记为达成。

### KR4.3 公平、可复现的性能方法学（承诺性 KR）

- **负责方向**：基准与性能验收。
- **证据**：`benchmarks/bench_decode.py`（纯解码）、`benchmarks/bench_write.py`（写出，当前按回读未闭环而阻断）；`src/agilent_raw/convert.py` 的 `elapsed_seconds`。
- **当前状态**：🟡🔴 基准脚本骨架已建立并写入公平规则（不丢扫描/峰、不降精度、不跳校验、合成与真实数字分段报告、不可用后端记 `blocked`、缺数记 `null` 不补全）；已有一份 orange.D 解码 JSON 报告（`artifacts/verification/bench_orange_20261217.json`，warm cache、单 fixture），覆盖样本与历史基线仍不足。写出基准按规则阻断，未发布写吞吐。
- **达成判定**：基准可一键复跑；报告记录机器、CPU、后端与版本、样本、后端模式；指标含 scans/s、points/s、峰值 RSS 与内存增量；对比基线定义明确（同样本 rainbow 参考后端或本项目 naive 基线）；合成数与真实数分开呈现。
- **未达成判定**：无基线定义的"快 N 倍"；用降精度/丢峰换吞吐；回读未通过却发布写吞吐；数字不可复现。

### KR4.4 Stretch（非承诺）：相对明确基线 100× 吞吐

- **负责方向**：性能优化（远期）。
- **证据**：无。当前仓库 docs/src 中不存在 100× speedup 宣称（已核对）。
- **当前状态**：⚪ 未测量、未启动。
- **判定约定**：100× 必须先写明基线对象（哪个后端、哪个版本、哪个样本、什么指标），在 KR4.3 方法学下复测后才可作为 stretch 结果登记；在此之前任何材料不得出现"100×"承诺。基准优化方向包括：profile/LZF 解码、数组视图与零拷贝、mmap  bulk 读取、回退路径选择；每项优化都要有前后测量。

---

## O5 CLI 与 Notebook 可用面

### KR5.1 CLI 端到端行为锁定

- **负责方向**：CLI / 编排。
- **证据**：`src/agilent_raw/cli.py`、`__main__.py`；`tests/test_cli.py`、`tests/test_cli_e2e.py`；`docs/CLI_TESTING.md`。
- **当前状态**：🟡 `help` / `formats` / `info` / `convert` 子命令与格式清单在位；早期快照记录过 option 转发、help 子命令、覆盖写行为断言失败，复核时以最新套件为准；模块入口与 console script 接线需在 wheel 冒烟中复验。
- **达成判定**：退出码与 stdout/stderr 分流符合 `docs/CLI_TESTING.md` §3；缺输入不产生半成品；未给 `--overwrite` 不截断原文件；reader/writer option 正确转发；域内异常转非零退出码且不穿透 traceback；`python -m agilent_raw` 与 console script 至少其一可用。
- **未达成判定**：失败路径写结果到 stdout；覆盖写破坏原文件；option 被丢弃。

### KR5.2 可执行的 Notebook 路径

- **负责方向**：使用体验 / 示例。
- **证据**：`notebooks/quickstart.ipynb`（评审窗口内新增，24 单元）。
- **当前状态**：🟡 notebook 骨架在位；尚未由本台账执行 kernel，执行记录与 CI/文档构建集成待补。
- **达成判定**：至少一个最小可复现 notebook（打开采集 → 谱图/TIC 概览 → 导出），单元可在 CI 或文档构建中执行；notebook 不作为测试正确性的唯一证据。
- **未达成判定**：示例笔记只截图、不可执行；或依赖未声明的本地状态。

### KR5.3 文档面与 CLI 实际表面一致

- **负责方向**：文档 / 打包。
- **证据**：`docs/RELEASE.md`（pyproject `readme` 指向）；`pyproject.toml`；`docs/CI.md`、`docs/ABF.md`、`docs/LINUX.md`、`docs/CLI_TESTING.md`。
- **当前状态**：🟡 打包配置、`README.md` 与若干专项文档已在评审窗口内补入；文档中的命令、格式名、extra 依赖需与代码逐项核对一致。
- **达成判定**：快速开始、安装（必需/可选 extra）、支持格式与局限、证据链接齐全；文档示例命令可跑通。
- **未达成判定**：文档描述的命令/格式在代码中不存在；可选依赖未声明。

---

## O6 Git / 开源 / 可复现验收

### KR6.1 版本控制可追溯：实现与测试入库，工作区状态不等于交付

- **负责方向**：仓库治理。
- **证据**：`git ls-files`；提交历史。
- **当前状态**：🔴 复核时仓库仅有早期契约提交，多数 `src/`、`tests/`、`benchmarks/`、新文档仍处于未跟踪状态；未跟踪的工作区文件不能记为已交付。
- **达成判定**：实现、测试、基准、文档与证据日志随提交入库；提交信息可回溯对应 KR；证据产物在仓库或归档位置可查。
- **未达成判定**：以本地未跟踪文件声称功能已交付；证据日志不入库且不可复得。

### KR6.2 开源合规：许可、第三方归属与样本许可保持

- **负责方向**：法律 / 归属。
- **证据**：`LICENSE`（MIT）、`NOTICE.md`、`tests/fixtures/README.md`（rainbow LGPL-3.0-or-later 归属）、reader 头部后端证据 URL。
- **当前状态**：🟡 主许可与第三方通知在位；新增后端、样本、基准对拍库时需持续核对归属，第三方数据不得被本项目许可重许可。
- **达成判定**：每个可选后端与每份样本都有来源、版本、许可与证据 URL；NOTICE 与实际依赖一致；vendored 材料保留原始声明。
- **未达成判定**：第三方代码/数据缺失归属；或把 LGPL 样本按 MIT 发布。

### KR6.3 可复现打包：PEP 517 构建、隔离环境安装冒烟

- **负责方向**：打包 / 发布工程。
- **证据**：`pyproject.toml`（setuptools src-layout、必需 numpy、可选 extras）；CI 的 editable install / `python -m build` / wheel 隔离安装 / CLI smoke 步骤；本地 `dist/`、`build/` 产物复核。
- **当前状态**：🟡🔴 `pyproject.toml` 已补；复核时本地尚未记录成功的 wheel/sdist 构建与隔离环境安装冒烟证据；CI 构建步骤是否在 Actions 通过无证据。
- **达成判定**：`python -m build` 产出 wheel/sdist；全新 venv 安装 wheel 后可 `import agilent_raw` 并跑 CLI smoke；必需/可选依赖声明与实际导入一致。
- **未达成判定**：只靠 editable 开发环境掩盖打包破损；或构建产物未在隔离环境验证。

### KR6.4 发布与引用里程碑（可选）

- **负责方向**：发布工程。
- **证据**：版本 tag、`CHANGELOG.md`、`CITATION.cff`、公开发布物。
- **当前状态**：⚪ 未观察到 tag / CHANGELOG / CITATION；`.research/` 已 gitignore，仅作本地参考，不构成发布物。
- **达成判定**：版本与变更记录可追溯；引用方式固定；发布物（wheel/sdist）有归档与校验和。
- **未达成判定**：无版本记录即对外宣称发布；或研究草稿目录被当作正式源码分发。

---

## O7 本轮评审窗口新增目标边界（2026-12-17 晚，本地 HEAD `9a14151`）

> O1–O6 保留 17:53 历史快照口径；本节只登记本轮新增方向、证据要求与缺口，历史测试计数不在本节复述。当次可核实事实以 `docs/OKR_EVIDENCE.md` §9 为准；复核时重跑命令并回填台账。
>
> **阻断项状态核对（以 `docs/BLOCKERS.md` 当前表为准）**：B34（fixture 测量数据再分发权利）**Closed**——公开代码不含权利未决测量数据，样本改为固定 commit + 逐文件 SHA-256 的 opt-in 下载；B36（无可见 macOS 执行证据）**Open**——本地 Mac 离线，匿名 GitHub/Actions 探针不可见，等待授权后在可见提交上实跑并留存日志。

### KR7.1 real-fixtures Actions：真实样本解码与独立回读在可见远端产生 run 证据

- **负责方向**：CI / 发布工程。
- **证据（测试 / 文件）**：
  - `.github/workflows/real-fixtures.yml`（独立于核心 `ci.yml` 的 real-fixtures job）
  - `tests/test_real_fixture_workflow.py`（workflow 结构静态契约测试）
  - `scripts/fetch_rainbow_fixtures.py`（固定 commit 下载 + 逐文件 SHA-256 校验）
  - `logs/real_fixture_ci_rehearsal.log`（本地 Linux 彩排输出）
- **当前状态**：🔴 workflow 与静态契约测试已在本地检出就位：`ubuntu-latest` + `macos-latest` × Python 3.12、`fail-fast: false`、push/PR/dispatch 触发、不引用 secrets；runner 安装 `.[rainbow,lzf,validation]` extras，下载 amber/orange/copper/gold，运行解码、集成回归、独立通道与独立回读测试，并以 `actions/upload-artifact` 在任何结果下留存 pytest 日志。本地 Linux 彩排计数见日志；workflow 与静态测试已随本地提交 `9a14151` 入库，但尚未推送、远端不可达，**无任何 hosted Actions run**；macOS 矩阵条目目前仍是 YAML 声明。
- **达成判定**：在可见提交上 real-fixtures job 于 ubuntu 与 macOS runner 均产生 run；上传日志可查 runner OS/架构、Python 版本、通过/失败/跳过计数；独立回读解析器（pyteomics/pymzml/pyabf）在 run 日志中为 match；静态测试与 run 证据分别登记，不互相替代。
- **未达成判定**：仅凭 YAML 静态断言或本地 Linux 彩排即记跨平台通过；把本地结果记为远端 Actions 证据；job 日志缺失仍宣称真实样本 CI 闭环。

### KR7.2 性能实测：时间与内存如实登记，未测项保持 null，不发头条倍率

- **负责方向**：基准与性能验收。
- **证据（测试 / 文件）**：
  - `benchmarks/bench_decode.py`、`benchmarks/bench_write.py`；`benchmarks/WRITE_RESULTS.md`
  - `artifacts/verification/bench_orange_20261217.json`（orange 解码 warm 单轮）
  - `artifacts/verification/bench_write_latest.json`（写阶段实验性 provisional）
  - `artifacts/verification/green_streaming_performance.json`、`docs/GREEN_STREAMING_PERFORMANCE.md`（green.D 大 bundle 流式/留存实测）
  - `artifacts/verification/performance_redteam_hourly.json`、`docs/PERFORMANCE_REDTEAM_HOURLY.md`（独立性能红队本轮缺口与观察项）
- **当前状态**：🟡 已有 orange 解码 warm 单轮记录、mzML 写阶段实验性 provisional 记录（pyteomics 回读 match）、green.D 大 bundle 流式与留存两种内存策略实测；写基准默认保持阻断（`WRITER_SUSPENDED`），provisional 结果不进入发布汇总。冷缓存计时、重复轮次中位数、msconvert 对比、跨后端倍率均未测；green 单遍 warm 区间读数是 2-vCPU 主机上的区间读数，不是稳定基线。
- **达成判定**：每份报告记录机器、CPU、后端与版本、样本、缓存状态与压缩/精度选项；扫描数、峰数、RSS 口径与来源标注清楚；合成与真实分段；blocked 记原因，缺数记 null 不补全；写吞吐只在 CI 回读闸通过后发布。
- **未达成判定**：引用 provisional 写吞吐；用单遍 warm 读数宣称稳定基线或跨后端倍率；以降精度/丢峰换吞吐；回读未 match 仍发布写指标。

### KR7.3 科学真值缺口：独立厂商参考覆盖与 same-backend 边界如实登记

- **负责方向**：科学验收 / 样本治理。
- **证据（测试 / 文件）**：`tests/golden_manifest.json`；`docs/VALIDATION.md` §8；`artifacts/verification/independent_truth_audit.json`；`artifacts/verification/real_output_evidence.json`；`artifacts/verification/redteam_variant_evidence.json`。
- **当前状态**：🟡🔴 厂商导出数值参考仅覆盖 orange/yellow/silver（brown 仅 info）；yellow Scan/SIM/FID 通道本轮比对 match，orange 辅助通道 match 但 MS 通道在 0.5 Da 分箱容差内存在越限 bin，分箱口径分歧未闭环；copper/gold/amber/cyan/green/magenta 等无独立厂商真值；cyan/magenta/gold/copper/silver 的适配器对照是 **same-backend 透明度**，不是双解码器科学互证；silver 强度 -1 是否为缺失码缺厂商规范证据；magenta 报 LZF 无效回退；OpenARaw 2.0.0 在现有变体上 blocked，仅作后端状态对照。
- **达成判定**：每个给出数值结论的样本标注参考来源类别（厂商导出 / 第二解码器 / 同后端透明度）；缺独立真值的条目不外推为仪器科学正确；取得厂商规范后复核 -1 判定；真值缺口矩阵随样本扩展更新。
- **未达成判定**：把同后端回读或适配器一致写成科学互证；无独立参考仍宣称全变体数值正确；无证据地裁剪负值或强制非负。

### KR7.4 下一小时轮换：可审计快照按小时手动产出，无人值守能力如实标注

- **负责方向**：小时级验收 / 编排记录。
- **证据（测试 / 文件）**：`scripts/hourly_validation.sh`；`scripts/write_progress_report.py`；`tests/test_progress_report.py`；`docs/HOURLY_OPERATIONS.md`；`docs/AGENT_ROTATION_ROSTER.md`。
- **当前状态**：⚪🟡 脚本、收集器与策略在位；本轮起点 2026-12-17 20:25 (+0800)，下一份快照目标 21:25 (+0800)；脚本内 `WINDOW_END` 常数为既有代码设置，本轮不改动；本轮 `artifacts/progress/` 尚无快照产物。VM 内 cron 二进制在位但无守护进程、无用户 crontab、`at` 未安装、无聊天推送通道；无人值守轮换与自动推送均未实现。活跃 agent 计数恒为 `null`，来源标注为对话层输入；工作区目录列表仅是带标注的文件系统代理，不得按槽位上限臆造并发数。
- **达成判定**：每轮手动调用产出带时间戳的 JSON + MD 快照；快照记录窗口内/外状态与下一建议小时边界；调度探测结果与实际一致；pytest/夹具信号失败时退出码真实非零。
- **未达成判定**：把脚本存在当成已自动运行；臆造活跃数（例如默认填 20）；把目录代理计数报成实时并发；声称存在自动聊天推送。

### KR7.5 未授权等待项：远端可见性、认证与 macOS 实跑均在维护者授权之后

- **负责方向**：发布治理 / 权限边界。
- **证据（测试 / 文件）**：`artifacts/verification/github_remote_state.json`；`artifacts/verification/macos_actions.json`；`docs/GITHUB_RELEASE_RUNBOOK.md`；`docs/MACOS_EXECUTION.md`；`docs/BLOCKERS.md` B36。
- **当前状态**：🔴 匿名条件：`gh` CLI 已安装但未登录，`GITHUB_TOKEN` 环境变量为空，仅能匿名访问；仓库主页、`/actions`、分支目录、本地 HEAD commit、raw workflow、状态徽章与备选仓库名匿名 404；`git ls-remote` 被要求凭据；REST 核心端点匿名额度耗尽返回 403。本地无 `refs/remotes/origin/*` 引用，从未 fetch。匿名证据不能区分「私有被隐藏 / 不存在 / 已删除或改名 / 从未推送」。本地 Mac 切换离线失败。`workflow_dispatch` 需要带 `workflow` 作用域的已认证凭证与仓库写权限；本轮未尝试 dispatch，未 push，未改动远端 URL/分支/ref/工作流文件。
- **达成判定**：仓库所有者或授权操作者使远端可见（公开，或提供 scoped token）→ 只读 fetch 核对 ahead/behind → 触发或推送产生可见 run → 回填远端 SHA、run URL、平台/版本/计数与 job 日志；B36 以可见 macOS job 日志关闭。
- **未达成判定**：匿名 404 下断言远端私有、不存在或已推送；无 token 尝试 dispatch；把 Linux 结果记为 macOS 或远端 CI 证据；未授权执行 push 或任何远端写操作。

---

## 评审节奏

1. 每个并行方向合入后，重跑 `PYTHONPATH=src python3 -m pytest -q` 与对应专项脚本，把结果、环境快照与失败清单更新进 `docs/OKR_EVIDENCE.md`。
2. 复核时逐条核对 KR：状态只能根据当次证据变更；被修复的失败要注明修复提交与复跑结果，新出现的失败要降级状态。
3. 红队项（O3）每次评审优先过一遍：薄封装五要素是否有新证据；独立回读是否仍缺位。
4. 性能项（O4）在回读未闭环前不得发布写出吞吐；100× 在基线定义与测量完成前保持 stretch 标注。
5. 平台项（KR4.2）在拿到真实 macOS 运行记录前保持 🔴，不因 CI 配置存在而升级。
