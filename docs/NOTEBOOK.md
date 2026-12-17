# Notebook quickstart 说明

`notebooks/quickstart.ipynb` 是面向公开 API 的可执行端到端演示。**默认使用内置
确定性合成样本**，离线 clean clone 即可在新鲜内核中跑通；只有当本机存在真实
采集 fixture（`tests/fixtures/<label>.D`）时才走真实读取路径。

## 归属与范围

本任务只拥有以下文件，不修改 `src/` 下其他模块，也不改动发行侧下载脚本：

- `notebooks/quickstart.ipynb`
- `tests/test_notebook.py`、`tests/test_notebook_acceptance.py`
- `docs/NOTEBOOK.md`、`docs/NOTEBOOK_ACCEPTANCE.md`

Notebook 只通过公开接口操作数据：`agilent_raw.open_raw`、`agilent_raw.convert`，
以及 writer 公共函数 `write_abf` / `write_mzml` / `write_ms1`。转换产物写入运行
时临时目录（`tempfile.mkdtemp`），不提交二进制导出文件；按 B34，tracked notebook
不内嵌任何 PNG 图（图在执行时重新渲染），提交进仓库的只有合成运行保存下来的文本
输出与执行计数。

## 数据模式与下载

每行输出带 `mode=real` / `mode=synthetic` 标记，模式判定规则：

| 条件 | 模式 | 说明 |
| --- | --- | --- |
| `AGILENT_RAW_NOTEBOOK_SYNTHETIC=1` | `synthetic` | 强制内置合成样本 |
| 未强制，且本机存在 `<label>.D` | `real` | 走 `open_raw(path, **options)` 真实读取 |
| 未强制，且 fixture 缺失 | `synthetic` | 离线 fallback，不伪造成真实数据 |

显式下载真实样本（opt-in，脚本由发行包 release agent 提供，不在本任务改动）：

```bash
AGILENT_RAW_NOTEBOOK_FETCH=1 python scripts/fetch_rainbow_fixtures.py \
    --fixtures amber orange copper gold
```

Notebook 的下载单元只在 `AGILENT_RAW_NOTEBOOK_FETCH=1` 时调用该脚本；脚本缺失或
下载失败时回退合成样本，并在输出中明确标注边界。真实 fixture 的再分发权利未解决，
从不提交进仓库（见 `docs/FIXTURE_DATA_RIGHTS.md`）。

## 运行方式

前置依赖：`numpy`、`matplotlib`、`pymzml`、`pyteomics`（mzML 解析另需
`psims`）、`pyabf`、`nbclient`/`nbformat`、`ipykernel`。

从仓库根目录执行测试：

```bash
python -m pytest tests/test_notebook.py tests/test_notebook_acceptance.py -q
```

在新鲜内核中以强制合成模式重新执行 notebook 并回存输出（提交的 saved 产物必须来自
这一运行）：

```bash
AGILENT_RAW_NOTEBOOK_SYNTHETIC=1 jupyter nbconvert --to notebook \
    --execute --inplace notebooks/quickstart.ipynb
```

测试用 `nbclient`（nbconvert 执行机制）在临时内核里完整跑一遍 notebook，任何 cell
抛出未捕获异常即失败；同时校验已提交的 `.ipynb` 携带合成模式保存的 stdout 流与至少
一张图。

## 内置合成样本规格

合成信号为演示用确定性序列，刻意避开真实采集指纹；强度包络
`0.6 + 0.4·sin(π·i/(n-1))` ×1000 加小高斯噪声，裁剪到 ≥1：

| label | scans | 首帧峰数 | RT 网格 | 严格 ABF |
| --- | ---: | ---: | --- | --- |
| orange | 12 | 8 | 非等间隔 | rejected（`FormatError`） |
| copper | 5 | 6 | 非等间隔 | rejected（`FormatError`） |
| gold | 4 | 6 | 等间隔 | ok |

## 演示覆盖

- **读取**：`open_raw` 自动识别容器；`iter_spectra()` 流式产出 `Spectrum`，
  `iter_chromatograms()` 产出原生色谱通道；`RunMetadata` 仪器/时间/扫描数。
- **谱图与 TIC**：首张谱图的 m/z、强度、ms level、极性、centroid 标志与元数据；
  从谱流派生 TIC（每帧强度求和）。
- **转换**：mzML、MS1 文本、ABF（严格模式 / 重采样模式）。真实数据走流式
  `convert()`；合成数据直接调用对应 writer，输入同为内存中的
  `Spectrum` / `Chromatogram` 记录。
- **独立回读**：pymzml、pyteomics 回读 mzML；pyabf 回读 ABF1 通道。
- **图**：三个样本的 TIC、首张棒状质谱、gold 严格模式 ABF 回读曲线、
  orange/copper 重采样 ABF 与源 TIC 叠加。

## ABF 模式与错误边界

### 严格模式（默认 `resample=False`）

- 所有通道必须已经落在同一严格递增、等间隔的时间网格上；非等间隔网格抛
  `FormatError`，orange/copper 的 TIC 即属此例。
- 把携带 `mz_array` 的谱图对象传给 `write_abf` 抛
  `UnsupportedFormatError`：ABF 没有可变长 m/z–强度谱图的无损表示。谱图
  无损导出应走 mzML。
- 严格只代表**不重采样**：强度仍按通道缩放到有符号 int16 并舍入，因此旁车
  同样标记 `lossy=True`、`raw_intensities=False`，并记录每通道量化误差与近零
  舍入计数；严格模式不是无损导出。

### 重采样模式（`resample=True`）

- 每条通道**线性插值**到共同的等间隔目标网格；网格由 `num_points`（点数）
  和/或 `sampling_rate`（Hz）定义，两者同给须一致。
- 这是 **lossy** 变换：旁车报告中 `resampled=True`、
  `interpolation="linear"`、`lossy=True`、`raw_intensities=False`。ABF 轨迹
  是插值后的近似值，**不是原始采集强度**；原始谱图仍应以 mzML/MS1 无损
  保存。
- 旁车 JSON（`<abf>.json`）记录目标网格（起止、点数、步长、采样率）、每
  通道源/目标点数、edge-hold、是否过采样，以及 int16 量化统计
  （最大绝对量化误差、近零舍入计数、裁剪样本数）。两种模式旁车均标记
  `lossy=True`、`raw_intensities=False`。
- 两种模式的数据都再经 16-bit 有符号整数量化。pyabf 回读用于核对通道名、单位、采样率
  与点数；其 `sampleRate` 为整数 Hz 截断值。逐点回读与线性插值参考的偏差
  同时包含插值近似与量化误差，不作为原始强度一致性证据。

### 旁车报告读取

严格与重采样单元直接调用 `write_abf`，旁车 JSON 落在目标 ABF 旁边，便于读取
`lossy`/`raw_intensities`/`interpolation`/`target_grid`/量化统计等报告字段。
`convert()` 路径同样把
`resample`/`num_points`/`sampling_rate` 透传给 writer，旁车随最终 ABF 成对落地
（`<out>.abf.json` 与 `<out>.abf` 同目录，无 `.partial*` 孤儿残留）。

## 读取侧边界

- MassHunter centroid 真实路径显式传入
  `reader_options={"backend": "rainbow", "hrms": False, "centroid": True}`：
  只读 `MSPeak.bin`，不接触 profile。默认 `backend="auto"` 先试 openaraw
  2.0.0，失败后回退 rainbow；openaraw 对该 corpus 报记录步长无法判定。
- LZF 压缩的 `MSProfile.bin` HRMS 段需要 `python-lzf`（`rainbow-api[hrms]`）；
  缺失时 reader 以 `DependencyError` 明确报错，不静默返回空采集。
- pyteomics 解析 PSI 格式需要 `psims`；Notebook 对可选依赖做守卫，缺失时
  记录依赖边界，不把回读伪造成通过。
- 所有保留时间单位为**秒**。

## 测试要点

`tests/test_notebook.py`：

1. 强制合成模式下新鲜内核执行 notebook，无 cell 错误输出；
2. 已提交 notebook 保存有合成模式 stdout 流，内嵌 PNG 数为 0，且不含真实采集
   指纹（`scans=469` / `peaks=768` 等）；
3. 静态覆盖演示点（`open_raw`、`convert`、谱图/色谱迭代、mzML/MS1/ABF/
   resample、pymzml/pyteomics/pyabf）、下载命令与环境变量、合成 fallback；
4. 本机存在真实 fixture 时独立跑一遍真实读取分支；缺失则明确 skip。

更严格的独立验收清单见 `tests/test_notebook_acceptance.py` 与
`docs/NOTEBOOK_ACCEPTANCE.md`。
