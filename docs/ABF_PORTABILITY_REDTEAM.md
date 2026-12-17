# ABF 跨平台 / 量化红队报告（科学边界 B）

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`（`<workspace-root>/uniconvert-public`）
- 配套证据：`artifacts/verification/abf_portability_redteam.json`
- 审计范围：ABF1 writer 的极端动态范围、±满量程边界、sub-LSB 塌陷、header 固定偏移/小端与 pyabf 回读一致性，以及 lossy/non-raw 披露在所有写出路径上的一致性。

## 1. 结论

**代码侧未复现新的高危或中危缺陷。** 量化统计、头部字段、通道布局和四条写出路径（strict / resample / stream / convert，含 derived-TIC）在 Linux 沙箱内与 pyabf 2.3.8 独立回读一致：独立重算的 int16 编码、clip 计数、近零计数和最大量化误差与 sidecar 逐项吻合；多路复用顺序解码与 pyabf `sweepY` 逐点差为 0.0；reader 重建增益是编码器缩放的逆，偏移回读为 0。

**文档/证据侧共 3 项低危项**（F-01～F-03），均不涉及 `src/`：F-01（"lossless container" 标题矛盾）与 F-02（B33 convert sidecar 开放/xfail 假状态）已在本轮文档清理中修复；F-03（历史日志旧 rootdir/旧测试名）按约束保留原状，标注为更名前快照。

基线回归：`test_abf_writer.py`、`test_resample_scientific.py`、`test_redteam_writers.py`、`test_convert_error_contract.py`、`test_notebook_acceptance.py`、`test_cli_resample.py` 共 **155 passed**。

## 2. 执行边界与证据分级

| 级别 | 本报告中的内容 |
| --- | --- |
| **Linux 实测** | 沙箱内真实构造合成通道、写出 ABF、struct 独立解码、pyabf 回读、convert fake-reader 管线；量化与披露结论均来自这些运行 |
| **静态对照** | header 偏移表与 pyabf 2.3.8 安装源码 `abf1/headerV1.py` 逐字段比对；struct 格式字节序源码审计；docs/CLI 措辞 grep |
| **未执行** | 未在任何 macOS / Darwin 机器上运行；未使用厂商 pCLAMP/ClampFit 或闭源 `abffio.dll`；语料中没有厂商参考 ABF1 文件。本报告不含 macOS 通过结论 |

约束遵守：未修改 `src/`、未新增 `tests/` 文件、未 commit、未访问 remote。

## 3. 攻击面与方法

- 量化：构造正常正弦+噪声、正/负过载（1e12）、sub-LSB（1e-7）、全零、以及同一文件内 1e6 量级与可分辨小通道共存六类输入；独立于 writer 重算每通道 scale 因子、整数编码、clip、近零塌陷和最大物理误差，与 sidecar 及字节流逐项比对。
- 头部/回读：两路通道 100 Hz、40 点；对照 pyabf 解析模型核对 magic、版本、操作模式、数据格式、通道数、点数、速率、名称、单位、量程、分辨率、数据段起点、聚合长度、文件大小、缩放因子、多路复用顺序、重建增益与偏移、小端字段。
- 披露：分别走 strict 直接路径、resample 路径、调用方 stream（BytesIO）路径、`convert()` 管线（原生色谱与 derived-TIC 两种 reader 供给），核对 sidecar 标志与 header 注释。

## 4. 量化攻击结果

| ID | 检查 | 结果 | 关键观测 |
| --- | --- | --- | --- |
| Q-01 | 四通道量化统计独立重算与 sidecar/字节流一致 | 通过 | scale、clip、near-zero、max error、存储 int16 全部吻合，无 mismatch |
| Q-02 | 正过载饱和于 +32767，全部样本计为 clipped | 通过 | 40/40 clipped；scale 锚定 1e-8 |
| Q-03 | 负过载饱和于 −32768，全部样本计为 clipped | 通过 | 20/20 clipped；存储值恒为 −32768 |
| Q-04 | sub-LSB 常量塌陷到整数零，近零计数与误差如实上报 | 通过 | 40/40 near-zero；max error 1e-7；scale 100.0 |
| Q-05 | 全零通道保持中性 scale 100.0，无 clip、零误差 | 通过 | near-zero 40，clipped 0，error 0 |
| Q-06 | 混合动态范围按通道独立 fit-to-range | 通过 | 大通道 scale 1e-6，小通道 scale 100.0；小通道 LSB 3.05e-6，峰值 7.49e-5，仅 1 点近零，无 clip |
| Q-07 | scale 十次除尽后锚定 1e-8 的下界行为 | 观察项 | 仍过载的样本被 clip；sidecar 无独立的 "scale 耗尽" 布尔位，过载可由 `clipped_samples == 点数` 且 `sf == 1e-8` 推断（见 O-1） |

量化口径（与 writer 实现一致）：`value_scale = 32768/10 × scale_factor`；`rounded = int(round(physical × value_scale))`；clip 到 [−32768, 32767]；物理重建 `stored / value_scale`。

## 5. 头部固定偏移 / 小端 / pyabf 回读一致性

| ID | 检查 | 结果 | 关键观测 |
| --- | --- | --- | --- |
| H-01 | magic `ABF `、版本 1.65、gap-free 模式 3、int16 数据格式 | 通过 | 字节与 pyabf 解析一致 |
| H-02 | 通道数、sweep 点数、聚合采集长度、补齐后文件大小 | 通过 | 大小 = (12 + ⌈Nch·Npt·2/512⌉)·512 |
| H-03 | 采样间隔按 1e6/(rate·Nch) 存储；pyabf 除以通道数后恢复 100 Hz | 通过 | `fADCSampleInterval` 偏移 122 |
| H-04 | 通道名/单位按 kind 默认值回读一致 | 通过 | TIC→counts，UV→mAU |
| H-05 | ADC 量程 10.0、分辨率 32768 | 通过 | 偏移 244 / 252 |
| H-06 | 数据段起点 = 12 个头块（6144 B）；数据点数一致 | 通过 | `lDataSectionPtr` 偏移 40 |
| H-07 | header 缩放因子与 sidecar 在 float32 往返容差内一致 | 通过 | 0.01 经 float32 存储为 0.009999999776，偏差在 float32 epsilon 内 |
| H-08 | point-major / channel-minor 多路复用顺序与 pyabf `sweepY` 一致 | 通过 | 独立解码 vs pyabf 最大差 **0.0**（两通道） |
| H-09 | reader 重建增益为编码缩放的逆；偏移回读为零 | 通过 | 增益 0.03051758（sf=0.01），`_dataOffset` 0.0 |
| H-10 | 多字节字段显式小端；通道数、聚合长度字节抽查 | 通过 | writer 全部 `struct.pack_into` 格式带 `<` 前缀（源码静态审计） |
| H-11 | 超长通道名（10 B）/单位（8 B）按固定宽度截断，不崩溃 | 通过 | `LONG_CHANNEL_NAME_XYZ`→`LONG_CHANN`，`mAU_per_cm_999`→`mAU_per_`；行为已文档化 |
| H-12 | writer 偏移表与 pyabf 2.3.8 `headerV1.py` 逐字段对照 | 通过（静态） | 23 个已写字段偏移全部一一对应，无错配 |
| H-13 | `sweepCount=1`；pyabf 优先读扩展 128s 注释，空时回退 56s 旧注释 | 通过 | pyabf `abf.py:210-213` |

已核对偏移对照（writer ↔ pyabf）：签名 0、版本 4、模式 8、采集长度 10、episode 16、数据段指针 40、数据格式 100、通道数 120、采样间隔 122、每 episode 点数 138、量程 244、分辨率 252、物理到逻辑映射 378、采样序列 410、通道名 442、单位 602、程控增益 730、仪器缩放 922、仪器偏移 986、信号增益 1050、信号偏移 1114、旧注释 310、新注释 5154。

## 6. lossy / non-raw 披露一致性

| ID | 路径 | 结果 | 观测 |
| --- | --- | --- | --- |
| D-01 | strict（默认）直接写出 | 通过 | `lossy=true`、`raw_intensities=false`、`resampled=false`、`interpolation=null`；两条注释字段均含 lossy/not-raw 标记 |
| D-02 | resample 路径 | 通过 | `lossy=true`、`raw_intensities=false`、`resampled=true`、`interpolation=linear`；注释含 resampled + lossy 标记 |
| D-03 | 调用方 stream（BytesIO，不落 sidecar） | 通过 | header 注释仍带 lossy/non-raw 标记；sidecar 字段为空 |
| D-04 | `convert()` 原生色谱 | 通过 | 终态 ABF 与 `<abf>.json` sidecar 成对；标志 `lossy=true / raw_intensities=false`；工作目录无 `.partial*` 孤儿 |
| D-05 | `convert()` derived-TIC（无原生色谱，由谱图求和） | 通过 | 同一套 `lossy=true / raw_intensities=false` 标志；sidecar 成对 |
| D-06 | 长 sidecar 名下旧 56s 注释截断 | 观察项 | 侧car 指针在旧字段被截断，但 lossy/not-raw 标记仍在；扩展 128s 字段保留全名（见 O-2） |
| D-07 | docs/CLI 残留 raw/lossless 措辞审计 | 通过（附遗留项） | CLI ABF 描述为色谱通道导出、谱图不可转 ABF；代码路径一致；文档/日志项处置见第 7 节（F-01/F-02 已修复，F-03 快照保留） |

## 7. 问题清单与处置

### 7.1 本轮已修复（文档，非 src）

**F-01 — strict 路径标题 "lossless container" 矛盾（已修复）**

- 原位置：`docs/RED_TEAM_WRITERS.md:135`（旧标题 `### Strict default (lossless container for uniform traces)`）
- 处置：标题改为 `### Strict default (int16 quantized; lossy, not raw)`（:136），并补一句 strict 仅表示不重采样、仍经 int16 量化、sidecar 标记 `lossy=true / raw_intensities=false`。
- 依据：`src/agilent_raw/writers/abf.py:728-729` 两种模式均写 `lossy=True`、`raw_intensities=False`；`docs/BLOCKERS.md` B37 已闭合。

**F-02 — B33 convert sidecar 开放/xfail 假状态（已修复）**

- 原位置：`docs/RED_TEAM_WRITERS.md:179-191`，残留跟进注记 :301
- 处置：小节改为 `### Closed — convert sidecar pairing (B33)`（:185）；第一条改为已修复陈述并引用当前回归：`test_convert_error_contract.py::test_abf_sidecar_receives_final_path_and_lands_beside_abf`、`test_abf_writer_failure_removes_committed_sidecar`、`test_abf_missing_staged_file_leaves_no_committed_sidecar`、`test_explicit_sidecar_option_is_passed_through`、`test_real_resample_sidecar_lands_next_to_final_abf`，以及 `test_notebook_acceptance.py::test_convert_resample_sidecar_lands_next_to_final_abf`；删除 xfail/待修/孤儿复现描述。:262-264 与 :312 两处残留注记同步更新。
- 依据：`docs/BLOCKERS.md` B33 已闭合（convert contract 16 passed、Notebook 双模式 14 passed、无 `.partial*` 孤儿）；`src/agilent_raw/convert.py:151-161,175-177` 注入终态 sidecar 路径并在提升失败时回滚；fake-reader 实测产出成对 `conv.abf` + `conv.abf.json`。

### 7.2 保留观察（历史快照，日志未篡改）

**F-03 — 历史日志旧 rootdir / 旧测试名（保留原状，标注为快照）**

- 位置：`docs/evidence/redteam_writers_suite_20261217.log:4,57`
- 处置：按约束**未修改该历史日志**。第 57 行测试名 `test_abf_strict_sidecar_marks_raw_and_lossless` 是 B37 更名前的旧名，本仓库当前测试为 `tests/test_redteam_writers.py:677 test_abf_strict_sidecar_marks_quantized_lossy_non_raw`，旧名在 `tests/` 中已不存在；第 4 行 rootdir 在工作区已脱敏为 `<repo-root>`（提交基线中为兄弟检出 `agilent-raw` 路径，该脱敏改动非本轮产生）。
- 口径：该日志视为更名前快照，不得作为当前契约引用；当前计数以重跑 `tests/test_redteam_writers.py` 为准（本次 56 passed，0 xfail）。

## 8. 观察项与已知边界

- **O-1 缩放耗尽无独立标志位**：scale 经十次十进制除尽后锚定 1e-8，仍超量程的样本被 clip。sidecar 没有专门的 scale-exhausted 布尔位；过载可由 `clipped_samples == 样本数` 且 `instrument_scale_factor == 1e-8` 推断。每通道 clip 数、最大绝对量化误差、近零计数均已上报。
- **O-2 旧注释截断**：长文件名下 56 字节旧注释在 sidecar 指针前截断，lossy/not-raw 标记仍容纳其中；pyabf 优先读 128 字节扩展字段。`docs/ABF.md:142` 已记录旧字段为截断字段。
- **O-3 固定宽度截断**：通道名 10 B、单位 8 B，超长按 ASCII 截断且不报错；属 ABF1 布局约束，`docs/ABF.md:23-24` 已文档化，非 writer 损坏。
- **O-4 float32 头部往返**：缩放因子以 float32 存储，reader 在 float64 内重建增益；int16 层面独立解码与 pyabf 完全一致（差 0.0），增益残差在 float32 epsilon 以内。
- **O-5 解码器覆盖边界**：ABF1 固定偏移布局仅与 pyabf 2.3.8 内置 reader 源码对照；无语厂商参考 ABF1 解码器或仪器校准量值。writer/reader 一致不等于测量正确性。

## 9. 未重复的已闭合套件

本波次不复检以下已由既有套件覆盖的断言（清单见证据 JSON `scope.out_of_scope_not_repeated`）：magic/布局、名称/单位/速率、pyabf 往返、stream 生命周期不关闭、谱图载荷拒绝、空输入、长度不符、非均匀网格、速率不符、>16 通道、单位映射、重采样对齐/sidecar、过采样、rate/points 一致与不一致、规格必填、非有限值、单点、strict 头部标记、近零塌陷、位移网格、极端量程 clip、小端字段、成对提交、回滚无孤儿。

## 10. 基线回归

| 测试文件 | 结果 |
| --- | --- |
| `tests/test_abf_writer.py` | 通过 |
| `tests/test_resample_scientific.py` | 通过 |
| `tests/test_redteam_writers.py` | 通过 |
| `tests/test_convert_error_contract.py` | 通过 |
| `tests/test_notebook_acceptance.py` | 通过 |
| `tests/test_cli_resample.py` | 通过 |

合计 **155 passed**（Linux x86_64，Python 3.12.11，NumPy 1.26.4，pyabf 2.3.8，pytest 9.2.0）。
