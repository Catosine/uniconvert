# 辅助通道 / 大小写路径 / 单通道 / DAD-only 交叉检查

- 生成时间：2026-12-17 (+08:00)
- 数据来源：`artifacts/verification/auxiliary_case_audit.json`（逐用例通道数、oracle 对照、大小写标记、错误堆栈均在该 JSON 内）
- 语料根目录：`<external-samples-root>`
- 代码快照：仓库 HEAD `b4f7b38`；未改 src、未跑 commit、未触碰 remote。

## 1. 结论（先读）

| 状态 | 数量 | 说明 |
|---|---:|---|
| passed | 23 | 4 个目录路由 + 19 个 standalone `.ch/.uv` 通道文件；路由、通道数、单通道隔离、检测器映射、时间轴有限/单调全部通过 |
| boundary_recorded | 4 | loose `.cg/.sp/.cd/.sd`：注册表路由到 auxiliary，但单文件读取器只接受 `.ch/.uv`，记为已观测边界（见 B1） |
| defect / blocked / skipped | 0 | 无读取失败、无缺样本跳过、无通道错配 |

> **B1 修复衔接（2026-12-17）**：原 4 例 loose 后缀不一致已按 rainbow 实际能力拆分修复——`.cg/.sp` 为可解码通道，`.cd/.sd` 为 DAD 描述符伴生文件。详见 §5.1 与 §8；定向回归见 `tests/test_auxiliary_loose_suffix.py`。

**本审计是独立交叉检查，未重复提交的 routing pytest 套件**（`test_registry_real_layouts.py` / `test_standalone_channels.py` / `test_auxiliary.py` 未在此重跑）。

### 环境

| 项 | 值 |
|---|---|
| Python | 3.12.11 |
| numpy | 1.26.4 |
| rainbow-api | 1.10.0（独立 oracle） |
| oracle 口径 | `rb.read(path)` 的 `datafiles`：detector、xlabels(分钟)、ylabels(波长)；通道数 = 非 MS 文件的 ylabels 列数 |

rainbow 1.10.0 的 `DataFile` 不暴露 `path`，standalone 目标匹配回退到**文件名大小写不敏感**比较（`name.lower()` 对 `target.name.lower()`）。

## 2. 目录路由（4 个真实 bundle）

| Bundle | 期望路由 | 实测路由 | MS 谱数 | 色谱通道数 | oracle 通道数 | 检测器 | 结果 |
|---|---|---|---:|---:|---:|---|---|
| bronze.D | auxiliary（DAD-only AcqData，无 MS payload） | auxiliary | 0 | 186 | 186 | UV | passed |
| brown.D | auxiliary（纯辅助 ChemStation） | auxiliary | 0 | 216 | 216 | UV | passed |
| pink.D | auxiliary（纯辅助 ChemStation） | auxiliary | 0 | 112 | 112 | UV | passed |
| yellow.D | chemstation_ms（legacy `.ms` 优先于共存 AcqData） | chemstation_ms | 2616 | 2（TIC:data.ms / TIC:dataSim.ms） | MS 扫描 2616 | — | passed |

- 三个 auxiliary 目录：0 条 MS 谱，通道数与 rainbow oracle 逐一相等。
- yellow 混合 bundle：legacy `data.ms` / `dataSim.ms` 路由到 ChemStation MS 读取器；FID 通道 `FID1A.ch` **未泄漏**进 MS 读取器（`no_aux_channel_leaked_into_ms_reader = true`），只能通过 standalone 方式打开（见 §3）。

### DAD-only 路由细节（bronze.D）

`AcqData/` 内仅 `DAD1.cd / .cg / .sd / .sp`，无 `MSScan.bin / MSProfile.bin / MSPeak.bin`：

- 注册表判定为 auxiliary（无 MS payload、有辅助证据），未误路由到 MassHunter。
- 读取器产出 186 条 UV 通道：5 条单波长 `.cg`（210/254/260/280/400 nm）+ `.sp` 立方体 181 个波长列；每条 4 点，RT 0.175→1.375 s，时间轴有限且单调。

## 3. Standalone 精确单通道（19 个文件）

打开方式：`open_raw(<file>)` → auxiliary；读取器打开父 bundle 且只保留目标通道。隔离判据：每条色谱的 `metadata.native_file` 等于目标文件名（忽略大小写），无其他文件通道混入；MS 谱数为 0。

| Bundle | 文件 | 文件名大小写 | 路由 | 通道数 | oracle y 列 | 检测器→kind | 点位数 | RT 首→末 (s) | 结果 |
|---|---|---|---|---:|---:|---|---:|---|---|
| brown.D | `dad1.uv` | stem 小写 / ext 小写 | auxiliary | 211 | 211 | UV→UV | 1344 | 0.150 → 537.350 | passed |
| brown.D | `dad1A.ch` | stem 混合 / ext 小写 | auxiliary | 1 | 1 | UV→UV（254 nm） | 1351 | -2.250 → 537.750 | passed |
| brown.D | `dad1B.ch` | 混合 / 小写 | auxiliary | 1 | 1 | UV→UV（210 nm） | 1351 | -2.250 → 537.750 | passed |
| brown.D | `dad1C.ch` | 混合 / 小写 | auxiliary | 1 | 1 | UV→UV（230 nm） | 1351 | -2.250 → 537.750 | passed |
| brown.D | `dad1D.ch` | 混合 / 小写 | auxiliary | 1 | 1 | UV→UV（280 nm） | 1351 | -2.250 → 537.750 | passed |
| brown.D | `dad1E.ch` | 混合 / 小写 | auxiliary | 1 | 1 | UV→UV（230 nm） | 1351 | -2.250 → 537.750 | passed |
| pink.D | `DAD1.uv` | stem 大写 / ext 小写 | auxiliary | 106 | 106 | UV→UV | 9000 | 0.162 → 3599.763 | passed |
| pink.D | `DAD1A.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（210 nm） | 9000 | 0.163 → 3600.000 | passed |
| pink.D | `DAD1B.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（230 nm） | 9000 | 0.163 → 3600.000 | passed |
| pink.D | `DAD1C.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（254 nm） | 9000 | 0.163 → 3600.000 | passed |
| pink.D | `DAD1D.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（280 nm） | 9000 | 0.163 → 3600.000 | passed |
| pink.D | `DAD1E.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（327 nm） | 9000 | 0.163 → 3600.000 | passed |
| pink.D | `DAD1F.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（380 nm） | 9000 | 0.163 → 3600.000 | passed |
| yellow.D | `FID1A.ch` | 大写 / 小写 | auxiliary | 1 | 1 | FID→FID（无波长） | 10197 | 0.050 → 509.850 | passed |
| red.D | `DAD1.UV` | 大写 / **ext 大写** | auxiliary | 106 | 106 | UV→UV | 2100 | 0.312 → 839.912 | passed |
| red.D | `DAD1B.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（280 nm） | 2100 | 0.312 → 839.912 | passed |
| red.D | `DAD1C.ch` | 大写 / 小写 | auxiliary | 1 | 1 | UV→UV（220 nm） | 2100 | 0.312 → 839.912 | passed |
| red.D | `ADC1A.CH` | 大写 / **ext 大写** | auxiliary | 1 | 1 | CAD→other（无波长） | 4200 | 0.047 → 839.847 | passed |
| orange.D | `ADC1A.CH` | 大写 / **ext 大写** | auxiliary | 1 | 1 | ELSD→other（无波长） | 1787 | 0.017 → 178.617 | passed |

- `.uv` 立方体按波长列展开：brown 211 列（190–400 nm，步长 1），pink/red 106 列（190–400 nm，步长 2）；`.ch` 单波长/模拟通道各 1 条。
- 所有通道时间轴有限、单调非降；强度有限。
- 观察项（非失败）：brown 五条 `.ch` 首点 RT 为 -2.250 s，属采集基线偏移，时间轴仍单调、有限，未做截断。
- 检测器映射：UV→`UV`，FID→`FID`，CAD/ELSD 无独立契约 kind，落 `other`，厂商标签保留在 `metadata.detector`。

## 4. 大小写路径矩阵

| 维度 | 实测样本 | 行为 | 结果 |
|---|---|---|---|
| 扩展名小写 `.ch` / `.uv` | brown `dad1A.ch`、pink `DAD1.uv`、yellow `FID1A.ch` | 后缀 `.lower()` 后命中 auxiliary 后缀集 | 通过 |
| 扩展名大写 `.CH` / `.UV` | red `ADC1A.CH`、`DAD1.UV`；orange `ADC1A.CH` | 同样经 `.lower()` 路由 auxiliary | 通过 |
| stem 全小写 | brown `dad1.uv` | 文件名小写匹配 | 通过 |
| stem 混合大小写 | brown `dad1A.ch` | 文件名小写匹配 | 通过 |
| stem 全大写 | pink `DAD1A.ch`、red `DAD1B.ch` | 文件名小写匹配 | 通过 |
| 目录条目匹配 | 四个 bundle 混合大小写文件名 | 目录检测以 `entry.name.lower()` 建表 | 通过 |
| 同名仅大小写不同（`DAD1A.ch` vs `dad1a.ch`） | 语料中不存在该对 | 未触发；读取器按小写名匹配，理论上会落入 ambiguous 分支，需构造用例另验 | 未覆盖 |

## 5. 缺陷与边界

### B1（已修复）：loose 辅助后缀注册表/读取器后缀集不一致

- 原现象：`detect_reader` 把 loose `.cg / .sp / .cd / .sd` 路由到 `auxiliary`；但 `AgilentChromatographyReader` 单文件只接受 `.ch / .uv`，直接打开这四类 loose 文件抛 `UnsupportedFormatError: not an auxiliary channel file`。
- 实测文件（bronze.D/AcqData/）：`DAD1.cg`、`DAD1.sp`、`DAD1.cd`、`DAD1.sd`。
- 能力判定（rainbow-api 1.10.0 实测 + 上游 `masshunter.py` DAD 注释）：DAD 四文件为描述符/数据配对——
  - `.cg`（tag 0x0201）色谱信号数据；`.sp`（tag 0x0203）光谱立方体数据；rainbow 将其列为 `DataFile`。
  - `.cd`（tag 0x0200）索引匹配 `.cg` 的信号；`.sd`（tag 0x0202）索引匹配 `.sp` 的记录；二者是布局描述符，rainbow 不列为 datafile。
- 修复后行为：
  - 可解码后缀 `.ch / .uv / .cg / .sp`：注册表路由 auxiliary；读取器接受为单文件目标。MassHunter DAD 通道位于 `AcqData/` 子目录，读取器向上解析到最近的 `.d` bundle 祖先再交给后端；`.cg` 磁盘文件由 rainbow 拆成每信号派生名（`DAD1A.cg`…`DAD1E.cg`），单文件目标按 `stem + 单字母 + .cg` 规则匹配这些派生名，同文件的多个信号属正常一对多，不误判 ambiguous。
  - 描述符后缀 `.cd / .sd`：注册表直接探测与读取器构造器抛**同一** `UnsupportedFormatError`（descriptor companion，不是独立通道），且在调用后端之前拒绝，不盲读、不伪造通道或谱图。
- 影响面：bundle 目录内打开不受影响（bronze 目录仍为 5 条 `.cg` 信号 + `.sp` 181 波长列）；描述符伴生文件不会泄漏为通道。

### 未发现的问题

- 单通道隔离：19/19 standalone 目标文件无外来通道混入。
- 通道计数：目录与 standalone 全部与 rainbow oracle 相等。
- 时间轴：无 NaN/Inf，无非单调通道。
- 混合 bundle：MS 读取器未吞掉 FID 辅助通道。

## 6. 复跑命令

```bash
cd <workspace-root>/uniconvert-public
PYTHONPATH=src python3 <scratch>/aux_case_audit.py
# 输出：artifacts/verification/auxiliary_case_audit.json
```

> `<scratch>/aux_case_audit.py` 为本轮临时 runner，不在仓库内；独立 oracle 为 rainbow-api 1.10.0。本审计不调用 committed routing pytest 套件；需要回归套件时另行执行 `pytest tests/test_registry_real_layouts.py tests/test_standalone_channels.py tests/test_auxiliary.py`。

## 7. 边界与限制

- 仅解析数据文件，未执行厂商二进制；语料为外部 `artifacts/samples` 只读副本。
- oracle 通道数按非 MS 文件的 ylabels 列数估算；`.sp` 立方体波长列与 `.cg` 单通道之和与读取器产出一致。
- 大小写仅在现有真实文件名上验证；同文件名下大小写冲突的 ambiguous 分支语料中不存在，未覆盖。
- CAD/ELSD 契约 kind 为 `other`，属既定映射，不计为缺陷。

## 8. B1 修复记录（2026-12-17）

改动范围（仅 registry/auxiliary reader 实际相关处 + 本审计 + 定向测试）：

- `src/agilent_raw/registry.py`：后缀集拆为可解码通道 `{.ch, .uv, .cg, .sp}` 与 DAD 描述符 `{.cd, .sd}`；loose 描述符抛 `UnsupportedFormatError`，目录辅助证据只认可解码后缀。
- `src/agilent_raw/readers/auxiliary.py`：单文件接受集对齐为 `{.ch, .uv, .cg, .sp}`；描述符在调用后端前抛同一 `UnsupportedFormatError`；新增最近 `.d` bundle 祖先解析；`.cg` 按 `stem + 单字母` 匹配 rainbow 每信号派生名，多信号属正常一对多。
- `tests/test_auxiliary_loose_suffix.py`：新增定向回归（合成 fake-backend 用例 + bronze 真实用例）。

定向测试结果（Python 3.12.11，rainbow-api 1.10.0）：

| 套件 | 结果 |
|---|---|
| `tests/test_auxiliary_loose_suffix.py` | 19 passed（含 bronze 真实 `.cg` 5 信号、`.sp` 181 列、`.cd/.sd` 拒绝） |
| `tests/test_auxiliary.py` / `test_standalone_channels.py` / `test_redteam_auxiliary.py` / `test_registry_real_layouts.py` | 88 passed，3 skipped（既有样本根缺失跳过，与本改动无关） |

未跑既有全套 942/928；未改 remote、未 commit。描述符文件未被盲读，未从描述符伪造色谱或谱图。
