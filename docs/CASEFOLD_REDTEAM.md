# A1 Casefold 路径红队报告（MassHunter AcqData / MSPeak.bin）

> 审查对象：`<workspace-root>/uniconvert-public`
> 新增用例：`tests/test_casefold_redteam.py`（只读审查，未改 `src/`，未 commit、未动 remote）
> 定向复测命令：`PYTHONPATH=src python -m pytest tests/test_casefold_redteam.py -q`
> 本地结果（2026-12-17，Python 3.12）：**13 passed**。C-1 已由 owner 落盘后复跑通过；初轮为 11 passed / 2 failed，失败用例未使用 `xfail`。

## 1. 目标与契约

针对 Agilent MassHunter `AcqData/` 容器及其载荷（`MSScan.bin` / `MSPeak.bin` / `MSProfile.bin`）在大小写不敏感卷（默认 APFS/HFS+）与大小写敏感卷（ext4、区分大小写的 APFS）之间的路径歧义，锁定以下契约：

1. **仅大小写变体可解析**：目录 `acqdata` / `ACQDATA`、载荷 `MSPeak.BIN` 等大小写变体必须被正确识别为同一目标，不靠前缀/后缀模糊匹配。
2. **多重 casefold 冲突 → `FormatError`**：两个 casefold 相等的条目（`AcqData`+`acqdata`、`data.ms`+`DATA.MS`、`MSPeak.bin`+`mspeak.bin`）必须报歧义错误，不得静默保留文件系统后遍历到的那一个。
3. **缺失/损坏不静默 fallback**：缺 `MSScan.bin`、载荷坏 magic / 过短截断，必须在落盘校验阶段抛 `FormatError`；auto 后端不得把损坏的 centroid 通道换成 profile 轨迹，也不得返回空采集。

## 2. 用例清单与当前状态

| # | 用例 | 层级 | 契约 | 当前结果 |
| --- | --- | --- | --- | --- |
| 1 | `test_registry_lowercase_acqdata_routes_to_masshunter` | registry 检测 | 小写 `acqdata/` 识别为 MassHunter | passed |
| 2 | `test_registry_uppercase_acqdata_routes_to_masshunter` | registry 检测 | 大写 `ACQDATA/` 识别为 MassHunter | passed |
| 3 | `test_registry_mixed_case_payload_name_is_recognized` | registry 检测 | 混合大小写 `MSPeak.BIN` 计入 MS 载荷标记 | passed |
| 4 | `test_registry_ambiguous_acqdata_casefold_raises_format_error` | registry 检测 | `AcqData`+`acqdata` 冲突 → `FormatError` | passed（C-1 闭合） |
| 5 | `test_registry_ambiguous_legacy_ms_casefold_raises_format_error` | registry 检测 | `data.ms`+`DATA.MS` 冲突 → `FormatError` | passed（C-1 闭合） |
| 6 | `test_registry_ms_backup_suffix_is_not_matched` | registry 检测 | `data.ms.bak` 等形似后缀不路由 ChemStation | passed |
| 7 | `test_reader_ambiguous_payload_casefold_raises_format_error` | rainbow reader | `MSPeak.bin`+`mspeak.bin` → `FormatError: Ambiguous` | passed |
| 8 | `test_reader_missing_msscan_under_lowercase_dir_raises_format_error` | rainbow reader | 小写目录下缺扫描索引 → `FormatError: Missing MSScan.bin` | passed |
| 9 | `test_reader_corrupt_peak_magic_mixed_case_raises_format_error` | rainbow reader | 混合大小写 `mspeak.bin` 坏 magic → `FormatError: Bad MSPeak.bin magic` | passed |
| 10 | `test_reader_truncated_payload_raises_before_backend_parse` | rainbow reader | 载荷短于最小头 → `FormatError: truncated` | passed |
| 11 | `test_outer_auto_ambiguous_payload_surfaces_error_without_reader` | auto 外层 | 歧义 bundle 在 auto 下抛 `AgilentRawError`，不返回可读 reader | passed |
| 12 | `test_outer_auto_missing_scan_surfaces_error_not_empty_acquisition` | auto 外层 | 缺索引抛错，不返回空采集 | passed |
| 13 | `test_forced_rainbow_corrupt_peak_does_not_switch_to_profile` | rainbow reader | 损坏 centroid 不得由 profile 轨迹顶替 | passed |

用例 7–13 在未安装 rainbow-api 时按 `skipif` 跳过；用例 1–6 不依赖可选后端。

## 3. 缺口与闭合记录

### C-1（已闭合）registry 检测层把 casefold 冲突静默折叠

- 初轮现象：用例 4、5 `DID NOT RAISE FormatError`；`detect_reader` 照常返回 `masshunter_openaraw` / `chemstation_ms`。
- 初轮根因（只读定位）：`registry.py` 用 `{entry.name.lower(): entry ...}` 构条目字典，casefold 相等条目后写覆盖先写，无唯一性检查；reader 层 `_casefold_unique` 已有歧义报错，但检测层未套用。
- 落盘修复：owner 在 `registry.py` 新增 `_index_casefold_unique`，按 `casefold()` 分组，组内多于一条即抛 `FormatError: Ambiguous ... case-variant entries`，并在 `detect_reader` 中替代原 lower() 字典。
- 复跑结果：用例 4、5 通过，模块 **13 passed**。
- 遗留观察：`readers/chemstation_ms.py` 顶层 `.ms` 通道仍有按 `name.lower()` 聚合的读取路径；路由入口已由 registry 歧义守卫拦截，该 reader 内部聚合是否也要补唯一性检查，建议后续单独核对。

### 已闭合/无需处理的观察项

- reader 层载荷歧义（用例 7）、缺索引（8）、坏 magic（9）、截断（10）、auto 不静默顶替（11–13）当前实现均已拒绝，行为与契约一致。
- `_casefold_unique` 只做精确 casefold 相等，不对后缀/备份名做模糊匹配（用例 6）。

## 4. 与既有套件的边界

- `tests/test_darwin_static_portability.py` 已覆盖 `_casefold_unique` helper 级别的目录/载荷变体解析、缺失返回 `None`、helper 级歧义报错；本文件不再重复 helper 单测，重点放在 **registry 检测层**与 **reader/auto 外层契约**。
- `tests/test_redteam_binary.py` 已用真实 fixture 副本覆盖坏 magic、截断、缺索引的黑盒拒绝；本文件用合成 bundle 覆盖大小写变体与歧义路径，不依赖 `tests/fixtures` 是否在位。
- 本文件未修改任何 `src/` 或 owner 测试；初轮失败用例保持普通 `pytest.raises`，未标 `xfail`、未 `skip`。

## 5. 复测与后续

- C-1 落盘后定向复跑：`PYTHONPATH=src python -m pytest tests/test_casefold_redteam.py -q` → **13 passed**。
- 若后续改动检测层错误类型/消息，同步更新用例的 `match=` 口径；错误应仍属 `AgilentRawError` 家族。
- 未验证项：大小写敏感/不敏感双卷的真实文件系统行为（本沙箱为单一 Linux ext4 视图）；双卷遮蔽语义需在对应卷上补测。
