# 辅助通道 ABF 元数据对抗性红队报告（ADVERSARIAL PROVENANCE）

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`（仓库根目录，相对路径；本机绝对路径不纳入发布材料）
- 配套测试：`tests/test_auxiliary_abf_metadata_adversarial.py`
- 上游基线：`tests/test_auxiliary_abf_metadata_redteam.py`（8 项 provenance 保留要求，12 项全绿）
- 审计对象：`agilent_raw.writers.abf.write_abf` 的 provenance 投影、JSON 序列化安全、source 绑定，以及 `agilent_raw.convert` ABF 分支到 writer 的采集级 source 接线
- 证据级别：Linux 沙箱内 pytest 实测；合成通道元数据形状对齐 `readers/auxiliary.py` 真实产出，未解码厂商载荷
- 本轮边界：**未修改 `src/`，未 commit，未访问 remote**；未改动 D4（ABF owner）既有源码与测试文件

## 1. 结论

**当前复跑：19 个测试函数 / 29 个参数化条目，29 passed，0 failed。**

> 历史计数：初轮 writer 层 13 函数 / 22 条目为 **18 passed，4 failed**；4 条失败是非有限数（NaN / Infinity）泄漏缺口 ADV-01 / ADV-02 在 strict / resample 两分支的参数化复现。其后 D4 owner 在工作树并行落盘有限性闸门，本轮 convert 管线层追加 6 函数 / 7 条目后整体复跑，**29 项全绿**。初轮失败用例全程为普通断言，未使用 `xfail`、未 `skip`、未删除。

| 分组 | 测试函数 | 参数化条目 | 通过 | 失败 |
| --- | ---: | ---: | ---: | ---: |
| A. 分支 parity：strict / resample 投影同一套 provenance 字段 | 1 | 2 | 2 | 0 |
| B. 缺失标量显式 `null`（键存在，值为 null） | 1 | 2 | 2 | 0 |
| C. JSON 安全：有限嵌套元数据 strict 往返、不支持对象按路径丢弃 | 2 | 4 | 4 | 0 |
| D. 投影 / 丢弃清单一致性；非 dict / 缺省 `native_metadata` | 3 | 4 | 4 | 0 |
| E. writer 层 source 绑定：通道级覆盖 > `run_source` 回退 > 显式 null | 3 | 5 | 5 | 0 |
| F. 非有限数（NaN / Infinity）不泄漏进 sidecar JSON | 2 | 4 | 4 | 0 |
| G. 写入不回写读取器侧元数据（无别名污染） | 1 | 1 | 1 | 0 |
| H. convert 管线：采集级 source 透传、优先级、Path 序列化、不回写 | 6 | 7 | 7 | 0 |
| **合计** | **19** | **29** | **29** | **0** |

已锁定成立的契约：两分支字段集一致；缺失标量以显式 null 落盘；嵌套 dict/list 递归投影，numpy 标量/数组、`Path`、tuple 归约为 JSON 原生类型；`set` / `bytes` 等不可序列化叶子按路径进入 `dropped_metadata_keys`；投影集与丢弃集互不相交；通道级 `source` 优先于采集级 `run_source`，回退缺失时为 null，不从 `id` / `kind` / 单位反推；convert 把 `reader.metadata.source` 字符串化为 `run_source` 透传 writer，且不回写读取器元数据。

## 2. 执行边界与环境

| 项 | 值 |
| --- | --- |
| 解释器 | Python 3.12.11（Linux x86_64） |
| 测试运行 | `pytest 9.2.0`；测试模块自行把 `src/` 加入 `sys.path`，未安装 editable 包 |
| numpy | 1.26.4 |
| pyabf | 2.3.8（本轮 provenance 断言不依赖 pyabf） |
| 代码基线 | 测试以工作树当前 `src/` 运行（`sys.path` 引导）；工作树含其他并行工作未提交的 `abf.py` / `convert.py` 改动，本轮未触碰 |
| 未执行 | 未在 macOS 运行；未使用厂商 pCLAMP / ClampFit；未解码真实 `.ch/.uv` 载荷 |

约束遵守：未修改 `src/` 下任何源码；未修改 D4 owner 的既有测试与台账文件；未执行任何 remote 操作（无 fetch / push / PR）；未创建提交。本轮新增仅：本测试模块与本报告。

## 3. 攻击面与方法

在既有红队 8 项 provenance 要求（`detector`、`signal`、`wavelength` / `wavelengths`、`native_file`、`method`、`source`、`channel_label`、`native_metadata` 投影或丢弃清单）之上，独立叠加两层对抗维度：

**Writer 层**

1. **分支漂移**：同一组合成通道分别走 strict（均匀共享网格）与 resample（非均匀、异点数网格）两条写入路径，逐键核对字段集与取值，防止两条分支只在一处补齐 provenance。
2. **缺省编码**：元数据字典为空时，逐个断言白名单键在 sidecar 通道对象中**存在且值为 `null`**；键被省略（`ch.get(key) is None` 但 `key not in ch`）视为不通过，以区分“字段未携带”与“值未知”。
3. **序列化对抗**：有限嵌套载荷（嵌套 dict/list、tuple、numpy 标量、numpy 数组、`Path`、bool/int/str）递归投影后，用 `json.dumps(report, allow_nan=False)` 做 strict JSON 往返；不可序列化对象（`set`、`bytes`）逐叶子丢弃并按路径登记；非有限数按同一“安全子集投影或显式丢弃”规则处理，不允许原样落盘。
4. **一致性对账**：输入 `native_metadata` 的每个顶层键，要么出现在投影块，要么以路径进入丢弃清单；投影集与丢弃集不相交；非 dict 输入整体记为丢弃 `["native_metadata"]`；输入缺省 / `None` 时两种块都不发。
5. **source 绑定层级**：通道 `metadata["source"]` 覆盖 `run_source`；通道缺 source 时继承字符串化的 `run_source`（str 与 `Path` 两种入参）；两者皆缺为显式 null，且不得从通道 `id`、`kind`、单位反推。
6. **无回写污染**：写入后读取器侧 `metadata` 原对象保持原样（含被丢弃的 `set` / `bytes`），投影不得就地改写调用方字典。

**Convert 管线层**（本轮追加）

7. **透传核对**：以录音 writer 双替身捕获 `convert` 交给 `write_abf` 的关键字参数，核对采集级 `reader.metadata.source` 是否作为 `run_source` 下行。
8. **优先级端到端**：经真实 `write_abf` 写出 sidecar，核对通道级 source 在 strict / resample 两分支均不被 convert 用采集级值覆盖；缺 source 的通道才回退到采集级 bundle。
9. **Path 序列化与元数据只读**：`Path` 来源在管线边界字符串化；convert 不回写 `reader.metadata`（source 对象身份与 `extra` 字典保持不变），交给 writer 的是字符串副本；元数据缺 `source` 属性时降级为 `None`，不臆造标识。
10. **顶层来源观察锁定**：记录当前报告顶层无采集级 `source` 字段、来源仅落在通道块这一边界，后续 owner 若补顶层字段属于刻意变更。

检查路径：写出 ABF + sidecar JSON → 解析 sidecar `channels[]` 与顶层报告 → 对照源 `Chromatogram` / `RunMetadata` 字段、类型与 JSON 严格性逐项核对；管线层另以 writer 双替身核对下行参数。

## 4. 已锁定的正确行为（29 passed）

### 4.1 Writer 层

| 测试函数 | 分支 | 锁定行为 |
| --- | --- | --- |
| `test_both_branches_project_identical_provenance_fields` | strict / resample | 两分支投影同一套 8 个 provenance 键；检测器、信号串、原生文件名、方法、source、通道标签、波长列表取值与源一致；UV 标量波长 254.0，非光学通道标量为 null |
| `test_missing_provenance_scalars_are_explicit_null` | strict / resample | 空元数据下白名单键全部存在且为 JSON `null`，无键省略 |
| `test_sidecar_roundtrips_strict_json_with_finite_nested_metadata` | strict / resample | 嵌套 dict/list、tuple、numpy 标量、numpy 数组、`Path` 归约为 JSON 原生类型；`allow_nan=False` 往返通过 |
| `test_unsupported_native_objects_are_dropped_with_paths` | strict / resample | `set` / `bytes` 叶子按路径进入 `dropped_metadata_keys`，投影块不含不安全叶子；安全兄弟保留 |
| `test_projected_and_dropped_keys_partition_input_native_metadata` | strict / resample | 输入顶层键全部被投影或丢弃清单覆盖；两集合不相交，无静默消失 |
| `test_non_dict_native_metadata_is_recorded_as_dropped` | strict | 非 dict `native_metadata` 记为 `dropped_metadata_keys=["native_metadata"]`，不产生投影块 |
| `test_absent_native_metadata_emits_neither_block` | strict | 缺省 / `None` 时既无 `native_metadata` 也无 `dropped_metadata_keys` |
| `test_channel_source_overrides_run_source` | strict / resample | 通道级 `source` 优先于采集级 `run_source` |
| `test_run_source_fills_missing_channel_source` | — | 通道缺 source 时回退 `run_source`；`Path` 入参字符串化 |
| `test_neither_source_is_explicit_null_not_derived_from_id_or_kind` | strict | 两者皆缺时 `source` 显式 null，不取自 `id="DAD1A.ch"` 或 `kind="UV"` |
| `test_writer_does_not_mutate_reader_side_metadata` | strict | 写入后读取器元数据原对象（含 `set` / `bytes`）未被就地改写 |
| `test_non_finite_native_metadata_values_are_sanitized_or_dropped` | strict / resample | 非有限标量被丢弃并以 `<non-finite>` 路径登记；strict JSON 往返通过 |
| `test_non_finite_wavelengths_are_sanitized_or_dropped` | strict / resample | 波长轴列表非有限项进入 `wavelengths_dropped`；保留项有限或为 null |

### 4.2 Convert 管线层

| 测试函数 | 核对点 | 锁定行为 |
| --- | --- | --- |
| `test_convert_forwards_reader_metadata_source_as_run_source` | 透传 | convert 把 `reader.metadata.source` 作为 `run_source` 下行；值为字符串，键存在 |
| `test_convert_keeps_channel_source_priority_over_run_source` | 优先级 / parity | strict / resample 两分支：自带 source 的通道保留自身值，缺 source 通道回退采集级 bundle；convert 不覆盖通道级 source |
| `test_convert_stringifies_path_metadata_source_for_sidecar` | Path 序列化 | `Path` 来源在 sidecar 中为纯字符串，类型为 `str` |
| `test_convert_does_not_mutate_reader_metadata` | 元数据只读 | `metadata.source` 对象身份与 `extra` 字典写入前后一致；下行给 writer 的是字符串副本，不是活 `Path` |
| `test_convert_degrades_to_null_when_metadata_has_no_source_attr` | 缺属性降级 | 读取器记录无 `source` 属性时 `run_source=None`，不抛错、不臆造 bundle 标识 |
| `test_top_level_report_records_source_only_per_channel` | 顶层边界观察 | 报告顶层无 `source` 字段；采集身份只经通道块（自带或回退）保留 |

## 5. 缺口状态

### ADV-01 / ADV-02：非有限数泄漏 —— 工作树已闭合（初轮 4 failed，复跑 4 passed）

**初轮现象（2026-12-17 首轮实测）**：

- `native_metadata={"signal": "ok", "bad_nan": NaN, "bad_inf": Infinity}` 与 `wavelengths=[254.0, NaN]` 写出后，非有限值原样进入 sidecar；文件文本携带裸 `NaN` / `Infinity` 记号；`json.dumps(report, allow_nan=False)` 抛 `ValueError: Out of range float values are not JSON compliant: nan`。
- 初轮根因（只读定位）：`_project_json_safe` 标量分支把 `float` 与 `str/int/bool` 一并直通，无 `math.isfinite` 闸门；numpy 标量 `.item()`、数组 `.tolist()` 同样未查有限性；`wavelengths` 复用该函数，列表递归同样直通。

**当前工作树实测（owner 并行落盘后复跑）**：

- `src/agilent_raw/writers/abf.py:163` 新增 `_finite_scalar`；`_project_json_safe` 对非有限 float / numpy 浮点返回 `(None, ["<non-finite>"])`，非有限叶子被丢弃并登记路径；`wavelengths` 列表项进入 `wavelengths_dropped`。
- 探针实测 sidecar：`native_metadata` 仅保留 `signal`；`dropped_metadata_keys=["bad_inf.<non-finite>", "bad_nan.<non-finite>"]`；`wavelengths=[254.0]`，`wavelengths_dropped=["[1]"]`；`allow_nan=False` 往返通过。
- 对应 4 条参数化用例复跑通过；本红队未代为修改 `src/`，闭合由 D4 owner 落地。

### 仍记录为观察项（不计失败）

- **顶层无采集级 source 字段**：sidecar 报告根级不设 `source`，bundle 身份只落在通道块（自带 source 或 `run_source` 回退）。单通道 standalone ABF 脱离管线后，顶层报告不直接携带采集 bundle 路径；如需顶层来源回溯，属管线接线项，由 owner 与 convert 维护人协调。
- `convert.py` ABF 分支同时向 writer 注入最终 sidecar 路径与 `lock_target`；本轮仅核对 source 接线，配对提交与锁语义归 `test_resample_scientific.py` 覆盖。

## 6. 与既有测试 / 审计的边界

- `test_auxiliary_abf_metadata_redteam.py`：8 项 provenance 字段保留 + 4 项守卫（网格对齐、lossy/non-raw、pyabf 回读、量化统计）；本轮不重复其网格 / 配对 / 回读断言，只对字段契约叠加对抗性复核。
- `test_abf_writer.py`：ABF1 布局、通道名 / 单位、量化统计、拒绝路径与 sidecar 配对。
- `test_resample_scientific.py`：strict / resample 网格规则、`edge_hold` / `oversampled` 标记、lossy/non-raw 披露与 convert 配对提交。
- 本模块新增维度：两分支字段 parity、显式 null 编码、strict JSON 安全、投影/丢弃一致性对账、writer 层 source 绑定层级、元数据无回写污染，以及 convert 管线层 source 透传 / 优先级 / Path 序列化 / 只读核对。

## 7. 复现步骤

```bash
cd <repo-root>
python3 -m pytest tests/test_auxiliary_abf_metadata_adversarial.py -ra
```

当前实测：**29 collected，29 passed，0 failed**；无 xfail、无 skip。

与上游基线及相邻 ABF 套件同跑：

```bash
python3 -m pytest tests/test_auxiliary_abf_metadata_adversarial.py \
  tests/test_auxiliary_abf_metadata_redteam.py tests/test_abf_writer.py \
  tests/test_resample_scientific.py -q
```

当前实测：**113 passed**（上游 12 项 + 本模块 29 项 + 相邻 ABF / resample 套件，无回归）。

## 8. 变更约束留档

- 未修改 `src/` 下任何源码；ADV-01 / ADV-02 由 D4 owner 在工作树闭合，本红队仅复核。
- 未修改 D4 owner 既有测试、台账与证据文件；未执行 remote 操作（无 fetch / push / PR）；未创建提交。
- 本轮新增：`tests/test_auxiliary_abf_metadata_adversarial.py`、`docs/AUXILIARY_ABF_METADATA_ADVERSARIAL.md`。
- 计数口径：函数数按 `def test_*` 计 19；参数化条目按 pytest collected 计 29；复跑时点 2026-12-17，Python 3.12.11 / pytest 9.2.0 / numpy 1.26.4。
