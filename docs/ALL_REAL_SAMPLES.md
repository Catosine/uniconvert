# 全真实样本端到端验收记录（ALL REAL SAMPLES）

- 生成时间：2026-12-17 18:52 (+08:00)
- 数据来源：`artifacts/verification/all_real_samples.json`（逐样本原始记录、回读比对、provenance、资源实测均在该 JSON 内）
- 样本清单：`tests/golden_manifest.json`（13 个 bundle，引用值由独立 rainbow 读取器于 2026-12-17 标定）
- 样本根目录：`<rainbow-corpus-root>`
- 代码快照：含主维护者提交 `06c7e2e`（按 source 文件 + SIM 模式修正多通道 ChemStation 谱筛选，green 4/4、yellow 2/2）。该提交保留未覆盖；未改 src/tests，未触碰 remote。

## 1. 结论（先读）

| 状态 | 数量 | 含义 |
|---|---:|---|
| verified | 7 | 读取器正常打开；manifest 标定的扫描数、RT 首尾、TIC 最大值/总量/TIC-max 扫描位、标定负峰全部通过；mzML 与 CSV 经独立解析器回读一致（green 大 bundle 导出按策略 deferred，见 §4） |
| reader_ok_no_ms_reference | 6 | 读取器正常打开，bundle 无 MS 参考标定（centroid/纯辅助通道）；数值比对 N/A，不等于对照参考通过 |
| blocked / missing | 0 | 本轮无读取器阻塞、无缺 bundle、无 missing skip |

**pytest 现状（`tests/test_real_samples.py`）**

| 运行模式 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| 默认（不设 `AGILENT_RAW_SAMPLE_INCLUDE_ALL`） | 11 | 0 | 4 |
| `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1` | 15 | 0 | 0 |

- 默认模式 4 个跳过全部是 green 非默认守卫（`test_real_samples.py:230`）；**跳过不是通过**。
- 全样本模式 15 用例全部通过：green 4 条 MS 通道、yellow 2 条流均通过选择器与参考比对。
- copper / gold / bronze / brown / pink / red 在 pytest 中没有参数化 MS 用例（manifest 无 `ms_recordings`），由本次独立审计覆盖。

### 待办（findings，详见第 5 节）

- **F1 纯辅助通道 bundle 的 mzML 导出**：bronze / brown / pink / red 无 MS 谱，写 mzML 被 `FormatError: Acquisition contains no mass spectra` 拒绝；辅助通道本身读取正常。属导出范围边界，不是读取失败。
- 上一轮记录的 green 选择器误标已在 `06c7e2e` 修复：green 四通道按 `SIM/monitoring=true` + `source_file` 筛选，4/4 命中参考。
- 上一轮 copper CSV 空扫描回读崩溃已闭环：CSV 回读 4/4 一致，空扫描保留。
- 上一轮 bronze 读取器 `AgilentRawError` 阻塞已闭环：读取器可打开 186 条 DAD 通道。

## 2. 样本获取与 provenance

语料已恢复到本地样本根目录；逐文件 size + sha256 对 manifest 标定值复核一致。公开源为 manifest 指定的 rainbow 仓库固定 commit，仅做只读校验，未向 remote 推送或写入。

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/evanyeyeye/rainbow |
| commit | `64d45b034f74b3f004f6419ca54057178a37a2f2` |
| 包地址 | `https://codeload.github.com/evanyeyeye/rainbow/tar.gz/64d45b034f74b3f004f6419ca54057178a37a2f2` |
| 仓内路径 | `tests/inputs/<bundle>.D` |
| 本地根目录 | `<rainbow-corpus-root>` |

| bundle | 本地路径 | 文件数 | 校验结果 |
|---|---|---:|---|
| green-chemstation-multi-ms | `inputs/green.D` | 15 | 全部 size/sha256 一致 |
| pink-chemstation-uv | `inputs/pink.D` | 7 | 全部一致 |
| red-chemstation-uv-cad | `inputs/red.D` | 21 | 全部一致 |

公开源中三个 bundle 均存在，无 HTTP 404 或缺文件。外部样本文件不纳入 git 提交。

## 3. 环境

| 项 | 值 |
|---|---|
| 平台 | Linux 6.6.95 x86_64 (glibc 2.35) |
| Python | 3.12.11（系统解释器；`.venv-sdist` / `.venv-smoke` 缺 pyteomics/pymzml/rainbow，未使用） |
| numpy / pyteomics / pymzml / rainbow | 1.26.4 / 5.0.2 / 2.6.1 / 1.10.0 |
| CPU / 内存 / 交换 | 2 核 / 总 4032 MiB / 可用约 2.4 GiB / 无 swap |

回读口径：mzML 用 pyteomics 逐点比对 m/z、强度、RT、ms level、极性，再用 pymzml 做计数与 RT 二次核对；CSV 用独立 `csv.DictReader` 行解析。负强度按原值保留参与比对，符号本身不作失败判据；仅 NaN/Inf、m/z 与强度长度不一致判失败。RSS 为单进程高水位（`ru_maxrss`），跨样本累计，不是单样本瞬时占用。

## 4. 逐样本记录

RT 单位为秒（项目契约）；参考值原始单位为分钟。“排序”列同时检查谱内 m/z 是否非降序、通道 RT 是否单调非降。

| # | 样本 ID | 家族 | 默认 | 状态 | 色谱/辅助通道 | 扫描数 / 峰数 | RT 首→末 (s) | RT 排序 | 负强度 | mzML 独立回读 | CSV 回读 | rainbow oracle |
|--:|---|---|:--:|---|---|---|---|---|---:|---|---|---|
| 1 | orange-chemstation-ms | chemstation | 是 | verified | TIC×1（469 点） | 469 / 282 512 | 1.420 → 178.604 | 单调；m/z 有序 | 0 | 469/469 点值一致；pymzml 469 | 469/469 一致 | 扫描数 469、RT 一致 |
| 2 | yellow-chemstation-gc-ms | chemstation | 是 | verified | `TIC:data.ms` 1307；`TIC:dataSim.ms` 1309 | 2616 / 199 909（Scan 1307 + SIM 1309） | 5.733 → 510.280 | 交织整体非单调（设计如此）；Scan/SIM 子流各自单调；m/z 有序 | 0 | 2616/2616 一致 | 2616/2616 一致 | 两流扫描数、RT 一致 |
| 3 | green-chemstation-multi-ms | chemstation | 否 | verified | TIC×4（147192 / 147217 / 147251 / 146020 点） | 587 680 / 587 680（SIM 单离子，每扫描 1 峰） | 2.835 → 8869.644 | 四通道交织整体非单调；按文件分组各自单调；m/z 有序 | 0 | 导出按策略 deferred（大 bundle，manifest `roundtrip=false`） | 同左 | 4 通道扫描数与 RT 首尾一致 |
| 4 | amber-masshunter-profile | MassHunter profile | 是 | verified | 无 | 500 / 103 000 | 2.452 → 252.154 | 单调；m/z 有序 | 0 | 500/500 一致；pymzml 500 | 500/500 一致 | 扫描数 500、RT 一致 |
| 5 | cyan-masshunter-profile | MassHunter profile | 是 | verified | 无 | 3 / 315 456 | 174.739 → 175.737 | 单调；m/z 有序 | 0 | 3/3 一致 | 3/3 一致 | 扫描数 3、RT 一致 |
| 6 | magenta-masshunter-profile | MassHunter profile | 是 | verified | 无 | 3 / 382 848 | 195.394 → 197.328 | 单调；m/z 有序 | 0 | 3/3 一致 | 3/3 一致 | 扫描数 3、RT 一致 |
| 7 | silver-masshunter-icpms | MassHunter ICP-MS（level=2 监测标签，非 MS/MS） | 是 | verified（峰值保真，非 MS/MS 前体验证） | 无 | 1861 / 3722 | 0.423 → 750.014 | 单调；m/z 有序 | **3 点 -1.0**（m/z 12.0，扫描 174/177/178）逐点保留，标定负峰核对通过 | 1861/1861 一致 | 1861/1861 一致 | 扫描数 1861、RT 一致；无前体 m/z / 电荷 / 隔离窗口 / 碰撞能 |
| 8 | copper-masshunter-centroid | MassHunter centroid | 否 | reader_ok_no_ms_reference | 无 | 4 / 112（峰 40/35/37/0，含 1 空扫描） | 2.068 → 2.370 | 单调；m/z 有序 | 0 | 4/4 一致 | 4/4 一致（空扫描保留） | rainbow `blocked_dependency`（python-lzf）；openaraw `fails`（manifest 记录，未当通过） |
| 9 | gold-masshunter-centroid | MassHunter centroid | 否 | reader_ok_no_ms_reference | 无 | 3 / 112（40/35/37） | 2.068 → 2.270 | 单调；m/z 有序 | 0 | 3/3 一致 | 3/3 一致 | 同 copper |
| 10 | bronze-masshunter-dad | MassHunter DAD | 否 | reader_ok_no_ms_reference | 186 条 UV：5 `.cg` + `.sp` 181 波长（各 4 点），RT 0.175→1.375 s | 0 MS 谱 | — | 通道时间单调 | 0 | 阻塞：无 MS 谱 | 未导出 | rainbow：5 `.cg` + 1 `.sp`(181 波长) 可读 |
| 11 | brown-chemstation-uv | chemstation UV | 否 | reader_ok_no_ms_reference | 216 条 UV：`dad1.uv` 190–400 nm 211 条 + `dad1A–E.ch` 5 条（1344/1351 点），RT 0.150→537.350 s | 0 MS 谱 | — | 通道时间单调 | 0 | 阻塞：无 MS 谱 | 未导出 | — |
| 12 | pink-chemstation-uv | chemstation UV | 否 | reader_ok_no_ms_reference | 112 条 UV：`DAD1.uv` 190–400 nm 106 条 + `DAD1A–F.ch` 6 条（各 9000 点），RT 0.162→3599.763 s | 0 MS 谱 | — | 通道时间单调 | 0 | 阻塞：无 MS 谱 | 未导出 | — |
| 13 | red-chemstation-uv-cad | chemstation UV/CAD | 否 | reader_ok_no_ms_reference | 109 条：UV 108（106 波长 + 2 `.ch`，各 2100 点）+ `ADC1A.CH` CAD 通道（4200 点），RT 0.047→839.847 s | 0 MS 谱 | — | 通道时间单调 | 0 | 阻塞：无 MS 谱 | 未导出 | — |

### green 大样本实测（资源与进度）

- 参考规模：4 条 MS 通道共 587 680 扫描，RT 0.047→147.827 min；bundle 约 38 MB。
- 实测（本次工作区）：
  - 流式探针（生成器遍历，不在列表中保留谱）：20.93 s，RSS 峰值 194.0 MB。
  - 分组留存运行（按 `source_file` 分组以做参考比对）：22.04 s / 683.8 MB；独立复跑 22.52 s / 744.1 MB 进程高水位。
  - 主机 2 核、4.0 GiB 内存、无 swap；**未出现内存耗尽或超时**，不构成资源阻塞。
- 按通道分组对参考标定值（全部命中）：

| 通道 | 扫描数（读取/参考） | RT 首→末 (s) | TIC max（读取/参考） | TIC 总量（读取/参考） | 首峰（读取/参考） |
|---|---|---|---|---|---|
| MSD1.MS | 147192 / 147192 | 2.835 → 8861.585 | 70 968 / 70 968 | 1 745 722 104 / 同 | 204.3, 207 / 204.0, 207 |
| MSD2.MS | 147217 / 147217 | 2.848 → 8863.105 | 912 256 / 912 256 | 10 759 976 038 / 同 | 162.3, 196 / 162.0, 196 |
| MSD3.MS | 147251 / 147251 | 2.860 → 8865.168 | 1 776 640 / 1 776 640 | 4 405 248 999 / 同 | 223.0, 184 / 223.0, 184 |
| MSD4.MS | 146020 / 146020 | 64.273 → 8869.644 | 124 136 / 124 136 | 578 969 734 / 同 | 588.3, 949 / 588.0, 949 |

m/z 偏差 0.3 Da 为 binning 差异（容差 0.5 Da 内）；强度逐值一致。mzML/CSV 导出按策略 deferred：587k 谱的全量导出不在本轮验收内，未伪称导出回读通过。

### 样本补充说明

- **orange**：ChemStation LC/MSD 全扫 `.MS`；极性 unknown，MS1，centroid。
- **yellow**：GC-MS，Scan 与 SIM 交织；选择器按 `source_file` + `scan_type` / `monitoring` 拆分，两流均未丢弃或重复。
- **amber / cyan / magenta**：profile，极性 negative，无独立色谱通道。
- **silver**：ICP-MS，profile，极性 positive；vendor `MSLevel=2` 是双通道监测通道的级别标签，不是碎裂 MS/MS——记录内没有前体 m/z、电荷、隔离窗口或碰撞能，不计入 MS/MS 覆盖。3 个 -1.0 为原始基线残差，读取器未截断/置零/丢弃。
- **copper / gold**：centroid；manifest 未标定 MS 参考值。rainbow 缺 python-lzf 阻塞、openaraw 解析失败，均按现状记录。
- **bronze / brown / pink / red**：纯辅助通道 bundle，无 MS 谱；辅助通道读取与时间单调性已核对，MS 导出不适用。

## 5. Findings 明细

| 编号 | 样本 | 类别 | 现象 | 建议归属 |
|---|---|---|---|---|
| F1 | bronze / brown / pink / red | 导出范围边界 | 无 MS 谱时 mzML 写入被 `Acquisition contains no mass spectra` 拒绝；UV/CAD 通道读取正常 | 记录为已知边界；若需辅助通道导出（如 ABF/UV）另立用例，不得以 MS 谱冒充 |
| — | green-chemstation-multi-ms | 上轮缺陷已闭环 | 上轮选择器误标导致 4 用例扫描数 0；`06c7e2e` 按 SIM/monitoring + source_file 修正后 4/4 通过 | 无需跟进；保留多通道回归用例 |
| — | copper-masshunter-centroid | 上轮缺陷已闭环 | 上轮 CSV 空扫描空峰行导致 `ValueError`；本轮回读 4/4 一致，空扫描保留 | 无需跟进，保留回归用例 |
| — | bronze-masshunter-dad | 上轮阻塞已闭环 | 上轮 `AgilentRawError`（两后端失败）；本轮读取器打开 186 条 DAD 通道 | 无需跟进；保留 DAD-only 回归覆盖 |

## 6. 可复跑命令

样本根目录固定为 `<rainbow-corpus-root>`：

```bash
cd <repo-root>

# 默认模式（仅 default:true；green 等非默认样本守卫跳过）
PYTHONPATH=src AGILENT_RAW_SAMPLE_ROOT=<rainbow-corpus-root> \
  python3 -m pytest tests/test_real_samples.py -v -ra

# 全样本模式（含 default:false；本轮 15/15 通过）
PYTHONPATH=src AGILENT_RAW_SAMPLE_ROOT=<rainbow-corpus-root> \
  AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 python3 -m pytest tests/test_real_samples.py -v -ra
```

独立回读审计（本报告 JSON 的生成脚本；独立解析器复用 `scripts/verify_real_outputs.py` 的 pyteomics / pymzml / CSV 解析逻辑）：

```bash
PYTHONPATH=src:scripts AGILENT_RAW_SAMPLE_ROOT=<rainbow-corpus-root> \
  AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 python3 <scratch>/audit_all_real.py
# 输出：artifacts/verification/all_real_samples.json
```

> `<scratch>/audit_all_real.py` 为会话临时 runner，不在仓库内；落库可复跑入口是上面两条 pytest 命令。`scripts/verify_real_outputs.py`（写 `real_output_evidence.json`）本轮未执行，避免覆盖其他 agent 在途产物。

## 7. 边界与限制

- manifest fixture 是真实 Agilent 采集的切片/m/z 窗口，不是完整原始运行；通过不代表格式全覆盖。
- 仅解析数据文件，未执行厂商二进制；样本为只读本地校验，未向 remote 推送。
- openaraw 失败在 manifest 中记为 `fails`，本报告同样记失败，未当通过。
- 负强度不视为非法值；只有 NaN/Inf、m/z 与强度长度不一致判失败。
- green 全量 mzML/CSV 导出未在本轮执行；其读取与参考比对结论不覆盖导出回读。
- 验收时代码仍在变动；若 src/tests 后续修复，以复跑结果为准。
