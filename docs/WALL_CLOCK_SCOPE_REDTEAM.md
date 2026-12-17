# 时钟边界红队报告（WALL-CLOCK SCOPE REDTEAM）

- 日期：2026-12-17（Asia/Shanghai）
- 环境：Linux x86_64，Python 3.12.11，pytest 9.2.0
- 责任分区：独立红队。只新增 `tests/test_wall_clock_scope_redteam.py` 与本报告；未修改 `src/`、
  既有归属 owner 的测试 / 文档 / 脚本 / CI；未触碰 remote，未 commit。
- 被测对象：`src/agilent_raw/` 的时钟使用边界——转换耗时计时、同目录文件锁截止、
  保留时间（RT）/ 色谱 `times` 来源、采集时间戳透传。

## 1. 结论摘要

| 边界 | 判定 | 依据 |
| --- | --- | --- |
| 转换 elapsed | 合规：仅用 `time.perf_counter()` | `convert.py:190,333`；无 `time.time` / `time.time_ns` |
| 锁截止时钟 | 合规：`time.monotonic()` 单调截止，`fcntl.flock`，无 stale 窃取 | `convert.py:98,109`；`writers/abf.py:631,642` |
| RT / `times` 来源 | 合规：全部来自采集文件记录换算，不由主机时钟合成 | 读者记录字段 → ms/min→s 换算；AST 无时钟喂入 |
| 采集时间戳 | 合规：源字符串透传，无 epoch 反解、无主机时钟读取 | `mzml.py:174-181` 纯字符串正则改写 |
| 禁止时钟 API 扫描 | 合规：AST 全树无 `time.time*` / `monotonic_ns` / `datetime.now` / `fromtimestamp` 等调用 | 见 §3.5 |

目标锁方案与代码现状一致：**`fcntl.flock` + `time.monotonic()` 截止，崩溃由内核自动释放，
不做陈旧锁窃取、不写 owner token、不读回 wall-clock 时间戳**。

## 2. 审查方法

- **AST 扫描，不是子串匹配**。既有 `tests/test_darwin_static_portability.py` 的禁止 API 检查
  按整段文本子串匹配，注释 / docstring 里出现 `time.time(` 会被误判；本套件改用 `ast` 遍历
  调用节点，注释、docstring、字符串常量中的时钟字样不计入违规，真实调用才上报。
- **扫描根限定 `src/agilent_raw/`**。`tests/`、`scripts/`、`benchmarks/` 出于夹具老化、
  锁探针、报告时间戳等目的合法读取 wall clock，不在本套件守卫范围内。
- 每个判定都配反例探针：故意写成 wall-clock 的 elapsed / RT / datetime 必须被探测器抓住
  （证明探测器非空转）；`perf_counter` / `monotonic` / `sleep` 的干净样例必须通过。

## 3. 逐项证据

### 3.1 转换 elapsed：`perf_counter`，不用 wall clock

- `convert.py:190` `started = time.perf_counter()`；`convert.py:333`
  `elapsed_seconds=time.perf_counter() - started`。
- `convert.py` / `writers/abf.py` 中不存在 `time.time()`、`time.time_ns()`、
  `time.monotonic_ns()`、`datetime.now`、`fromtimestamp` / `utcfromtimestamp` 调用。
- ABF writer 自身不计算耗时；elapsed 只在 `convert()` 编排层取一次。

### 3.2 锁截止：`monotonic` + `flock`，无 stale stealing

两套同目录锁（convert promote lock、ABF pair lock）同一契约：

- 非阻塞排他 `fcntl.flock(LOCK_EX | LOCK_NB)`；截止线
  `time.monotonic() + <timeout>`，重试间隔 `time.sleep(0.01)`。
  - `convert.py:73-74` 超时常量 `5.0 s` / 重试 `0.01 s`；`:98` 截止、`:109` 超时判定、`:114` 重试睡眠。
  - `writers/abf.py:614-615` 同量级常量；`:631` 截止、`:642` 超时判定、`:647` 重试睡眠。
- 锁 sibling 以 `O_CREAT | O_RDWR` 创建（`convert.py:100`、`abf.py:633`），**不是** `O_EXCL`；
  释放后文件保留在磁盘，release 只 `LOCK_UN` + `close(fd)`，不 unlink。
- 锁绑定打开的文件描述符；持有者崩溃内核自动释放。代码与 docstring 均明确：无陈旧文件删除、
  无 owner token、无 release/读回竞态、无阈值窃取。
- 可重试 errno 仅限 `EAGAIN` / `EACCES` / `EWOULDBLOCK`；`EBADF` / `EINVAL` 等首次调用直接上抛
  （`convert.py:99,107-108`；`abf.py:632,640`）。

### 3.3 RT / 色谱 `times`：记录派生，非时钟合成

| 读者 | RT 来源 | 换算 |
| --- | --- | --- |
| `readers/chemstation_ms.py:639,802-803` | `segment.time_ms` | `/ 1000.0` 毫秒→秒 |
| `readers/masshunter_rainbow.py:668,711` | `xlabels[scan_index]`（分钟） | `* _SECONDS_PER_MINUTE` 分钟→秒 |
| `readers/masshunter_openaraw.py:372,401,422` | 后端记录 `retention_time_sec` / `time_sec` | 直接取秒 |
| `readers/auxiliary.py:518,583,660` | `xlabels`（分钟） | `* _SECONDS_PER_MINUTE`；谱图回凑取 `spectrum.retention_time` |
| `convert.py:150-160` | `spectrum.retention_time` | 回凑 TIC，不改写数值 |

模型层 `models.py:94,109` `retention_time: float | None` 经 `_check_optional_float`；
`Chromatogram.times` 为 float64 秒。AST 检查：没有任何 `retention_time=` / `times=` 形参或
同名赋值直接取自主机时钟调用。

### 3.4 采集时间戳：字符串透传

- 读者把原生记录里的日期字段取到 `acquisition_time`，统一 `str()` 透传
  （`rainbow.py:601-605,637`；`openaraw.py:275-277,301`；`chemstation_ms.py:769`；
  `auxiliary.py:410-411,429`）。
- `writers/mzml.py:174-181` `_normalize_datetime` 只用正则把
  `YYYY-MM-DD HH:MM[:SS]` 的首空格替换为 `T`；无 `strptime`、无时区反解、不读主机时钟。

### 3.5 禁止 API AST 扫描结果

对 `src/agilent_raw/` 全树 `.py` 文件做 AST 遍历，下列调用均为 **0 命中**：

- `time.time` / `time.time_ns` / `time.monotonic_ns` / `time.gmtime` / `time.localtime` / `time.strftime`
- `datetime.now` / `datetime.utcnow` / `datetime.fromtimestamp` / `datetime.utcfromtimestamp`

## 4. 探测器反例探针（防空转）

`tests/test_wall_clock_scope_redteam.py` 内置样例片段：

| 探针 | 预期 | 结果 |
| --- | --- | --- |
| 注释 / docstring / 字符串里提及 `time.time()`、`datetime.now` | AST 不触发 | 通过 |
| elapsed 用 `time.time()` 往返 | 抓到 `time.time` 调用 | 通过（2 处上报） |
| `retention_time = time.time()` | 抓到时钟喂入 RT 字段 | 通过 |
| `datetime.datetime.now()` | 抓到 datetime wall-clock | 通过 |
| `perf_counter` / `monotonic` / `sleep` 干净样例 | 0 命中 | 通过 |

## 5. 与 `docs/DARWIN_BINARY_AUDIT.md` 的一致性核对

按任务边界，**本波次不改动该既有文档**；以下为独立核对发现的偏差，交锁 / 文档 owner 后续修订。
机制级偏差优先于行号漂移。

### 5.1 〔已核对一致〕§3.4 D4-01 锁方案与代码相符

当前文档 D4-01 段落描述的方案与代码一致：`fcntl.flock(LOCK_EX|LOCK_NB)` 非阻塞排他、
`time.monotonic()` 单调截止、明确标注「非 O_EXCL / owner-token / stale-unlink」、锁文件释放后
保留、崩溃由内核自动释放、不做陈旧阈值窃取、不读回 wall-clock 时间戳、release 只 `LOCK_UN` +
关 fd；平台口径为 POSIX Unix 原语（Linux/macOS），Windows 不在契约范围。

| 核对点 | 代码位置 | 结论 |
| --- | --- | --- |
| 打开标志 `O_CREAT \| O_RDWR`，无 `O_EXCL` | `convert.py:100`；`abf.py:633` | 一致 |
| 超时 **5.0 s** `monotonic` 截止，无 stale 窃取 | `convert.py:73,98,109`；`abf.py:614,631,642` | 一致 |
| 锁文件保留；release 不 unlink | `convert.py:120-126`；`abf.py:653-659` | 一致 |
| 可重试 errno 白名单 `EAGAIN`/`EACCES`/`EWOULDBLOCK`，其余直接上抛 | `convert.py:99,107-108`；`abf.py:632,640` | 一致 |

早期快照中曾出现的 `O_EXCL`、「30 s 陈旧锁窃取」、「finally 清理锁」等旧代表述，在当前
`DARWIN_BINARY_AUDIT.md` 中已不存在；本节留作对照基线，防止旧表述回流。

### 5.2 〔命名机制与行号过时〕§3.4 D3 暂存名仍写旧 PID 方案

- 文档引 `with_name` 与 `.{name}.{pid}.partial`；代码已改用 `tempfile.mkstemp` 同目录唯一名，
  暂存名不含 PID：`convert.py:52-70`；`abf.py:662-677`。
- 同目录放置、`os.replace` 不跨文件系统的结论仍成立；过时的只是命名机制与行号。

### 5.3 〔行号漂移〕§3.5 E2 elapsed 行号

- 文档写 `convert.py:110,212`；`perf_counter` 实际位于 `convert.py:190,333`。

### 5.4 〔清单名不符〕§5 测试清单

- 文档列 `test_casefold_does_not_fuzzy_match_unrelated_file`；实际函数名
  `test_casefold_does_not_fuzzy_match_unrelated`（`tests/test_darwin_static_portability.py:226`）。

### 5.5 〔次要行号漂移，机制结论不变〕

- mzML 可寻址探测：文档 `mzml.py:217` → 实际 `:233`。
- ChemStation mmap / 句柄：文档 `136 / 348 / 354-355 / 359-367 / 642-651` → 实际
  `136 / 354 / 360-361 / 368 / 652,656-657`。
- 读者 `detect()`：rainbow 文档 `783` → 实际 `785`；openaraw 文档 `569` → 实际 `587`。
- RT 换算引用：chemstation 文档 `633,797` → 实际 `639,802-803`；rainbow 文档 `86,626` →
  实际 `86,668/711`。
- registry 后缀小写引用 `102,105,125,144,152` → 实际 `133,162,181,189`。

### 5.6 核对一致的部分

- §1 / §6.2 套件规模「39 项」与 `test_darwin_static_portability.py` 实测 **39 passed** 一致。
- §3.3 C1「共 39 处」struct 打包格式，AST 计数与代码一致。
- RT float64 秒、无 `retention_time_ns` 字段、采集时间戳字符串透传等结论与代码一致。
- `test_darwin_static_portability.py` 未被删弱：无 `skip` / `xfail` 放宽，禁止 API 与
  字节序 / 流可寻址等断言均为普通断言。

## 6. 范围外与基线观察

- **合法 wall-clock 用途（不扫描）**：`tests/` 内锁探针用 `time.time()` 模拟 owner token /
  锁老化；`scripts/` 用 `datetime.now` 写验证报告时间戳。这些在 `src/` 守卫边界之外。
- **基线复测（本机 Linux / Python 3.12.11 / pytest 9.2.0）**：

  | 套件 | 结果 |
  | --- | --- |
  | `tests/test_wall_clock_scope_redteam.py` | **11 passed** |
  | `tests/test_darwin_static_portability.py` | **39 passed** |
  | `tests/test_atomic_output_concurrency.py` | **15 passed** |
  | `tests/test_atomic_output_redteam.py` | **43 passed** |
  | 四套件合并 | **108 passed** |

- **既有、与本边界无关的失败**：
  - 9 个 `test_gap_*` MS2 / precursor 语义缺口用例（`tests/test_ms2_precursor_contract_redteam.py`），
    属下一阶段待实现契约，按普通失败保留、未 xfail/skip，台账见 `docs/MS2_PRECURSOR_GAP.md`。
  - 路径卫生扫描 1 例：`docs/EVIDENCE_SANITIZER_ADVERSARIAL.md` 含具体主机路径（既有文档，非本次新增）。
  - 笔记本证据台账 1 例：证据 JSON 钉住的 HEAD 与当前检出不一致（并发提交推进 HEAD 后台账未刷新）。
  - 本轮复测中 auxiliary / 日志解析器 / 证据消毒测试套件本身均已通过；以上均不构成时钟或锁边界问题。
- **调度敏感观察**：会话早期 `test_atomic_output_redteam.py` 的线程互斥探针曾出现一次
  峰值并发数 >1；其后独立重跑 3 次与合并运行均通过，未能复现，未归因为 `flock` 排除失效，
  留 owner 在高负载条件下顺带复核。

## 7. 变更声明

- 新增：`tests/test_wall_clock_scope_redteam.py`、本报告 `docs/WALL_CLOCK_SCOPE_REDTEAM.md`。
- 未修改 `src/` 下任何源码；未修改 `docs/DARWIN_BINARY_AUDIT.md` 或其他既有文档；
  未读取 / 写入 remote；未执行 `commit` / `push`。
