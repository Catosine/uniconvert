# MS2 / Precursor 语义契约与真实证据边界

日期：2026-12-18
状态：**Linux 真实碎裂 MS/MS 峰表与 mzML 独立回读已闭合；Sample19 的 CE 源单位、500 个原始 ChargeState、500 个 DDScanID→MS1 链接和当前精确 220-byte 布局的 rainbow 兼容已验证；macOS、完整 isolation/activation、跨样本 CE 单位与其他 MSScan 变体仍未闭合**

配套测试：`tests/test_ms2_precursor_contract_redteam.py`、`tests/test_openaraw_method_semantics.py`、`tests/test_real_qtof_msms.py`。原先的 9 个普通失败锚点已随实现改为正向行为测试，没有使用 `xfail` / `skip` 隐藏缺口。真实 PRIDE 样本只有显式 opt-in 且原始目录与参考 MGF 同时存在时才运行；缺样本的 skip 不得计作真实样本通过。本文区分“代码路径可处理这些字段”和“真实仪器数据已经科学验证”，两者不能混用。

## 1. 已落地的最小契约

| 层级 | 当前行为 | 明确边界 |
| --- | --- | --- |
| `Spectrum` 模型 | 提供 precursor m/z/charge、`parent_scan_id`、`isolation_target_mz`、`isolation_lower_offset`、`isolation_upper_offset`、`isolation_width`、`collision_energy`、`collision_energy_unit`、`activation_method` 可选一等字段，并校验数值、非空单位/活化标签与父扫描级别 | `precursor_intensity`、多碰撞能列表仍未提升为一等字段；原始列表继续留在 metadata |
| rainbow reader | 从扫描表映射 precursor m/z、charge、显式 isolation target/lower/upper/width、collision energy、可选能量单位和 activation；对精确 220-byte Q-TOF 布局使用临时 XSD 规范化，并从原始 MSScan 补充 charge、parent link 和已验证的 target | 缺字段保持 `None`；临时布局外的 stride/schema 不套用；逐谱 RT/level/峰数不一致即拒绝，不把 SIM/monitoring 改造成碎裂 MS/MS，也不猜测能量单位 |
| OpenARaw reader | 提升显式 precursor 字段；`target_mz` 可作为 isolation target；若唯一 AutoMS2 ramp 与逐谱 CE 匹配则标源单位 V。对通过完整 XSD、220-byte 几何、MSPeak 边界和后端 scan_number/MS level 校验的 Q-TOF 记录，另从原始 `ChargeState` 与 `DDScanID` 补充 charge 和 parent link | 后端只给 isolation width 时不虚构上下偏移；公式缺失、多组参数或逐谱不匹配均保持单位未知；窄布局之外不套用偏移，也不由此推断 activation、精确 isolation 或 eV |
| mzML writer | 写 `<isolationWindow>`、selected-ion charge 和 precursor `spectrumRef`；模型 CE/activation 优先，metadata 向后兼容 | target 可单独写出；lower/upper 必须成对，缺 target 的 offset 拒绝；parent link 仅来自已验证原始 ScanID；CID 使用精确 PSI-MS 名称，未知 activation accession 明确拒绝 |
| mzML 碰撞能单位 | 仅显式 eV 值写标准 `MS:1000045` + `UO:0000266` | 未知或非 eV 单位保留为 `source collision energy` / `source collision energy unit` 扩展 `userParam`，不冒充标准 eV 量 |
| mzML 不完整前体 | `ms_level>=2` 且 precursor m/z 缺失时抛出 `FormatError` | 不再无声写出没有 precursor identity 的 MSn 谱；真实 level=2 monitoring 样本因此不能走该 mzML 路径 |
| MGF writer | 对 MS/MS 写 `COLLISION_ENERGY`、`ACTIVATION` 和已解码的 `ISOLATION_*` 键 | target 可单独存在，lower/upper 必须成对；这些是带标签的扩展键，不冒充 MGF 统一标准；MS2/MSP/CSV 的 isolation/CE 限制仍未全部消除 |
| CLI `info` | 流式汇总 MS level 分布、precursor-bearing、isolation-window 和 collision-energy 谱数 | `info` 因而需要遍历谱图，不再只是 metadata 的常数时间打印 |
| golden manifest | orange、amber、silver 增加 `ms_semantics`，钉 MS level 分布和前体/隔离/碰撞能计数为 0 | silver 的 level=2 只表示 ICP-MS monitoring，不是碎裂 MS/MS |

ChemStation reader 继续维持 Scan/SIM 的 MS1 语义；没有证据时不生成 precursor 字段。

## 2. 真实碎裂样本与已闭合证据

PRIDE `PXD030293` 的 `180814-Sample19.d` 是 CC0 的 Agilent 6550 Q-TOF 真实采集。原始 ZIP 为 959,141 字节，MD5 `b4535628fa878e9c1069e1137aaab8bc`，SHA-256 `54309c9f6bdc20f846a278fad2bad0f0500e0689294a8d2135c1db6392c755d1`；同项目 `180814-Sample19.mgf` 是独立参考峰表。PRIDE 项目文件列表与专用 checksum 端点曾给出不同旧值，本验收采用与双方下载字节一致的专用 checksum 清单：MGF MD5 `2a9c63688012437ccccf66ec955588a2`、SHA-256 `c1db18bd506d887ae2d5ac616dc1643d07c5ad8cf8c2629a825b50aa124e7783`。

| 样本 | 扫描数 | 观测级别 | 已验证字段 | 判定与剩余边界 |
| --- | ---: | --- | --- | --- |
| PXD030293 Sample19 | 4,616 | 4,116 MS1 + 500 MS2 | 500/500 precursor m/z、isolation target、CE 数值与源单位 V；500/500 原始 ChargeState 与 PRIDE 一致；500/500 DDScanID 链接到更早 MS1；40,250/40,250 MS2 峰匹配 | Linux 峰表、charge、parent link 与 mzML 验收通过；lower/upper、activation 未解出；V 不升级为标准 eV，其他布局不能外推 |
| orange | 469 | MS1 | precursor / isolation / CE 均为 0 | ChemStation full-scan |
| amber | 500 | MS1 | precursor / isolation / CE 均为 0 | Q-TOF profile 切片；CE=0 是占位，不是碎裂证据 |
| silver | 1,861 | vendor level=2 | precursor / isolation / CE 均为 0 | ICP-MS 双通道 monitoring，**不是碎裂 MS/MS** |
| yellow / green | 2,616 / 587,680 | MS1 | precursor / isolation / CE 均为 0 | Scan/SIM 或多通道 monitoring |

真实 Sample19 的科学对拍结果：

- PRIDE MGF 与 OpenARaw 路径的 500 张 MS2 scanId 顺序一致；逐谱峰数完全一致。
- 相对 PRIDE 文本的小数舍入，m/z 最大绝对差为 `4.996e-7`，强度最大绝对差为 `5.003e-11`，RT 最大绝对差为 `5.69e-14` 秒。
- mzML 由 pyteomics 独立回读 4,616 谱、58,753 峰，m/z 与强度逐值相等；500 个 target-only isolationWindow、500 个 `source collision energy unit=V`、500 个 charge state 和 500 个 precursor `spectrumRef` 均存在，未冒充标准 eV。
- `AcqMethod.xml` 中唯一 AutoMS2 ramp 为 slope=3.6、offset=-4.8。对 500 张 MS2 逐谱计算 `3.6 × isolation_target_mz / 100 - 4.8`，与原始 CE 的绝对差均不超过 0.005000001；实测残差约 ±0.005，符合原始两位小数舍入。该公式只用于确认本样本的源单位 V，不改写 CE 数值，也不生成 charge、activation 或 isolation offsets。
- PRIDE `PEPMASS` 与原始 isolation target 分开记录，最大差 `0.007308959960710126` m/z，不把两者强行视为同一语义。原始 MSScan `ChargeState` 分布为 2+:292、3+:165、4+:42、5+:1，与 PRIDE MGF 的 500/500 逐谱 charge 完全一致；PRIDE 仅作独立验证，未参与解码或反填。参考 MGF 不含 CE 和 parent link，因此这两项没有来自该 MGF 的独立对拍。
- 原始 220-byte 记录中，`ChargeState` 位于 offset 116，`DDScanID` 位于 offset 144。XSD 描述 224-byte 记录，但实际二进制缺少可选 `NumOfActualsPerScan` 的 4 字节。补充解析要求完整字段签名、ScanID 唯一、ScanTime 单调、MSLevel 合法、MSPeak 块边界和点宽有效，并逐谱核对 OpenARaw scan_number/MS level。500/500 DDScanID 均解析到更早的 MS1，父扫描距离为 1–5 条而非一律相邻；任何冲突均明确拒绝。
- Rainbow 1.10 原生解析同一样本时曾返回 2,885 谱、69 张空 MS2，与 OpenARaw/PRIDE 的 4,616 谱、500 张非空 MS2 不一致。根因已定位：`MSScan.bin` 记录体为 1,015,520 字节，真实布局是 4,616 × 220 字节；Rainbow 按 XSD 计算 scalar=160、block=64，只考虑 224/288/352/... 字节候选，因 220 不在候选中而误选 352 × 2,885。错位记录中 2,308 条原生 `ms_level=0`。
- 适配器仍拒绝非法的 0、负数、非整数或不可解析 MS level，缺失/NaN 才维持既有 MS1 默认。对完整字段签名、224-byte schema 与实际 220-byte 几何均精确匹配的当前布局，适配器在临时目录生成只移除 `NumOfActualsPerScan` 声明的 XSD，其余文件只读链接，原始 MSScan/XSD 哈希保持不变；随后逐记录核对 rainbow 与原始 MSScan 的扫描数、RT、MS level 和峰数。真实 opt-in 回归 `test_real_qtof_rainbow_normalized_layout_matches_openaraw` 验证 4,616 谱、58,753 峰、500 charge、500 parent link 及 mzML 回读；m/z 最大绝对差约 `2.274e-13`，强度和 RT 差为 0。**这闭合的是当前精确布局的 rainbow 兼容，不是上游 rainbow 修复，也不外推到其他 stride/schema。**

因此可以说**此真实 Q-TOF 样本的 MS/MS 峰表、RT、precursor target、charge、DDScanID→MS1 parent link、方法公式验证的 CE 源单位 V、当前精确布局的 OpenARaw/rainbow 双路径和 mzML 写出已在 Linux 上验收**；不能扩张为所有 Agilent MS/MS 变体、完整隔离窗口、活化方式或 CE 单位均已验证。

## 3. 有损与拒绝边界

1. **不完整 isolation**：target 可单独写；只有 width 时保留 width，不推测 lower/upper；lower/upper 必须成对，缺 target 的 offset 拒绝。
2. **MSn 缺 precursor m/z**：mzML 明确拒绝，避免产生语义残缺但看似有效的文件。
3. **文本格式不等价于 mzML**：MGF 扩展键可读性取决于下游；MS2、MSP、CSV 仍未完整承载全部 isolation/activation 语义。真实混合采集经 `convert()` 导 MS1/MS2 时按级别筛选；直接 writer API 仍拒绝错误级别。
4. **文本数值有舍入**：真实 Sample19 的文本输出按既有 6 位小数的 m/z 与 6 位有效数字强度格式回读，不能称为无损。峰数匹配且误差须在声明的舍入容差内；mzML 64 位路径才要求逐值一致。
5. **单位**：CE 保留来源值和显式单位；只有明确为 eV 时才映射标准 `MS:1000045` / `UO:0000266`。未知或非 eV 单位以扩展 `userParam` 保存，不能当成标准 collision energy 被下游解释。activation 仅对已知 accession 写精确 PSI-MS 名称，未知 accession 拒绝；未获得厂商映射前不擅自归一化为 CID。
6. **真实 monitoring**：level=2 不自动等价于碎裂，缺 precursor 的真实 monitoring 数据需要单独的 mzML 表达策略，不能靠补假 precursor 通过转换。

## 4. 正向契约锚点

- 模型：`test_model_has_first_class_isolation_window`、`test_model_has_first_class_collision_energy_and_activation`
- reader：`test_rainbow_reader_maps_precursor_semantics`、`test_openaraw_reader_promotes_isolation_and_collision_energy`
- mzML：`test_isolation_window_is_emitted_in_mzml`、`test_isolation_target_without_offsets_is_emitted`、`test_isolation_offsets_must_be_paired`、`test_ms2_without_precursor_mz_is_rejected_loudly`、`test_mzml_precursor_contract_pyteomics_readback`
- MGF：`test_mgf_carries_isolation_window_and_collision_energy`、`test_mgf_allows_target_without_decoded_offsets`
- 混合级别转换：`test_convert_selects_requested_level_from_mixed_acquisition`
- 方法验证 CE 单位：`test_unique_method_ramp_marks_matching_source_energy_as_volt`、`test_ambiguous_or_mismatched_method_leaves_energy_unit_unknown`、`test_volt_source_unit_does_not_become_standard_electronvolt`
- 原始 MSScan 语义：`test_openaraw_msscan_semantics.py` 覆盖 charge、非相邻 parent link、零 charge 未知、非目标布局不猜测，以及非法 parent/MSLevel/ChargeState/峰块/ScanTime 拒绝。
- Rainbow 规范化：`test_masshunter_rainbow.py` 覆盖只删除目标 XSD 字段、错误字段类型拒绝、RT 错位拒绝和峰数错位拒绝。
- 真实 PRIDE Q-TOF：`test_real_qtof_msms_matches_pride_and_exports` 与 `test_real_qtof_rainbow_normalized_layout_matches_openaraw`（opt-in，真实样本存在时不得用合成数据替代）。
- CLI：`test_cli_info_reports_ms_level_and_precursor_summary`
- manifest：`test_manifest_captures_ms_level_and_precursor_reference`

这些测试使用合成记录、明确标注的真实 MS1/monitoring 参考，以及单独标识的 opt-in PRIDE Q-TOF 样本；只有最后一类属于外部真实 MS/MS 科学验证。

## 5. 剩余科学验收条件

1. Sample19 的 precursor charge 和 DDScanID parent link 已由原始 MSScan 恢复，charge 与 PRIDE 独立一致；继续调查 selected ion、完整 isolation window 和 activation，不能用 PRIDE MGF 反填后冒充原始解码。其他 MSScan stride/schema 变体不得套用本偏移。
2. 将 CE 源单位验证扩展到更多有独立方法证据的采集；Sample19 已闭合为 V，但公式缺失、歧义或逐谱不匹配时仍必须使用未知单位扩展字段，且不得自动换算成 eV。
3. 当前精确 220-byte 布局的 rainbow 兼容已由临时 XSD 规范化、原始记录交叉校验和 OpenARaw/PRIDE 对拍闭合；继续调查其他 MSScan stride/schema，只有获得同等级真实证据才扩展门控。非法 MS level、RT、扫描数或峰数错位仍必须拒绝，不能通过静默切换掩盖。
4. 在 Linux 与 macOS 各跑同一真实样本；当前只有 Linux 通过，macOS 不得标为通过。
5. 由独立红队复核 PRIDE 参考、容差、混合级别筛选和文本有损边界；Main 自测不等于独立红队验收。

## 6. 规范与实现依据

- mzML isolation window：`MS:1000827` target、`MS:1000828` lower offset、`MS:1000829` upper offset。
- selected ion / charge：`MS:1000744` / `MS:1000041`；activation / collision energy：`MS:1000044` / `MS:1000045`。
- PSI-MS CV：https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo
- 活化与碰撞能独立红队：[`MS2_ACTIVATION_SEMANTICS_REDTEAM.md`](MS2_ACTIVATION_SEMANTICS_REDTEAM.md)。
- 代码：`models.py`、`masshunter_rainbow.py`、`masshunter_openaraw.py`、`writers/mzml.py`、`writers/text.py`、`cli.py`。
- 真实样本证据：`tests/golden_manifest.json`、`artifacts/verification/all_real_samples.json`。
- PRIDE 项目与许可：https://www.ebi.ac.uk/pride/archive/projects/PXD030293
- 原始 ZIP：https://ftp.pride.ebi.ac.uk/pride/data/archive/2022/07/PXD030293/180814-Sample19.d.zip
- 独立 MGF：https://ftp.pride.ebi.ac.uk/pride/data/archive/2022/07/PXD030293/180814-Sample19.mgf
- 实际 MD5 清单：https://www.ebi.ac.uk/pride/ws/archive/v2/files/checksum/PXD030293
- Agilent Q-TOF 官方手册（ramp 公式与伏特背景）：https://www.agilent.com/cs/library/usermanuals/public/usermanual-familiarization-Q-TOF-G3335-90206EN_B-agilent.pdf
- OpenARaw 已知限制：https://sigilweaver.app/openaraw/docs/format/known-limitations
- OpenARaw MSScan stride / block-offset 证据：https://github.com/Sigilweaver/OpenARaw/blob/main/docs/docs/format/msscan.md
- Rainbow 1.10 MSScan 候选跨度实现：https://github.com/evanyeyeye/rainbow/blob/64d45b034f74b3f004f6419ca54057178a37a2f2/rainbow/agilent/masshunter.py
- 可选真实集成回归：`tests/test_real_qtof_msms.py`。
