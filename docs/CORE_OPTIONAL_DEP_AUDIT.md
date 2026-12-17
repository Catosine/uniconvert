# 核心 / 可选依赖隔离审计

独立红队核查：在**仅安装 NumPy 核心依赖**的干净 venv 中，核心路径（legacy ChemStation
解码、CLI）必须开箱可用；MassHunter / 辅助通道缺少可选后端时，必须抛出分类后的
`DependencyError`，而不是把裸 `ImportError` / `ModuleNotFoundError` 泄漏给调用方。

本审计只做跨进程的干净环境实证；不重复 `test_redteam_core.py` / `test_redteam_binary.py`
里的进程内 monkeypatch 与默认全套用例。未修改 `src/`，未访问 remote，未执行 commit。

## 1. 环境与复现

- 仓库：`<workspace-root>/uniconvert-public`
- Python 3.12.11（Clang 20.1.4），Linux x86_64（glibc 2.35）
- 干净 venv：`<scratch>/audit_venv`，`pip freeze`（不带 `PYTHONPATH`）：

```
numpy==1.26.4
pip==25.0.1
```

`agilent_raw` 源码通过 `PYTHONPATH=src` 提供，**没有**安装进 venv。审计时以下可选模块
均确认缺失：`openaraw`、`rainbow`、`lzf`、`pymzml`、`pyteomics`、`pyabf`、`matplotlib`。

复现命令：

```bash
python3 -m venv <scratch>/audit_venv
<scratch>/audit_venv/bin/pip install --no-deps numpy==1.26.4
cd <workspace-root>/uniconvert-public
PYTHONPATH=src <scratch>/audit_venv/bin/python <scratch>/audit_probe.py \
  artifacts/verification/core_optional_dep_audit.json
```

CLI 子命令以独立子进程运行（`python -m agilent_raw ...`），与库调用路径分开取证。

## 2. 依赖声明映射（`pyproject.toml`）

| 分组 | 声明 | 触发路径 |
| --- | --- | --- |
| 核心 | `numpy>=1.26,<3` | 模型层、legacy ChemStation 自解码、文本/mzML/ABF writer、CLI |
| `masshunter` | `openaraw>=2.0`；`rainbow-api>=1.10`（Python ≥3.11 marker） | MassHunter `AcqData` 加速后端 + rainbow 回退 |
| `rainbow` | `rainbow-api>=1.10`（Python ≥3.11 marker） | MassHunter rainbow 后端、辅助 `.ch/.uv` 通道 |
| `lzf` | `python-lzf` | LZF 压缩 `MSProfile.bin` 段 |
| `validation` | `pymzml>=2.6`、`pyteomics>=5.0`、`pyabf>=2.3` | 导出产物的独立参考解析器，不参与读取主路径 |
| `notebook` | `[validation]` + `jupyter`/`nbconvert`/`matplotlib` | 笔记本与交互校验 |
| `all` | `masshunter,rainbow,lzf,validation,notebook` | 聚合便利 extras |

后端均为**惰性导入**：reader 模块与注册表在未装后端时仍可加载，wheel 的 `import`
推迟到 reader 构造函数内完成。

## 3. 结果汇总

13 项核查全部通过（`checks_total=13, passed=13, failed=0`），逐项数字见
`artifacts/verification/core_optional_dep_audit.json`。

### 3.1 核心路径（仅 NumPy + 标准库）

| 核查 | 结果 | 实测数字 |
| --- | --- | --- |
| 包导入 `import agilent_raw` | 通过 | 导入 156.58 ms；11 个公共导出齐备（`Spectrum`/`Chromatogram`/`RunMetadata`/`ConversionResult`/`RawReader`/`open_raw`/`convert`/四类异常） |
| 注册表惰性解析三个 reader 类 | 通过 | `MassHunterReader`、`ChemStationMSReader`、`AgilentChromatographyReader` 均可解析，未触发后端导入 |
| legacy ChemStation 打开 `orange.D` | 通过 | 469 谱、1 条 TIC 通道；首扫 index 0、RT 1.42 s、768 对峰、首峰 m/z 150.2、强度 3083.0；格式 `agilent_chemstation_ms`；迭代 20.46 ms |
| CLI `formats`（子进程） | 通过 | 退出码 0；列出 abf/csv/mgf/ms1/ms2/msp/mzML 七种格式 |
| CLI `info orange.D`（子进程） | 通过 | 退出码 0；`scan count: 469`、instrument `LCMS_2-30`、`index_source: footer`、`channels: ['MSD1.MS']`、`acquisition_mode: Scan`、`is_partial: False` |
| CLI `convert` → CSV（子进程） | 通过 | 退出码 0；写出 469 谱、0 色谱；输出 15,122,580 字节；耗时 0.744 s |
| CLI `convert` → mzML（子进程） | 通过 | 退出码 0；写出 469 谱、0 色谱；输出 2,796,761 字节；耗时 0.558 s；mzML 走标准库 zlib，未引入验证解析器 |

### 3.2 缺可选后端时的异常分类

 fixture：`copper.D`（MassHunter AcqData）；辅助通道 `orange.D/ADC1A.CH`。

| 入口 | 抛出类型 | `DependencyError` | `AgilentRawError` | `ImportError` | 裸 `ImportError` | `__cause__` |
| --- | --- | --- | --- | --- | --- | --- |
| `open_raw(copper, backend="openaraw")` | `agilent_raw.exceptions.DependencyError` | 是 | 是 | 是（依赖继承） | 否 | `builtins.ModuleNotFoundError`：`No module named 'openaraw'` |
| `open_raw(copper, backend="rainbow")` | `DependencyError` | 是 | 是 | 是 | 否 | `builtins.ModuleNotFoundError`：`No module named 'rainbow'` |
| `open_raw(copper, backend="auto")` | `agilent_raw.exceptions.AgilentRawError`（双后端聚合） | 否（顶层） | 是 | 否 | 否 | `DependencyError`（rainbow 末位）；消息同时列出 openaraw 与 rainbow 两条原因 |
| `open_raw(ADC1A.CH)`（辅助通道） | `DependencyError` | 是 | 是 | 是 | 否 | `builtins.ModuleNotFoundError`：`No module named 'rainbow'` |

异常消息均带安装提示（`pip install agilent-raw[masshunter]` / `pip install rainbow-api`），
未泄漏后端 traceback 原文。

## 4. 观察与建议

1. **强制后端模式分类正确**：`backend="openaraw"` / `backend="rainbow"` 直接抛
   `DependencyError`；它同时继承 `ImportError`，依赖 `except ImportError` 的旧调用方仍可捕获，
   但抛出的具体类型永远不是裸 `ModuleNotFoundError`/`ImportError`。
2. **`auto` 聚合异常的捕获口径需要注意**：双后端都缺失时顶层是聚合 `AgilentRawError`，
   **不继承 `ImportError`**；分类后的 `DependencyError` 保留在 `__cause__` 链上。建议调用方
   按契约捕获 `AgilentRawError` 家族（或 `DependencyError`），不要只 `except ImportError`，
   否则 `auto` 路径的聚合错误会漏网。
3. **惰性边界保持正确**：包导入、注册表解析、CLI `formats` 在无后端环境下不触发任何
   可选 wheel 导入；缺失只在真正打开对应家族采集时才暴露。
4. **核心 writer 不依赖验证解析器**：CSV 与 mzML 在仅 NumPy 环境写出成功；`pymzml` /
   `pyteomics` / `pyabf` 仅属 `validation` extra，用于回读校验，不在读取/写出主路径。

## 5. 边界与未覆盖

- 仅在 Linux x86_64 / Python 3.12.11 验证；`requires-python >=3.10` 的 3.10 地板版本未在
  本审计的 venv 中实测。
- MassHunter 失败路径是“两个后端都没装”的干净状态；混合状态（openaraw 已装、rainbow 缺）
  由进程内既有套件覆盖，本审计不重复。
- 未跑 `validation` / `notebook` extra；LZF 压缩 profile 解码依赖 `python-lzf` + rainbow，
  不在核心路径核查范围内。
- 本审计不重复 core74 / 默认全套 pytest 套件；那些用例见 `tests/test_redteam_core.py`、
  `tests/test_redteam_binary.py` 及 `tests/test_packaging.py`。

## 6. 证据文件

- 机器可读证据：`artifacts/verification/core_optional_dep_audit.json`（本报告全部命令输出、
  异常分类标记、逐点数字均来自该文件）
- 核查脚本（仓库外临时目录，未入库）：`<scratch>/audit_probe.py`
- 依赖声明来源：`pyproject.toml` `[project.dependencies]` / `[project.optional-dependencies]`
- 异常层级：`src/agilent_raw/exceptions.py`（`DependencyError(AgilentRawError, ImportError)`）
