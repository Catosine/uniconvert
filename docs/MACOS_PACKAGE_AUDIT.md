# macOS 打包交叉检查报告（agilent-raw / uniconvert-public）

> 结论先行：本仓库核心包是 **纯 Python + NumPy** 的 `py3-none-any` wheel，Linux 沙箱内干净构建、
> 隔离安装与 amber 端到端回读全部通过；但 **没有任何 macOS 真机或 macOS Actions runner 参与本轮
> 审计**，所有 Darwin 相关结论仅来自打包元数据（PyPI wheel 文件名）与源码静态阅读，**不得记为
> macOS 实机通过**。CI 矩阵中的 `macos-latest` 仍是 YAML 声明（边界见 `docs/MACOS_EXECUTION.md`）。

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`（`<workspace-root>/uniconvert-public`）
- 机器可读证据：`artifacts/verification/macos_package_audit.json`
- 归属：打包/发布 worker（`pyproject.toml`、`tests/test_validation_extra_static.py`）；NOTICE 传递依赖补全归依赖许可审计 agent，本报告只保留已写入的 psims 条目。

## 1. 执行边界与证据分级

| 级别 | 含义 | 本报告对应内容 |
| --- | --- | --- |
| **Linux 实测** | 在当前 Linux x86_64 沙箱真实执行，记录退出码与输出 | 第 3、4、5 节：构建、隔离 venv 安装、import/CLI/formats、amber 转换回读 |
| **PyPI 元数据** | 通过 PyPI JSON API 检查 wheel/sdist 文件名、分类器与 `Requires-Python`；未在该平台安装 | 第 7 节：可选后端平台标签矩阵 |
| **静态源码** | 读码 / grep / AST 检查，未在 Darwin 执行 | 第 6 节：Darwin 原生依赖与可移植性审查 |
| **未执行** | 明确标注未验证的平台、解释器或路径 | 第 9 节限制项 |

纪律：Linux 上跑通的 wheel 安装、CLI 与真实夹具回读，不外推为 macOS 通过；可选后端在 macOS 上的编译/安装可行性本轮均未实测。

## 2. 环境快照（Linux 实测）

| 项 | 值 |
| --- | --- |
| 操作系统 | Linux 6.6.95 amd64，glibc 2.35（Ubuntu 22.04 内核） |
| 解释器 | Python 3.12.11（`/opt/python3.12/bin/python3`），pip 25.0.1 |
| 构建工具 | setuptools 84.2.1，build 1.6.1 |
| 本地解释器 | 3.10.12（无 ensurepip，仅能 `--target` 安装导入）、3.11、3.12；**3.13 未安装** |
| 构建副本 | `pkg_audit_scratch/src_copy`（排除 `.git`、`artifacts`、`dist`、`build`、`__pycache__`） |

## 3. 干净构建产物（Linux 实测）

命令：`python3 -m build --wheel --sdist`（构建隔离开启）。

| 产物 | 文件 | 字节 | 关键元数据 |
| --- | --- | --- | --- |
| wheel | `agilent_raw-0.1.0-py3-none-any.whl` | 81,634 | `Root-Is-Purelib: true`，Tag `py3-none-any`，setuptools 84.2.1 |
| sdist | `agilent_raw-0.1.0.tar.gz` | 540,536 | 145 个成员，67 个 `.py` |

wheel 内容核对：

- 入包 Python 文件 **17 个**；**不含** `tests/`、fixtures、docs。
- `entry_points.txt` 仅 console script：`agilent-raw = agilent_raw.cli:main`；`__main__.py` 入包，支持 `python -m agilent_raw`。
- dist-info 许可文件：`LICENSE`、`NOTICE.md`。
- `Requires-Python: >=3.10`；核心 `Requires-Dist: numpy<3,>=1.26`；validation extra 元数据含 `psims>=1.4; extra == "validation"`。

sdist 内容核对：

- 无 fixture 二进制 blob（`.bin/.ms/.sp/.cg/.ch/.xsd` 均未入包）；fixtures 目录仅含 `README.md`。
- `LICENSE`、`NOTICE.md`、`README.md` 入包。

## 4. 隔离安装与冒烟（Linux 实测）

全部为新建 venv、`--no-cache-dir`，不继承主环境站点包。

### 4.1 核心安装（无任何 extra）

venv `venv_core`，安装 wheel：

- freeze：`agilent-raw==0.1.0`、`numpy==2.5.5`、`pip==25.0.1`。
- `import agilent_raw` 成功，模块文件指向 site-packages（非源码树）。
- import 后 `sys.modules` 中 **无** `openaraw / rainbow / lzf / pymzml / pyteomics / pyabf / psims / lxml`——可选后端保持惰性导入。
- `available_formats()`：`mzml, ms1, ms2, mgf, msp, csv, abf`（7 种）。
- `agilent-raw --help`、`agilent-raw formats`、`python -m agilent_raw --help` 退出码均 **0**。

### 4.2 validation extra（不含后端）

venv `venv_val`，安装 `wheel[validation]`：

| 包 | 版本 | 说明 |
| --- | --- | --- |
| agilent-raw | 0.1.0 | 本体 |
| numpy | 2.5.5 | 核心依赖 |
| pymzml | 2.6.1 | 纯 Python |
| pyteomics | 5.0.2 | 纯 Python |
| pyabf | 2.3.8 | 纯 Python |
| psims | 1.4.0 | 本轮补声明；纯 Python |
| lxml | 6.2.1 | 经 psims 传递解析安装 |
| six | 1.17.0 | psims 传递 |
| SQLAlchemy | 2.1.10 | psims 传递 |

- 未安装 `openaraw`、`rainbow-api`、`python-lzf`；对应模块未泄漏进 `sys.modules`。
- `agilent-raw formats` 退出码 0。
- **pyteomics 独立回读**：在该干净 venv 中用 `pyteomics.mzml.read` 解析 amber 导出的 mzML，读出 **500 条谱图**；无需任何手动补装（对比上一轮 `wheel_real_output.json` 中手动补 psims 的 workaround）。

### 4.3 `[rainbow,lzf,validation]` 端到端

venv `venv_e2e`，从源码副本 `pip install .[rainbow,lzf,validation]`：

- 在 4.2 依赖之上增加 `rainbow-api==1.10.0`、`python-lzf==0.2.6`（lzf 由 sdist 在本地编译为 cp312 linux wheel）；**未安装** openaraw。
- 夹具：`tests/fixtures/amber.D`（MassHunter profile）。
- 探测到的 reader key 为 `masshunter_openaraw`；openaraw 缺失时 auto 回退，实际解码后端 **rainbow**（`backend_name=rainbow`），`lzf` 模块可导入。

| 指标 | 数值 |
| --- | --- |
| 源谱图数 | 500 |
| 源峰总数 | 103,000 |
| 写出谱图数 | 500 |
| 写出色谱通道 | 0 |
| mzML 字节 | 2,184,384 |
| 回读谱图数 / 峰总数 | 500 / 103,000 |
| 回读 MS 级别 | [1] |
| 长度不一致 | 0 |
| RT 最大绝对差（秒） | 0.0 |
| m/z 最大绝对差 | 0.0 |
| 强度最大绝对差 | 0.0 |
| 空谱图 | 0 |
| 读取耗时 / 转换耗时 | 1.4682s / 1.5289s |

回读解析器为 `pyteomics.mzml.read`；真值数组来自 agilent_raw reader。

### 4.4 sdist 隔离安装

venv `venv_sdist`，从 tarball 安装：import 成功，版本 0.1.0，freeze 仅 `agilent-raw 0.1.0`、`numpy 2.5.5`、`pip 25.0.1`。

### 4.5 Python 3.10 下限导入

系统 CPython 3.10.12 无 `ensurepip`，无法创建 pip 隔离 venv；改用 `pip install --target <dir> --no-deps` 装 wheel，配合系统 NumPy 2.2.6 做导入冒烟：`import agilent_raw` 成功，版本 0.1.0。

> 限制：`--target` 安装不生成 console script 入口脚本，3.10 上的 CLI 入口未在本轮执行；wheel 标签与 `Requires-Python` 元数据对 3.10 兼容。

## 5. 打包元数据审查（静态 + Linux 实测）

| 审查项 | 结论 | 证据 |
| --- | --- | --- |
| Wheel 标签 | `py3-none-any`，`Root-Is-Purelib: true`；包内无 `.so/.dylib/.dll/.exe/.bin` | wheel `WHEEL`、RECORD |
| Python 下限 | `>=3.10`；classifier 列 3.10/3.11/3.12/3.13 | METADATA |
| 入口点 | console script `agilent_raw.cli:main`；另支持模块执行 `python -m agilent_raw` | `entry_points.txt`、`__main__.py` |
| 核心依赖 | 仅 `numpy>=1.26,<3`；可选后端全部在 extras 下，不进核心 | METADATA Requires-Dist |
| 条件 marker | rainbow/openaraw 中的 rainbow 项带 `python_version >= '3.11'`，3.10 解析时排除 | pyproject.toml |
| 许可文件 | `LICENSE`、`NOTICE.md` 入 wheel 与 sdist | dist-info licenses、sdist 成员 |
| 测试/夹具隔离 | wheel 不含 tests/fixtures；sdist 仅带 fixture README，无二进制 blob | RECORD、sdist 成员清单 |

## 6. Darwin 静态源码审查（静态，未在 macOS 执行）

对 `src/agilent_raw/` 做平台敏感符号 grep 与读码：

- **未出现** `fcntl`、`pwd`、`grp`、`os.uname`、`/proc`、`subprocess`、`socket`、`ctypes`、`winreg`。
- **mmap** 仅 ChemStation reader 使用：只读映射，`except (ValueError, OSError)` 回退普通 `read()`；映射在句柄关闭前释放。mmap 在 Darwin 同样可用，回退分支覆盖不可用情形。
- **字节序**：`struct` 解包/打包均显式标注 `>`（大端）或 `<`（小端），未观测到本机字节序打包。
- **文本编码**：文本/ABF writer 显式 `encoding="utf-8"`；mzML prologue 声明 UTF-8。
- **路径**：统一 pathlib；目录条目查表前转小写，兼容大小写不敏感卷（APFS/HFS+）。
- 包内不附带任何原生扩展；原生能力全部来自可选第三方后端（见第 7 节）。

> 本层结论为读码推导。更细的 Darwin 二进制语义（casefold、mmap 生命周期、流可寻址性）由 `docs/DARWIN_BINARY_AUDIT.md` 与 `tests/test_darwin_static_portability.py` 覆盖，本报告不重复。

## 7. 可选后端 PyPI 平台标签矩阵（PyPI 元数据，非 macOS 安装）

| 包（审计解析版本） | macOS arm64 | macOS x86_64 | Linux | Windows | 形态 / 备注 |
| --- | --- | --- | --- | --- | --- |
| openaraw 2.0.0 | 有（cp310-abi3 11.0） | 有（cp310-abi3 10.12） | 有 aarch64/x86_64 | 有 amd64 | Rust 扩展 wheel；本轮未在隔离环境安装 masshunter extra |
| rainbow-api 1.10.0 | 有（cp311/312/313 11.0） | **无** | 有 x86_64 | 有 amd64 | `Requires-Python >=3.11`；Intel macOS 只能走 sdist |
| python-lzf 0.2.6 | **无 wheel** | **无 wheel** | **无 wheel** | **无 wheel** | 仅 sdist，C 扩展；任何平台都需本地编译 |
| pyabf 2.3.8 | — | — | — | — | `py3-none-any` |
| pymzml 2.6.1 | — | — | — | — | `py3-none-any` |
| pyteomics 5.0.2 | — | — | — | — | `py3-none-any` |
| psims 1.4.0 | — | — | — | — | `py3-none-any` |
| lxml 6.2.1（psims 传递） | 有 universal2/x86_64（cp310–315） | 同左 | 有 | 有 | macOS wheel 覆盖宽 |
| numpy 2.5.5（本轮解析） | 有 | 有 | 有 | 有 | wheel 覆盖 cp312+；3.10/3.11 需回落 1.26.x |
| numpy 1.26.4（3.10/3.11 分支） | 有（cp310/311/312 11.0） | 有（cp310/311/312 10.9） | 有 | 有 | PyPI 元数据；未在 macOS 安装验证 |
| SQLAlchemy 2.1.10（psims 传递） | 观测到 arm64 wheel | 本版本文件集未见 x86_64 | 有 | 有 | `Requires-Python >=3.11`；3.10/Intel macOS 会解析其他版本，未验证 |

## 8. 本轮打包侧变更

1. `pyproject.toml` 的 `validation` extra 增加 `psims>=1.4`：pyteomics 5.0 把 lxml/psims 放在其 `xml` extra 下，裸装 pyteomics 无法解析 mzML；psims 同时传递带入 lxml、six、SQLAlchemy、NumPy。
2. `NOTICE.md` 保留 psims 许可条目（Apache-2.0，https://github.com/mobiusklein/psims）；传递依赖的完整许可补全归依赖许可审计 agent，本侧不继续扩写 NOTICE。
3. 新增独立静态测试 `tests/test_validation_extra_static.py`（4 项）：psims 已声明、reference parser 保留、psims 不进核心依赖、NOTICE 记录 psims 许可。未改动 Main 的 real-fixtures workflow 及其测试。

测试结果：

- 仓库开发环境（Python 3.12.11）：`test_validation_extra_static.py` + `test_packaging.py` **25 passed / 0 failed**（4 新 + 21 既有打包静态检查）。
- `venv_e2e` 隔离安装环境：`test_validation_extra_static.py` **4 passed / 0 failed**。

## 9. 风险、限制与未决项

- **R1（开放风险）**：`python-lzf` 仅 sdist，C 扩展；macOS 安装需要 Xcode Command Line Tools/clang，本轮未在 macOS 编译。
- **R2（开放风险）**：`rainbow-api` macOS 仅 arm64 wheel，且要求 Python ≥3.11；Intel Mac 走 sdist，工具链可行性未核查。
- **R3（未验证）**：psims 传递的 SQLAlchemy 2.1.10 要求 Python ≥3.11，所列 macOS wheel 仅见 arm64；validation extra 在 Python 3.10 或 Intel macOS 上会解析哪个 SQLAlchemy 版本、是否有对应 macOS wheel，本轮未验证。
- **R4（记录项）**：NumPy 在 3.10/3.11 与 3.12+ 分版本分支；核心约束 `>=1.26,<3` 允许 pip 按解释器/架构选分支，3.10/3.11 macOS 的实际解析结果未安装验证。
- **R5（未测量）**：openaraw 后端本轮未装入任何审计 venv；amber 回读走的是 rainbow 回退路径。
- **环境限制**：无真实 Mac、无 macOS runner；本地缺 Python 3.13；3.10 因系统缺 ensurepip 只做了 `--target` 导入冒烟，未跑 console script。
- **纪律**：未修改 `src/` 产品代码；未联系 git remote，未创建分支/标签/ref，未 commit；未跑默认全套测试。

## 10. 证据索引

- 机器可读事实与逐条命令/版本/字节数：`artifacts/verification/macos_package_audit.json`
- mzML 1.1.0 schema 与双解析器回读专项：`docs/MZML_PORTABILITY_AUDIT.md`、`artifacts/verification/mzml_portability_audit.json`
- 上一轮 wheel 隔离 amber 回读（含旧的手动补装 psims 记录）：`artifacts/verification/wheel_real_output.json`
- macOS Actions 执行边界（B36，仍开放）：`docs/MACOS_EXECUTION.md`
- Darwin 二进制可移植性静态审查：`docs/DARWIN_BINARY_AUDIT.md`
