# Notebook 独立验收报告 — `notebooks/quickstart.ipynb`

- 验收时间：2026-12-17（Asia/Shanghai）
- 验收对象：`notebooks/quickstart.ipynb`
- 自有文件：`tests/test_notebook_acceptance.py`、本报告
- 未改动：Notebook 本体、`src/`、其他 `tests/`、既有 `docs/` 文件
- 验收方式： committed 输出静态复核 + 独立 fresh fixture 读取比对 + nbclient 新内核实际重跑 + writer 级独立冒烟，不做伪代码通读

## 1. 结论

**有条件通过。** 已保存输出与新内核重跑均通过复核；orange / copper / gold 的 mzML、MS1 转换与 pymzML / pyteomics / pyabf 独立回读证据齐全；ABF 严格模式拒绝路径有真实输出证据。

未闭合 1 项（阻塞 B1，对应 `docs/BLOCKERS.md` B20 的 Notebook 侧剩余项）：**Notebook 尚未演示 `resample=True` 重采样路径**。另记录 1 个 convert 层接线缺陷（B2，测试以 xfail 复现，非 Notebook 问题）。

独立验收测试结果（仓库根目录执行）：

```
6 passed, 1 failed (resample 门控, 预期阻塞), 1 xfailed (B2 缺陷复现)
```

与既有 `tests/test_notebook.py` 合并运行：`9 passed, 1 failed, 1 xfailed`，无收集冲突。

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

- 24 个 cell；所有 code cell 均有正整数 `execution_count`，按 cell 顺序严格递增、无重复。
- 全 notebook 无 `output_type == "error"`；stream 文本中无 `Traceback (most recent call last)`。
- 保存 stdout stream ≥ 5 路，matplotlib `image/png` 图 ≥ 1 张。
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
- 汇总表（末 cell）与逐 fixture 结果一致：orange `rejected`、copper `rejected`、gold `ok`。

### 3.4 新内核实际重跑（非伪代码审阅）

`nbclient.NotebookClient` 以 fresh kernel 执行 committed notebook，`allow_errors=False`：无 cell error 输出，且产出了 stream / 图。CEO 要求的“实际执行成功”在当前源码状态下成立。

### 3.5 Writer 侧 resample 独立冒烟（Notebook 之外）

直接调用 `write_abf`（不经 Notebook），对 orange 派生 TIC（非等间隔，469 点）执行 `resample=True, num_points=200, sidecar=…`：

- sidecar：`resampled=true`、`lossy=true`、`interpolation="linear"`；target grid 1.420–178.604 s / 200 点；channel `source_points=469`；`clipped_samples=[0]`。
- pyabf 回读：200 点；与 `np.interp` 线性插值源序列比对，最大偏差 558.24、中位偏差 315.76；int16 量化步长 305.18，最大偏差 ≈1.83 步（测试阈值 ≤3 步）。

**结论：writer 的 resample 能力本身可用；缺口在 Notebook 演示与 convert 接线（见第 4 节）。**

## 4. 阻塞与未闭合项

### B1（阻塞）：Notebook 未演示 `resample=True` 重采样路径

- **事实**：`write_abf` 已暴露 `resample / num_points / sidecar` 参数；committed Notebook 源码与保存输出中检索不到 `resample`、`num_points`、`sidecar`、`lossy / 有损 / 量化 / 插值 / 重采样` 任何字样，也没有第二条绑定到 resample 路径的 pyabf 回读。
- **门控测试**：`test_resample_demo_gate_in_notebook` 失败，缺失要素逐项列出。writer 未落地时该测试自动 skip；writer 落地后转为强制断言。
- **Notebook 需补齐的演示要素**：
  1. 对非等间隔的 orange / copper 显式 `convert(..., writer_options={"resample": True, "num_points": … 或 "sampling_rate": …})`，与默认 strict 拒绝路径并列；
  2. 写明 **lossy** 性质：线性插值、int16 量化、端点 edge-hold / 过采样标记；引用 sidecar JSON（`target_grid`、`channels[]`、`scaling.clipped_samples`）；
  3. pyabf 回读 resampled ABF，给出回读 vs 插值源的误差（最大 / 中位偏差或量化步数）；
  4. 说明 strict 为默认无损路径，`resample=True` 是有损可选路径，二者边界不得混淆。
- **责任归属**：Notebook 实现 agent；验收门控在 `tests/test_notebook_acceptance.py`。对应 `docs/BLOCKERS.md` B20 的 Notebook 侧剩余项。

### B2（缺陷，已 xfail）：`convert()` 路径下 sidecar JSON 未随最终 ABF 落地

- **事实**：`convert()` 先写 `.{name}.abf.{pid}.partial`，writer 把 sidecar 写到 partial 旁（`.partial.json`），`os.replace` 只移动 ABF；最终 `<out>.json` 不存在。`artifacts/verification/redteam_work/{cyan,gold,magenta,silver}/` 下可见同名 `.partial.json` 孤儿，佐证为 convert / writer 接线问题，非个例。
- **复现**：`test_convert_resample_sidecar_lands_next_to_final_abf`（`xfail`, `strict=False`），经 `convert()` 导出 orange resample ABF 后断言最终旁侧 sidecar 存在。
- **修复方向**：`convert()` 在替换产物时同步迁移 sidecar；或 writer 接收最终目标路径再写 sidecar。归属 convert / writer 层，不依赖 Notebook 改动。

### 观察项（非阻塞）

- pyabf 对低采样率轨迹把 `sweepX` 显示为采样索引 `0..n-1`、`sampleRate` 取整：resample 目标 1.123 Hz，ABF 头内间隔 890371.9 µs（正确），pyabf 报 1 Hz；strict gold 目标约 9.9 Hz，报 9.000 Hz。**秒级时间轴应以 sidecar `target_grid` 为准，不要用 `pyabf.sweepX` 直接做秒级比对。**
- 可选依赖边界：pymzML / pyteomics / pyabf 在 Notebook 内 try-import，缺失时记录边界消息而非伪造成成功；本环境三者均可用，回读证据完整。

## 5. 验收测试清单

`tests/test_notebook_acceptance.py`：

| 测试 | 性质 | 断言要点 |
| --- | --- | --- |
| `test_committed_notebook_execution_is_real` | 静态 | 执行计数正整数且递增、无 error 输出、无 traceback、stream / 图数量达标 |
| `test_saved_counts_match_independent_fixture_read` | 独立读取 | 保存 scans / peaks0 与 fresh `open_raw` 结果逐 fixture 一致 |
| `test_mzml_ms1_export_and_readback_evidence` | 静态 + 独立读取 | mzML / MS1 写出计数等于源谱图数；pymzML / pyteomics 回读谱图数、首帧峰数一致 |
| `test_abf_strict_rejection_and_roundtrip_evidence` | 静态 | orange / copper `FormatError` 非等间隔；gold OK；谱图 `UnsupportedFormatError`；pyabf 回读与误差行；汇总表一致 |
| `test_notebook_reexecutes_in_fresh_kernel` | 实际执行 | nbclient 新内核跑通全部 cell，无错误输出 |
| `test_resample_demo_gate_in_notebook` | 门控 | writer 支持 resample 后，Notebook 必须具备 resample 演示 / 目标网格 / lossy 说明 / resampled 回读；当前失败（B1） |
| `test_writer_resample_smoke_independent` | writer 冒烟 | 直接 `write_abf(resample=True)` + pyabf 回读 + sidecar lossy 标记；回读偏差 ≤3 量化步 |
| `test_convert_resample_sidecar_lands_next_to_final_abf` | 缺陷复现 | convert 路径 sidecar 应落在最终 ABF 旁；当前 xfail（B2） |

### 未覆盖范围

- 未逐字段校验 mzML schema（由 `tests/test_mzml_writer.py` 覆盖）；
- 未运行 external 大型语料（`external` marker）；
- 未修改任何被验收文件；Notebook 转换产物只落临时目录，`notebooks/` 下无提交的二进制。

## 6. 复现命令

```bash
cd agilent-raw
python -m pytest tests/test_notebook_acceptance.py -q
```

B1 解除条件：Notebook 补齐第 4 节要素后，`test_resample_demo_gate_in_notebook` 转绿；B2 修复后将对应 xfail 转为常规断言。
