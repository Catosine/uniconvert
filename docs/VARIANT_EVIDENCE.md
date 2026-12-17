# 变体证据报告：cyan / magenta / gold / copper / silver

- 生成时间：2026-12-17 18:20 (UTC+8)
- 复现脚本：`scripts/verify_variant_evidence.py`
- 机器可读结果：`artifacts/verification/variant_evidence.json`
- 中间产物：`artifacts/verification/variant_mzml/{cyan,magenta,gold,copper,silver}.mzML`
- 本报告扩展自 amber 证据方法（`scripts/verify_amber_evidence.py`、`artifacts/verification/amber_evidence.json`），覆盖其余五个真实 Agilent MassHunter 变体。

## 1. 结论先行

| 结论项 | 结果 |
| --- | --- |
| 五个变体均可由 rainbow-api 1.10.0 解码 | 是，5/5 |
| 适配器与直连 rainbow 逐点一致（仅透传校验） | 5/5 一致 |
| openaraw 2.0.0 可解码 | **0/5**；全部失败，异常已逐样本记录，未记为通过 |
| 存在独立参考（非同一解码器、非自写回读）逐点一致的变体 | **仅 silver.D**（厂商导出 CSV） |
| 可主张“科学正确性已验证”的变体 | **无**。所有变体 `scientific_correctness_claim = false` |
| silver 三个原生 `-1.0` 负值保真 | 是，扫描 174 / 177 / 178、m/z 12.0，逐字保留，未截断/置零/丢弃 |

**核心边界：** 适配器对照的是同一个 rainbow 后端，两边走同一条解码代码路径；这种一致只能证明适配器没有改写、重排或裁剪数组，**不能证明 rainbow 把厂商字节解码正确**。双解码器互证、厂商真值对照才是独立证据；本批五个变体中只有 silver 拿到了后者。

## 2. 方法与证据分级

脚本对每个样本依次执行：

1. **来源与上游哈希**：在候选根目录（`AGILENT_RAW_SAMPLE_ROOT` → `<rainbow-corpus-root>` → 仓库 `tests/fixtures/` → `artifacts/samples/`）定位副本；逐文件记录大小与 sha256，并与 `tests/golden_manifest.json` 钉死的上游哈希/尺寸比对。
2. **后端探测**：分别直连 rainbow、直连 openaraw、经项目适配器（`open_raw(..., backend="rainbow")`）读取；记录扫描数、峰数、RT 范围、通道类型（Scan / SIM(MRM)、profile / centroid、共享轴 / 逐扫描轴）、MS 级、极性。
3. **逐点 hash 比较**：按证据等级分开记录，不混为一谈。

| 证据等级 | 含义 | 能证明什么 | 不能证明什么 |
| --- | --- | --- | --- |
| `same_backend_transparency` | 适配器 ↔ 直连 rainbow，逐扫描比对 m/z、强度、RT，并计算载荷 sha256 | 适配器透传未改变数组 | rainbow 解码是否正确 |
| `cross_backend` | rainbow ↔ openaraw，两个独立解码器 | 两解码器对同一采集的一致性 | 任一解码器对厂商真值的正确性 |
| `pinned_rainbow_snapshot` | 与清单中 2026-12-17 由 rainbow 捕获的参考值（扫描数、RT、TIC、首峰、负峰）回归比对 | 当前 rainbow 流与历史快照无漂移 | 独立于 rainbow 的正确性 |
| `independent_vendor_export` | 与厂商派生的 CSV 导出（置于任解码器之外）比对 | 采集数值被如实保留 | 仪器测量本身的准确度 |
| `independent_xml_readback` | 转换 mzML 后由独立解析器 pyteomics 5.0.2 回读，逐点比对 | 写出/回读往返无损 | 厂商测量准确度，也不校验解码真值 |

**诚实性规则：** 后端抛异常即记录 `status`、异常类型与消息，不伪装通过；比较未实际运行则记 `available: false` 并给出原因；同一后端的一致结果不写入独立证据清单。

## 3. 运行环境

| 组件 | 版本 |
| --- | --- |
| Python | 3.12.11（Linux 6.6.95 x86_64） |
| rainbow-api | 1.10.0 |
| openaraw | 2.0.0 |
| pyteomics | 5.0.2 |
| numpy | 1.26.4 |
| agilent_raw | 0.1.0 |

## 4. 逐样本结果汇总

| 变体 | 通道（直连 rainbow） | 扫描数 | 峰数 | RT 范围（秒） | rainbow | openaraw | 适配器↔rainbow | 清单快照 | 独立参考 | mzML 往返 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cyan.D | MSProfile.bin，profile，Scan，MS1，负极性 | 3 | 315,456 | 174.739 – 175.737 | parsed | error | 一致（3 扫描 / 315,456 点） | 通过 | 无 | 3/3 一致 |
| magenta.D | MSProfile.bin，profile，Scan，MS1，负极性 | 3 | 382,848 | 195.394 – 197.328 | parsed | error | 一致（3 扫描 / 382,848 点） | 通过 | 无 | 3/3 一致 |
| gold.D | MSPeak.bin centroid 3 扫描；MSProfile.bin profile 3 扫描，Scan，MS1，正极性 | 3（centroid） | 112 | 2.068 – 2.270 | parsed | error | 一致（3 扫描 / 112 点） | 无参考数值 | 无 | 3/3 一致 |
| copper.D | MSPeak.bin centroid 4 扫描（第 4 扫描为空）；MSProfile.bin profile 3 扫描，Scan，MS1，正极性 | 4（centroid） | 112 | 2.068 – 2.370 | parsed | error | 一致（4 扫描 / 112 点） | 无参考数值 | 无 | 4/4 一致（空扫描 3 无二进制数组） |
| silver.D | MSProfile.bin，共享 m/z 轴 grid，MRM（monitoring），vendor MSLevel=2 标签（ICP-MS 监测，非碎裂 MS/MS），正极性，m/z 12.0 / 13.0 | 1,861 | 3,722 | 0.42297 – 750.01413 | parsed | error | 一致（1,861 扫描 / 3,722 点） | 通过 | **CSV 逐点一致** | 1,861/1,861 一致 |

### 4.1 cyan.D（`cyan-masshunter-profile`）

- 来源：`artifacts/samples/cyan.D`（5 文件，642,733 字节；逐文件 sha256 与清单全部 `match`）。运行时 `<rainbow-corpus-root>` 副本已不存在，脚本回退到其余候选根。
- 直连 rainbow：`ProfileDataFile`，3 扫描，`acquisition_mode=Scan`，ms_level 1，极性 `-`，逐扫描 m/z 轴；RT 2.9123 – 2.9290 min。
- openaraw 失败：`RuntimeError: parse error: Cannot determine record stride for payload len 576`。
- 适配器透传：3 扫描 / 315,456 点，m/z、强度、RT 与直连 rainbow 逐点相等；载荷 sha256 `5ecfda33…69e4b900`。
- 清单快照：扫描数、首尾 RT、TIC 最大值 710,420,594（扫描索引 2）、TIC 总和 1,790,171,457、首非零峰 m/z 599.9839608938131 / 强度 333.0，全部在容差内。
- 无厂商导出参考；mzML 往返 3/3，回读载荷 digest 与源一致。

### 4.2 magenta.D（`magenta-masshunter-profile`）

- 来源：`artifacts/samples/magenta.D`（5 文件，667,803 字节；哈希全部 `match`）。
- 直连 rainbow：`ProfileDataFile`，3 扫描，Scan，MS1，极性 `-`；RT 3.2566 – 3.2888 min。
- openaraw 失败：`RuntimeError: vendor parser error: scanId=195402: profile block: parse error: LZF: invalid back reference`（LZF 段损坏/不被该后端接受）。
- 适配器透传：3 扫描 / 382,848 点，逐点相等；载荷 sha256 `d53e7916…8585afc34`。
- 清单快照：TIC 最大值 96,850,008（索引 1）、TIC 总和 267,484,370、首非零峰 m/z 399.9941090894337 / 强度 206.0，全部通过。
- 无厂商导出参考；mzML 往返 3/3 一致。

### 4.3 gold.D（`gold-masshunter-centroid`）

- 来源：`tests/fixtures/gold.D`（6 文件，266,153 字节；另有 `artifacts/samples/gold.D` 副本，哈希全部 `match`）。
- 直连 rainbow 双通道：`CentroidDataFile`（MSPeak.bin，3 扫描）与 `ProfileDataFile`（MSProfile.bin，3 扫描），Scan，MS1，极性 `+`。
- 适配器默认提供 centroid 通道：3 扫描 / 112 峰，RT 2.068 – 2.270 s；centroid 强制流结果相同。适配器↔直连逐点一致，载荷 sha256 `22aefc45…f6ebbd`。
- 清单未钉参考数值（`ms_recordings` 为空，历史上因 python-lzf 依赖阻塞未捕获），故无快照回归项。
- openaraw 失败：`RuntimeError: parse error: Cannot determine record stride for payload len 768`。
- mzML 往返 3/3 一致。

### 4.4 copper.D（`copper-masshunter-centroid`）

- 来源：`tests/fixtures/copper.D`（6 文件，266,409 字节；另有 `artifacts/samples/copper.D` 副本，哈希全部 `match`）。
- 直连 rainbow 双通道：`CentroidDataFile`（MSPeak.bin，**4 扫描**）与 `ProfileDataFile`（MSProfile.bin，3 扫描），Scan，MS1，极性 `+`。
- 适配器提供 centroid 通道：4 扫描 / 112 峰；**第 4 扫描（索引 3）为空峰表**（m/z 与强度长度均为 0），这是采集本身的空扫描，不是解码丢峰。适配器↔直连逐点一致，载荷 sha256 `9571f59d…0d322867`。
- 清单未钉参考数值；openaraw 失败：`RuntimeError: parse error: Cannot determine record stride for payload len 1024`。
- mzML 往返 4/4 一致；空扫描 3 在 mzML 中不写二进制数组，pyteomics 回读时缺 `m/z array` / `intensity array` 键，脚本按空数组处理并在 JSON `empty_readback_scans: [3]` 中记录。
- 关联未决项：仓库 B02 记录的双通道选择缺陷——当前适配器在 MSPeak.bin 存在时优先 centroid，gold 3 扫描、copper 4 扫描均与直连 rainbow 一致；profile 通道未被当作损坏 centroid 的替代。

### 4.5 silver.D（`silver-masshunter-icpms`，Agilent 8900 ICP-MS）

- 来源：`artifacts/samples/silver.D`（9 文件，415,478 字节；哈希全部 `match`）。
- 直连 rainbow：共享 m/z 轴 `DataFile`（grid），1,861 扫描，`scan_type=MRM`、`monitoring=True`，ms_level 2，极性 `+`，两个监测通道 m/z 12.0 与 13.0；RT 0.00705 – 12.50024 min。这里的 ms_level 2 是 ICP-MS 监测通道的级别标签，**不是碎裂 MS/MS**：记录内没有前体 m/z、电荷状态、隔离窗口或碰撞能，不据此宣称 MS/MS 前体支持。
- 适配器：1,861 扫描 / 3,722 点，RT 0.42297 – 750.01413 s；适配器↔直连逐点一致，载荷 sha256 `5cb6352a…f56f9f217278727f6be2b388fc7e1f33`。
- 清单快照全部通过：TIC 最大值 174,875,621.76（索引 176）、TIC 总和 1,359,818,249.459、首非零峰 m/z 12.0 / 强度 204,242.6875。
- **独立厂商导出对照**（`artifacts/samples/ground_truth/silver/MSProfile.csv`，1,861 行，列 `RT (min),12.0,13.0`）：RT 最大绝对差 1.78e-15 min；12.0 与 13.0 两通道强度最大绝对差均为 **0.0**。这是本批唯一一条独立于解码器的一致证据。
- **负峰保真**：全谱仅三处负值，均为 m/z 12.0、强度 `-1.0`：

  | 扫描索引 | m/z | 适配器实测强度 | 期望 | 状态 |
  | --- | --- | --- | --- | --- |
  | 174 | 12.0 | -1.0 | -1.0 | 保留 |
  | 177 | 12.0 | -1.0 | -1.0 | 保留 |
  | 178 | 12.0 | -1.0 | -1.0 | 保留 |

  CSV 第 176 / 179 / 180 行（0 基索引 174 / 177 / 178）同样为 `-1.0`，互相印证；未做截断、置零、丢弃或 NaN 替换。
- openaraw 失败：`RuntimeError: parse error: Cannot determine record stride for payload len 253096`。
- mzML 往返 1,861/1,861 一致。

## 5. 未覆盖项与风险

1. **双解码器互证缺失**：五个变体 openaraw 均不能解码，`openaraw_vs_rainbow` 全部 `available: false`。当前所有适配器一致性证据都是 rainbow 同后端透传；在 openaraw 覆盖这些 stride/LZF 变体之前，不存在第二解码器佐证。
2. **gold / copper 无钉参考数值**：历史上受 python-lzf 阻塞未捕获 TIC / 首峰参考；其一致性仅为同后端透传 + mzML 自写回读，缺少独立回归基准。
3. **空扫描表示**：copper 索引 3 为空峰表，mzML 无二进制数组；回读侧按空数组处理。若下游消费者假定每条谱图都带峰数组，需自行判空。
4. **样本代表性**：夹具是真实采集的缩减切片 / 质量窗口（见清单 `provenance.caveats`），通过这些变体不等于覆盖全部 Agilent 仪器、固件与压缩变体。
5. **测量准确度不在本证据范围内**：本报告不评估厂商仪器的质量准确度、校准或定量正确性；那需要独立标准品 / BioConfirm 级真值。
6. **gold 与 copper 的 MSPeak.bin、MSProfile.bin 哈希相同**，两包仅 MSScan.bin / MSTS.xml 不同；其峰表一致是数据本身决定的，不构成跨样本独立验证。

## 6. 产物清单

| 文件 | 说明 |
| --- | --- |
| `scripts/verify_variant_evidence.py` | 可运行验证脚本；从仓库根目录执行 `python scripts/verify_variant_evidence.py` |
| `artifacts/verification/variant_evidence.json` | 逐样本路径、哈希、后端状态、扫描/峰/RT、通道分类、逐点比较 digest、异常与负峰记录 |
| `artifacts/verification/variant_mzml/*.mzML` | 各变体转换产物，供 pyteomics 独立回读 |
| `docs/VARIANT_EVIDENCE.md` | 本报告 |
