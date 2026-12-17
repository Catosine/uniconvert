# python-lzf macOS Python 3.12 wheel 可用性静态核查（F-04 前置证据）

> 核查对象：仓库声明的可选依赖 `python-lzf`（`pyproject.toml:76-78`，`lzf` extra）。
> 核查方式：PyPI JSON 清单 + `pip download` 离线 resolver（`--platform` / `--python-version` / `--abi`），**未触真实 macOS 主机**，未执行任何 macOS 编译。
> 证据副本：`artifacts/verification/lzf_macos_wheel_availability.json`（含命令、退出码、下载文件、stderr 关键行、sdist 元数据）。
> 环境：Linux x86_64，Python 3.12.11，pip 25.0.1；核查时间 2026-12-17（UTC+8）。
> **边界声明：本报告只证明“是否存在预编译 wheel / 安装走哪条路径”，不构成 B36 通过；B36 仍以 hosted macOS runner 实际执行日志为准（见 `docs/CI.md`）。macOS 上源码编译能否成功，本核查未验证。**

## 1. 结论

| 目标平台 / 解释器 | 预编译 wheel 是否可用 | 安装路径 |
| --- | --- | --- |
| macOS arm64（`macosx_11_0_arm64`），cp312 | **否** | 必须从 sdist 源码编译 |
| macOS x86_64（`macosx_10_9_x86_64` / `macosx_10_15_x86_64`），cp312 | **否** | 必须从 sdist 源码编译 |
| 任意平台（含 linux x86_64 对照） | **否** | 该包在 PyPI 上 **全部版本仅提供 sdist，无任何 wheel** |

- PyPI 最新版 `0.2.6`（仓库未钉版本，resolver 默认取最新）；所有已发布版本（0.1、0.1.1、0.2、0.2.1、0.2.3、0.2.4、0.2.6）均为 sdist-only；`0.2.2` 在 PyPI 上无文件。
- sdist 内自带 lzf C 源码（`lzf_module.c`、`lzf_c.c`、`lzf_d.c`、`lzf.h`、`lzfP.h`），通过 legacy `setup.py` + setuptools `Extension` 编译，未见外部 liblzf 链接依赖；安装时需要 C 编译器与 CPython 3.12 头文件。
- 本地 Linux x86_64 已装的 0.2.6 是源码编译产物（`lzf.cpython-312-x86_64-linux-gnu.so`），**不代表存在 macOS wheel，也不代表 macOS 编译成功**。

## 2. 仓库内依赖声明

- `pyproject.toml:76-78`：

  ```toml
  lzf = [
      "python-lzf",
  ]
  ```

  版本未约束（无 `>=`/`==` 上限下限）；无运行时依赖声明（PyPI metadata `requires_dist: null`，`requires_python: null`）。
- 工作流安装行：`.github/workflows/real-fixtures.yml:52` `pip install -e ".[rainbow,lzf,validation]"`；当前树内 L54-58 另有安装后 `import lzf` 校验步骤（并行修复加入，与本报告的 wheel 可用性结论无关）。
- 依赖链旁证：`rainbow-api 1.10.0` 自身把 `python-lzf` 挂在其 `hrms` / `test` extra 下；仓库安装 `rainbow-api` 时未带这些 extra，而是通过自身 `lzf` extra 直接引入 `python-lzf`。

## 3. PyPI 发行清单（静态清单证据）

| 版本 | 发行类型 | 文件 |
| --- | --- | --- |
| 0.1 | sdist | `python-lzf-0.1.tar.gz` |
| 0.1.1 | sdist | `python-lzf-0.1.1.tar.gz` |
| 0.2 | sdist | `python-lzf-0.2.tar.gz` |
| 0.2.1 | sdist | `python-lzf-0.2.1.tar.gz` |
| 0.2.2 | 无文件 | — |
| 0.2.3 | sdist | `python-lzf-0.2.3.tar.gz` |
| 0.2.4 | sdist | `python-lzf-0.2.4.tar.gz` |
| 0.2.6 | sdist | `python_lzf-0.2.6.tar.gz` |

`0.2.6` sdist 元数据：大小 9776 字节，上传时间 2024-06-13T19:16:34Z，SHA-256
`47db5c2cb371bdc45f61cca3e12154ca5a7a7fbb8e1a3af8e5c62d14129da1d0`（与离线下载包一致）。

## 4. 离线 resolver 探针（`pip download`，证据 JSON 第 `resolver_probes` 节）

`--only-binary=:all:` 禁止 sdist；若存在匹配平台/解释器的 wheel，resolver 应下载 wheel，否则报 `No matching distribution found`。

| # | 目标 | 命令要点 | 退出码 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | macOS arm64 cp312 | `--only-binary=:all: --platform macosx_11_0_arm64 --python-version 3.12 --implementation cp --abi cp312` | 1 | 无匹配发行；未下载文件 |
| 2 | macOS x86_64 cp312 | `--platform macosx_10_9_x86_64 ... --abi cp312` | 1 | 无匹配发行；未下载文件 |
| 3 | macOS x86_64 cp312（另一平台标签） | `--platform macosx_10_15_x86_64 ... --abi cp312` | 1 | 无匹配发行；未下载文件 |
| 4 | Linux x86_64 cp312（对照） | `--platform manylinux2014_x86_64 ... --abi cp312` | 1 | 无匹配发行；说明 wheel 缺失是包级问题，非平台标签问题 |
| 5 | macOS arm64，未钉版本 | `python-lzf --only-binary=:all: --platform macosx_11_0_arm64 --python-version 3.12 --implementation cp` | 1 | 无匹配发行；未下载文件 |
| 6 | macOS arm64，仅 sdist 对照 | `--no-binary :all: --platform macosx_11_0_arm64 ...` | 0 | 下载 `python_lzf-0.2.6.tar.gz`（resolver 可取到源码包；**不代表编译成功**） |

探针 1-5 的 stderr 关键行一致：

```
ERROR: Could not find a version that satisfies the requirement python-lzf[==0.2.6] (from versions: none)
ERROR: No matching distribution found for python-lzf[==0.2.6]
```

## 5. sdist 编译路径分析（来自解包内容）

- 构建后端：legacy `setup.py`（setuptools），sdist 内无 `pyproject.toml` `[build-system]` 段；构建环境需自带 setuptools。
- 扩展定义：`Extension('lzf', ['lzf_module.c', 'lzf_c.c', 'lzf_d.c'], include_dirs=['.'], extra_compile_args=['-Wall'])`。
- 源码自带：`lzf_module.c`、`lzf_c.c`、`lzf_d.c`、`lzf.h`、`lzfP.h`；未见链接系统 liblzf。
- 含义：在 macOS 上安装该包需要 clang（Xcode Command Line Tools）与对应 CPython 3.12 开发头文件；CI 机器上工具链是否齐备、C 源码能否通过近期 clang 编译，本核查未验证。

## 6. 本证据不能证明的事项（未知项）

- macOS arm64 / x86_64 上源码编译是否成功：无真实 macOS 主机，未编译。
- hosted macOS runner 上 clang / Xcode CLT / CPython SDK 头文件是否齐备：未检查。
- C 源码与 macOS deployment target、近期 clang 的兼容性（警告等级、C 标准）：未探针。
- 不存在 abi3 wheel；编译产物绑定具体 CPython 次版本。
- `0.2.2` 在 PyPI 无文件，不构成可用发行。

## 7. 对 F-04 / 工作流的含义（供 owner，非本次改动）

1. macOS runner 装 `python-lzf` 时走源码编译路径，CI 耗时与工具链依赖高于纯 wheel 安装；若 runner 缺编译器/头文件，安装阶段即失败（而非解码阶段）。
2. 仓库未钉 `python-lzf` 版本（`pyproject.toml:77`），resolver 浮动取最新 sdist；建议钉版本并记录 macOS 编译结果。
3. 与 `docs/REAL_FIXTURE_LZF_PROFILE_ADVERSARIAL.md` W-1 呼应：当前树内工作流已在 L54-58 加安装后 `import lzf` 闸门；但 wheel 仍为 sdist-only，若 macOS 源码编译失败，该闸门会在安装/导入阶段暴露，而不是靠解码时回退 centroid 兜底。
4. wheel 缺失不等于 B36 通过；B36 关闭条件仍是 hosted macOS runner 实际解码/回读日志（`docs/CI.md`）。

## 8. 复测命令

```bash
cd <workspace-root>/uniconvert-public

# wheel-only 解析（macOS arm64 / x86_64，cp312）
pip download python-lzf==0.2.6 --no-deps --only-binary=:all: \
  --platform macosx_11_0_arm64 --python-version 3.12 \
  --implementation cp --abi cp312 -d <scratch>/lzf-arm64
pip download python-lzf==0.2.6 --no-deps --only-binary=:all: \
  --platform macosx_10_9_x86_64 --python-version 3.12 \
  --implementation cp --abi cp312 -d <scratch>/lzf-x86_64

# sdist 对照（仅证明源码包可取，不证明编译成功）
pip download python-lzf==0.2.6 --no-deps --no-binary :all: -d <scratch>/lzf-sdist

# PyPI 清单
python -c "import json,urllib.request; d=json.load(urllib.request.urlopen('https://pypi.org/pypi/python-lzf/json')); \
[print(v, [(f['packagetype'], f['filename']) for f in files]) for v,files in sorted(d['releases'].items())]"
```

## 9. 边界

- 本次仅新增 `docs/LZF_MACOS_WHEEL_AVAILABILITY.md` 与 `artifacts/verification/lzf_macos_wheel_availability.json`；未修改 `pyproject.toml`、工作流、reader 或既有测试；未 commit、未推送 remote。
- 证据基于查询时点的 PyPI 元数据；wheel 若后续发布，需重新跑第 8 节命令刷新结论。
