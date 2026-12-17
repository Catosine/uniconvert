# Linux 兼容验证说明

本文件由 Linux 实跑 worker 维护，归属文件仅三件：

- `tests/test_linux_compat.py` — 兼容验证用例
- `scripts/test_linux.sh` — 一键运行脚本与日志归集
- `docs/LINUX.md` — 本说明

验证依据 `INTERFACE_CONTRACT.md`：代码须支持 Python 3.10+、Linux/macOS，
仅使用文档化的公开 Python API；NumPy 1.26+；不执行下载的厂商二进制。

## 1. 覆盖范围

| 验证维度 | 对应用例 | 验证内容 |
| --- | --- | --- |
| 平台与版本 | `test_posix_platform_sanity`、`test_python_version_at_least_3_10`、`test_platform_report` | POSIX 平台、`sys.platform` 合法、Python ≥ 3.10，输出环境快照 |
| 路径 / 大小写 | `test_filesystem_case_sensitivity`、`test_posix_separators_in_resolved_paths`、`test_dot_d_directory_detection` | Linux 文件系统大小写敏感；解析后路径仅含 `/`；`.d` 采集目录按后缀识别 |
| pathlib | `test_pathlib_posix_semantics` | 拼接、`parts`/`stem`/`suffix`/`parent`、绝对路径解析、`Path.cwd()` |
| 文件描述符关闭 | `test_context_manager_releases_fds`、`test_explicit_close_releases_fd` | `with` 块批量开关后 fd 数回到基线（容忍 2）；显式 `close` 后 `fstat` 抛 `OSError`（EBADF） |
| mmap | `test_mmap_read_write_flush_persists`、`test_mmap_private_does_not_touch_disk` | 共享映射读写 + `flush` 落盘；私有（copy-on-write）映射修改不回写文件；映射关闭后无 fd 泄漏 |
| 流式内存 | `test_streaming_read_bounds_resident_memory`、`test_streaming_writer_emits_one_record_at_a_time` | 逐行扫描 10 万条记录，RSS 增量上限 25 MB；写入侧逐条追加、不整批缓冲 |
| Python 3.10+ 语法 | `test_310_grammar_compiles_and_runs`、`test_owned_sources_import_no_windows_only_modules` | 联合类型 `int \| str`、`match` 语句可编译执行；归属源码不导入 `msvcrt`/`winreg`/`ntpath` 等 Windows-only 模块 |
| 可选依赖诊断 | `test_required_numpy_present_and_compatible`、`test_optional_dependency_diagnostic_report`、`test_agilent_raw_package_probe` | NumPy ≥ 1.26 为必需依赖；可选包仅报告在/缺，缺失不作为本套件失败；探测 `agilent_raw` 包可导入性 |

## 2. 运行方式

```bash
# 一键运行（推荐）：环境快照 → 依赖自检 → pytest → 归集日志
bash scripts/test_linux.sh

# 等价的直接调用（项目为未安装的 src/ 布局）
PYTHONPATH=src python3 -m pytest -v tests/test_linux_compat.py
```

脚本行为：

1. 打印时间戳、仓库根、解释器、`uname`、locale、资源上限、相关包版本，写入日志；
2. 检查 `pytest`、`psutil` 是否可导入；缺失时执行
   `python3 -m pip install --quiet pytest psutil`（仅轻量测试辅助依赖，不改动任何源码模块）；
3. 运行归属用例，退出码透传 pytest 状态；
4. 日志落在 `logs/linux_compat_<时间戳>.log`，失败时在日志末尾给出复现命令。

可用环境变量 `PYTHON_BIN` 指定解释器（默认 `python3`）。

## 3. 本次实跑证据（2026-12-17）

### 平台

- 内核：`Linux vefaas-...-sandbox 6.6.95.bck.4-rc6-amd64 #rc6 SMP Debian ... x86_64 GNU/Linux`
- 平台标识：`sys.platform = linux`，`os.name = posix`，machine = `x86_64`
- 解释器：Python 3.12.11（`/opt/python3.12/bin/python3`）
- locale：`en_US.UTF-8`；打开文件描述符上限 `20480`

### 依赖版本（日志快照）

| 包 | 版本 | 性质 |
| --- | --- | --- |
| numpy | 1.26.4 | 必需（合同要求 ≥ 1.26，满足） |
| pytest | 9.2.0 | 测试辅助 |
| psutil | 7.2.2 | 测试辅助（fd/RSS 统计） |
| scipy | 1.17.1 | 可选 |
| pandas | 2.2.3 | 可选 |
| pyteomics | 5.0.2 | 可选 |
| pymzml | 2.6.1 | 可选 |

### 结果

> 计数口径：套件通过 / 失败数量以集成者最终复跑回填的
> `logs/acceptance_full_suite_20261217.log` 为准；本节以下为 2026-12-17 开发窗口内的
> **历史快照**，不复用为当前状态，复跑后以最新日志与 `docs/TROUBLESHOOTING.md`
> 阻断台账为准。

- 归属套件 `tests/test_linux_compat.py`：历史快照见 `logs/linux_compat_20261217_174510.log`。
- 全量套件历史快照：`logs/full_suite_20261217_174406.log`（早期 125 passed / 8 failed
  的快照记录，失败位于并行开发中的 reader/CLI 模块，非 Linux 平台兼容问题）。
  最新通过 / 失败计数见 `logs/acceptance_full_suite_20261217.log`，不在本文固化数字。

## 4. Linux 行为约定（供 reader/writer 实现参考）

1. **路径与大小写**：不要假设大小写不敏感；对外给路径做匹配时须按原样比较。
   采集目录以路径后缀 `.d` 判定，并先确认其为目录，避免把同名普通文件误判为目录。
2. **分隔符**：一律使用 `pathlib` 拼接；不要在代码里手写 `\` 或依赖 `os.path` 字符串替换。
3. **文件描述符**：文件/映射句柄通过上下文管理器释放；需显式关闭时调用 `close()`。
   禁止把调用方传入的流关闭（合同：writers never close a caller-owned stream）。
4. **mmap**：标准库访问常量只有 `ACCESS_READ`、`ACCESS_WRITE`、`ACCESS_COPY`，
   不存在 `ACCESS_READ_WRITE`；`ACCESS_WRITE` 即为可读写的共享映射。私有映射
   （`ACCESS_COPY`）的修改不回写磁盘，需要落盘必须用共享映射并 `flush()`。
5. **流式内存**：读取逐记录迭代，写入逐条追加；避免 `read()` 整文件载入内存。
   大数据量场景以 RSS 增量作为回归观测指标。
6. **语法**：可使用 3.10 特性（`X | Y` 联合类型、`match`）；不得引用 Windows-only
   标准库模块；平台分支应针对 `sys.platform`/`os.name`，不要硬编码 Windows 路径行为。
7. **可选依赖**：可选包缺失时，应在真正用到该依赖的调用点抛出合同定义的
   `DependencyError`（`agilent_raw.exceptions`，integrator 归属），不要在模块导入期
   直接崩溃；本套件只做在/缺诊断，不替业务代码判定。

## 5. 失败日志与复现

开发归属用例期间产生过两次可复现失败，日志保留在 `logs/` 供追溯：

- `linux_compat_20261217_174234.log` / `linux_compat_20261217_174303.log`：
  误用不存在的常量 `mmap.ACCESS_READ_WRITE`（`AttributeError`）；已改为
  `mmap.ACCESS_WRITE`。
- `linux_compat_20261217_174319.log`：映射写入后的预期字节串计算错误；断言已修正为
  实际落盘内容 `0123ZZZZ89ABCDEF`。

复现任意一次归属运行：

```bash
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
bash scripts/test_linux.sh
# 或：PYTHONPATH=src python3 -m pytest -v tests/test_linux_compat.py
```

## 6. 不在本套件范围

- 真实 Agilent `.d` / `.ch` 二进制解析的正确性与字节级格式行为（须用纳入版本管理的
  受控样本或外部数据集，标记 `real` / `external` / `slow`）；
- macOS、Windows 平台矩阵（本套件在 Linux 实跑，POSIX 断言对 darwin 放行）；
- 并行模块的错误处理、CLI 接线与导入隔离——这些由对应 worker 负责，其失败见第 3 节；
- 不执行任何下载的厂商可执行程序。
