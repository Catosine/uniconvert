# OpenARaw 2.0.0 兼容性核查：stride / LZF 失败证据与最小复现路线

> 结论先行：在本地公开夹具上，OpenARaw 2.0.0 对 6 个 MassHunter/ChemStation 夹具报 **记录 stride 无法判定**，对 1 个 profile 夹具报 **LZF 无效回退引用**；这些是后端真实解码失败，已按 `fails` 记录，**不得改成 skip**。失败可归到上游两类已知逻辑：`msscan.rs` 的候选 stride 表 `[284, 220, 216, 196, 186]` 除不尽当前负载，以及 `msprofile.rs` 仅认 run-length 标记 `00 ff 02 90`、其余一律按 LZF 解码。LZF 一类与上游未关闭 issue #57 同类；stride 一类在上游 issue 中暂无直接对应。配套结构化证据：`artifacts/verification/openaraw_compatibility.json`。

核查时间：2026-12-17 20:36 (+08:00)；仓库 `uniconvert-public`（origin `https://github.com/Catosine/uniconvert.git`）。

## 1. 核查范围与边界

- 对象：Apache-2.0 的 OpenARaw Rust wheel（`openaraw` 2.0.0）适配器 `src/agilent_raw/readers/masshunter_openaraw.py`。**未安装任何厂商 Agilent DLL/SDK**；上游依据为公开 PyPI wheel/sdist、公开源码与 issue 页面。
- 本地环境：Python 3.12.11，openaraw 2.0.0 可导入；本地 wheel 为 Linux x86_64 abi3。**macOS 上的 openaraw 执行未观测到**，PyPI 的 macOS wheel 标签只是元数据，不构成 macOS 执行证据（B36 仍开放，见 `docs/MACOS_EXECUTION.md`）。
- 适配器 API 面与 2.0.0 导出一致：`RawReader` 方法 `scan_count / read_spectrum / run_info / device_info / read_chromatograms` 均存在，未发现 API 漂移。
- 未新增变体 reader 测试；复用既有 redteam 强制后端守卫。未改 `src/`、remote 与历史，未 commit。

## 2. 上游版本与覆盖范围

- PyPI：`openaraw 2.0.0`，发布于 2026-11-27，`Requires-Python >=3.10`。
- 发布产物：macOS x86_64（10.12）、macOS arm64（11.0）、Linux x86_64/aarch64、win_amd64 wheel 与 sdist；当前 PyPI 最新版即 2.0.0。
- 上游 README 自述测试语料：G6410A QQQ、G6530/G6540/G6550 Q-TOF；**未覆盖**离子迁移（6560）、GC-MS ChemStation `.D`（`DATA.MS`）以及未见过的 6545/6546/6470/6495 型号。338 个语料上传中 6 个无法打开。

## 3. 本地失败证据（按类别）

### 3.1 stride 判定失败（`Cannot determine record stride for payload len N`）

上游 `crates/openaraw/src/raw/msscan.rs:105-150` 的规则：

1. MSScan.bin 偏移 `0x58`(88) 的小端 u32 为全局头长度；`payload_len = 文件大小 - 头长度`。
2. 候选 stride 仅 `[284, 220, 216, 196, 186]`；必须整除 `payload_len`，并通过 ScanID 探针（下一 scan_id > 首个、且 < 首个 +100000，记录偏移 20 的 ms_level 为 1 或 2）。
3. 无候选通过即报 stride 无法判定。

下表负载长度已按上述公式本地只读核算；均不能被任一候选 stride 整除：

| 样本 | 家族 | MSScan 大小 | 头长度 | payload_len | 可整除的候选 stride |
| --- | --- | ---: | ---: | ---: | --- |
| `yellow.D` | ChemStation GC-MS Scan+SIM | 481504 | 160 | 481344 | 无 |
| `amber.D` | MassHunter profile HRMS | 96228 | 228 | 96000 | 无 |
| `cyan.D` | MassHunter profile 切片 | 804 | 228 | 576 | 无 |
| `silver.D` | MassHunter ICP-MS 8900 | 253304 | 208 | 253096 | 无 |
| `copper.D` | MassHunter centroid | 1252 | 228 | 1024 | 无 |
| `gold.D` | MassHunter centroid | 996 | 228 | 768 | 无 |

补充：`magenta.D` 的 MSScan payload 660 可被 220 整除，因此它能越过 stride 判定，失败发生在后续 profile 解码（见 3.2）。

### 3.2 profile 编码误判 → LZF 回退引用失败

上游 `msprofile.rs:33,51-60`：`ProfileEncoding::detect` 仅当块字节 `[16..20]` 等于 `RUN_LENGTH_MARKER = 00 ff 02 90` 且轴头 `x0 > 0` 时判为 RunLength，**其余一律按 Lzf**。LZF 解码器（`lzf.rs:46,65`）回退引用越界时报 `LZF: invalid back reference`。

- `magenta.D`：首个 profile 块 `x0=35920.0`、`dx=0.5`，标记字节 `80 f2 01 90`（非 `00 ff 02 90`），被归入 LZF 后报 `scanId=195402: profile block: parse error: LZF: invalid back reference`。
- 上游 issue **#57（open）**：G6530C / MassHunter 10.1 的 run-length 块使用标记 `00 5f 02 90`（第二字节 `0x5f` 而非 `0xff`），同样使 detect 落入 LZF 并在每个扫描上报 `LZF: invalid back reference`；根因定位在 `msprofile.rs` 的 `ProfileEncoding::detect` / `decode_run_length`。这是与 magenta 同类的失败，只是变体标记字节不同。

### 3.3 格式范围外与缺文件（非 stride/LZF 解码缺陷）

- **无 AcqData 目录**（`unsupported_format`）：`orange.D`、`green.D`、`brown.D`、`pink.D`、`red.D`。OpenARaw 只面向现代 MassHunter `AcqData` 布局；ChemStation legacy `.ms` 与 UV/DAD 通道不在其格式范围，与上游自述覆盖范围一致。
- **缺负载文件 I/O 错误**：`bronze.D` 目录仅有 `DAD1.cd/.cg/.sd/.sp`，无 MSScan.bin / MS 负载，后端报 I/O 缺文件。

### 3.4 暂无直接上游 issue 的情形

- 小切片/裁剪包 MSScan 负载除不尽任何候选 stride（amber、cyan、copper、gold、yellow、silver）；
- Agilent 8900 ICP-MS 布局（silver）；
- bronze 这类 DAD-only 部分包。

## 4. 上游 issue 对照

| # | 状态 | 标题 | 与本核查的关系 |
| --- | --- | --- | --- |
| [#57](https://github.com/Sigilweaver/OpenARaw/issues/57) | open | Run-length 块标记 `00 5f 02 90` 而非 `00 ff 02 90` | magenta 同类：标记不匹配 → 误判 LZF → 无效回退引用 |
| [#19](https://github.com/Sigilweaver/OpenARaw/issues/19) | open | stride=284 偏移 36/44 的 TIC/强度字段未解析 | MSScan 记录布局字段缺口，不是本次 stride 判定失败本身 |
| [#21](https://github.com/Sigilweaver/OpenARaw/issues/21) | open | 不支持离子迁移 / CCS（6560 IM-QTOF） | 仪器族覆盖缺口，背景参考 |
| [#55](https://github.com/Sigilweaver/OpenARaw/issues/55) | open | 空谱图 base peak 报 0.0 而非 None | 元数据语义缺口，非解码失败 |
| #25 | closed | 用 Devices.xml 推导分析器类型，替代 stride 启发式 | stride 相关假设的背景 |
| #34 | closed | Q-TOF 校准与 profile 解码 | 既往 profile 修复；2.0.0 仍缺本记录的变体 |
| #52 | closed | 采用 openmassspec-core 4（openaraw 2.0.0） | 本次审计对应的发布线 |

## 5. 最小复现（只读 + 强制后端抛错，不装厂商 DLL）

1. **固定夹具字节**：经 `scripts/fetch_rainbow_fixtures.py` 的 SHA-256 清单校验后再复现，记录包目录与文件清单。
2. **stride 类**：读 MSScan.bin 大小、偏移 88 的头长度，算 `payload_len`；对 `[284, 220, 216, 196, 186]` 逐一试整除；读首个 u32 ScanID。记录非整除结果与 openaraw 抛出的原始错误信息（逐字）。
3. **profile/LZF 类**：转储首个 MSProfile.bin 块 0..19 字节；0..15 小端 f64 读 `x0/dx`，16..19 读标记；与 `00 ff 02 90` 及 #57 的 `00 5f 02 90` 比对。记录 scanId 与 `profile block: parse error: LZF: invalid back reference`。
4. **强制后端**：`agilent_raw.open_raw(path, backend="openaraw")` 必须抛错；`backend="auto"` 仅在 openaraw 尚未产出谱图时回退 rainbow，已产出谱图后失败不得重启回退（避免扫描重复）。
5. **计数归属**：rainbow 回退解码的扫描数对照清单参考值；openaraw 失败不得记为 openaraw 通过。

复用的既有守卫（不新增变体测试）：

- `tests/test_redteam_binary.py::test_forced_openaraw_rejects_unsupported_stride_fixtures`
- `tests/test_redteam_binary.py::test_forced_openaraw_does_not_silently_fallback`
- `tests/test_redteam_binary.py::test_real_copper_auto_path_falls_back_to_rainbow_backend`
- `tests/test_redteam_binary.py::test_both_backends_failing_raises_aggregated_error`

## 6. 可验证的兼容性路线

**阶段 0 — 保持现状**

- 清单中 openaraw 条目保持 `fails` / `unsupported_format` 与原始 detail；不得改为 skip。
- 保留 auto 回退与强制后端抛错契约；常规 CI 不装后端 extra，缺依赖走 `DependencyError`/缺席跳过守卫（`tests/test_platform_static.py` 已钉住该边界）。

**阶段 1 — 补复现证据（不写新变体 reader 测试）**

- 按第 5 节把头部算术与标记字节补进证据文件，逐包记录。
- magenta 仅向上游 #57 附最小头部字节（`x0`、`dx`、16..19 标记）；数据权属未决前不分发整个夹具（见 `docs/FIXTURE_DATA_RIGHTS.md`）。
- stride 类准备仅含头部的算术复现（payload_len、头长度、候选 stride、首/次 ScanID、ms_level），说明候选 stride 在哪一步（整除或探针）失败。

**阶段 2 — 对齐上游**

- 跟踪 #57 的 run-length 标记泛化，以及 `msscan.rs` 是否扩充 stride 表或改进 stride 推断。
- 上游发新版后，提升 `masshunter` extra 的 openaraw 钉版，对同一批固定夹具重跑强制后端用例。
- 上游语料外的仪器族（8900 ICP-MS、GC-MS ChemStation、DAD-only 包）在上游支持前只记为覆盖缺口。

**判定 openaraw 兼容一个夹具前必须同时满足**

1. 真实 openaraw wheel 在该 runner 上解出该包（不允许注入 fake 后端）；
2. 扫描数、RT 范围、峰数组与清单中钉住的 rainbow 参考逐点对上；
3. `backend="openaraw"` 强制用例对该包不再抛错，清单条目才可由 `fails` 改为 `parsed`；
4. macOS 上的 openaraw 执行必须在 macOS runner 上真实观测到，才能宣称 macOS 兼容——PyPI wheel 标签不算执行证据。

## 7. 边界与未决项

- 本核查未安装厂商 DLL/SDK；仅使用 Apache-2.0 openaraw wheel 与公开上游源码/issue。
- 未把失败改成跳过，未新增重复变体 reader 测试；本地 Linux 证据不外推到 macOS。
- 上游 sdist 只读核查了 `msscan.rs`、`msprofile.rs`、`lzf.rs`、`reader.rs`；未构建 Rust 工程。
- 未改动 `src/`、remote 与提交历史，未执行 commit。
