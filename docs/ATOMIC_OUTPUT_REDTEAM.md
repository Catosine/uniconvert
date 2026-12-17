# 原子输出与文件锁红队报告（ATOMIC OUTPUT REDTEAM, D4）

- 日期：2026-12-17（Asia/Shanghai）
- 环境：Linux x86_64，Python 3.12.11，pytest 9.2.0
- 责任分区：独立红队。只新增 `tests/test_atomic_output_redteam.py` 与本报告；未修改 `src/`、其他归属 owner 的测试、脚本或 CI；未触碰 remote，未 commit。
- 被测对象：`agilent_raw.convert` 输出编排（暂存、提升、回滚、并发同目标碰撞）与同目录文件锁（convert promote lock、ABF pair lock）。

## 1. 当前基线（2026-12-17 本机复测）

| 套件 | 结果 |
| --- | --- |
| `tests/test_atomic_output_redteam.py` | **43 passed** |
| `tests/test_atomic_output_concurrency.py`（owner 对照实现） | passed（并入下方合并运行） |
| `tests/test_darwin_static_portability.py` | passed |
| `tests/test_convert_error_contract.py` | passed |
| `tests/test_notebook_acceptance.py` | 9 passed |
| 合并：darwin + concurrency + redteam | 97 passed |
| 合并：docs_license + ci_security + convert_error_contract | 68 passed |

红队纪律：失败用例保留为普通断言，不 xfail、不删除；未绿不提交。当前本分区无未闭合失败项。

## 2. 覆盖的不变量

### 2.1 暂存与提升原子性

1. 暂存文件与目标同目录（保证 `os.replace` 同一文件系统）；
2. 成功提升后不残留 `.partial` 暂存或 `.partial.json` sidecar；
3. 写者/管线异常清理自身暂存，回滚 ABF sidecar，保留既有目标字节；
4. 同目标并发（线程、进程）不产生撕裂/交错/空目标，不泄漏暂存；
5. 既有目标在 `overwrite=False` 下不被并发调用替换；
6. 历史崩溃遗留的外部暂存不阻断本次转换。

### 2.2 文件锁契约（Main 指定目标方案）

两套锁（promote / pair）同一契约：

- 非阻塞排他 `fcntl.flock`（`LOCK_EX | LOCK_NB`），竞争重试至 `time.monotonic()` 单调时钟截止；
- 稳定锁 sibling 以 `O_CREAT` 创建，释放后**保留在磁盘上**；内核在持有者崩溃时自动释放锁，因此不做 stale 窃取、不写 owner token、不读回 wall-clock 时间戳、不在 acquire/release 路径 unlink 锁文件；
- 重试仅限 `EAGAIN`/`EACCES`；`EBADF`/`EINVAL` 首次调用直接上抛；
- release 助手只收一个 `(path, fd)` handle；convert / writer 的 `finally` 不得再传 token 或第二参数；
- ABF pair lock 必须同为 flock，不允许 `O_EXCL` 混合态；
- 锁顺序：ABF 路径先取 promote，pair 嵌套在其内；异常路径两者均释放。

### 2.3 orphan 分类口径

- 已释放的 `.lock` sibling 允许保留，不计为 orphan；
- 豁免仅按 `.lock` 后缀生效；`.partial` 负载与 `.partial.json` sidecar 残留仍必须被标记；
- 不允许借“允许 lock”掩盖 partial 残留。

## 3. 用例清单

### 3.1 暂存 / 提升 / 清理

| # | 测试 | 核查不变量 | 基线 |
| --- | --- | --- | --- |
| 1 | `test_staged_file_is_sibling_in_destination_directory` | 暂存与目标同目录；前缀 `.{目标名}.`、后缀 `.partial`；提升后暂存消失、读者关闭 | passed |
| 2 | `test_successful_conversion_leaves_no_partial_stage` | 成功转换后无 `.*.partial` | passed |
| 3 | `test_writer_exception_cleans_partial_and_preserves_destination` | 写者中途抛错：既有目标字节不变，暂存清除，读者释放 | passed |
| 4 | `test_abf_failure_removes_orphan_sidecar_and_partial` | ABF 失败：主文件与 sidecar JSON 均不留存，暂存清除 | passed |
| 5 | `test_concurrent_threads_same_target_leave_complete_output_and_no_partial` | 8 线程同目标：完整标记负载，无撕裂，无暂存残留 | passed |
| 6 | `test_preexisting_destination_survives_concurrent_non_overwrite_callers` | 既有目标在 4 个并发 `overwrite=False` 调用下字节保留，均被拒绝 | passed |
| 7 | `test_concurrent_creators_do_not_clobber_each_other_without_overwrite` | 并发新建者在 promote flock 下序列化；至多一个提升成功，已提升文件不被后续非覆盖调用替换 | passed（D4-01 已闭合） |
| 8 | `test_concurrent_processes_same_target_leave_complete_output_and_no_partial` | 8 进程同目标：完整标记负载，无暂存残留；子进程异常仅允许 upfront `FileExistsError` | passed |
| 9 | `test_conversion_succeeds_with_a_preexisting_stale_partial` | 外部遗留暂存不阻断本次转换；自身暂存清理干净 | passed |

### 3.2 锁：arity / finally 回归

| # | 测试 | 核查不变量 | 基线 |
| --- | --- | --- | --- |
| 10 | `test_release_helper_takes_single_handle_argument` | release 助手形参仅 1 个（handle） | passed |
| 11 | `test_non_abf_convert_releases_promote_lock_without_type_error` | 最小非 ABF 路径：finally 释放 handle，无 token 第二参数 TypeError；promote 锁可重新获取 | passed |
| 12 | `test_abf_convert_releases_promote_and_pair_locks_without_type_error` | ABF 路径：promote 与 pair flock 均释放，无 TypeError | passed |
| 13 | `test_convert_exception_path_releases_promote_lock_without_type_error` | 写者失败后 finally 仍释放 promote handle | passed |
| 14 | `test_convert_finally_releases_handle_without_token_argument` | 静态：convert finally 调用点为单参 handle，不存在 `(handle, token)` 两参调用 | passed |

### 3.3 锁：flock 迁移与错误码分类

| # | 测试 | 核查不变量 | 基线 |
| --- | --- | --- | --- |
| 15 | `test_lock_uses_flock_and_not_o_excl` | 两套锁均使用 `fcntl.flock`；模块内无 `O_EXCL` 混合态 | passed |
| 16 | `test_flock_retries_on_eagain_then_succeeds` | `EAGAIN`（BlockingIOError）重试，第二次成功 | passed |
| 17 | `test_flock_retries_on_eacces_then_succeeds` | `EACCES`（PermissionError）重试，第二次成功 | passed |
| 18 | `test_flock_fatal_errno_propagates_without_retry` | `EBADF`/`EINVAL` 首次调用直接上抛，不重试 | passed |

### 3.4 锁：核心并发与崩溃语义

| # | 测试 | 核查不变量 | 基线 |
| --- | --- | --- | --- |
| 19 | `test_active_holder_blocks_waiter_until_release` | 活跃持有者排除等待者；释放后下一个调用方可进入 | passed |
| 20 | `test_lock_file_is_retained_after_release` | 释放只解锁关 fd，锁 sibling 保留 | passed |
| 21 | `test_kernel_releases_lock_when_holder_process_dies` | 子进程 `os._exit(3)` 硬崩溃后内核释放 flock，父进程可重新获取 | passed |
| 22 | `test_lock_threads_exclude_concurrent_holders` | 8 线程互斥：峰值同时持有者 = 1，全部进入临界区 | passed |
| 23 | `test_lock_processes_serialize_and_retain_sibling` | 4 进程在 flock 上序列化；sibling 保留，无进程错误 | passed |
| 24 | `test_exception_releases_flock_so_lock_is_reacquirable` | 临界区异常后 flock 释放、锁可重新获取；sibling 保留 | passed |
| 25 | `test_lock_acquire_and_release_never_unlink_lock_path` | 静态：acquire/release 函数体内无 `unlink` | passed |
| 26 | `test_released_old_holder_cannot_delete_new_holder_lock` | 旧 stale-steal 交错回归：A 结束后 B 持有同一 sibling，B 的锁存活且排他，不被 A 的清理删除 | passed |
| 27 | `test_abf_pair_lock_is_acquired_inside_promote_section` | pair 获取时 promote 仍被持有；返回后两把 flock 均可重新获取 | passed |
| 28 | `test_abf_failure_releases_promote_flock` | ABF 写者失败后 promote flock 释放 | passed |
| 29 | `test_lock_deadline_uses_monotonic_no_wall_clock` | 静态：截止用 `time.monotonic()`；锁路径无 `time.time(`/`time.time_ns(`/`datetime.now`/`fromtimestamp` | passed |
| 30 | `test_lock_flock_is_exclusive_nonblocking` | 静态：`LOCK_EX` + `LOCK_NB`；无 `LOCK_SH` | passed |

### 3.5 orphan 分类

| # | 测试 | 核查不变量 | 基线 |
| --- | --- | --- | --- |
| 31 | `test_released_lock_siblings_are_exempt_from_orphan_glob` | `.promote.lock`/`.pair.lock` 不计 orphan | passed |
| 32 | `test_partial_payload_and_sidecar_residue_still_flagged` | `.partial` 负载与 `.partial.json` sidecar 仍被标记，不被 lock 豁免掩盖 | passed |
| 33 | `test_successful_abf_conversion_leaves_no_partial_payload` | 真实 ABF 转换后无 `.partial` 残留；允许存在已释放 lock sibling | passed |
| 34 | `test_acceptance_orphan_check_still_scans_partial_and_exempts_only_lock` | 静态：notebook acceptance 仍扫描 `*.partial*`，豁免仅限 `.lock` 后缀 | passed |

> 注：表号为分组内逻辑编号；文件内实际用例 43 条（含参数化展开）。

## 4. 历史发现与处置

### D4-01 同目标提升竞态（已闭合）

早期基线（8 passed / 1 failed）：12 个并发新建者在写者侧屏障下全部报告成功，最后一个 `os.replace` 静默覆盖先前产物，`overwrite=False` 承诺在并发窗口内不成立。根因：入口存在性检查与提升段之间是 check-then-act，同路径无互斥。

处置：convert 提升段与 ABF pair 提交段均改为同目录 `fcntl.flock` 排他互斥，提升前在锁内复核目标/sidecar 存在性。复测用例 7 通过。

### 旧 stale-steal + owner-token 方案（已否决，回归已固化）

曾实现 `O_CREAT|O_EXCL` + 内嵌 `time.time()` wall 时间戳 + owner token 读回校验后 unlink 的方案。Main 指出仍存在精确双入交错：A 读 stale → 旧 owner 释放 → C 建新锁 → A unlink C。该方案同时混用 monotonic 与 st_mtime/wall 时钟，被 Darwin 静态守卫命中。

目标方案替换为 flock + monotonic 截止；用例 15、18、25、26、29 固化上述约束，防止回退到 token/unlink 或 wall-clock 算龄。

### notebook acceptance orphan 误报（owner 已修正，红队复核）

旧 notebook acceptance 用 `glob('*.partial*')` 列 orphan，把稳定保留的 pair.lock 计入残留。按“锁 sibling 可保留”的新契约，owner 在分类器中仅对 `.lock` 后缀豁免；用例 31–34 复核：豁免不波及 `.partial` 负载与 `.partial.json` sidecar，partial 残留仍必须报警。

## 5. 边界与非目标

- 未验证跨主机 / 共享文件系统上的 flock 与 `os.replace` 语义；未覆盖权限不足、磁盘满、目标被换为符号链接等 OS 级故障。
- 未对真实厂商二进制样本跑并发；替身写者/读者用于编排层竞态、清理与锁语义核查。真实样本回读由其他分区覆盖。
- `fcntl.flock` 为 POSIX Unix 原语，目标平台 Linux/macOS；Windows 不在契约范围。
- 历史崩溃遗留 `.partial` 的自动清扫属于独立内务项，不在本红队断言内。
- 本报告与测试不构成对转换正确性（峰、RT、强度）的结论。

## 6. 复现命令

```bash
# 仅本红队分区
python3 -m pytest tests/test_atomic_output_redteam.py -q

# 锁与静态守卫合并回归
python3 -m pytest tests/test_darwin_static_portability.py \
  tests/test_atomic_output_concurrency.py tests/test_atomic_output_redteam.py -q

# 相邻转换契约与文档守卫
python3 -m pytest tests/test_convert_error_contract.py \
  tests/test_docs_license.py tests/test_ci_security_redteam.py -q

# notebook 端到端（需要本地 orange fixture）
python3 -m pytest tests/test_notebook_acceptance.py -q
```
