# macOS / Linux 可移植性与 CI 静态审计报告

- 审计日期：2026-12-17
- 仓库：`agilent-raw`（`/home/user/Doubao/chats/38461044007572994/agilent-raw`）
- 归属文件：本报告 `docs/PORTABILITY_AUDIT.md`、静态测试 `tests/test_platform_static.py`
- 合同基准：`INTERFACE_CONTRACT.md` —— Python 3.10+，Linux 与 macOS，仅使用文档化的公开 Python API，NumPy 1.26+，不执行下载的厂商二进制。

## 1. 执行边界（证据分级）

本报告严格区分三类证据，**不得把配置声明或静态推断当作 macOS 实跑结论**：

| 级别 | 含义 | 本审计中的来源 |
| --- | --- | --- |
| **Linux 实测** | 在当前 Linux 沙箱内真实执行过的命令与结果 | 第 2 节，含解释器版本、wheel 构建、隔离 venv 安装与 CLI 冒烟 |
| **macOS 静态验证** | 仅通过阅读源码、打包元数据、依赖 wheel 标签得出的判断；未在任何 macOS 机器上执行 | 第 3、4 节 |
| **尚未执行的 macOS Actions** | `.github/workflows/ci.yml` 中的 `macos-latest` 矩阵项只是 YAML 声明；本审计未观察到任何 GitHub Actions macOS 运行 | 第 5 节 |

> 警告：CI 矩阵里出现 `macos-latest`、文档里写了 “Linux and macOS”，都不构成 macOS 已通过的证据。macOS 上的安装、测试、构建、wheel 安装与 CLI 行为，目前全部停留在静态推断层。

## 2. Linux 实测证据（本沙箱真实执行）

### 2.1 环境快照

| 项 | 值 | 来源 |
| --- | --- | --- |
| 操作系统 | Linux x86_64（内核 6.6.95 amd64，glibc 2.35） | 沙箱 `uname`；另见 `docs/LINUX.md` 第 3 节 |
| 解释器 | Python 3.12.11（`/opt/python3.12/bin/python3`），pip 25.0.1，setuptools 84.2.1 | 实测 |
| 沙箱已装依赖 | numpy 1.26.4、openaraw 2.0.0、rainbow-api 1.10.0、lxml、pytest 9.2.0、psutil 7.2.2、PyYAML 6.0.3 | `pip list` |
| 包导入 | `PYTHONPATH=src python -c "import agilent_raw"` 成功；`python -m agilent_raw --help` 退出码 0 | 实测 |

### 2.2 打包与 wheel 冒烟（在 `/tmp` 副本中执行，未改动仓库）

为避免污染仓库，把工作树复制到 `/tmp/agcopy2` 后执行 PEP 517 构建：

1. **wheel 构建**：`pip wheel . --no-deps -w /tmp/agwhl2` 成功，产物
   `agilent_raw-0.1.0-py3-none-any.whl`；`WHEEL` 元数据 `Root-Is-Purelib: true`，标签 `py3-none-any`。
2. **sdist 构建**：`python -m build --sdist` 成功，产物 `agilent_raw-0.1.0.tar.gz`。
3. **隔离 venv 安装**：新建 `/tmp/agvenv`，安装上述 wheel（带依赖解析，得到 numpy 2.5.5）：
   - `import agilent_raw` 成功；
   - `python -m agilent_raw --help` 退出码 0；
   - 控制台脚本 `agilent-raw --help` 退出码 0（入口点 `agilent-raw = agilent_raw.cli:main` 已写入 wheel 的 `entry_points.txt`）。

### 2.3 既有测试日志（其他 worker 留存，本次未重跑全套）

> 计数口径：当前套件通过 / 失败数量以最终复跑回填的 `logs/integration_latest.log`
> 为准；下列均为 2026-12-17 开发窗口的历史快照，不再作为当前状态引用。

- `tests/test_linux_compat.py`：历史快照见 `logs/linux_compat_20261217_174510.log`、`docs/LINUX.md` 第 3 节。
- 全量套件历史快照：`docs/evidence/baseline_full_20261217.log`、`docs/evidence/baseline_regression_20261217.log`、`logs/full_suite_20261217_174406.log`；失败集中在并行开发中的 reader/CLI 模块，不属于平台兼容问题。最新计数见 `logs/integration_latest.log`。
- `artifacts/verification/amber_evidence.json`：`amber.D`（500 谱、103000 峰）在 Linux 上经适配器读取并 mzML 往返，pyteomics 回读逐点一致。

### 2.4 Linux 实测未能覆盖的部分

- 未在 Linux arm64 上执行；rainbow-api 无 manylinux aarch64 wheel（见 3.3）。
- 隔离 venv 解析到 numpy 2.5.5，仅做了导入与 CLI 冒烟；**全套测试未在 numpy 2.x 下复跑**，静态阅读未发现被 numpy 2 移除的 API，但这不是兼容证明。

## 3. 静态审计发现（macOS / 跨平台推断，未在 macOS 执行）

### 3.1 大小写路径

**现状**

- `registry.py` 的容器探测把目录项名称统一小写后匹配：`entries = {entry.name.lower(): ...}`，判定键为 `"acqdata"`、`"data.ms"`、`"msd1.ms"`、`*.ch`（大小写不敏感）。
- 读者构造函数随后用**精确大小写**字面量复查子目录：
  - `readers/masshunter_openaraw.py:192` —— `(self._path / "AcqData").is_dir()`
  - `readers/masshunter_rainbow.py:244` —— 同上；`detect()` 在 511 行同样检查 `"AcqData"`
  - `readers/chemstation_ms.py` 的 `_resolve_ms_file` 也按小写键解析，与注册表一致。

**风险（R-3，低）**：在大小写敏感的卷上（Linux，或大小写敏感的 macOS APFS/HFS+ 卷），若采集包目录拼作 `acqdata` 或 `ACQDATA`，注册表会判为 MassHunter 容器，读者构造时却因精确大小写检查被拒绝。macOS 默认 APFS 为大小写不敏感，默认卷上不会触发；大小写敏感卷与 Linux 上可能出现该不一致。

**建议**：读者复查时复用注册表的大小写不敏感探测（遍历目录项后大小写不敏感匹配 `acqdata`），不要在两处各写一份字面量。

### 3.2 Windows-only API / DLL 依赖

**结论（静态，通过 AST 扫描 `src/`）**：未发现 Windows-only 标准库导入，也未发现原生库加载调用。

- 禁止清单扫描结果为空：`msvcrt`、`winreg`、`_winapi`、`ntpath`、`win32api`、`win32con`、`ctypes`、`cffi` 均未导入。
- 未发现 `CDLL` / `LoadLibrary` / `add_dll_directory` 调用。
- 源码中唯一的 DLL 字样出现在 `writers/abf.py` 模块文档串里（描述 ABF2 上游指引使用闭源 `abffio.dll`），代码本身不加载任何厂商 DLL；`NOTICE.md` 亦声明不夹带 Agilent 专有二进制。
- 路径拼接全部走 `pathlib`，源码字符串常量中未发现反斜杠路径分隔符。

**备注**：可选后端 `openaraw` / `rainbow-api` 各自捆绑/编译自己的原生组件；本仓库不直接加载 DLL。Windows 不在合同目标平台内，CI 矩阵也无 Windows runner。

### 3.3 二进制 endian 与对齐

| 模块 | 解码/编码方式 | endian 处理 | 评价 |
| --- | --- | --- | --- |
| `readers/chemstation_ms.py` | `struct.unpack(">I"/">H"/"<H"/">III")`；NumPy 视图 `np.ndarray(count, ">H", ...)`，按 stride 取值 | 显式大端/小端前缀 | 与主机字节序无关，可移植 |
| `writers/mzml.py` | NumPy `<f4` / `<f8` 显式小端，再 `tobytes()` | 显式小端 | 符合 mzML 规范，可移植 |
| `writers/abf.py` | `struct.pack_into("<4s"/"<f"/"<h"/"<i"/"<10s"/"<8s", ...)` | 显式小端前缀 | 与主机字节序无关，可移植 |

**已修复（原 R-1）**：ABF1 写入侧原先使用无 `endian` 前缀的原生格式串，隐含主机字节序假设；当前 `abf.py` 所有 `struct` 格式串均已改为小端显式前缀（`<f`、`<h`、`<i`、`<4s`、`<10s`、`<8s`）。对齐方面，每次 `pack_into` 只打包单个标量并显式指定偏移，不依赖原生对齐填充，未发现错位问题。静态回归由 `test_writer_struct_formats_declare_explicit_endianness` 守住。

### 3.4 依赖 wheel 在 macOS arm64 / x86_64 的可得性（PyPI 标签静态核查）

核查时点 2026-12-17，来源为 PyPI JSON 接口的文件标签；**未在 macOS 上下载安装这些 wheel**。

| 依赖 | 版本 | requires_python | macOS wheel | Linux wheel | 备注 |
| --- | --- | --- | --- | --- | --- |
| `openaraw` | 2.0.0 | >=3.10 | ✅ `cp310-abi3-macosx_10_12_x86_64`；✅ `cp310-abi3-macosx_11_0_arm64` | ✅ x86_64；✅ aarch64 | abi3（cp310 ABI），3.10/3.12/3.13 通用；另有 win_amd64 |
| `rainbow-api` | 1.10.0 | **>=3.11** | ⚠️ 仅 arm64（`macosx_11_0_arm64`，cp311/312/313）；❌ 无 x86_64 macOS wheel | ⚠️ 仅 x86_64；❌ 无 aarch64 wheel | 无 abi3，按 CPython 版本出轮；缺 wheel 时回落 sdist 本地编译 |
| `python-lzf` | 0.2.6 | 未声明 | ❌ 仅 sdist（C 扩展） | ❌ 仅 sdist | LZF 压缩 profile 段才需要；任何平台都需本地编译器 |
| `lxml`（rainbow 传递依赖） | >=4.9 | — | 未逐版本深查 | 未逐版本深查 | 上游通常提供多平台二进制 wheel |

**R-2（中）：rainbow-api 1.10.0 的平台覆盖缺口。** macOS Intel（x86_64）与 Linux arm64 没有预编译 wheel，只能走 sdist 编译；`python-lzf` 全平台只有 sdist。CI 实际矩阵是 `ubuntu-latest`（x86_64）与 `macos-latest`（当前 GitHub 托管为 arm64），CI 路径内 rainbow 的 arm64 wheel 可用；缺口主要影响非 CI 的 Intel Mac / arm64 Linux 用户。矩阵未固定 macOS 架构，若 GitHub 切换 Intel 托管机，rainbow 将只能源码编译。

**本仓库自身**：纯 Python wheel（`py3-none-any`），不在仓库内编译任何扩展，macOS 双架构不存在本仓库原生编译风险。

### 3.5 Python 版本条件依赖

- `pyproject.toml`：`requires-python = ">=3.10"`；核心依赖 `numpy>=1.26,<3`。
- extras 与环境标记：
  - `masshunter`：`openaraw>=2.0`；`rainbow-api>=1.10; python_version >= '3.11'`
  - `rainbow`：`rainbow-api>=1.10; python_version >= '3.11'`
  - `lzf`：`python-lzf`；`validation`：pymzml / pyteomics / pyabf；`notebook`；`all` 聚合。
- 标记处理正确：rainbow-api 1.10 上游声明 `Requires-Python: >=3.11`，extra 用 `python_version >= '3.11'` 把门，Python 3.10 不会解析到不兼容的 rainbow 版本；openaraw abi3 轮覆盖 3.10–3.13，无需版本标记。
- 源码静态扫描：未发现 3.11+ 专属标准库或 API（`tomllib`、`removeprefix`、`TaskGroup`、`ExceptionGroup` 等均未使用）；`X | Y` 联合类型均位于 `from __future__ import annotations` 之后，3.10 下以字符串注解保存；`@dataclass(slots=True)` 为 3.10 特性。

**遗留观察（R-5，低）**：核心包声明 numpy `>=1.26,<3`，新鲜 venv 解析到 numpy 2.5.5；静态阅读未发现 numpy 2 移除 API，但 2.x 下的全套行为未经 Linux 实跑验证。

### 3.6 CI 是否真正覆盖安装 / 测试 / 构建 / wheel / CLI

对照 `.github/workflows/ci.yml` 的 `test` 作业，步骤与本审计核查结果：

| CI 步骤 | YAML 现状 | 静态/实测核查 |
| --- | --- | --- |
| 检出 | `actions/checkout@v4` | 存在 |
| Python 环境 | `actions/setup-python@v5`，矩阵 3.10 / 3.12 / 3.13，`cache: pip` | 存在；版本与合同一致 |
| 工具依赖 | `pip install pytest pyyaml psutil build` | 存在；pyyaml 供 workflow 静态检查，psutil 供兼容检查 |
| 安装包 | `pip install -e .` | 元数据可被 PEP 517 后端解析（Linux 实测 wheel/sdist 构建成功）；**editable 安装本身未在隔离环境复测** |
| 测试 | `pytest tests/ -q -m "not external and not slow"` | 存在；仅排除 `external`/`slow`，未排除 `real`/`real_sample`，但这些用例在缺夹具/缺后端时按设计 skip |
| 构建 | `python -m build` | Linux 实测 wheel + sdist 均产出 |
| wheel 冒烟 | 新建 `.venv-smoke`，安装 `dist/*.whl`，`import agilent_raw` | Linux 实测隔离 venv 安装与导入成功 |
| CLI 冒烟 | 先 `python -m agilent_raw --help`，失败再回退控制台脚本 `agilent-raw`，`set -euo pipefail` 失败即报错 | Linux 实测两条入口在 venv 内均退出 0；控制台脚本入口已在 wheel 元数据中声明 |

**R-4（低）：常规 CI 不安装任何后端 extra。** `pip install -e .` 只装核心依赖（numpy），openaraw / rainbow-api / lxml / python-lzf 均不进入常规运行环境。当前 reader/auxiliary 测试通过注入 fake 后端或在缺依赖时 skip/DependencyError 规避；若今后有非 skip 的后端用例进入常规 pytest 选择集，缺依赖会直接 error。建议在 CI 注释或测试标记策略上保持这一边界可见。

`large-corpus` 作业为 `workflow_dispatch` 手动触发，仅 `ubuntu-latest`，从 secrets/vars 取夹具地址，常规 push/PR 不下载样本、不引用密钥。

## 4. 风险清单与建议

| 编号 | 等级 | 类别 | 事实 | 证据级别 | 建议 |
| --- | --- | --- | --- | --- | --- |
| R-2 | 中 | 依赖 wheel | rainbow-api 1.10.0 无 macOS x86_64 / Linux aarch64 wheel；python-lzf 全平台仅 sdist | 静态（PyPI 标签） | 文档标注源码编译前提；CI 如需覆盖 Intel Mac 先验证 sdist 构建 |
| R-3 | 低 | 大小写路径 | 注册表大小写不敏感，读者按精确 `AcqData` 复查；大小写敏感卷可能不一致 | 静态（源码） | 读者复用大小写不敏感探测 |
| R-4 | 低 | CI 依赖 | 常规 CI 不装后端 extra；后端用例必须保持 skip 守卫 | 静态（YAML） | 标记策略评审，防止非 skip 后端用例混入常规选择集 |
| R-5 | 低 | numpy 版本 | 新鲜环境解析 numpy 2.5.5；2.x 全套行为未实跑 | Linux 观察 + 静态 | 在 CI 中增加 numpy 1.26 与 2.x 双版本矩阵 |
| R-6 | 信息 | 打包形态 | 本仓库纯 Python，`py3-none-any`，无仓库内原生扩展 | Linux 实测 + 静态 | 保持；若今后加入 C/Rust 扩展须补平台 wheel 矩阵 |

> 已修复留档：原 R-1（ABF 写入侧主机字节序假设）已通过给全部 struct 格式串加 `<` 小端前缀解决，见 3.3；对应静态测试已转为普通通过用例，不再以 xfail 留账。

## 5. 尚未执行的 macOS Actions（待 GitHub Actions 实际运行后回填）

以下事项目前**没有任何 macOS 执行证据**，YAML 声明不能替代实跑：

- [ ] `macos-latest` × Python 3.10 / 3.12 / 3.13 上的 editable install 成功；
- [ ] 同等矩阵下 pytest 全套（排除 external/slow）通过；
- [ ] macOS 上 `python -m build` 产出 wheel 与 sdist；
- [ ] macOS 隔离 venv 安装 wheel 并 `import agilent_raw`；
- [ ] macOS 上 `python -m agilent_raw --help` 与控制台脚本 `agilent-raw --help` 均退出 0；
- [ ] macOS 上 openaraw arm64 wheel 安装并读取 `amber.D` 类夹具；rainbow arm64 wheel 安装；
- [ ] macOS 文件系统大小写不敏感/敏感两种卷上的目录探测行为；
- [ ] macOS 上 `mmap` 映射、fd 释放与 Linux 行为一致性；
- [ ] 若支持 Intel Mac：rainbow-api / python-lzf sdist 在 macOS x86_64 的编译可行性。

回填方式：首次 macOS Actions 绿跑后，在此节记录 runner 镜像、Python 版本、wheel 标签与 CLI 冒烟结果；失败项按编号转入第 4 节风险清单。

## 6. 静态测试映射

归属测试：`tests/test_platform_static.py`（离线可跑；PyPI 联网用例在断网时 skip）。

| 测试 | 覆盖发现 |
| --- | --- |
| `test_source_imports_no_windows_only_modules` | 3.2 Windows-only 导入扫描 |
| `test_source_does_not_load_native_libraries` | 3.2 原生库加载调用扫描 |
| `test_source_uses_pathlib_not_windows_path_strings` | 3.2 反斜杠路径字面量扫描 |
| `test_reader_struct_formats_declare_explicit_endianness` | 3.3 读者 endian 显式性 |
| `test_writer_struct_formats_declare_explicit_endianness` | 3.3 写入侧 endian 显式性（原 R-1 已修复） |
| `test_numpy_binary_views_carry_explicit_endian_dtype` | 3.3 NumPy 视图 endian |
| `test_registry_detects_entries_case_insensitively` | 3.6 注册表大小写行为 |
| `test_reader_acqdata_checks_are_recorded_as_case_sensitive_risk` | R-3 大小写风险定点 |
| `test_packaging_declares_python_floor_and_core_dependency` | 3.5 Python 下限与核心依赖 |
| `test_console_script_entry_is_declared` | 3.6 CLI 入口打包声明 |
| `test_rainbow_extra_carries_python_version_marker` | 3.5 版本条件依赖标记 |
| `test_declared_readme_file_exists` / `test_license_files_entries_exist` | 3.6 打包元数据完整性 |
| `test_ci_matrix_targets_posix_only_and_matches_contract` | 3.6 CI 矩阵 |
| `test_ci_routine_steps_cover_install_test_build_wheel_cli` | 3.6 CI 步骤覆盖 |
| `test_ci_routine_job_does_not_install_backend_extras` | R-4 常规 CI 不装 extra |
| `test_openaraw_publishes_macos_x86_64_and_arm64_wheels` | 3.4 openaraw 双 arch wheel |
| `test_rainbow_wheel_macos_intel_coverage_is_recorded_as_gap` | R-2 rainbow 平台缺口 |
| `test_audit_doc_states_execution_boundaries` | 第 1 节证据分级落档 |

## 7. 本地复现

```bash
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
PYTHONPATH=src python3 -m pytest tests/test_platform_static.py -q
```

断网环境下 PyPI 用例自动 skip；其余用例纯静态解析源码、`pyproject.toml` 与 `ci.yml`。
