# F-04 lzf / 通道选择科学红队报告

> 审查对象：`<workspace-root>/uniconvert-public`
> 新增用例：`tests/test_lzf_channel_redteam.py`（未改 `src/`，未 commit、未动 remote）
> 定向复测：`PYTHONPATH=src python -m pytest tests/test_lzf_channel_redteam.py -q`
> 原始基线（2026-12-17，Python 3.12）：**4 passed, 2 failed**，缺口 L-1 / L-2 未使用 `xfail`。
> 修复后复核：`tests/test_lzf_channel_redteam.py` **6 passed**。下表与 §5 保留原始缺陷作为回归依据；当前实现按显式请求门控，并同步修正 OpenARaw delegate 的默认 centroid 语义。

## 1. 范围与判定原则

围绕 `python-lzf` 缺失时 MassHunter profile / centroid 通道的取舍，隔离模拟后端缺扩展，判定每种组合下：

- **合理 `DependencyError`**：请求的通道依赖缺失扩展，且没有可替代的合法通道；
- **允许的降级**：默认请求下 centroid 通道不依赖 lzf，profile 不可用时保留 centroid；
- **缺陷（静默降级/顶替）**：**显式**请求 profile（`centroid=False, hrms=True`）却被换成 centroid 通道，或在后端调用里重新打开 centroid 请求。

明确不作为缺陷：默认打开时 centroid 优先于 profile 的通道策略（`MSPeak.bin` 命中即选 centroid）——这是文档化的默认行为。

## 2. 隔离模拟方法

- 用脚本化 fake backend 替代 `rainbow` 模块：`read(path, hrms=..., centroid=...)` 记录调用参数，并按用例抛 `ModuleNotFoundError("No module named 'lzf'")`（命中 `_is_lzf_missing` 的 lzf 标记）或返回 fake 数据目录。
- fixture 副本用例通过 `mock.patch.object(mr, "_import_rainbow", ...)` 注入 fake，**不**通过构造参数传 backend，因此 `_injected=False`，落盘头校验仍然执行；纯合成用例直接注入 backend/datadir。
- 本地沙箱实际装有 python-lzf；本报告的缺扩展结论来自上述隔离模拟，不代表真实 runner 上 lzf  wheel 的可用性（见 CI 红队 F-04）。

## 3. 场景矩阵与当前判定

| 场景 | 请求 (`hrms, centroid`) | 盘上通道 | lzf | 当前行为 | 判定 |
| --- | --- | --- | --- | --- | --- |
| profile-only bundle（amber） | 默认 (`True, True`) | 仅 MSProfile.bin | 缺失 | `DependencyError`（profile 解码器需要 lzf） | 合理边界 ✓ |
| profile-only bundle，显式 profile | (`True, False`) | 仅 MSProfile.bin | 缺失 | `DependencyError`，未返回 reader | 合理边界 ✓ |
| 双通道，默认请求，后端可用 | (`True, True`) | MSPeak + MSProfile | 可用 | 选 `MSPeak.bin` | 默认 centroid 优先，允许 ✓ |
| 双通道，默认请求，profile 需 lzf | (`True, True`) | MSPeak + MSProfile | profile 缺失 | 二次读 `hrms=False` 保留 centroid，打开 centroid-only | 默认下降级，允许 ✓ |
| 双通道，**显式 profile**，后端可用 | (`True, False`) | MSPeak + MSProfile | 可用 | 仍选 `MSPeak.bin` | **缺陷 L-1** |
| centroid bundle（copper），**显式 profile** | (`True, False`) | MSPeak.bin | 缺失 | 两次后端读都带 `centroid=True` | **缺陷 L-2** |

## 4. 已锁定的正确行为（回归用例，4 passed）

- `test_profile_only_fixture_missing_lzf_raises_dependency_error`：profile-only bundle 缺 lzf → `DependencyError`，不返回空采集。
- `test_explicit_profile_request_missing_lzf_raises_dependency_error`：显式 profile 在 profile-only bundle 上缺 lzf → `DependencyError`。
- `test_default_opening_prefers_centroid_when_both_channels_present`：默认双通道选 centroid（锁定默认策略）。
- `test_default_retry_drops_unavailable_profile_but_keeps_centroid`：默认请求下 profile 不可用、centroid 可用，重试关闭 profile 并保留 centroid。

## 5. 原始可复现缺口（修复后已转绿）

### L-1（原始 FAILED，现 PASSED）显式 profile 请求被 centroid 通道顶替

- 用例：`test_explicit_profile_request_selects_profile_not_centroid`。
- 现象：`centroid=False, hrms=True`，后端同时提供 `MSPeak.bin` / `MSProfile.bin`，选中结果仍是 `['MSPeak.bin']`。
- 根因（只读定位，未改）：`src/agilent_raw/readers/masshunter_rainbow.py:561`，`_collect_ms_files` 中 `if centroid_files: selected.extend(centroid_files)` 不判断 `self._centroid`；centroid 文件只要存在就入选，profile 请求被覆盖。
- 期望契约：`centroid=False` 时不选 centroid 文件；双通道且只请求 profile 时选中 `MSProfile.bin`。

### L-2（原始 FAILED，现 PASSED）显式 profile 仍按盘上 peak 重新打开 centroid 读

- 用例：`test_explicit_profile_does_not_request_centroid_when_peak_on_disk`（copper 副本）。
- 现象：显式 `centroid=False`，但两次后端读记录为 `{'hrms': True, 'centroid': True}` / `{'hrms': False, 'centroid': True}`。
- 根因：`masshunter_rainbow.py:503`，`read_centroid = self._centroid or self._peak_on_disk`；只要盘上有 `MSPeak.bin`，就把已显式关闭的 centroid 请求重新打开。这还影响 lzf 重试条件 `self._hrms and read_centroid`（:509），使 profile 请求可能被带着 centroid 重试降级。
- 期望契约：`centroid=False` 时 `read_centroid=False`，后端每次调用都带 `centroid=False`；是否读 centroid 只由请求决定，不由盘上文件存在与否反推。

### 修复方向（供 owner，非本次改动）

1. `_collect_ms_files` 按 `self._centroid` 门控 centroid 文件选择；profile 文件按 `self._hrms` 门控。
2. `read_centroid` 不再用 `self._peak_on_disk` 覆盖显式 `self._centroid`；盘上存在 peak 只影响“默认未指定”时的通道广告，不反转显式请求。
3. 显式 profile 通道在 lzf 缺失时保持 `DependencyError`，不要走 centroid 重试。

## 6. 观察项（不计为失败）

- profile-only bundle 在 lzf 缺失、重试又拿不到任何通道时，当前可能落到“空采集”`FormatError` 而非 `DependencyError`；两者都不是静默接受，但错误类型边界建议后续统一为缺扩展优先报 `DependencyError`。
- reader 元数据已记录请求的 `hrms` / `centroid`（`masshunter_rainbow.py:616-617`）；降级发生时建议在元数据里显式标注“profile unavailable, served centroid”，便于 CI 与调用方识别。
- `masshunter_openaraw.py` 外层把 `centroid`/`hrms` 透传给 delegate（:544-545）；L-1/L-2 修复后需确认 openaraw 适配层沿用同一请求门控。

## 7. 复测与边界

- owner 修复后定向重跑：`PYTHONPATH=src python -m pytest tests/test_lzf_channel_redteam.py -q`，实测 **6 passed**。
- 主集成联合运行 L1/L2、MassHunter、二进制/集成、notebook acceptance 与真实输出回读共 112 项：**111 passed / 1 failed**。唯一失败是 D4 新稳定 `pair.lock` 被旧 `*.partial*` 清理断言误判，不是 L1/L2 回退；该断言需按“无 partial payload/sidecar 残留、允许已释放稳定锁文件”修订后复验。
- 本文件未修改 `src/` 或 owner 测试；两条失败用例为普通 `pytest.raises`/断言，未 `xfail`、未 `skip`（rainbow 缺失时按 `skipif` 跳过属环境守卫）。
- 未在真实缺 lzf 的操作系统环境验证 wheel 缺失行为；隔离结论基于后端 stub。
