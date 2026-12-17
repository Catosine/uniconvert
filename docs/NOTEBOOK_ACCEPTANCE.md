# Notebook 独立验收报告 — `notebooks/quickstart.ipynb`

- 验收时间：2026-12-17（Asia/Shanghai）
- 验收对象：`notebooks/quickstart.ipynb`
- 自有文件：`tests/test_notebook_acceptance.py`、本报告
- 未改动：Notebook 本体、`src/`、其他 `tests/`、既有 `docs/` 文件
- 验收方式：committed 输出静态复核 + 独立 fresh fixture 读取比对 + nbclient 新内核实际重跑 + writer 级独立冒烟，不做伪代码通读

## 1. 结论

**验收通过，全部用例绿色，无遗留 xfail / 阻塞项。** 已保存输出与新内核重跑均通过复核；orange / copper / gold 的 mzML、MS1 转换与 pymzML / pyteomics / pyabf 独立回读证据齐全；ABF 严格模式拒绝路径、`resample=True` 重采样演示（含 lossy 说明与 pyabf 回读残差）、`convert()` 路径 sidecar 成对落地均有真实证据。

测试结果（仓库根目录执行，最终稳定快照）：

```
验收套件 tests/test_notebook_acceptance.py：8 passed
合并实现测试 tests/test_notebook.py：11 passed（3 + 8）
```

- 通过：已保存输出真实性、fixture 计数独立比对、mzML/MS1 与第三方回读、严格拒绝与严格回读、新内核实际重跑、Notebook resample 演示证据、writer resample 独立冒烟、convert 路径 sidecar 成对落地。

> 复核早期源码与 Notebook 曾被并行修改：出现过一次新内核 180 s 超时（ZMQ socket 关闭）与一次中途编辑态的 `AttributeError`，源码稳定后重跑均通过；报告数字以最终稳定快照为准。

## 2. 执行环境

| 项 | 值 |
| --- | --- |
| 平台 | Linux 6.6.95 x86_64 / glibc 2.35 |
| Python | 3.12.11 |
| pytest | 9.2.0 |
| nbformat / nbclient | 5.11.1 / 0.11.0 |
| pymzml | 2.6.1 |
| pyteomics + psims | pyteomics 可用 / psims 1.4.0 |
| pyabf | 2.3.8 |
| numpy / matplotlib | 1.26.4 / 3.11.0 |
| agilent_raw | 0.1.0（`src/` 直挂 `sys.path`） |

## 3. 已复核通过的证据

### 3.1 已保存输出来自真实执行

- 所有 code cell 均有正整数 `execution_count`，按 cell 顺序严格递增、无重复。
- 全 notebook 无 `output_type == "error"`；stream 文本中无 `Traceback (most recent call last)`。
- 保存 stdout stream 与 matplotlib `image/png` 图齐全。
- 保存数字与**独立 fresh 读取**（不经 Notebook 缓存，直接 `open_raw` 三个 fixture）一致：

| fixture | 保存 scans | 独立读取 scans | 保存 peaks0 | 独立读取 peaks0 |
| --- | --- | --- | --- | --- |
| orange | 469 | 469 | 768 | 768 |
| copper | 4 | 4 | 40 | 40 |
| gold | 3 | 3 | 40 | 40 |

### 3.2 mzML / MS1 转换与第三方回读证据

数字取自 committed notebook 已保存输出；回读计数与源谱图计数逐 fixture 核对一致。

| fixture | mzML `spectra_written` / 大小 | MS1 `spectra_written` / 大小 | pymzML 回读 | pyteomics 回读 |
| --- | --- | --- | --- | --- |
| orange | 469 / 2,752,669 B | 469 / 4,385,790 B | spectra=469 (source=469)，首帧 768 峰，m/z 150.2 | spectra=469，peaks0=768，mz0=150.200，int0=3083.0，RT=1.42（source peaks=768） |
| copper | 4 / 11,465 B | 4 / 2,611 B | spectra=4 (source=4)，首帧 40 峰，m/z 101.0147 | spectra=4，peaks0=40，mz0=101.015，int0=613.0，RT=2.068（source peaks=40） |
| gold | 3 / 9,922 B | 3 / 2,512 B | spectra=3 (source=3)，首帧 40 峰，m/z 101.0147 | spectra=3，peaks0=40，mz0=101.015，int0=613.0，RT=2.068（source peaks=40） |

回读使用与写入方无关的第三方库（pymzML、pyteomics），非自写解析器互证。

### 3.3 ABF 严格模式边界证据

- **orange / copper 被拒绝**：`FormatError: ABF channel TIC time grid is not equally spaced (max dt deviation 0.001 s vs median dt 0.379 s); ABF1 traces require a uniform sample interval.`（copper 中位 dt 0.101 s）。
- **gold 严格网格写出成功**：`abf OK | channels=1 | size=6656 B`。
- **谱图 -> ABF 被契约拒绝**：`UnsupportedFormatError: ABF is not an m/z spectrum container … Export mzML instead`。
- **pyabf 独立回读 gold 严格 ABF**：`channels=1 names=['TIC'] units=['counts'] sampleRate=9.000 Hz points=3`；`max |ABF 回读 - 源 TIC|（int16 量化后）= 1.354`。
- 汇总表 strict 列与逐 fixture 结果一致：orange `rejected`、copper `rejected`、gold `ok`。

### 3.4 Notebook resample 演示证据（`resample=True` 路径）

Notebook 对严格模式被拒的 orange / copper 显式走重采样路径（直接调用 `write_abf`，`num_points` 取源谱图数），并读取 sidecar JSON：

| fixture | 重采样写出 | sidecar / 插值标记 | pyabf 回读残差 |
| --- | --- | --- | --- |
| orange | `points=469, rate=2.641 Hz, channels=1` | `resampled=True interpolation=linear lossy=True raw_intensities=False` | `points=469`，线性插值参考 vs ABF 回读最大偏差 567.3（含 int16 量化） |
| copper | `points=4, rate=9.934 Hz, channels=1` | 同上 | `points=4`，最大偏差 1.4 |

- 回读单元明确标注：**“重采样轨迹为插值近似，非原始采集强度”**；汇总表 `ABF resample` 列：orange `ok`、copper `ok`、gold `-`。
- 边界说明写入 Notebook 末单元：`resample=True` 为线性插值的 lossy 重采样，ABF 轨迹不是原始采集强度。
- 验收测试交叉核对：重采样点数 == 源 scans（orange 469、copper 4）；回读点数一致；lossy / 插值标记齐全。

### 3.5 新内核实际重跑（非伪代码审阅）

`nbclient.NotebookClient` 以 fresh kernel 执行 committed notebook，`allow_errors=False`：无 cell error 输出，且产出 stream / 图。CEO 要求的“实际执行成功”在当前源码状态下成立。

### 3.6 Writer 侧 resample 独立冒烟（Notebook 之外）

直接调用 `write_abf`（不经 Notebook、不经 `convert()`），对 orange 派生 TIC（非等间隔，469 点）执行 `resample=True, num_points=200, sidecar=…`：

- sidecar：`resampled=true`、`lossy=true`、`interpolation="linear"`；target grid 1.420–178.604 s / 200 点；channel `source_points=469`；`clipped_samples=[0]`。
- pyabf 回读：200 点；与 `np.interp` 线性插值源序列比对，最大偏差 558.24、中位 315.76；int16 量化步长 305.18，最大偏差 ≈1.83 步（测试阈值 ≤3 步）。

### 3.7 `convert()` 路径 sidecar 成对落地证据

经 `convert()` 导出 orange resample ABF（`resample=True, num_points=200`）：最终目录仅含 `via-convert.abf` 与 `via-convert.abf.json`，无 `.partial` / `.partial.json` 孤儿。sidecar 内容核对：`resampled=True`、`lossy=True`、`interpolation=linear`、`target_grid.num_points=200`、`channels[0].source_points=469`。

`convert()` 现在把 sidecar 暂存在 `.partial.json` 旁，提交时先迁 sidecar 再迁主文件；主文件改名失败会回滚已落地的 sidecar，异常路径清理暂存文件。

## 4. 验收事项闭环与观察项

### B1（已闭合）：Notebook resample 演示

初验时 writer 已暴露 `resample` 而 Notebook 未演示；本轮复核 Notebook 已补齐显式 `resample=True`、目标网格 `num_points`、sidecar 读取、lossy / 线性插值标记、pyabf 回读残差与“非原始采集强度”边界说明（见 3.4）。对应 `docs/BLOCKERS.md` B20 的 Notebook 侧要求已满足。

### B2（已闭合）：`convert()` 路径 sidecar 随最终 ABF 成对落地

- **早期事实**：`convert()` 先写 `.{name}.abf.{pid}.partial`，writer 把 sidecar 写到 partial 旁（`.partial.json`），`os.replace` 只移动 ABF；最终 `<out>.json` 缺失，暂存 sidecar 成为孤儿。
- **修复**：`convert()` 为 ABF 导出暂存 `.partial` 与 `.partial.json` 成对文件；提交时先迁 sidecar 到 `<out>.json`，再迁主 ABF；主文件改名失败回滚 sidecar，异常路径清理暂存件。调用方显式传入 `sidecar` 时仍由 writer 掌控该路径。
- **验收**：`test_convert_resample_sidecar_lands_next_to_final_abf` 为普通通过用例——断言最终旁侧 sidecar 存在、内容标记正确（`resampled/lossy/interpolation/target_grid/source_points`），且临时目录无 `*.partial*` 残留。

### 观察项（非阻塞）

- pyabf 对低采样率轨迹把 `sweepX` 显示为采样索引 `0..n-1`、`sampleRate` 整数截断：resample orange 目标 2.641 Hz，pyabf 报 2 Hz；strict gold 目标约 9.9 Hz，报 9.000 Hz；ABF 头内间隔本身正确。**秒级时间轴应以 sidecar `target_grid` 为准，不要用 `pyabf.sweepX` 直接做秒级比对。** Notebook 回读单元已注明“整数截断”。
- 可选依赖边界：pymzML / pyteomics / pyabf 在 Notebook 内 try-import，缺失时记录边界消息而非伪造成成功；本环境三者均可用，回读证据完整。

## 5. 验收测试清单

`tests/test_notebook_acceptance.py`：

| 测试 | 性质 | 断言要点 |
| --- | --- | --- |
| `test_committed_notebook_execution_is_real` | 静态 | 执行计数正整数且递增、无 error 输出、无 traceback、stream / 图数量达标 |
| `test_saved_counts_match_independent_fixture_read` | 独立读取 | 保存 scans / peaks0 与 fresh `open_raw` 结果逐 fixture 一致 |
| `test_mzml_ms1_export_and_readback_evidence` | 静态 + 独立读取 | mzML / MS1 写出计数等于源谱图数；pymzML / pyteomics 回读谱图数、首帧峰数一致 |
| `test_abf_strict_rejection_and_roundtrip_evidence` | 静态 | orange / copper `FormatError` 非等间隔；gold OK；谱图 `UnsupportedFormatError`；pyabf 严格回读与误差行；汇总表 strict 列一致 |
| `test_notebook_reexecutes_in_fresh_kernel` | 实际执行 | nbclient 新内核跑通全部 cell，无错误输出 |
| `test_resample_demo_evidence_in_notebook` | 静态 + 独立读取 | writer 支持 resample 后，Notebook 具备 `resample=True` / `num_points` / sidecar；写出行 lossy=True、linear、raw_intensities=False；pyabf 回读残差与“插值近似”说明；汇总表 resample 列一致 |
| `test_writer_resample_smoke_independent` | writer 冒烟 | 直接 `write_abf(resample=True)` + pyabf 回读 + sidecar lossy 标记；回读偏差 ≤3 量化步 |
| `test_convert_resample_sidecar_lands_next_to_final_abf` | convert 接线 | convert 路径 sidecar 与最终 ABF 成对落地；sidecar 内容标记正确；无 `.partial*` 孤儿残留 |

### 未覆盖范围

- 未逐字段校验 mzML schema（由 `tests/test_mzml_writer.py` 覆盖）；
- 未运行 external 大型语料（`external` marker）；
- 未修改任何被验收文件；Notebook 转换产物只落临时目录，`notebooks/` 下无提交的二进制。

## 6. 复现命令

```bash
cd agilent-raw
python -m pytest tests/test_notebook.py tests/test_notebook_acceptance.py -q
```

当前全部验收项与 Notebook 实现测试均为通过状态。
