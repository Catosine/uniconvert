# 独立厂商导出真值审计（边界 A）

- 复现脚本：`scripts/verify_independent_truth_audit.py`（仓库根目录执行 `python scripts/verify_independent_truth_audit.py`）
- 机器可读结果：`artifacts/verification/independent_truth_audit.json`
- 样本根：`../artifacts/samples/`；厂商导出根：`../artifacts/samples/ground_truth/`
- 审计范围：orange / yellow / silver / brown 四个真实采集束的外部厂商导出能否提供独立于解码器的参考
- 环境：Python 3.12，rainbow-api 1.10.0，openaraw 2.0.0，numpy 1.26.4，pyteomics 5.0.2

## 1. 结论先行

| 样本 | 通道 | 厂商导出 | 参考形状 | 审计状态 | 关键数字 |
| --- | --- | --- | --- | --- | --- |
| orange.D | MS Scan（MSD1.MS） | `orange/MSD1.csv` | 469 行 × 851 m/z | `compared_partial` | 扫描数 469/469；RT 最大差 4.44e-16 min；逐扫描 TIC 相对差 0.0；242,391 个共有分箱，9,771 个超容差；残余质量占比 3.17%；残差全部为相邻 1 Da 分箱互换，根因见 3.1 |
| orange.D | ELSD（ADC1A.CH） | `orange/ADC1A.csv` | 1787 点 | `compared_match` | 点数 1787/1787；RT 最大差 4.44e-16 min；强度最大绝对差 0.0（mAU） |
| yellow.D | MS Scan（data.ms） | `yellow/data.csv` | 1307 行 × 199 m/z | `compared_match` | 扫描数 1307/1307；RT 最大差 1.78e-15 min；196,981 个分箱，强度差全部 0.0 |
| yellow.D | MS SIM（dataSim.ms） | `yellow/dataSim.csv` | 1309 行 × 2 通道 | `compared_match` | 扫描数 1309/1309；2618 个比对点；m/z 131.0 / 202.0 强度差全部 0.0 |
| yellow.D | FID（FID1A.ch） | `yellow/FID1A.csv` | 10197 点 | `compared_match` | 点数 10197/10197；RT 最大差 8.88e-16 min；强度最大绝对差 0.0（pA） |
| silver.D | ICP-MS MRM（MSProfile.bin） | `silver/MSProfile.csv` | 1861 行 × 2 通道 |  prior 审计结论引用，本审计未重算 | RT 最大差 1.78e-15 min；12.0 / 13.0 通道强度最大绝对差均 0.0 |
| brown.D | DAD UV（5 `.ch` + `.uv`） | 仅 `brown/info.json` | 5×1351 点 + 1344×211 | `no_numeric_reference` | 解码器结构与 info.json 声明一致；无厂商数值导出，不能做点对点核对 |

汇总：4 个通道完全一致（`compared_match`），1 个通道部分一致（`compared_partial`），0 个通道确认不一致；brown 仅有元数据参考。

## 2. 方法与证据分级

**参考定义**：`ground_truth/` 下的 CSV 是采集时由仪器/工作站派生的数值导出，位于任解码器之外，属于独立参考。解码器侧无论是内部 legacy 解析还是 rainbow 后端，对照该 CSV 都构成独立证据；CSV 本身不是同后端自证。

**比对方式**：

- Scan 网格：按扫描序号对齐 RT（解码器秒换算为分钟）；解码器稀疏峰对按最近 1 Da 归入厂商网格列（半 Da 平局向上仅作审计侧默认口径；平局方向在 0.1 Da 网格上不可恢复，见 3.1），在并集分箱上比对强度。
- SIM：按 m/z 直配通道，逐扫描比对强度。
- 色谱图：按点序号对齐 RT 与强度。

**容差**：RT 绝对差 ≤ 1e-3 min；强度容差 `max(1 原始计数, 1% 参考值)`。容差仅用于审计汇总判定，不代表更大残差在物理上可忽略。

**状态定义**：

- `compared_match`：扫描/点数一致，RT 与强度在容差内全部一致。
- `compared_partial`：扫描数、RT、逐扫描 TIC 一致，但离散分箱/通道存在超容差残差；记部分一致，不宣称整网格一致或无损。
- `compared_mismatch`：RT、计数或 TIC 级核对未通过。
- `incomparable`：参考缺失、解码器未暴露对应通道或读取异常，记录具体原因。
- `no_numeric_reference`：仅有元数据描述，无数值导出可比对。

**本审计不重复的内容**：

- 不重复 silver 三个原生 `-1.0` 负峰（扫描 174/177/178，m/z 12.0）的保真检查；该结论已在上一版变体证据审计中记录。
- 不重复适配器 ↔ 直连同后端（rainbow）的透明度测试；那类一致只能证明数组透传，不构成独立正确性证据。

## 3. 逐样本结果

### 3.1 orange.D — ChemStation LC-MS（仪器 LCMS_2-30）

束内 legacy `MSD1.MS`（Scan）与 `ADC1A.CH`（ELSD）。解码器格式 `agilent_chemstation_ms`，469 张谱图。

**MSD1.csv（MS Scan，部分一致）**

- 参考：`ground_truth/orange/MSD1.csv`，sha256 `019b0a004cf1359b209499d6a51b47614b32c7e6e3eb49594fe894b9548ecadf`，469 行 × 851 列（m/z 150.0–1000.0，步长 1 Da）。
- 扫描数：解码器 469 = 参考 469；RT 最大绝对差 4.44e-16 min；逐扫描 TIC 最大相对差 0.0。
- 分箱比对：共有分箱 242,391；解码器独有分箱 5,517；参考独有分箱 6,018；超容差分箱 9,771（占有共有分箱约 4.0%）；强度最大绝对差 11,496 计数；最大相对差 58.4%；残余质量（并集质量口径）占比 3.17%；469 张扫描均带少量残差。
- 判定：`compared_partial`。扫描计数、RT 与逐扫描总离子流保真，但离散 1 Da 分箱强度未能完全复现厂商网格。

**残差根因解剖（本轮新增，脚本 `root_cause_analysis` 可复算）**

解码器侧事实先行核对：`.ms` 每对记录为 m/z 原始 `>H` 与强度编码 `>H`；m/z = 原始 short / 20，全部 282,512 个原始 short 均为偶数，有效网格 0.1 Da（方法参数 `mz_step: 0.1`）；强度 = `base * 8^power`，全部为整数；文件内为高到低降序轴，stable argsort 升序重排后 m/z 与强度位置配对保持不变，无重复 m/z。

四种明确分箱假设对照（同一解码器数组，仅改审计侧归箱规则）：

| 归箱规则 | 共有分箱 | 超容差分箱 | 解码器独有 | 参考独有 | 残余质量占比 | 最大绝对差 |
| --- | --- | --- | --- | --- | --- | --- |
| 最近邻，平局向上 | 242,391 | 9,771 | 5,517 | 6,018 | 3.17% | 11,496 |
| 最近邻，平局向下 | 244,364 | 8,786 | 5,173 | 4,045 | 2.74% | 22,632 |
| 向下取整 floor | 213,936 | 65,045 | 33,141 | 34,473 | 17.86% | 41,528 |
| 向上取整 ceil | 202,817 | 154,375 | 35,968 | 45,592 | 56.00% | 447,360 |

floor / ceil 被明确否定；最近邻是唯一站得住的归箱规则，平局向上/向下都不能完整复现厂商网格。

残差分解（最近邻向上口径）：

- 相邻分箱互换对：10,653 对，互换质量 6,688,214 计数；**100%** 的残差质量落在 ±1 Da 相邻分箱对上；非相邻不一致事件 0、非相邻残差质量 0、无法配成相邻对的残差质量 0。
- 每一对互换都能对应到解码器中一个解码 m/z 恰为 k+0.50 的单点，其强度与互换质量精确相等（最大绝对差 0.0）。
- 逐扫描 TIC 与厂商行相对差 0.0；总采集强度 415,735,340；残差质量占采集总量 1.61%。
- 网格平局点（解码值 x.50）共 19,655 个、强度 12,465,955（占采集总量 3.00%）；其中 8,351 个站在厂商上侧、11,304 个站在下侧——平局两侧都存在，方向逐点不同，不是统一的向上或向下规则。

**根因判断**：`.ms` 只在 0.1 Da 有效网格上保存 m/z；解码为 k+0.50 的点，其真实亚 0.1 Da 偏向（归 k 还是 k+1）在束内没有记录。厂商 CSV 由全精度采集值归箱，平局方向无法从该网格参考反推。解码器报出的平局点强度本身是对的；无法核对的只是名义分箱归属，不是峰强度解码或挑峰。

**剩余真值缺口**：平局方向需要保留亚 Da m/z 的参考（profile 导出、第二解码器或全精度原始存档）才能核对。本解剖未发现强度解码/挑峰错误的证据，但这一否定结论来自相邻互换分解，不来自 TIC 相等。旁证：yellow Scan 仅 1 个平局点，三通道全部逐点一致。

**未做的事**：没有为迎合 CSV 改写原始网格；没有把 TIC 相等当作逐峰一致；未改动 `src/`。

**ADC1A.csv（ELSD 色谱图，一致）**

- 参考：`ground_truth/orange/ADC1A.csv`，sha256 `7be434dfe3699dbf44fa11e14f706f495e2042e5c3fe3088bb3d66d71d54d0a4`，1787 点，单位 mAU。
- 点数 1787/1787；RT 最大绝对差 4.44e-16 min；强度最大绝对差 0.0，最大相对差 0.0。

### 3.2 yellow.D — ChemStation GC-MS（仪器 5977B GCM）

束内 legacy `data.ms`（Scan）、`dataSim.ms`（SIM）与 `FID1A.ch`（FID）。解码器合计 2616 张谱图（1307 Scan + 1309 SIM）。

**data.csv（MS Scan，一致）**

- 参考：`ground_truth/yellow/data.csv`，sha256 `a7759fd748b2182de64c64b720f82fcf7370441b617bba9e67ab040975971253`，1307 行 × 199 列（m/z 100.0–299.0，缺 293.0）。
- 扫描数 1307/1307；RT 最大绝对差 1.78e-15 min；196,981 个共有分箱，解码器/参考独有分箱均为 0，超容差分箱 0，强度最大绝对差 0.0，TIC 相对差 0.0。

**dataSim.csv（MS SIM，一致）**

- 参考：`ground_truth/yellow/dataSim.csv`，sha256 `1a0682a4cbed7b7bf87d0a37b2334020b78826dd959ea1903fe16df5cffe5096`，1309 行 × 2 通道（m/z 131.0、202.0）。
- 扫描数 1309/1309；比对点 2618；RT 最大绝对差 1.78e-15 min；两通道强度最大绝对差均 0.0。

**FID1A.csv（FID 色谱图，一致）**

- 参考：`ground_truth/yellow/FID1A.csv`，sha256 `9a6a2475fefc83eff62bb03b386a45e72e3e884694344ba8d6bbc942f041028f`，10197 点，单位 pA。
- 点数 10197/10197；RT 最大绝对差 8.88e-16 min；强度最大绝对差 0.0，最大相对差 0.0。

### 3.3 silver.D — Agilent 8900 ICP-MS（引用既有结论，未重算）

- 参考：`ground_truth/silver/MSProfile.csv`，sha256 `a355e1fd637289486bcff8a86c18a9a9e2f7b5ff8a70a9080dd7e0e98cc27b2a`，1861 行 × 2 通道（m/z 12.0、13.0）。
- 既有独立参考核对（见 `variant_evidence.json` 的 `independent_reference`）：RT 最大绝对差 1.78e-15 min；12.0 与 13.0 通道强度最大绝对差均 0.0。
- 本审计仅引用该结果；三个原生 `-1.0` 负峰（扫描 174/177/178，m/z 12.0）按约定不复查。

### 3.4 brown.D — DAD UV（仅元数据参考）

- 参考目录：`ground_truth/brown/`，仅 `info.json`，无 CSV/数值导出。
- info.json 声明：5 条 DAD 通道（dad1A–E.ch，各 1351 点，波长 254/210/230/280/230 nm）与 dad1.uv 矩阵（1344 × 211，190–400 nm）。
- 解码器侧结构：5 条 `.ch` 通道（各 1351 点）+ 211 条 UV 波长通道（各 1344 点），与声明形状一致。
- 判定：`no_numeric_reference`。结构对齐不能替代数值核对；在拿到厂商 DAD/UV 数值导出前，brown 不存在独立强度证据。

## 4. 真值缺口

下列束在 `ground_truth/` 中没有可用的厂商数值导出；其现有证据至多是同后端透传、mzML 自写回读或历史快照回归，**不构成独立正确性参考**。

| 束 | 缺口类别 | 说明 |
| --- | --- | --- |
| gold.D | 无参考目录 | 无厂商导出；只有同后端透传与 mzML 自回读，缺独立参考 |
| copper.D | 无参考目录 | 同上；第 4 扫描为空峰表，无外部数值可对照 |
| amber.D | 无参考目录 | MassHunter profile，无厂商导出 |
| cyan.D | 无参考目录 | MassHunter profile，无厂商导出 |
| magenta.D | 无参考目录 | MassHunter profile，无厂商导出 |
| bronze.D | 无参考目录 | 无厂商导出 |
| green.D | 无参考目录 | 无厂商导出 |
| navy.D | 无参考目录 | 无厂商导出 |
| pink.D | 无参考目录 | 无厂商导出 |
| red.D | 无参考目录 | 无厂商导出 |
| nist_03032022_Tryp_02.D | 无参考目录 | 无厂商导出 |
| olive.sirslt | 无参考目录 | 无厂商导出 |
| brown.D | 仅元数据 | 有 info.json 描述，无数值导出（见 3.4） |

## 5. 边界与未决项

1. **一致的含义**：与厂商导出一致，只能说明解码器保留了该次采集的数值；不证明仪器测量准确度、质量校准或定量正确性。
2. **缺第二解码器互证**：orange / yellow 的 legacy `.ms` 由仓库内部 chemstation 解码器解析；openaraw 2.0.0 未提供 legacy `.ms` 的第二解码路径（其拒绝的是束内 AcqData 副本）。本批 legacy 束没有第二个独立解码器做交叉佐证，CSV 一致性是目前唯一的外部参照。
3. **orange MS 网格残差**：本轮已解剖到相邻分箱互换 + 0.1 Da 网格平局点这一层（3.1）；残差中未见强度解码或挑峰错误的证据，但平局方向仍属未决真值缺口，需亚 Da 参考才能核对。orange MSD1 维持 `compared_partial`。
4. **brown 待补导出**：需要厂商 DAD 通道与 UV 矩阵的数值导出，才能做点对点强度核对。
5. **科学正确性主张**：本审计所有结论均不主张科学正确性已验证；独立证据仅限上表中标注一致/部分一致的通道。
