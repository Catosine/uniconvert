# Python 3.10 地板隔离审计（NumPy 1.26 / 2.2 双单元矩阵）

核查包声明的 `requires-python >=3.10` 地板在受控 CPython 3.10 环境下是否成立。
本轮补齐此前留下的 NumPy 下限单元：**全新 3.10.12 venv 严格 pin `numpy==1.26.4`**，
与既有 `numpy==2.2.6` 单元并列成矩阵；每单元安装当前 public 核心，跑 orange 最小
reader、CLI 与 CSV 转换，记录数组 dtype、首峰、谱数与任何兼容失败。本审计是地板
冒烟，不重复 `CORE_OPTIONAL_DEP_AUDIT.md` 的 13 项核心/可选依赖核查。未修改 `src/`、
未访问 remote、未执行 commit。

## 1. 环境与复现

- 仓库：`<workspace-root>/uniconvert-public`
- 解释器：本机 `/usr/bin/python3.10`，CPython **3.10.12**（GCC 11.4.0，Linux x86_64，glibc 2.35）
- 两个独立全新 venv（uv 0.8.9 创建），核心包均以 editable、`--no-deps` 安装：
  `agilent-raw 0.1.0`；NumPy 按单元分别 pin。

| 单元 | venv | NumPy | 安装方式 |
| --- | --- | --- | --- |
| 下限单元 | `<scratch>/audit310_np126` | `numpy==1.26.4`（声明下限严格 pin） | `uv pip install -e . --no-deps` |
| 上侧单元 | `<scratch>/audit310_np22` | `numpy==2.2.6`（`<3` 区间内上侧） | `uv pip install -e . --no-deps` |

复现命令（每个单元重复一次，替换 numpy pin 与 venv 路径）：

```bash
/usr/bin/python3.10 --version
/usr/local/bin/uv venv --python /usr/bin/python3.10 <venv>
/usr/local/bin/uv pip install --python <venv>/bin/python 'numpy==<pin>'
cd <workspace-root>/uniconvert-public
/usr/local/bin/uv pip install --python <venv>/bin/python -e . --no-deps
env -u PYTHONPATH <venv>/bin/python <scratch>/floor310_matrix_probe.py <out.json>
# 各 extra 在 3.10 下的可解析性（dry-run，不安装）：
/usr/local/bin/uv pip install --dry-run --python <venv>/bin/python <pkg>
```

探针不读取 `PYTHONPATH`，避免污染已安装核心的判定。

## 2. 依赖下限与 marker 核查（`pyproject.toml`）

| 分组 | 声明 | 3.10 dry-run 解析 | 备注 |
| --- | --- | --- | --- |
| 核心 | `numpy>=1.26,<3` | 1.26.4 与 2.2.6 均可装入 | 两单元分别覆盖下限与上侧 |
| `masshunter` | `openaraw>=2.0` | 可解析，`openaraw==2.0.0` | 无 Python marker |
| `masshunter` / `rainbow` | `rainbow-api>=1.10; python_version >= '3.11'` | **3.10 不可满足**：仅 1.10.0 可用且要求 ≥3.11 | marker 已在 3.10 正确排除 |
| `lzf` | `python-lzf` | 可解析，`python-lzf==0.2.6` | 无 marker |
| `validation` | `pymzml>=2.6`、`pyteomics>=5.0`、`pyabf>=2.3`、`psims>=1.4` | 均可解析（2 / 1 / 19 / 6 个包） | 仅验证参考解析器，不在读取主路径 |
| `notebook` | `[validation]` + `jupyter>=1.0`、`nbconvert>=7.0`、`matplotlib>=3.6` | 未在本审计解析/安装 | 笔记本 extra，超出地板范围 |

源码侧静态核查：`src/` 在 3.10 语法下 `compileall` 通过；未发现 3.11 专属标准库
（`tomllib`、`ExceptionGroup`、`TaskGroup`、`typing.Self`）或 3.11 专属语法；运行时
注解以 `from __future__ import annotations` 延迟。

## 3. 双单元矩阵结果

每单元 6 项核查全部通过（合计 12/12，0 失败）。逐项原始记录见
`artifacts/verification/python310_floor_audit.json`。

| 指标 | 3.10.12 × NumPy **1.26.4** | 3.10.12 × NumPy **2.2.6** |
| --- | --- | --- |
| 包导入 | 通过，559.64 ms | 通过，870.15 ms |
| 谱数（`orange.D`） | 469 | 469 |
| 色谱通道 | 1（TIC） | 1（TIC） |
| m/z dtype | `float64` | `float64` |
| 强度 dtype | `float64` | `float64` |
| 数组形状 | `[768]` / `[768]` | `[768]` / `[768]` |
| 有限值 | 是（m/z 与强度均全有限） | 是（m/z 与强度均全有限） |
| 首峰 | m/z 150.2，强度 3083.0 | m/z 150.2，强度 3083.0 |
| 首扫 RT（秒） | 1.42 | 1.42 |
| 迭代耗时 | 58.21 ms | 74.86 ms |
| CLI `formats` | 退出码 0 | 退出码 0 |
| CLI `info` | 退出码 0，scan count 469 | 退出码 0，scan count 469 |
| CLI `convert` → CSV | 469 谱，15,122,580 字节，2.259 s | 469 谱，15,122,580 字节，2.503 s |
| 缺 openaraw 后端 | `DependencyError`（非裸 `ImportError`） | `DependencyError`（非裸 `ImportError`） |
| 兼容失败 | 无 | 无 |

两单元解码结果一致：469 谱、首峰与数组类型/形状相同，CSV 产物字节数相同
（15,122,580）。未在 3.10 核心读取/CLI/CSV 路径上观察到 NumPy 1.26 与 2.2 之间的
兼容差异。

## 4. 观察

1. **核心路径在 3.10 × 1.26.4 地板成立**：严格 pin 声明下限版本后，包导入、legacy
   自解码、CLI 三命令与 CSV 写出均正常；数组按契约为 float64 一维。
2. **3.10 上 MassHunter 回退面收窄**：rainbow-api 上游要求 Python ≥3.11，marker 在
   3.10 正确排除；3.10 环境下 `AcqData` 只能依赖 openaraw，rainbow 回退与 LZF profile
   解码不可用。若 openaraw 无法覆盖某 stride/压缩变体，3.10 上没有第二后端兜底——这是
   声明出的设计约束，不是本审计发现的缺陷。
3. **异常分类跨单元一致**：缺 openaraw 抛 `DependencyError`（继承 `AgilentRawError`/
   `ImportError`，但抛出的不是裸 `ImportError`）。
4. 表内耗时为审计主机单次暖缓存读数，仅作地板冒烟记录，不作为性能基准。

## 5. 边界与未覆盖

- 仅 CPython 3.10.12 / Linux x86_64；3.10 在 macOS 上、以及其他 3.10 补丁版本未测。
- NumPy 侧仅测 1.26.4（下限 pin）与 2.2.6（`<3` 上侧）；`1.26.x` 其他补丁版本与区间内
  其他 2.x 版本未逐一清扫。
- MassHunter 在 3.10 只走缺后端错误路径；未在 3.10 上安装 openaraw 做真实 `AcqData` 解码。
- `notebook` extra（jupyter/nbconvert/matplotlib）未解析、未安装。
- 本审计不重复 13 项核心/可选依赖套件，也不重复默认全套 pytest 用例。

## 6. 证据文件

- 机器可读证据：`artifacts/verification/python310_floor_audit.json`（双单元环境、freeze、
  dtype/形状/首峰/谱数/CSV 字节数、12 项核查与异常分类标记均来自该文件）
- 核查脚本（仓库外临时目录，未入库）：`<scratch>/floor310_matrix_probe.py`
- 依赖声明来源：`pyproject.toml` `[project] requires-python`、`[project.dependencies]`、
  `[project.optional-dependencies]`
- 对照审计：`docs/CORE_OPTIONAL_DEP_AUDIT.md`（3.12 核心/可选依赖隔离）
