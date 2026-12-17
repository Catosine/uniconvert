# flock 进程锁语义独立红队报告（FLOCK PROCESS REDTEAM, D4）

- 日期：2026-12-17（Asia/Shanghai）
- 环境：Linux x86_64（kernel 6.6.95.bck.4-rc6-amd64, glibc 2.35），Python 3.12.11，pytest 9.2.0，numpy 1.26.4
- 责任分区：独立红队。只新增 `scripts/probe_flock_crash_semantics.py`、`tests/test_flock_process_redteam.py`、本报告与 `artifacts/verification/flock_process_redteam.json`；**未修改** `src/agilent_raw/convert.py`、`src/agilent_raw/writers/abf.py` 及既有红队文件；未 commit，未触碰 remote。
- 被测对象：D4 提升锁（`convert.py` `_acquire_promote_lock` / `_release_promote_lock`）与 ABF pair 锁（`abf.py` `_acquire_pair_lock` / `_release_pair_lock`）拟采用的 `fcntl.flock` 内核语义。探针不导入、不驱动 converter，全部检查在临时目录的 scratch 锁兄弟文件上复现生产 acquire/release 形状。
- 证据边界：**Linux 沙箱实测**；**macOS/Darwin 仅静态**，待 B36（无可见 macOS runner 日志/计数）。本报告不含任何 hosted macOS 执行通过证据。

## 1. 方法与接缝

探针以与生产一致的形状驱动原生 `flock`：

- `os.open(path, O_CREAT | O_RDWR, 0o644)` 打开稳定锁兄弟；
- `fcntl.flock(fd, LOCK_EX | LOCK_NB)` 非阻塞尝试，按 `time.monotonic()` 截止时间重试（复刻生产超时循环）；
- 释放为 `LOCK_UN` 后 `os.close(fd)`，不删除锁文件。

竞态构造不依赖可选后端、二进制 fixture 或厂商可执行文件：持锁方由 `multiprocessing.Process` 启动；fork 继承用 `os.fork`；exec 泄漏边界用 `subprocess` 扫描 `/proc/self/fd`；多进程互斥的在持计数与峰值只在持锁临界段内写入共享计数器文件（flock 串行保护），队列仅作 enter/exit/done 可观测性。

覆盖的不变量：

1. 持锁进程被 `SIGKILL` 后，内核自动释放锁，下一进程在全新 open 上直接获得，无需清扫陈旧文件或读取 owner token；
2. 活跃锁上非阻塞尝试返回 `EAGAIN`/`EWOULDBLOCK`；有界重试到截止时间抛 `TimeoutError`，且不改动持锁方文件；
3. `flock` 绑定打开文件描述（OFD）：fork 子进程共享继承的重复描述符，关闭子进程副本不释放父进程锁；同进程独立 open 不共享；描述符带 `FD_CLOEXEC`，exec 出的 payload 不继承；
4. 多进程同锁串行进入，峰值在持数 = 1，全部进入，无锁文件泄漏；
5. 释放后锁兄弟稳定保留：循环周期内 inode 不变，释放路径不 unlink、不改写 owner token；释放前已打开描述符的等待者获得的仍是同一 inode。

## 2. 用例清单与基线结果

基线（2026-12-17 本机 Linux）：探针 **5 pass / 0 fail / 0 error**；pytest 套件 **7 passed**（5 个实时语义用例 + 2 个静态锚定/边界用例）。

| # | 测试 / 探针 | 核查不变量 | 基线 |
| --- | --- | --- | --- |
| P-1 | `test_sigkill_holder_releases_lock_and_next_process_acquires` / `probe_sigkill_reclaims_lock` | 持锁方被 SIGKILL（exitcode -9）后，新 open 单次 NB 即获得；崩溃前活跃竞争成立；锁兄弟保留；持锁标记字节留存；无陈旧清扫/token 回读 | passed |
| P-2 | `test_active_lock_nonblocking_backoff_and_bounded_timeout_preserves_holder` / `probe_active_lock_nonblocking_timeout` | 活跃锁上 NB 返回 errno 11（EAGAIN，Linux 上与 EWOULDBLOCK 同值）；0.15 s 截止内重试至超时（约 26–27 次，随调度波动）；持锁方 payload 未被等待者改动；持锁方释放后等待者获得 | passed |
| P-3 | `test_fork_shares_ofd_lock_separate_open_does_not_and_cloexec_guards_exec` / `probe_fork_descriptor_inheritance` | 子进程继承 fd 上锁已持有；子进程独立 open 不共享；子进程关闭副本后父进程仍持锁；fd 置 `FD_CLOEXEC`；exec 出的 payload 进程 `/proc/self/fd` 中无锁路径；子进程退出码 0 | passed |
| P-4 | `test_multiple_processes_enter_critical_section_exclusively` / `probe_multiprocess_exclusion` | 6 个竞争者全部进入；峰值在持数 = 1；无超时、无异常；锁兄弟保留 | passed |
| P-5 | `test_release_retains_stable_lock_file_without_unlink_race` / `probe_release_retains_stable_file` | 20 次 acquire/release 循环后文件未被 unlink；inode 全程唯一；等待者释放前后 inode 相同；持锁标记 `owner-marker` 字节原样保留 | passed |
| S-1 | `test_source_lock_shape_matches_probed_flock_semantics` | 静态只读锚定：两处锁均用 `LOCK_EX \| LOCK_NB`；release 函数体含 `LOCK_UN` 与 `os.close`，不含 `unlink` | passed |
| S-2 | `test_report_artifacts_record_linux_measured_macos_static_boundary` | 报告文档与 JSON 记录 Linux 实测 / macOS 静态 B36 边界；计数与探针用例数一致 | passed |

## 3. 实测结论

### 3.1 崩溃回收（P-1）

`SIGKILL` 不可捕获、不走 `finally`，但进程死亡时内核关闭其全部描述符，绑定 OFD 的 `flock` 随之释放。实测：杀掉持锁子进程后，父进程在新 open 上单次 `LOCK_EX|LOCK_NB` 即成功（毫秒级以内，随调度波动），期间没有任何陈旧文件清扫、owner token 校验或 payload 回读步骤。锁兄弟文件与持锁标记在崩溃后保留在磁盘上。这正是相对“token + 年龄判定 + 释放时 unlink”方案的核心优势：崩溃方不会留下需要他人接管裁决的锁状态。

### 3.2 活跃锁非阻塞与有界超时（P-2）

持锁方存活期间，独立 open 的 `LOCK_NB` 尝试返回 `EAGAIN`（errno 11；`EWOULDBLOCK` 在 Linux 为同一值，macOS 上 `flock` NB 返回 `EWOULDBLOCK`）。复刻生产形状的单调截止重试循环在 0.15 s 后抛 `TimeoutError`；超时等待全程未改写、未删除持锁方的锁文件。持锁方收到释放信号后，等待者随即获得。实现侧只需把“竞争”统一建模为 `OSError`（EAGAIN/EWOULDBLOCK）并重试到 deadline，不应把其他 `OSError` 当作竞争吞掉。

### 3.3 fork 继承与 payload 描述符风险（P-3）

`flock`（BSD flock）绑定**打开文件描述**，不是 PID：

- fork 子进程继承重复 fd，指向同一 OFD，因此共享同一把锁；在继承 fd 上 NB 尝试直接返回已持有；
- 子进程关闭其副本**不会**释放父进程的锁——父进程复测仍持锁；
- 同进程/子进程内独立 `open()` 得到不同 OFD，**不共享**锁，NB 尝试竞争失败；
- `os.open` 新建描述符默认置 `FD_CLOEXEC`（PEP 446），实测 `F_GETFD` 标志含 `FD_CLOEXEC`；exec 出的 payload 子进程扫描 `/proc/self/fd` 找不到锁路径，不会通过泄漏 fd 把锁带过 exec 保活。

残留风险（实现注意，非本红队发现的缺陷）：Linux 默认 fork 启动方式下，若持锁期间 fork 出 payload/worker 子进程，子进程会继承重复 fd 并与父进程共享锁；该副本在子进程退出或显式关闭前一直引用 OFD。因此临界段内不应 fork 长寿命 payload worker；若必须 fork，worker 应尽快关闭继承到的锁 fd。此点与 POSIX 记录锁（`fcntl` `F_SETLK`，进程作用域）语义不同，不能混用推论。

### 3.4 多进程唯一进入（P-4）

6 个进程在同一锁兄弟上竞争。在持计数与峰值文件只在持锁临界段内读写（由 flock 串行保护），队列仅承载 enter/exit/done 可观测性——跨进程队列消息不保证 FIFO 顺序，互斥结论不从消息顺序推算。实测：峰值在持数 = 1，结束后计数归零，6 个竞争者全部进入，无超时、无异常、退出码均为 0，锁兄弟保留。互斥由内核仲裁，不依赖应用层 token 或目录占位。

### 3.5 释放稳定保留，无 unlink 竞态（P-5）

20 次 acquire/release 循环后：锁兄弟未被释放路径 unlink；文件 inode 全程唯一；释放路径没有改写 owner token，持锁写入的标记字节原样留存。释放前打开描述符的等待者，在持锁方 `LOCK_UN`+`close` 后获得锁，前后 inode 相同——等待者拿到的是同一个稳定文件，而不是被 unlink 后重建的新 inode。对照方案（释放时删除锁文件）存在经典竞态：释放方 unlink 与等待方 open 交错时，等待者可能打开已替换的新目录项，或在旧 inode 上空等；保留稳定兄弟文件规避了这一类竞态。

## 4. 与生产实现的对应（只读核对）

静态锚定测试 S-1 核对了两处生产实现与本报告探针形状一致：

- `src/agilent_raw/convert.py`：`_acquire_promote_lock` 以 `O_CREAT|O_RDWR` 打开，`LOCK_EX|LOCK_NB` 重试到 `_PROMOTE_LOCK_TIMEOUT_SECONDS`；`_release_promote_lock` 执行 `LOCK_UN` + `os.close`，函数体不含 `unlink`。
- `src/agilent_raw/writers/abf.py`：`_acquire_pair_lock` / `_release_pair_lock` 同构。

本红队未改动上述文件；生产实现内部的提升复核、sidecar 回滚等编排正确性由 `tests/test_atomic_output_redteam.py` 与相邻契约回归覆盖，不在这里重复。

## 5. 平台边界（B36）

- **Linux（本环境）**：P-1 至 P-5 均为内核实测，证据见 `artifacts/verification/flock_process_redteam.json` 的 `checks[].detail`。
- **macOS/Darwin**：本环境无 macOS runner，未执行任何 Darwin 探针。报告中涉及 Darwin 的内容仅为 POSIX/`flock` 手册层面的静态推断；`tests/test_flock_process_redteam.py` 在 darwin 上以 B36 为理由 skip。Darwin 上的崩溃回收、NB 竞争 errno、fork/OFD 共享与 CLOEXEC 行为，需待可见的 hosted macOS run 上传日志与测试计数后复核（对应 `docs/BLOCKERS.md` B36，Open — platform verification boundary）。

## 6. 边界与非目标

- 未验证 NFS / 共享文件系统上的 `flock` 语义（部分网络文件系统不支持或降级为本地锁）；未覆盖权限不足、磁盘满、目标被替换为符号链接等 OS 级故障。
- 未对真实厂商二进制样本跑并发；探针只覆盖锁原语本身，不构成转换正确性（峰、RT、强度）结论。
- 未模拟恶意并发 unlinker；P-5 只验证生产采用的“保留稳定兄弟”形状，未注入目录项删除攻击。
- 未修改 `src/`、既有测试、脚本或 CI；未 commit，未推送 remote。

## 7. 复现命令

```bash
# 独立探针（写出 artifacts/verification/flock_process_redteam.json）
python3 scripts/probe_flock_crash_semantics.py

# 本红队测试套件
python3 -m pytest tests/test_flock_process_redteam.py -q
```

相邻转换契约回归（未在本红队内重复执行）：

```bash
python3 -m pytest tests/test_atomic_output_redteam.py \
  tests/test_convert_error_contract.py tests/test_isolation_regressions.py -q
```
