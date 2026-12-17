# 显式 profile / centroid 通道语义独立复核（EXPLICIT PROFILE SEMANTICS REDTEAM）

> 复核对象：`<workspace-root>/uniconvert-public` 当前工作树中的 MassHunter L-1/L-2 修复（rainbow delegate 通道门控已在当前树中；复核期间未改 `src/`，未 commit、未动 remote）
> 新增用例：`tests/test_explicit_profile_semantics_redteam.py`
> 定向复测：`PYTHONPATH=src python -m pytest tests/test_explicit_profile_semantics_redteam.py -q`
> 本地结果（2026-12-17，Linux x86_64，Python 3.12.11，rainbow-api 1.10.0，python-lzf 可用）：**8 passed**
> 复核纪律：只新增红队测试与本说明文档；源码改动归属 owner，本复核不修改、不回退、不标注 `xfail`。

## 1. 范围与判定原则

本次复核围绕 MassHunter rainbow delegate 在 **显式** `centroid` 请求下的通道取舍，独立验证上一轮 `docs/LZF_CHANNEL_REDTEAM.md` 记录的两条缺口是否真正闭合，并守住既有默认策略不被误改：

- **允许**：省略 `centroid` 的默认打开，双通道时优先 centroid（`MSPeak.bin`）；默认请求下 profile 因缺 lzf 不可用时，保留不依赖 lzf 的 centroid 通道。
- **不允许（缺陷）**：显式 `centroid=False, hrms=True` 被换成 centroid 通道；后端调用仍带 `centroid=True`；显式 profile 缺扩展时静默降级为 centroid-only；盘上 `MSPeak.bin` 损坏后由 `MSProfile.bin` 顶替。
- 显式请求是否被尊重，只看调用方传入的 `centroid`，不由盘上是否存在 peak 文件反推。

OpenARaw 适配层的选项透传与默认值对齐由 `tests/test_openaraw_centroid_default.py` 与 `docs/OPENARAW_CENTROID_DEFAULT.md` 归属，本文只在边界处引用，不重复覆盖。

## 2. 被复核的修复点（只读走读）

| 编号 | 位置 | 改动语义 |
| --- | --- | --- |
| L-1 | `src/agilent_raw/readers/masshunter_rainbow.py:564-572` | `_collect_ms_files` 按 `self._centroid` 门控 centroid 文件；`centroid=False` 时只在 `hrms=True` 下选 profile 文件，后端仍报告的 centroid 类文件一律排除。 |
| L-2 | `src/agilent_raw/readers/masshunter_rainbow.py:504` | `read_centroid = self._centroid`，不再用 `self._peak_on_disk` 把已显式关闭的 centroid 读重新打开；后端每次调用都按请求带 `centroid`。 |
| 默认对齐 | `src/agilent_raw/readers/masshunter_openaraw.py:476` | 组合 reader `centroid` 默认 `False → True`，与 rainbow delegate 自身默认（`masshunter_rainbow.py:379`）及契约默认一致。 |
| 完整性护栏 | `masshunter_rainbow.py:577-582` | 盘上广告了 `MSPeak.bin` 但解码不出可用 centroid 通道时，抛 `FormatError`，不得用 profile trace 顶替；该护栏独立于被请求的视图。 |

## 3. 场景矩阵与当前判定

| # | 场景 | 请求 (`hrms, centroid`) | 盘上/后端通道 | 当前行为 | 判定 |
| --- | --- | --- | --- | --- | --- |
| 1 | 双通道，显式 profile | (`True, False`) | 后端同时返回 centroid + profile 类文件 | 只选 `MSProfile.bin`；谱图 `centroid=False` | 闭合 ✓ |
| 2 | 后端把 centroid 类文件混回 profile 请求 | (`True, False`) | 文件名与类型互相错标（centroid 类叫 profile 名，profile 类叫 peak 名） | 按 rainbow 数据文件类型分类，只选 `ProfileDataFile`；默认请求只选 `CentroidDataFile` | 闭合 ✓ |
| 3 | 显式 profile，profile 解码器缺 lzf | (`True, False`) | 后端首次 `hrms=True` 读抛 lzf `ModuleNotFoundError` | 一次调用即抛 `DependencyError`；调用记录均为 `centroid=False`；不做 `hrms=False` 的 centroid 重试 | 闭合 ✓ |
| 4 | 显式 profile，后端只回 centroid 通道 | (`True, False`) | 仅 centroid 类文件 | 抛 `FormatError`（无可用 MS 谱），不静默产出 centroid-only 流 | 闭合 ✓ |
| 5 | 双通道，默认打开 | 默认 (`True, True`) | centroid + profile | 选 `MSPeak.bin`；后端首读 `{'hrms': True, 'centroid': True}`；谱图 `centroid=True` | 默认策略不变 ✓ |
| 6 | 盘上 `MSPeak.bin` 损坏、profile 完好 | 默认 (`True, True`) | 合成盘上 bundle + stub 后端只回 profile；copper 副本截断 `MSPeak.bin` | 完整性护栏抛 `FormatError`，profile 不注册为顶替通道 | 闭合 ✓ |

## 4. 已锁定的正确行为（回归用例，8 passed）

| 用例 | 锁定的不变量 |
| --- | --- |
| `test_explicit_profile_selects_only_profile_channel` | 显式 profile 在双通道 bundle 上只选 `MSProfile.bin`，全部谱图 `centroid=False`。 |
| `test_mislabeled_centroid_file_excluded_when_profile_requested` | 通道分类以 rainbow 数据文件类型为准；错标文件名不改变选择；显式 profile 排除 centroid 类文件，默认请求排除 profile 类文件。 |
| `test_explicit_profile_missing_lzf_raises_dependency_error` | 显式 profile 缺 lzf → `DependencyError`；所有后端调用 `centroid=False`；不存在降级到 `hrms=False` 的 centroid 重试。 |
| `test_explicit_profile_not_served_centroid_only` | 后端只回 centroid 通道时，profile 请求失败 loud（`FormatError`），不静默顶替。 |
| `test_default_request_still_prefers_centroid` | 默认双通道仍选 centroid；后端首读参数 `hrms=True, centroid=True`；默认 centroid-first 策略未被 L-1/L-2 改动波及。 |
| `test_adapter_default_centroid_flag_is_true` | 组合 reader 构造签名 `centroid` 默认 `True`，与 delegate 默认对齐。 |
| `test_damaged_mspeak_not_hidden_behind_profile` | 合成盘上 bundle：广告了 `MSPeak.bin` 但后端解码不出 centroid 通道时，护栏抛 `FormatError`；`_import_rainbow` 被打桩，落盘头校验仍执行。 |
| `test_truncated_copper_mspeak_does_not_serve_profile` | 真实 copper 副本：截断 `MSPeak.bin` 后迭代抛 `FormatError`，不产出 profile 谱图。 |

## 5. 观察项（不计为本次阻断缺陷，供 owner 定夺）

1. **损坏 peak 护栏对显式 profile 调用方同样生效**。`masshunter_rainbow.py:577` 的判断不看 `self._centroid`：盘上 `MSPeak.bin` 解码不出通道时，即使调用方只要 profile，也会被拒绝、拿不到 profile trace。这是“不隐藏损坏”的严格取舍，方向正确；但语义上把“未请求通道的健康度”耦合进了“被请求通道的可用性”。若后续要允许 profile-only 调用方绕过损坏 peak，需要单独评估是否在护栏里区分请求视图——当前行为不算静默顶替，不建议在未达成共识前放宽。
2. **显式 profile 缺 lzf 的错误提示粒度偏粗**。该路径落到 `masshunter_rainbow.py:528-531` 的通用 `DependencyError`，安装提示是 `agilent-raw[masshunter]` / `rainbow-api`；而 centroid 重试路径（`:518-522`）给出的是 `rainbow-api[hrms]` 的 lzf 专项提示。显式 profile 用户从错误信息里不容易直接看出缺的是 python-lzf。仅诊断性问题，错误类型边界（`DependencyError`）正确。
3. **遗留共享网格（grid）文件绕过请求门控**。`_collect_ms_files` 末尾对无 `scan()` 的 legacy `DataFile` 去重后无条件追加，不受 `centroid` / `hrms` 门控。这是改动前就存在的 legacy 路径；显式 profile 调用方仍可能收到一个网格通道。现代 per-scan profile/centroid 路径不受影响。
4. **OpenARaw 路径不消费 `centroid` / `hrms`**。`backend='auto'` 下若 OpenARaw 成功打开，显式 profile 偏好不在该后端强制执行，谱图标记由后端 `scan_mode` 推导。该边界已在 `docs/OPENARAW_CENTROID_DEFAULT.md` 记录，本次复核确认 rainbow 兜底路径在构造期与迭代期回退都保留显式请求。
5. **CLI 只暴露 `--centroid`（置 `True`）**。profile-only 只能经 `--reader-option centroid=false` 表达；reader API 层的显式 profile 语义在命令行没有对等开关。属产品面取舍，非 reader 缺陷。
6. **注入后端的测试替身会跳过落盘校验**。`_injected=True`（传入 `backend` 或 `_datadir`）时 `_peak_on_disk` 保持 `False`，损坏 peak 护栏不触发；护栏只在真实盘上 bundle 或打桩 `_import_rainbow` 的用例里生效。新增用例第 6 条按此约束选择了打桩 `_import_rainbow` 的方式。

## 6. 复测记录

### 6.1 定向与相关 MassHunter 套件（本机逐个运行）

| 套件 | 结果 |
| --- | --- |
| `tests/test_explicit_profile_semantics_redteam.py` | **8 passed** |
| `tests/test_lzf_channel_redteam.py`（上一轮 L-1/L-2 缺口用例） | **6 passed** |
| `tests/test_masshunter_rainbow.py` | **16 passed** |
| `tests/test_masshunter_hardening.py` | **18 passed** |
| `tests/test_openaraw_centroid_default.py` | **13 passed** |
| `tests/test_registry_real_layouts.py` + `test_standalone_channels.py` + `test_integration_regressions.py` + `test_real_samples.py` + `test_redteam_binary.py` | **93 passed, 9 skipped**（跳过项为外部样本未配置） |
| `tests/test_core_api.py` + `test_convert_error_contract.py` + `test_cli.py` + `test_acceptance_evidence.py` | **101 passed** |

### 6.2 全量合并运行中的噪声归类

全量 `pytest -q`（约 10 分钟）出现 34 条失败，全部落在原子输出/文件锁、resample 管线、notebook 侧车、证据卫生套件；MassHunter 通道选择相关用例无一失败。这些套件单独运行均通过（`test_atomic_output_concurrency.py` 15 passed，`test_resample_scientific.py` 43 passed，`test_evidence_path_hygiene.py` + `test_notebook_acceptance.py` 15 passed，`test_atomic_output_redteam.py` 43 passed），判定为合并并发负载下的锁超时/临时目录状态噪声，归属未提交的原子输出工作流（`convert.py` / `writers/abf.py`），与本次 L-1/L-2 profile 语义复核无关。本复核未改 `src/`，这些失败不是本次新增测试引入。

## 7. 边界与未覆盖项

- 隔离结论基于后端 stub 与已提交的 copper/gold/amber 公开夹具（rainbow-api 1.10.0 corpus, LGPL-3.0-or-later）；未在真实缺 python-lzf 的操作系统环境验证 wheel 缺失行为，缺扩展结论由 stub 模拟。
- 未在 macOS 上观测 OpenARaw 执行；OpenARaw 路径结论来自适配器静态走读与替身用例。
- 未复核化学工作站 `.MS` legacy 网格通道的 profile/centroid 语义（见观察项 3）。
- 未修改 `src/`、owner 测试、脚本、CI 与文档清单；未执行 commit，未推送 remote。
