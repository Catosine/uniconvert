# Darwin (macOS) 二进制可移植性静态审查报告

> **集成状态更新（2026-12-17）**：§3.1 的 A1 字面量路径风险已在 `80f9ded`
> 修复：reader 通过 casefold 后的确定性单匹配解析实际目录/载荷名，歧义冲突显式拒绝；
> `test_casefold_redteam.py` 13 项通过，本静态/合成审计套件扩展后 39 项通过。
> §3.4 的 D4 暂存唯一名与 D4-01 同目标提升竞态已在工作树闭合：两套同目录锁改为
> POSIX `fcntl.flock` 排他互斥（见 §3.4）。独立 D4 最终门 9 个模块 **235/235 passed**，
> `convert.py` / `writers/abf.py` 前后 sha256 一致（留存 `artifacts/verification/
> d4_final_independent_20261217.json` 与 `logs/d4_final_independent_20261217.log`）。
> 下文逐项源码行号与“风险”描述保留为修复前审查快照，不代表当前 HEAD 仍有同一未修
> 缺陷；所有结论仍不构成 macOS runner 实跑证据。

> 审查对象：`src/agilent_raw/` 拥有源码。
> 审查方式：**静态**源码/AST 检查 + 在 Linux 沙箱内运行的**合成 POSIX 原语**。
> 执行边界：本报告中的 Darwin/macOS 结论均为读码推导，**未在 macOS / Darwin 真机或
> macOS Actions runner 上执行过**；沙箱内跑通的只是与平台无关的 stdlib/NumPy 合成用例，
> 不能作为 macOS 运行证据。CI 里的 `macos-latest` 条目仅是 YAML 声明，不代表已在
> macOS 上跑过（参见 `docs/PORTABILITY_AUDIT.md`）。

## 1. 范围与不重复项

本报告聚焦五类 Darwin 相关可移植风险：

1. 文件路径大小写（APFS/HFS+ 默认不区分大小写、保留大小写；case-sensitive 卷则相反）。
2. `mmap` / 文件描述符生命周期（映射先于句柄释放、无逃逸的映射视图）。
3. `struct` 与打包 NumPy dtype 的显式字节序。
4. 不可 seekable 流（管道 / socket / 重定向 stdout）不被假定可寻址。
5. 保留时间（RT）与时钟数值语义在不同 Darwin Python 构建下的可移植性。

**有意不重复**既有套件：fixture 二进制解码、截断/坏 magic 的 `FormatError` 红队用例
（`tests/test_redteam_binary.py`、MassHunter hardening 套件）不在本报告内复述。

对应测试：`tests/test_darwin_static_portability.py`（39 项，静态/合成 + 真实临时目录
行为用例，不读真实采集数据）。

## 2. 结论摘要

| 类别 | 总体判定 | 主要依据 |
| --- | --- | --- |
| 路径大小写 | A1 已修复：MassHunter 目录/负载 bin 按 casefold 确定性单匹配，变体可读、多匹配报 `FormatError`；其余后缀/基名匹配已小写归一 | §3.1 |
| mmap / 句柄生命周期 | 无缺陷：唯一使用点关闭顺序正确，返回数组为独立拷贝 | §3.2 |
| struct / dtype 字节序 | 无缺陷：全部打包格式显式带 `<`/`>` 前缀 | §3.3 |
| 不可 seekable 流 | 写出侧已用 `seekable()` 探测并提供缓冲分支；读入侧仅接受路径（契约限制） | §3.4 |
| RT / 时钟语义 | 无缺陷：RT 为 float64 秒，计时用单调时钟，无 wall-clock / ns 时钟 API | §3.5 |

A1（路径大小写）已按最小修复落地到两个 MassHunter delegate；其余类别未发现需要改动
`src/` 的新缺陷，相关风险点为记录与待真机复核项。本波次未触碰 remote，未提交 commit。

## 3. 逐项证据

### 3.1 文件路径大小写

#### A1〔已修复〕MassHunter 目录与负载 bin 按 casefold 确定性单匹配

容器探测在 `registry.py` 中把目录条目名小写后再匹配；两个 delegate 原先随后用**字面量
混合大小写**拼 `AcqData/` 与三个 `*.bin` 路径，在大小写敏感卷上会失配。

**修复**：两个读者各自内置私有 `_casefold_unique(directory, expected, *, is_dir)`：

- 匹配键为 `name.casefold()` 与 `expected.casefold()` 的**精确相等**，不做后缀/前缀模糊
  匹配，不会认领备份件或近似名文件。
- 唯一命中：返回该子项；零命中：返回 `None`，交回调用方既有的缺失边界
  （`AcqData` 缺失 → `UnsupportedFormatError`；`MSScan.bin` 缺失 → `FormatError`；
  `MSPeak.bin`/`MSProfile.bin` 缺失 → 该通道不被标记为在盘，保持既有依赖/格式边界）。
- 同目录出现两个及以上 casefold 同名变体（如 `AcqData` 与 `acqdata`）→ 直接
  `FormatError("Ambiguous ...")`，不任意挑一个，也不掩盖损坏。

落点：

- `readers/masshunter_rainbow.py:118` — `_casefold_unique` 辅助函数。
- `readers/masshunter_rainbow.py:406` — 构造期解析 `AcqData`，存入 `self._acqdata`。
- `readers/masshunter_rainbow.py:271` — `MSScan.bin` casefold 单匹配。
- `readers/masshunter_rainbow.py:311` — 负载 bin（`MSPeak.bin` / `MSProfile.bin`）解析。
- `readers/masshunter_rainbow.py:443,446` — 通道在盘标记经 casefold 判定。
- `readers/masshunter_rainbow.py:783` — 模块级 `detect()` 探测同样按 casefold。
- `readers/masshunter_openaraw.py:54` — 同名 `_casefold_unique`；`:218` 解析 `AcqData`；
  `:569` `detect()` 一致。openaraw 的负载 bin 由后端 wheel 解析，本侧只做目录门禁。

可移植含义：

- 大小写敏感卷（Linux ext4；case-sensitive APFS/HFS+ 卷）上，`acqdata/mspeak.bin` 这类
  变体命名现在可被正确解析。
- 默认 Darwin APFS（不区分大小写、保留大小写）行为不变；仅大小写不同的重复条目在
  文件系统层本就折叠，代码侧遇到重复变体仍会报 `FormatError` 而不是静默取一。

边界保持：修复只改路径解析，未放宽二进制头/魔数/长度校验，未用 profile 顶替损坏的
centroid 通道，未把空结果当成功。

#### A2〔已覆盖〕ChemStation / 辅助通道的后缀与基名匹配均小写归一

- `readers/chemstation_ms.py:287-295` — 目录条目按 `entry.name.lower()` 建字典，
  `_MAIN_CHANNELS` 键也是小写；`entry.suffix.lower() == ".ms"`。
- `readers/auxiliary.py:218` — `self._path.suffix.lower() not in _AUX_FILE_SUFFIXES`。
- `registry.py:102,105,125,144,152` — 后缀比较一律 `.lower()`。

测试 `test_reader_literal_case_paths_are_recorded_as_risk` 把 A1 的字面量站点固化为风险
清单，并断言不存在未经小写归一的裸后缀比较。

#### A3〔备注〕Darwin 默认卷不区分大小写的折叠效应

同一包内若并存 `data.ms` 与 `DATA.MS`，在默认 Darwin 卷上无法作为两个独立条目存在；
代码按小写建字典取最后一个，属边缘场景，记录备查。

### 3.2 mmap / 文件描述符生命周期

#### B1〔无缺陷〕mmap 仅出现在 ChemStation 读者，关闭顺序正确

- `readers/chemstation_ms.py:136` — 唯一 `import mmap`。
- `readers/chemstation_ms.py:348` — `open(path, "rb")`。
- `readers/chemstation_ms.py:354-355` — `seek(0, 2)` 取尺寸后 `seek(0)`。
- `readers/chemstation_ms.py:359-367` — `ACCESS_READ` 只读映射；失败捕获
  `(ValueError, OSError)` 回退到 `self._file.read()`。
- `readers/chemstation_ms.py:642-651` — `close()` 先 `self._mmap.close()`
  （`ValueError` 守卫），再 `self._file.close()`；`_mmap` 置 `None`，可重复调用。

#### B2〔无缺陷〕返回谱图数组不逃逸映射内存

`readers/chemstation_ms.py:597-603`：`np.ndarray(count, ">H", buf, ...)` 映射视图之后，
立即 `/ _MZ_PER_DALTON` 与位运算并 `.astype(np.float64)` 拷贝，`np.argsort` 再产生独立
数组。读者关闭后，调用方拿到的是与映射无关的 float64 数组，不存在悬挂映射视图。

#### B3〔备注〕无 `__del__` / finalizer，依赖上下文管理

`base.py:41-45` 提供 `__enter__`/`__exit__` 调 `close()`；若调用方既不用上下文管理器也不
显式 `close()`，映射与句柄依赖 GC 回收。Darwin 上 `mmap` 对象由 GC 释放，行为与 Linux
一致，但建议调用约定保持「用完即 `close`」。

#### B4〔备注〕空文件先于映射被拒；长度 0 映射整文件

`chemstation_ms.py:356-357` 尺寸为 0 直接 `FormatError`，不会进入 mmap。映射长度传 `0`
表示映射整个常规文件；合成用例验证空文件映射抛 `ValueError`/`OSError`，与读者回退路径
吻合。

### 3.3 struct / 打包 dtype 显式字节序

#### C1〔无缺陷〕全部 struct 格式带显式序前缀

AST 扫描 `src/` 下所有 `struct.pack / pack_into / unpack / unpack_from / calcsize`
常量格式串，共 39 处，前缀均为 `<` 或 `>`，无裸格式、无主机原生 `@`、无 `=`：

- `readers/chemstation_ms.py`：LC 通道大端 `>I / >H / >III`；GC 计数 `<H`
  （`390,399,401,404,407,411,455,456,458,492,529`）。
- `readers/masshunter_rainbow.py:234,263`：`<H` / `<I`。
- `writers/abf.py:352-449`：ABF1 小端 `<` 系列。

#### C2〔无缺陷〕打包 NumPy 视图带显式序前缀

- `readers/chemstation_ms.py:597-598` — `np.ndarray(count, ">H", buf, ...)`。
- `writers/mzml.py:223` — `np.dtype("<f4" if ... else "<f8")`。
- `chemstation_ms.py:243` 的 `np.array(..., dtype=np.uint32)` 是内存查找表，不是落盘
  打包类型，不计入线序约束。

说明：`>H` 在小端主机（x86_64 / arm64，含两类 macOS）上由 NumPy 自动交换字节；显式
前缀正是可移植的关键。合成用例 `test_synthetic_little_endian_pack_round_trips` 验证 LE
打包/解包往返。

### 3.4 不可 seekable 流

#### D1〔无缺陷〕写出侧按 `seekable()` 探测，不假定可寻址

- `writers/mzml.py:217` — `self._seekable = bool(stream.seekable())`。
- `writers/mzml.py:335-343` — 可寻址：记录占位符偏移并就地回填计数。
- `writers/mzml.py:345-372` — 不可寻址：`_header_text` 与 `_chunks` 缓冲到 `close()`
  一次性输出整份文档。
- 全源码无 `isatty()` 作为可寻址判断；`fileno()` 仅在 `chemstation_ms.py:362` 用于对
  已打开的常规文件做 mmap。

#### D2〔契约限制，非缺陷〕读入侧只接受文件路径

读者对自己 `open(path, "rb")` 的常规文件做 `seek()`/`mmap()`，不接受管道或内存流作为
输入。二进制索引解码需要可寻址常规文件；流式/管道输入不在当前契约内。测试
`test_readers_are_path_based_not_stream_input` 仅扫描 `readers/`，确认构造函数不接受
`stream/fh/handle` 形参；写出侧 mzML 允许流接收方，不在此约束内。

#### D3〔无缺陷〕原子落盘使用同目录临时兄弟 + `os.replace`

- `writers/abf.py::_staged_sibling` — 主文件与 sidecar 均由 `tempfile.mkstemp` 置于目标同目录。
- `writers/abf.py::_atomic_write_pair` — `os.replace` 先 sidecar 后主文件，失败回滚。
- `convert.py::_staged_sibling` — 同目录唯一暂存；提升阶段使用 `os.replace`。

临时兄弟与目标同目录，避免跨文件系统 `rename`；`os.replace` 在 Darwin/Linux 均为 POSIX
原子替换。

#### D4〔已修复〕临时名改用 `tempfile` 同目录唯一名

**原缺陷**：`writers/abf.py` 主文件/sidecar 暂存与 `convert.py` 的 `.partial` 暂存名仅以
`os.getpid()` 区分。同一进程内两个线程并发写同一目标目录会选中同名临时文件；跨进程 PID
复用也存在碰撞可能。非 Darwin 专属问题。

**修复**：三处暂存均经 `tempfile.mkstemp(dir=<目标同目录>, prefix=<隐藏兄弟名>, …)`
生成目录内唯一名，描述符立即关闭后交写出方打开：

- `writers/abf.py` — `_staged_sibling()`：主 ABF 与 sidecar 各取一个唯一兄弟；保留
  sidecar 先于主文件 `os.replace`、主文件提交失败回滚 sidecar、异常清理全部暂存文件的
  成对事务语义。
- `convert.py` — `_staged_sibling()`：占位空文件在返回前删除，暂存路径在 writer 真正
  产出前不存在，因此「writer 未落地暂存文件」的 `FormatError` 检测不受影响；提升仍走
  `os.replace`，异常路径删除暂存并回滚已提交 sidecar。

同目录放置保证 `os.replace` 不跨文件系统；随机后缀使同进程线程与跨进程并发都不碰撞。

**回归测试**：`tests/test_atomic_output_concurrency.py` — 同 PID 重复取暂存名断言唯一且
不含 PID；并发写同一目标后无 `.tmp.`/`.partial` 暂存残留，已打开的 reader 均关闭。
已释放的 `.lock` sibling 为有意保留的稳定锁文件，不计残留（见 D4-01）。

#### D4-01〔已修复〕overwrite=False 并发新建者 check-then-act 竞态

**缺陷**（独立红队确认，D4-01）：入口 `destination.exists()` 检查之后是无条件
`os.replace`。线程或进程并发新建同一目标时，多个调用者都能通过入口 gate，后到者覆盖
先到者的 payload（last-writer-wins），违背 overwrite=False 契约；ABF sidecar 在 writer
内同样无条件 replace。

**修复**（POSIX `fcntl.flock` 方案，非 O_EXCL / owner-token / stale-unlink）：

- `convert.py` — 目标同目录隐藏提升锁 `.{name}.promote.lock`：`O_CREAT` 打开后取
  `LOCK_EX | LOCK_NB` 非阻塞排他锁，竞争重试至 `time.monotonic()` 单调时钟截止；
  重试仅限 `EAGAIN`/`EACCES`/`EWOULDBLOCK`，`EBADF`/`EINVAL` 等非白名单 errno 直接
  上抛。mzml/text 暂存保持并行，锁只包裹存在性复核与提升；ABF 的 sidecar 在 writer
  内提交，因此锁跨 writer 持有。锁内原子复核主文件与 sidecar，已存在且未授权覆盖时抛
  `FileExistsError`。
- `writers/abf.py` — 成对锁 `.{name}.pair.lock`，同一 flock 契约，串行化 sidecar 与
  主文件两次 `os.replace`；`write_abf` 新增 `overwrite` 形参，锁内复核主文件/sidecar
  存在性；流输出旁路对显式 sidecar 同口径复核。pair 锁锚定最终目标（convert 把最终
  destination 作为 `lock_target` 下行），避免随暂存随机名留下每次运行一个的锁兄弟。
- 锁生命周期：稳定锁文件释放后**保留在磁盘**；持有者崩溃由内核自动释放 flock，因此
  不做陈旧阈值窃取、不写 owner token、不读回 wall-clock 时间戳、不在 acquire/release
  路径 unlink 锁文件。release 只做 `LOCK_UN` + 关闭 fd。
- 平台口径：`fcntl.flock` 是 POSIX Unix 原语，目标平台 Linux/macOS；Windows 不在
  契约范围，未在共享文件系统或跨主机上验证 flock/`os.replace` 语义。

**provenance 闭合**（同波次，`writers/abf.py`）：strict 与 resample 两路 `channels[]`
投影 `detector`/`signal`/`wavelength`/`wavelengths`/`native_file`/`method`/`source`/
`channel_label`；`native_metadata` 递归投影 JSON 安全子集，不可序列化叶子按路径记入
`dropped_metadata_keys`；NaN/Inf 等非有限 float、numpy 标量/数组叶子同样按丢弃清单
处理，sidecar 以 `allow_nan=False` strict JSON 往返。

**验收计数**（当前静止树，独立 D4 最终门，命令与日志留存）：

- 最终门 9 模块 **235 collected / 235 passed / 0 failed / 0 skipped**：atomic redteam
  43、atomic concurrency 15、provenance redteam 12、provenance adversarial 29、
  Darwin 静态守卫 39、convert 错误契约 16、notebook 验收 9、abf writer 29、resample
  scientific 43；`convert.py`/`abf.py` 运行前后 sha256 一致。
- 证据：`artifacts/verification/d4_final_independent_20261217.json`、
  `logs/d4_final_independent_20261217.log`、`docs/D4_FINAL_INDEPENDENT.md`。
- **历史探索数据（不作当前 HEAD 验收依据）**：早期 16 进程 × 30 轮 = 480 次提交/尝试
  的 /tmp 探针计数（0 错配、30 次唯一提升等）未留存可复跑命令与日志，仅作修复前窗口
  观察记录；并发正确性以上述最终门模块与并发回归用例为准。

### 3.5 保留时间 / 时钟数值语义

#### E1〔无缺陷〕RT 模型为 float64 秒，无 ns 整数字段

- `models.py:94,109` — `retention_time: float | None`，经 `_check_optional_float`。
- `readers/chemstation_ms.py:633,797` — 毫秒整数 `/ 1000.0` 转秒。
- `readers/masshunter_rainbow.py:86,626` — 分钟 `* _SECONDS_PER_MINUTE`（60.0）转秒。
- 全源码无 `retention_time_ns` 字段，无纳秒整数缩放。

#### E2〔无缺陷〕计时用单调时钟，无 wall-clock / ns 时钟 API

- `convert.py:190,333` — `time.perf_counter()` 计耗时。
- 静态扫描禁止 `time.time(`、`time.time_ns(`、`time.monotonic_ns(`、`datetime.now`、
  `fromtimestamp`、`utcfromtimestamp`；源码中均未出现。

#### E3〔无缺陷〕采集时间戳仅作字符串透传，不做 locale 相关解析

- `readers/masshunter_openaraw.py:249-251` — `start_timestamp` 取 `str()` 透传。
- `writers/mzml.py:158-165` — `_normalize_datetime` 用正则匹配
  `YYYY-MM-DD HH:MM[:SS]` 并把首空格替换为 `T`，纯字符串改写，不依赖本地时区或
  `strptime`。

#### E4〔备注〕float64 秒的精度边界

RT 以 float64 秒保存；长保留时间（~1000 s）下 ulp 约 1e-13 s，亚毫秒信息可保留，代码
也不声称纳秒级分辨率。若未来某个后端返回纳秒整数 RT，换算到秒时必须保持 float64，避免
整数截断。文本写出固定 `{:.6f}` 秒（`writers/text.py:109`）。

## 4. 待真机 / CI 复核项（本次未执行）

1. **macOS runner 未观测到执行**：`macos-latest` 仅为 CI YAML 声明；上述结论在 Darwin
   上的实际行为需在 macOS 环境复跑。
2. **原生后端 wheel 覆盖**：openaraw 提供 abi3 x86_64/arm64 wheel；rainbow-api 1.10.0
   仅发布 macOS arm64 wheel，Intel macOS 需回落 sdist 本地编译（已在
   `docs/PORTABILITY_AUDIT.md` 记录）。
3. **case-sensitive APFS 卷**：A1 的 casefold 单匹配已在 Linux 大小写敏感文件系统上用
   临时目录行为用例覆盖；在显式建为大小写敏感的 macOS 卷上的实际表现仍待真机复跑。
4. **并发临时文件碰撞 / 提升竞态**：D4 唯一名与 D4-01 同目录提升互斥均已修复，线程与
   多进程回归覆盖（见 §3.4 D4、D4-01）；锁为 POSIX `fcntl.flock` Unix 原语，Linux/
   macOS 目标平台，Windows 不在契约范围；共享文件系统与跨主机 flock 语义仍待真机复核。

## 5. 测试清单

`tests/test_darwin_static_portability.py`（39 项）：

- 路径：`test_registry_detection_normalises_entry_case`、
  `test_reader_literal_case_paths_are_recorded_as_risk`、
  `test_synthetic_path_lowercase_normalisation`。
- 路径 casefold 行为（真实临时目录，大小写敏感 FS 复现）：
  `test_casefold_dir_variant_resolves`、`test_casefold_dir_missing_returns_none`、
  `test_casefold_dir_ambiguous_raises`、`test_casefold_bin_variant_resolves`、
  `test_casefold_bin_ambiguous_raises`、
  `test_casefold_does_not_fuzzy_match_unrelated`、
  `test_rainbow_gate_accepts_lowercase_acqdata`、
  `test_readers_reject_missing_acqdata`、`test_readers_reject_ambiguous_acqdata`。
- mmap 生命周期：`test_only_one_reader_module_imports_mmap`、
  `test_mmap_closed_before_underlying_handle`、
  `test_decoded_spectra_do_not_escape_mmap_backed_views`、
  `test_synthetic_mmap_readonly_lifecycle`、
  `test_synthetic_mmap_on_empty_file_is_rejected`。
- 字节序：`test_all_struct_formats_pin_explicit_endianness`、
  `test_packed_numpy_views_carry_explicit_byte_order`、
  `test_synthetic_little_endian_pack_round_trips`。
- 不可寻址流：`test_writer_probes_stream_seekability`、
  `test_nonseekable_sink_is_buffered_until_close`、
  `test_readers_are_path_based_not_stream_input`、
  `test_synthetic_seekable_probe_semantics`。
- 时间语义：`test_no_wall_clock_or_nanosecond_clock_api_in_source`、
  `test_elapsed_timing_uses_monotonic_perf_counter`、
  `test_retention_time_units_are_seconds_with_float64`、
  `test_synthetic_rt_unit_round_trip`。
- 文档边界：`test_audit_doc_records_static_only_boundary`。

## 6. 本次变更声明

- 新增：`tests/test_darwin_static_portability.py`、本报告 `docs/DARWIN_BINARY_AUDIT.md`。
- 未修改 `src/` 下任何源码；新缺陷仅记录，未在本波次修复。
- 未读取或写入 remote；未执行 `commit` / `push`。

### 6.1 D4 后续变更（2026-12-17）

- 修复 D4：`src/agilent_raw/convert.py`、`src/agilent_raw/writers/abf.py` 的暂存名改用
  `tempfile.mkstemp` 同目录唯一名；新增 `tests/test_atomic_output_concurrency.py`。
- 修复 D4-01：两套同目录锁（promote / pair）改为 `fcntl.flock` 非阻塞排他 + monotonic
  截止，锁内原子复核主文件/sidecar，overwrite=False 并发新建仅唯一赢家成功，其余
  `FileExistsError`；锁文件稳定保留，崩溃由内核释放，无 token/stale-unlink/wall-clock
  算龄；重试 errno 白名单 EAGAIN/EACCES/EWOULDBLOCK，其余直接上抛。
- 闭合 provenance：sidecar `channels[]` 投影白名单字段，`native_metadata` 安全投影或
  dropped 清单，非有限数（NaN/Inf）不泄漏；strict/resample 两路 parity。
- 验收：独立 D4 最终门 9 模块 **235/235 passed**（明细见
  `artifacts/verification/d4_final_independent_20261217.json`），`convert.py`/`abf.py`
  前后 sha256 一致。早期 480 次 / 16×30 轮 /tmp 探针计数为历史探索，未留存日志，不作
  HEAD 验收依据。
- 其余 `src/` 源码未在本波次改动；未读取或写入 remote，未执行 `commit` / `push`。

### 6.2 A1 后续变更（2026-12-17）

- 修复 A1：`src/agilent_raw/readers/masshunter_rainbow.py`、
  `src/agilent_raw/readers/masshunter_openaraw.py` 内 `AcqData` 与三个负载 bin 路径改为
  casefold 确定性单匹配；多匹配报 `FormatError`，缺失保持既有依赖/格式边界，不做模糊
  匹配。
- 扩展 `tests/test_darwin_static_portability.py`：新增 19 项真实临时目录行为用例
  （变体解析、缺失、目录/bin 歧义、近似名不匹配、读者门禁接受/拒绝）。
- 定向回归：`test_darwin_static_portability.py` 当前静止树复测 **39 passed**（命令：
  `python3 -m pytest tests/test_darwin_static_portability.py -q`）。早先叠加 MassHunter /
  redteam binary / registry / platform / linux 兼容套件合计 **177 passed** 的聚合数未
  留存可复跑命令与日志，记为历史探索快照，不作当前 HEAD 验收依据；真实 fixtures 计数
  （copper 4 scans、gold 3 scans、amber 500 scans，amber RT 2.452 s）属当时快照。
- 其余 `src/` 源码未在本波次改动；未读取或写入 remote，未执行 `commit` / `push`。
