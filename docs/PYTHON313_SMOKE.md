# Python 3.13 平台交叉冒烟（core + real 两阶段）

在受控 CPython 3.13 干净 venv 上分两阶段核查：**core 阶段**仅装当前核心与 NumPy，
跑 orange 最小 reader、CLI 与缺后端分类；**real 阶段**在同一 venv 安装
`.[rainbow,lzf,validation]`，解码 amber 真实采集、转 mzML，并用 pyteomics / pymzml
独立回读。本报告只记录 3.13 本机实测；**不把 dry-run 或 CI matrix 状态当作可运行证据**，
也不重复 `PYTHON310_FLOOR_AUDIT.md` 的 3.10 × NumPy 矩阵。未修改 `src/`、未访问
remote、未执行 commit。

## 1. 解释器来源与环境

- 本机无系统 Python 3.13；3.13 由 **uv 0.8.9 受控下载**：`cpython-3.13.6-linux-x86_64-gnu`
  （Clang 20.1.4），venv `<scratch>/audit313_venv`，平台 Linux x86_64（glibc 2.35）。
- 核心：`agilent-raw 0.1.0`，editable、`--no-deps` 安装；NumPy 由解析器按
  `numpy>=1.26,<3` 选到 3.13 兼容的 **2.5.5**（1.26.x 无 cp313 wheel，未在 3.13 上 pin 1.26）。
- openaraw 未安装（不属于本次 extras）；real 阶段装入的是 rainbow / lzf / validation。

复现命令：

```bash
/usr/local/bin/uv venv --python 3.13 <scratch>/audit313_venv
/usr/local/bin/uv pip install --python <scratch>/audit313_venv/bin/python 'numpy>=1.26,<3'
cd <workspace-root>/uniconvert-public
/usr/local/bin/uv pip install --python <scratch>/audit313_venv/bin/python -e . --no-deps
env -u PYTHONPATH <scratch>/audit313_venv/bin/python <scratch>/smoke313_probe.py <core.json>
# ---- real 阶段 ----
/usr/local/bin/uv pip install --python <scratch>/audit313_venv/bin/python -e '.[rainbow,lzf,validation]'
env -u PYTHONPATH <scratch>/audit313_venv/bin/python <scratch>/smoke313_real.py <real.json>
```

## 2. 阶段 A：core-only（7/7 通过）

无任何可选后端。结果与 3.12 核心审计、3.10 矩阵口径一致。

| 指标 | 3.13.6 × NumPy 2.5.5 实测 |
| --- | --- |
| 包导入 | 通过，500.54 ms；源码 `compileall` 通过 |
| 谱数（`orange.D`） | 469，1 条 TIC |
| m/z / 强度 dtype | `float64` / `float64`，形状 `[768]`，全有限 |
| 首峰 | m/z 150.2，强度 3083.0；首扫 RT 1.42 s |
| 迭代耗时 | 155.29 ms |
| CLI `formats` / `info` | 退出码 0；info scan count 469 |
| CLI `convert` → CSV | 469 谱，15,122,580 字节，1.885 s |
| 缺 openaraw（强制） | `DependencyError`，cause `ModuleNotFoundError: openaraw`，非裸 `ImportError` |
| 缺后端（`auto` 聚合） | `AgilentRawError`，cause 链为 `DependencyError` |

## 3. 阶段 B：real fixture（4/4 通过）

### 3.1 实际安装与 wheel 兼容

`.[rainbow,lzf,validation]` 装入并在 3.13.6 实际导入成功：

| 包 | 版本 | 3.13 状态 |
| --- | --- | --- |
| rainbow-api | 1.10.0 | wheel 装入，导入 OK |
| python-lzf | 0.2.6 | **无 cp313 wheel，sdist 源码构建后导入 OK** |
| psims | 1.4.0 | 装入/导入 OK |
| pyteomics | 5.0.2 | 装入/导入 OK |
| pymzml | 2.7.2 | 装入/导入 OK |
| pyabf | 2.3.8 | 装入/导入 OK |
| lxml | 6.2.1 | 装入/导入 OK |
| numpy | 2.5.5 | 核心依赖 |

未观察到 wheel 兼容失败；解析器另拉入 matplotlib 3.11.2 及其传递依赖（contourpy、
cycler、fonttools、kiwisolver、pillow、pyparsing、python-dateutil 等），完整 freeze
见 JSON。openaraw 仍缺失，amber 经 rainbow 委派解码。

### 3.2 amber 解码 → mzML → 独立回读

fixture：`tests/fixtures/amber.D`（500-scan profile 切片，manifest 参考 500 谱 / 103000 峰）。

| 环节 | 实测 |
| --- | --- |
| rainbow 解码 | 500 谱，103000 峰；后端 `rainbow`；格式 `agilent-masshunter-acqdata` |
| 首非零峰 | m/z 823.8042349246224，强度 137.0（与 manifest 参考一致） |
| RT 区间 | 2.452 s → 252.154 s（对应参考 0.0409–4.2026 min，已换算秒） |
| 数组 dtype | m/z、强度均 `float64` |
| 解码耗时 | 573.2 ms（单次暖缓存读数，非基准） |
| mzML 写出 | 500 谱，0 色谱，2,184,384 字节，1309.0 ms |
| **pyteomics 回读** | 500 谱，**103000 峰**，逐谱峰数与源一致 |
| **pymzml 回读** | 500 谱，**103000 峰**，逐谱峰数与源一致 |

> pymzml 2.7.2 的 `peaks("raw")` 返回形状 `(n_peaks, 2)` 的二维数组；峰数取行数，
> 不是首列长度。回读脚本据此计数。

## 4. 观察

1. **3.13 核心路径与真实 profile 解码均可用**：orange legacy 与 amber MassHunter
   profile 在 3.13.6 上解码、转换、双独立解析器回读全部通过，谱数/峰数与 manifest 一致。
2. **异常分类跨平台一致**：缺后端在强制模式抛 `DependencyError`，`auto` 聚合为
   `AgilentRawError`，分类错误保留在原因链上。
3. 3.13 满足 rainbow-api 的 `>=3.11` marker；本阶段 openaraw 未装，amber 由 rainbow
   覆盖（openaraw 对该 stride 本就报 stride 不支持，见 manifest `backend_status`）。
4. python-lzf 在 3.13 走源码构建；若分发环境无 C 编译器，该扩展在 3.13 上可能装不上，
   属于需要在打包/发布流程复核的兼容点。

## 5. 边界与未覆盖

- 仅 CPython 3.13.6 / Linux x86_64（uv 托管下载）；3.13 在 macOS、其他 3.13 补丁版本未测。
- NumPy 在 3.13 为 2.5.5；1.26 下限 pin 无 cp313 wheel，未在 3.13 构建。
- 真实解码只跑了 amber profile；copper/gold 与 legacy 之外的变体未在 3.13 端到端解码。
- 回读核对谱数、峰数与逐谱峰数一致；amber 的逐点 m/z/强度容差比对由专用 real-sample
  套件承担，本冒烟不重复。
- validation / notebook 其余工具链与 mzML 二进制精度（32/64、zlib/none）未在本阶段穷尽。
- 耗时为单次暖缓存读数；CI matrix 状态不计入本报告证据。

## 6. 证据文件

- 机器可读证据：`artifacts/verification/python313_smoke.json`（两阶段环境、freeze、
  安装版本、wheel 兼容标记、11 项核查与回读计数）
- 核查脚本（仓库外临时目录，未入库）：`<scratch>/smoke313_probe.py`、`<scratch>/smoke313_real.py`
- 对照审计：`docs/PYTHON310_FLOOR_AUDIT.md`、`docs/CORE_OPTIONAL_DEP_AUDIT.md`
- fixture 参考：`tests/golden_manifest.json`（amber `n_scans_total=500`，峰数 103000）
