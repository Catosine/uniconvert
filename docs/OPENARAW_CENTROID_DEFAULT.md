# OpenARaw 适配器 `centroid` 默认值 False→True 兼容性核查

> 结论先行：组合 reader `MassHunterReader`（`src/agilent_raw/readers/masshunter_openaraw.py`）的 `centroid` 参数默认值由 `False` 改为 `True`，与 rainbow 回退 delegate 自身的默认值对齐：调用方省略 `centroid` 时，rainbow 兜底通道优先取 centroid（`MSPeak.bin`）。该选项**只作用于 rainbow delegate**；OpenARaw 后端不消费它，OpenARaw 路径上每条谱图的 profile/centroid 标记由后端 `scan_mode` 记录推导，不随调用方偏好改写。显式 `centroid=False` 仍是 profile 请求，必须原样透传到 rainbow delegate，不得被 centroid 通道替代。

核查时间：2026-12-17（Asia/Shanghai）；仓库 `uniconvert-public`。配套聚焦测试：`tests/test_openaraw_centroid_default.py`。

## 1. 核查范围与边界

- 对象：MassHunter 组合 reader `MassHunterReader`，其两个 delegate：
  - OpenARaw 适配器 `MassHunterOpenArawReader`（Apache-2.0 `openaraw` wheel，本地 2.0.0）；
  - rainbow 适配器 `MassHunterRainbowReader`（`rainbow-api` 1.10）。
- 只核查 `centroid` / `hrms` 选项在组合层与 delegate 之间的透传、默认值一致性，以及 OpenARaw 后端是否被传入它并不消费的选项。
- 行为代码未改；收尾阶段仅在组合 reader docstring 补 Parameters 段，并同步 CHANGELOG 与一处历史红队文档表述（见 §5 闭合项），未执行 commit。rainbow delegate 内部通道选择规则见 `docs/LZF_CHANNEL_REDTEAM.md` 与既有 rainbow 测试套件，不在本文重复。

## 2. 默认值与透传事实

### 2.1 默认值对齐

| 层 | 参数 | 默认值 | 说明 |
| --- | --- | ---: | --- |
| `MassHunterReader`（组合） | `centroid` | `True` | 省略时 centroid 优先 |
| `MassHunterRainbowReader`（rainbow delegate） | `centroid` | `True` | delegate 自身默认同为 `True` |
| `MassHunterReader`（组合） | `hrms` | `True` | profile/HRMS 解析偏好，透传 rainbow |
| `MassHunterRainbowReader` | `hrms` | `True` | 与组合层一致 |

改动前组合层默认 `centroid=False`，与其 rainbow delegate 的 `True` 默认值不一致；改动后两层对齐。

### 2.2 透传路径

组合 reader 内三条构造路径，选项去向如下：

1. **注入非字符串 backend 分支**：delegate 为 `MassHunterOpenArawReader(path, backend=backend, **options)`。`centroid` / `hrms` 不传给 OpenARaw delegate。
2. **字符串 backend（`auto` / `openaraw` / `rainbow`）构造期**：
   - OpenARaw 尝试：`MassHunterOpenArawReader(path, **options)`，`centroid` / `hrms` 不传入；
   - 构造期 rainbow 兜底：`MassHunterRainbowReader(path, centroid=centroid, hrms=hrms, **options)`，显式透传。
3. **迭代期 auto 回退**：OpenARaw 打开后、尚未产出谱图即失败时，用保存的 `self._centroid` / `self._hrms` / `self._reader_options` 重建 rainbow delegate；调用方的显式 profile 请求在回退后仍然保留。OpenARaw 已经产出谱图后中途失败，不重启回退（避免扫描重复），该约束不变。

### 2.3 OpenARaw 不消费该选项

- 本地 `openaraw` 2.0.0 公开 API 面：`RawReader` 方法为 `scan_count / read_spectrum / run_info / device_info / read_chromatograms / scan_index`；`Spectrum` 暴露 `scan_mode` 等字段。公开构造面未见通道偏好（centroid/profile）选项。
- 适配器对 OpenARaw 谱图的标记来自 `_normalize_centroid(record.scan_mode)`：`"profile"` → `False`，`"centroid"` 或未识别/`None` → 契约默认 `True`。调用方的 `centroid` 偏好不参与该判定。
- 因此向 OpenARaw delegate 透传 `centroid` 既无对应后端参数，也不会改变其输出；保持 withhold 是正确边界。

## 3. 行为矩阵（聚焦测试钉住）

| 调用方式 | 落点 delegate | `centroid` 取值 | 行为 |
| --- | --- | ---: | --- |
| 省略 `centroid`，`backend="auto"`，OpenARaw 构造失败 | rainbow | `True` | centroid 通道优先；profile 仅在无 centroid 通道且 `hrms=True` 时备选 |
| 省略 `centroid`，OpenARaw 打开后首谱前失败 | 迭代期重建 rainbow | `True` | 回退后仍按 centroid 优先 |
| `centroid=True`，OpenARaw 失败 | rainbow | `True` | 显式 centroid 请求透传 |
| `centroid=False, hrms=True`，OpenARaw 失败 | rainbow | `False` | 显式 profile 请求；centroid 通道不得作为替代 |
| `centroid=False`，迭代期回退 | 重建 rainbow | `False` | profile 请求跨回退保留 |
| `backend="rainbow", centroid=False` | rainbow | `False` | 强制 rainbow 直连同样尊重 profile 请求 |
| 任意 `centroid`，`backend="openaraw"` 或注入 backend | OpenARaw | 不透传 | 谱图标记只取决于后端 `scan_mode` |

## 4. API 兼容性核查

- **构造签名**：`MassHunterReader(path, *, backend="auto", centroid=True, hrms=True, **options)`。命名参数 `centroid` / `hrms` 被形参吸收，不会落入 `**options` 误传给 delegate。
- **OpenARaw delegate 签名**：`MassHunterOpenArawReader(path, *, backend=None, _reader=None)`；组合层只传 `backend` 与额外 `**options`，不传 `centroid` / `hrms`。
- **注册表 / 转换管道**：`open_raw(path, **options)` 与 `convert(..., reader_options=...)` 原样转发 reader 选项；`centroid` 作为普通 reader 选项绑定到组合层形参，链路无额外转换。
- **CLI**：`--centroid` 仅在显式给出时追加 `centroid=True`；省略时不注入选项，走 reader 默认 `True`。需要 profile 只能经 `--reader-option centroid=false` 表达（标量按布尔解析）。
- **默认变更的行为影响**：此前省略 `centroid` 的调用方在 rainbow 兜底路径上走 profile 优先；变更后走 centroid 优先。需要 profile 视图的调用方必须显式 `centroid=False`。该新默认与 rainbow delegate 自身默认、既有通道优先级测试一致，不属于回归；但属于面向调用方的默认行为变化，已记入 `CHANGELOG.md`（含显式 `centroid=False, hrms=True` 用法）。

## 5. 观察项与闭合状态

1. **组合类 docstring 参数段（已闭合）**：`MassHunterReader` 类 docstring 已补 `backend` / `centroid` / `hrms` / `**options` Parameters 段，写明 `centroid` / `hrms` 仅透传 rainbow 回退 delegate、OpenARaw 不消费，以及显式 `centroid=False` 的 profile 边界。仅文档补充，未改构造逻辑。
2. **历史文档陈旧表述（已闭合）**：`docs/RED_TEAM_BINARY.md` §O1 原按旧默认 `centroid=False` 描述 profile 优先的观察；现标注为改动前历史快照，并写明当前默认 `centroid=True`（centroid 优先）与显式 profile 请求用法。
3. **注入分支属性初始化（仍开放，潜在健壮性问题，当前不可达）**：注入非字符串 backend 的分支没有初始化 `self._centroid` / `self._hrms` / `self._reader_options`。当前该分支 `_selected_backend` 固定为 `"openaraw"`，不会进入迭代期 rainbow 重建块，因此不触发；若日后回退条件放宽，需补齐这些属性。

## 6. 未决与验证边界

- 本核查基于本地安装的 `openaraw` 2.0.0 公开 Python API 与源码适配器静态走读；未在 macOS 上观测 OpenARaw 执行（macOS wheel 标签不构成执行证据，见 `docs/OPENARAW_COMPATIBILITY.md`）。
- 聚焦测试全部使用后端替身，不执行厂商二进制、不依赖真实夹具解码；真实夹具上的通道计数与逐点对照沿用既有 rainbow/openaraw 套件。
- 未把任何 OpenARaw 解码失败改为 skip，未放宽 rainbow 显式 profile 请求的边界。

## 7. 测试证据（2026-12-17 复跑）

- 聚焦套件 `tests/test_openaraw_centroid_default.py`：**13 passed**。
- 定向回归（rainbow reader / hardening / lzf 红队 / redteam-binary / redteam-core / integration-regressions / docs-license）：**199 passed**；与聚焦套件合计 **212 passed**。
- 全量套件中其余失败均属于其他 worker 未跟踪的缺口/对抗套件（evidence sanitizer、MS2 precursor 契约、real-fixture log parser），与本次 centroid 默认值改动无关。
