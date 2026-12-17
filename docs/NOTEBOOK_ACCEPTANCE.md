# Notebook 独立验收报告 — `notebooks/quickstart.ipynb`

- 验收时间：2026-12-17（Asia/Shanghai）
- 验收对象：`notebooks/quickstart.ipynb`
- 自有文件：`tests/test_notebook.py`、`tests/test_notebook_acceptance.py`、本报告、`docs/NOTEBOOK.md`
- 未改动：`src/`、发行侧 `scripts/fetch_rainbow_fixtures.py`、其他 `tests/` 与既有 `docs/`
- 验收方式：committed 输出静态复核 + 合成规格独立比对 + 本机真实 fixture 独立读取（缺失即 skip）+ nbclient 新内核实际重跑 + writer 级独立冒烟，不做伪代码通读

## 1. 结论

**验收通过，全部用例绿色，无遗留 xfail / 阻塞项。** Committed notebook 在强制合成
模式下经 fresh kernel 实际执行并保存非真实谱图输出；旧真实谱图计数 / 指纹已清除。
orange / copper / gold 的 mzML、MS1 转换与 pymzML / pyteomics / pyabf 独立回读证据
齐全；ABF 严格模式拒绝路径、严格与 resample 两种模式均按 c14d0df 合同标记
int16 量化 lossy / non-raw（严格旁车含量化误差与近零舍入统计）、`resample=True`
重采样演示（含 lossy 说明与 pyabf 回读残差）、`convert()` 路径 sidecar 成对落地
均有真实证据。

测试结果（仓库根目录执行，最终稳定快照）：

```
合并执行 tests/test_notebook.py tests/test_notebook_acceptance.py：14 passed
（实现测试 5 + 独立验收 9）
```

- 通过：已保存输出来自真实执行、合成计数独立比对、mzML/MS1 与第三方回读、严格拒绝
  与严格回读、新内核合成模式实际重跑、下载指令与离线 fallback 静态校验、Notebook
  resample 演示证据、writer resample 独立冒烟、convert 路径 sidecar 成对落地。
- 真实 fixture 路径用例在本机样本存在时独立执行；clean clone / 样本缺失时明确
  `pytest.skip`，不再把 committed notebook 的真实计数或图片作为必须。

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

### 3.1 已保存输出来自真实执行（合成模式）

- 所有 code cell 均有正整数 `execution_count`，按 cell 顺序严格递增、无重复。
- 全 notebook 无 `output_type == "error"`；stream 文本中无 `Traceback (most recent call last)`。
- 保存 stdout stream 齐全；按 B34，tracked notebook 内嵌 PNG 数为 0，图在执行时
  重新渲染，不随 blob 提交。
- 保存行均带 `mode=synthetic` 标记；committed streams 中不含真实采集指纹
  （`scans=469`、`peaks=768`）。

合成规格与保存计数一致（独立比对，不经 notebook 缓存）：

| label | 保存 scans | 合成规格 scans | 保存 peaks0 | 合成规格 peaks0 |
| --- | ---: | ---: | ---: | ---: |
| orange | 12 | 12 | 8 | 8 |
| copper | 5 | 5 | 6 | 6 |
| gold | 4 | 4 | 6 | 6 |

### 3.2 mzML / MS1 转换与第三方回读证据

数字取自 committed notebook 已保存输出；回读计数与源谱图计数逐 label 核对一致。

| label | mzML `spectra_written` / 大小 | MS1 `spectra_written` / 大小 | pymzML 回读 | pyteomics 回读 |
| --- | --- | --- | --- | --- |
| orange | 12 / 27,686 B | 12 / 3,120 B | spectra=12 (source=12)，首帧 8 峰，m/z 121.1 | spectra=12，peaks0=8，mz0=121.100，int0=601.0，RT=1.42（source peaks=8） |
| copper | 5 / 12,579 B | 5 / 1,191 B | spectra=5 (source=5)，首帧 6 峰，m/z 101.0 | spectra=5，peaks0=6，mz0=101.000，int0=558.1，RT=2.068（source peaks=6） |
| gold | 4 / 10,477 B | 4 / 974 B | spectra=4 (source=4)，首帧 6 峰，m/z 101.0 | spectra=4，peaks0=6，mz0=101.000，int0=612.0，RT=2.0（source peaks=6） |

回读使用与写入方无关的第三方库（pymzML、pyteomics），非自写解析器互证。

### 3.3 ABF 严格模式边界证据

- **orange / copper 被拒绝**：`FormatError: ABF channel TIC time grid is not equally
  spaced …`（orange max dt 偏差 0.15 s / 中位 dt 0.29 s；copper 0.0845 s /
  0.0575 s）。
- **gold 严格网格写出成功**：`abf OK | channels=1 | size=6656 B`。
- **谱图 -> ABF 被契约拒绝**：`UnsupportedFormatError: ABF is not an m/z spectrum
  container … Export mzML instead`。
- **pyabf 独立回读 gold 严格 ABF**：`channels=1 names=['TIC'] units=['counts']
  sampleRate=4.000 Hz points=4`；`max |ABF 回读 - 源 TIC|（int16 量化后）= 0.116`。
- **严格旁车同样标记 lossy / non-raw（c14d0df 合同）**：gold 严格 ABF 旁车
  `lossy=True raw_intensities=False resampled=False`；通道
  `max_abs_quantization_error=0.1159`、`near_zero_rounding_count=0`、
  `clipped_samples=0`。严格只代表不重采样，强度仍经 int16 量化，不是原始强度
  无损导出。
- 汇总表 strict 列与逐 label 结果一致：orange `rejected`、copper `rejected`、
  gold `ok`。

### 3.4 Notebook resample 演示证据（`resample=True` 路径）

Notebook 对严格模式被拒的 orange / copper 显式走重采样路径（直接调用 `write_abf`，
`num_points` 取源谱图数），并读取 sidecar JSON：

| label | 重采样写出 | sidecar / 插值标记 | pyabf 回读残差 |
| --- | --- | --- | --- |
| orange | `points=12, rate=2.989 Hz, channels=1` | `resampled=True interpolation=linear lossy=True raw_intensities=False` | `points=12`，线性插值参考 vs ABF 回读最大偏差 0.1（含 int16 量化） |
| copper | `points=5, rate=13.245 Hz, channels=1` | 同上 | `points=5`，最大偏差 0.1 |

- 回读单元明确标注：**“重采样轨迹为插值近似，非原始采集强度”**；汇总表
  `ABF resample` 列：orange `ok`、copper `ok`、gold `-`。
- 边界说明写入 Notebook 末单元：严格模式与 resample 模式都经 int16 量化、均为
  lossy / 非原始强度；`resample=True` 另做线性插值，ABF 轨迹不是原始采集强度。
- 验收测试交叉核对：重采样点数 == 源 scans（orange 12、copper 5）；回读点数一致；
  lossy / 插值标记齐全。

### 3.5 新内核实际重跑（非伪代码审阅）

`nbclient.NotebookClient` 以 fresh kernel、强制合成模式执行 committed notebook，
`allow_errors=False`：无 cell error 输出，且产出 stream / 图。CEO 要求的“实际执行
成功”在当前源码状态下成立。

### 3.6 Writer 侧 resample 独立冒烟（Notebook 之外，真实 fixture）

> 本机 `orange.D` 存在时执行；clean clone 无样本则 `pytest.skip`。

直接调用 `write_abf`（不经 Notebook、不经 `convert()`），对 orange 派生 TIC（非等
间隔，469 点）执行 `resample=True, num_points=200, sidecar=…`：

- sidecar：`resampled=true`、`lossy=true`、`interpolation="linear"`；target grid
  200 点；channel `source_points=469`；`clipped_samples=[0]`。
- pyabf 回读：200 点；与 `np.interp` 线性插值源序列比对，偏差 ≤3 个 int16 量化步。

### 3.7 `convert()` 路径 sidecar 成对落地证据（真实 fixture）

> 本机 `orange.D` 存在时执行；缺失则 skip。

经 `convert()` 导出 orange resample ABF（`resample=True, num_points=200`）：最终目录
仅含 `via-convert.abf` 与 `via-convert.abf.json`，无 `.partial` / `.partial.json`
孤儿。sidecar 内容核对：`resampled=True`、`lossy=True`、`interpolation=linear`、
`target_grid.num_points=200`、`channels[0].source_points=469`。

`convert()` 把 sidecar 暂存在 `.partial.json` 旁，提交时先迁 sidecar 再迁主文件；主
文件改名失败会回滚已落地的 sidecar，异常路径清理暂存文件。

## 4. 数据模式、下载与离线边界

### 4.1 双模式判定

- `AGILENT_RAW_NOTEBOOK_SYNTHETIC=1`：强制合成；未强制且本机存在 `<label>.D`：
  `real`；未强制且缺失：`synthetic`。
- Committed saved 产物固定为合成运行结果；真实 orange/copper/gold 路径只在本机外部
  样本上由测试独立验收，不要求 committed notebook 携带真实计数或真实图。
- 合成样本为确定性演示信号（固定 seed），不是真实采集强度；ABF 重采样轨迹为线性
  插值近似（lossy）。

### 4.2 下载指令

- Notebook 静态校验包含下载脚本 `scripts/fetch_rainbow_fixtures.py`、`--fixtures`
  与 `amber orange copper gold`、环境变量 `AGILENT_RAW_NOTEBOOK_FETCH`；
  `AGILENT_RAW_NOTEBOOK_SYNTHETIC` 强制合成标记亦在源码中。
- 下载单元仅在 `AGILENT_RAW_NOTEBOOK_FETCH=1` 时调用脚本；脚本缺失时打印边界并回退
  合成样本，不伪造成真实数据。下载脚本属 release agent 交付物，本任务不改动。

### 4.3 历史 / 产物清理

- committed tree 的 notebook blob 内嵌 PNG 数为 0；图在 fresh-kernel 执行时于内存
  中渲染，不随 tracked blob 提交。真实 fixture 从不提交（gitignored 本地
  `tests/fixtures`）。
- 注：git 历史中是否仍含早期真实图 blob 属发布侧历史重写决策，超出本轮“小步 commit、
  不动 remote”范围；本轮仅保证 committed tree 与当前工作产物不含旧真实图。

## 5. 验收事项闭环与观察项

### B1（已闭合）：Notebook resample 演示

writer 已暴露 `resample`，Notebook 具备显式 `resample=True`、目标网格 `num_points`、
sidecar 读取、lossy / 线性插值标记、pyabf 回读残差与“非原始采集强度”边界说明
（见 3.4）。

### B2（已闭合）：`convert()` 路径 sidecar 随最终 ABF 成对落地

`convert()` 为 ABF 导出暂存 `.partial` 与 `.partial.json` 成对文件；提交时先迁
sidecar 到 `<out>.json`，再迁主 ABF；主文件改名失败回滚 sidecar，异常路径清理暂存件。
`test_convert_resample_sidecar_lands_next_to_final_abf` 为普通通过用例。

### 观察项（非阻塞）

- pyabf 对低采样率轨迹把 `sweepX` 显示为采样索引 `0..n-1`、`sampleRate` 整数截断：
  resample orange 目标 2.989 Hz，pyabf 报 2 Hz；copper 13.245 Hz，报 13 Hz；strict
  gold 目标 4.0 Hz，报 4.000 Hz。**秒级时间轴应以 sidecar `target_grid` 为准，不要用
  `pyabf.sweepX` 直接做秒级比对。** Notebook 回读单元已注明“整数截断”。
- 可选依赖边界：pymzML / pyteomics / pyabf 在 Notebook 内 try-import，缺失时记录边界
  消息而非伪造成成功；本环境三者均可用，回读证据完整。

## 6. 验收测试清单

`tests/test_notebook_acceptance.py`：

| 测试 | 性质 | 断言要点 |
| --- | --- | --- |
| `test_committed_notebook_execution_is_real` | 静态 | 执行计数正整数且递增、无 error 输出、无 traceback、stream 数量达标、内嵌 PNG 数为 0 |
| `test_committed_outputs_are_synthetic_no_real_fingerprint` | 静态 | 保存行 `mode=synthetic`；不含 `scans=469` / `peaks=768` 真实指纹；无 `mode=real` |
| `test_saved_counts_match_independent_read` | 独立比对 | 合成模式对照合成规格；real 模式对照 fresh `open_raw`（样本缺失 skip） |
| `test_mzml_ms1_export_and_readback_evidence` | 静态 + 独立比对 | mzML / MS1 写出计数等于源谱图数；pymzML / pyteomics 回读谱图数、首帧峰数一致 |
| `test_abf_strict_rejection_and_roundtrip_evidence` | 静态 | orange / copper `FormatError` 非等间隔；gold OK；谱图 `UnsupportedFormatError`；pyabf 严格回读与误差行；汇总表 strict 列一致 |
| `test_notebook_reexecutes_in_fresh_kernel` | 实际执行 | nbclient 新内核（强制合成）跑通全部 cell，无错误输出 |
| `test_resample_demo_evidence_in_notebook` | 静态 + 独立比对 | `resample=True` / `num_points` / sidecar；写出行 lossy=True、linear、raw_intensities=False；pyabf 回读残差与“插值近似”说明；汇总表 resample 列一致 |
| `test_writer_resample_smoke_independent` | writer 冒烟 | 直接 `write_abf(resample=True)` + pyabf 回读 + sidecar lossy 标记；回读偏差 ≤3 量化步；无 orange fixture 时 skip |
| `test_convert_resample_sidecar_lands_next_to_final_abf` | convert 接线 | convert 路径 sidecar 与最终 ABF 成对落地；sidecar 内容标记正确；无 `.partial*` 孤儿残留；无 orange fixture 时 skip |

`tests/test_notebook.py`（实现侧）：

| 测试 | 性质 | 断言要点 |
| --- | --- | --- |
| `test_notebook_executes_without_cell_errors` | 实际执行 | 强制合成 fresh kernel 跑通，无 cell 错误 |
| `test_committed_notebook_saves_synthetic_outputs` | 静态 | 保存合成流与图；合成计数齐全；无真实指纹 |
| `test_notebook_covers_contract_demo_points` | 静态 | 公开 API / 转换 / 回读 / resample / 异常类型演示点齐全 |
| `test_download_instruction_and_offline_fallback_present` | 静态 | 下载脚本、`--fixtures`、四个 label、两个环境变量、合成 builder 与 real/synthetic 分支 |
| `test_real_fixture_path_runs_when_present` | 实际执行 | 本机样本齐全时跑真实读取分支；缺失 skip |

### 未覆盖范围

- 未逐字段校验 mzML schema（由 `tests/test_mzml_writer.py` 覆盖）；
- 未运行 external 大型语料（`external` marker）；
- 未修改被验收文件；Notebook 转换产物只落临时目录，`notebooks/` 下无提交的二进制。

## 7. 复现命令

```bash
cd agilent-raw
python -m pytest tests/test_notebook.py tests/test_notebook_acceptance.py -q
```

强制合成模式回存 notebook 输出：

```bash
AGILENT_RAW_NOTEBOOK_SYNTHETIC=1 jupyter nbconvert --to notebook \
    --execute --inplace notebooks/quickstart.ipynb
```

当前全部验收项与 Notebook 实现测试均为通过状态。
