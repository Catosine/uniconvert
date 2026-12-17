# 辅助通道 ABF 元数据红队报告（provenance 保留边界）

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`（仓库根目录，相对路径；本机绝对路径不纳入发布材料）
- 配套测试：`tests/test_auxiliary_abf_metadata_redteam.py`
- 配套证据：`artifacts/verification/auxiliary_writer_boundary.json` 中 `abf_metadata_redteam` 块
- 审计对象：`agilent_raw.writers.abf.write_abf` 对辅助色谱通道（UV/DAD/ELSD/模拟通道）的 sidecar provenance 保留
- 证据级别：Linux 沙箱内 pytest 实测；合成通道元数据形状对齐 `readers/auxiliary.py` 真实产出，未解码厂商载荷

## 1. 结论

**守卫回归 4 项通过；provenance 保留 8 项普通失败（无 xfail、无 skip）。**

| 分组 | 用例数 | 通过 | 失败 |
| --- | ---: | ---: | ---: |
| 守卫：resample 网格对齐 / lossy-non-raw 标记 / pyabf 回读 / 网格与量化统计 | 4 | 4 | 0 |
| Provenance：sidecar 通道元数据保留 | 8 | 0 | 8 |
| **合计** | **12** | **4** | **8** |

resample 非均匀网格对齐、int16 lossy/non-raw 披露、pyabf 回读与量化统计均与既有实现一致；**缺陷集中在 sidecar `channels[]` 未携带通道来源元数据**：检测器标签、信号串、波长、原生文件名、方法名、采集来源、通道标签、原生元数据清单全部缺失。独立 ABF 仅凭被截断到 10 字节的头部通道名无法回溯到厂商文件、波长与方法，影响通道来源追踪。

失败用例按普通失败记录，未使用 `xfail`；修复要求见第 5 节，由 ABF owner（D4）在 `src/agilent_raw/writers/abf.py` 落地。

## 2. 执行边界与环境

| 项 | 值 |
| --- | --- |
| 解释器 | Python 3.12.11（Linux x86_64） |
| 测试运行 | `pytest 9.2.0`；测试模块自行把 `src/` 加入 `sys.path`，未安装 editable 包 |
| numpy | 1.26.4 |
| pyabf | 2.3.8（独立回读） |
| lxml | 6.1.3 |
| rainbow-api | 1.10.0（本模块不直接解码，元数据形状对齐其产出） |
| 代码基线 | 测试以工作树当前 `src/` 运行（`sys.path` 引导）；工作树含其他并行工作未提交的 `abf.py`/`convert.py` 改动。provenance 字段在当前工作树中仍缺失，8 项失败即基于该状态 |
| 未执行 | 未在 macOS 运行；未使用厂商 pCLAMP/ClampFit；未解码真实 `.ch/.uv` 载荷 |

约束遵守：未修改 `src/`、未 commit、未访问 remote；新增文件仅测试模块与本报告。

## 3. 攻击面与方法

构造两条对齐辅助读取器产出形状的合成通道：

- UV：`id=DAD1A.ch`，`kind=UV`，`wavelength=254.0`，元数据含 `detector=UV`、`signal="DAD1 A, 254 nm"`、`native_file=DAD1A.ch`、`method=PURITY_HPLC.M`、`source=brown.D`、`wavelengths=[254.0]`、`channel_label=254`、`native_metadata={…}`。
- ELSD：`id=ADC1A.CH`，`kind=other`，`wavelength=None`，元数据含 `detector=ELSD`、`signal="ADC1 CHANNEL A"`、`native_file=ADC1A.CH`、`method=PURITY_HPLC.M`、`source=orange.D`、`wavelengths=[""]`、`channel_label=ADC1 CH A`。

两条源网格分别带受控 dt 抖动（非均匀、点数不同：41 / 63），`resample=True, num_points=80` 对齐到公共目标网格；另构造均匀网格覆盖 strict 路径。

检查路径：写出 ABF + sidecar JSON → 解析 sidecar `channels[]` 与顶层报告 → 对照源 `Chromatogram` 字段逐项核对；pyabf 回读核对通道名、单位、点数与有限性。

## 4. 守卫回归结果（通过）

| ID | 测试 | 结果 | 关键观测 |
| --- | --- | --- | --- |
| G-01 | `test_resample_nonuniform_source_grids_align_to_common_target` | 通过 | 两通道非均匀网格对齐到 80 点公共网格；`source_points=[41,63]`、`target_points=[80,80]`；`resampled=True`、`interpolation=linear` |
| G-02 | `test_strict_and_resample_marked_lossy_non_raw_int16` | 通过 | strict 与 resample 两路径均 `lossy=True`、`raw_intensities=False`，量化格式 `signed 16-bit integer (int16)`；头部注释含 `lossy` / `not raw` |
| G-03 | `test_pyabf_readback_names_units_and_points` | 通过 | pyabf 回读 2 通道，名称 `[DAD1A.ch, ADC1A.CH]`，单位 `[mAU, mAU]`，回读点数 80，采样值有限 |
| G-04 | `test_sidecar_records_source_grid_and_quantization_stats` | 通过 | `source_points/start/end/dt_median`、`target_points`、`clipped_samples`、`max_abs_quantization_error`、`near_zero_rounding_count` 齐备且为非负数值 |

当前 sidecar 通道块实际字段（13 个）：`clipped_samples, edge_hold, id, kind, max_abs_quantization_error, near_zero_rounding_count, oversampled, source_dt_median, source_end, source_points, source_start, target_points, unit`。

## 5. 缺陷清单与精确修复要求

### 5.1 缺陷清单

| ID | 缺失字段 | 对应测试 | 现状 | 对来源追踪的影响 |
| --- | --- | --- | --- | --- |
| D-RT-01 | `detector` | `test_sidecar_channel_retains_detector_label` | 通道块无 `detector`，读回 `None` | 无法区分 UV / ELSD / FLD / FID / 模拟通道 |
| D-RT-02 | `signal` | `test_sidecar_channel_retains_signal_string` | 通道块无 `signal`，读回 `None` | 厂商通道/信号描述串丢失 |
| D-RT-03 | `wavelength` / `wavelengths` | `test_sidecar_channel_retains_wavelength` | 通道块无波长字段 | UV 波长（254.0 nm）与波长轴列表无法回溯 |
| D-RT-04 | `native_file` | `test_sidecar_channel_retains_native_file` | 通道块无原生文件名 | 无法定位源厂商文件 |
| D-RT-05 | `method` | `test_sidecar_channel_retains_method` | 通道块无方法名 | 无法关联采集方法文件 |
| D-RT-06 | `source` | `test_sidecar_channel_retains_source_acquisition` | 通道块/顶层无采集来源标识 | 无法回溯到所属 bundle / 采集 |
| D-RT-07 | `channel_label` | `test_sidecar_channel_retains_channel_label` | 立方体/列通道标签丢失 | 多列 UV 立方体的列标签无法对齐 |
| D-RT-08 | `native_metadata` 清单 | `test_sidecar_records_which_native_metadata_is_projected_or_dropped` | 嵌套厂商元数据被静默丢弃，既无投影也无丢弃键清单 | 无法判断哪些厂商字段被保留、哪些被省略 |

### 5.2 给 ABF owner（D4）的精确修复要求

改动范围：`src/agilent_raw/writers/abf.py`；本红队不代为修改。

1. **在两个分支的通道报告中统一投影白名单 provenance 字段。**
   - resample 分支：`_resample_channel` 返回的 `meta` 之后（当前约 L698–706，补 `meta["id"]/["kind"]/["unit"]` 处）。
   - strict 分支：通道报告字典（当前约 L759–774）。
   - 建议抽出 `_provenance_report(chrom: ChromatogramLike) -> dict[str, Any]` 辅助函数，两分支合并同一套字段，避免两处漂移。

2. **字段契约**（写入 sidecar `channels[]` 对应通道对象）：

   | sidecar 字段 | 来源 | 类型 / 缺失约定 |
   | --- | --- | --- |
   | `detector` | `chrom.metadata.get("detector")` | 字符串；无值显式 `null` |
   | `signal` | `chrom.metadata.get("signal")` | 字符串；无值显式 `null` |
   | `wavelength` | `chrom.wavelength` | 数值或 `null` |
   | `wavelengths` | `chrom.metadata.get("wavelengths")` | 数值/字符串列表；无值 `null` |
   | `native_file` | `chrom.metadata.get("native_file")` | 字符串；无值 `null` |
   | `method` | `chrom.metadata.get("method")` | 字符串；无值 `null` |
   | `source` | `chrom.metadata.get("source")`（或顶层参数，见第 4 点） | 字符串；无值 `null` |
   | `channel_label` | `chrom.metadata.get("channel_label")` | 字符串/数值；无值 `null` |

3. **序列化约束。** 所有字段必须是 JSON 可序列化类型（`str/int/float/None` 及其列表）；禁止把厂商原生对象写入 sidecar。标量字段缺失时写 `null` 而不是省略键，便于读取方区分“字段不存在”与“值未知”。保留现有 13 个字段与键名不变，向后兼容。

4. **`native_metadata` 不得静默丢弃。** 二选一（建议前者）：
   - 投影其 JSON 安全子集到通道块 `native_metadata`；
   - 或在通道块 `dropped_metadata_keys` 中列出未能序列化/被省略的键名。
   两种方式至少有一种出现在报告中，对应 D-RT-08。

5. **顶层采集来源（管线配合项）。** 通道级 `source` 可先从 `metadata["source"]` 取；采集级 bundle 路径建议在 `write_abf` 增加可选 `source: str | None = None` 形参并写入报告顶层 `source`，由 `convert.py` 的 ABF 分支把 `reader.metadata.source` 传入。该项涉及管线接线，owner 可与 convert 维护人协调；通道级字段保留是本轮必须闭合的部分。

6. **验收口径。** 修复后：本模块 8 个失败用例全部转通过，4 个守卫保持绿色；既有 `test_abf_writer.py`、`test_resample_scientific.py`、`test_redteam_writers.py`、`test_auxiliary*.py` 套件不回归。
   - 修复前相邻基线 **178 passed / 1 skipped** 为当时工作树的历史快照，未留存可复跑命令与日志，**不作为当前 HEAD 验收依据**。
   - 当前静止树复跑（命令与日志留存于 `artifacts/verification/provenance_adjacent_latest.log`）：`test_auxiliary_abf_metadata_adversarial.py` + `test_auxiliary_abf_metadata_redteam.py` + `test_abf_writer.py` + `test_resample_scientific.py` 合计 **113 passed**。

## 6. 与既有测试/审计的边界

- `test_abf_writer.py`：ABF1 布局、通道名/单位、量化统计、拒绝路径、既有 resample 网格与 sidecar 配对。
- `test_resample_scientific.py`：strict/resample 网格规则、`edge_hold`/`oversampled` 标记、lossy/non-raw 披露、convert 配对提交、pyabf 回读容差。
- `test_redteam_writers.py`：双读取器往返、负采样值。
- `auxiliary_case_audit.json` / `auxiliary_writer_boundary.json`：读取器路由、通道解码、转换拒绝与 partial 清理。

本模块新增的是上述未覆盖的 **通道 provenance 字段保留** 维度；守卫用例仅作防回归锚点，不重复既有网格/配对断言的完整矩阵。

## 7. 复现步骤

```bash
cd <repo-root>
python3 -m pytest tests/test_auxiliary_abf_metadata_redteam.py -ra
```

修复前快照（2026-12-17 首轮）：`4 passed, 8 failed`；失败清单见第 5.1 节。当前静止树复跑：**`12 passed`**（日志 `artifacts/verification/provenance_adjacent_latest.log`）。

边界证据重跑：

```bash
<venv>/bin/python scripts/verify_auxiliary_writer_boundary.py
```

## 8. 变更约束留档

- 未修改 `src/` 下任何源码；缺陷待 ABF owner 按第 5.2 节落地。
- 未执行任何 remote 操作（无 fetch / push / PR）；未 commit。
- 本轮新增：`tests/test_auxiliary_abf_metadata_redteam.py`、`docs/AUXILIARY_ABF_METADATA_REDTEAM.md`；更新 `artifacts/verification/auxiliary_writer_boundary.json` 的 `abf_metadata_redteam` 交叉引用块与 `scripts/verify_auxiliary_writer_boundary.py`。
