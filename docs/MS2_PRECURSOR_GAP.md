# MS2 / Precursor 语义契约与真实证据边界

日期：2026-12-17  
状态：**合成契约已实现；真实碎裂 MS/MS 验证仍未闭合**

配套测试：`tests/test_ms2_precursor_contract_redteam.py`。原先的 9 个普通失败锚点已随实现改为正向行为测试，没有使用 `xfail` / `skip` 隐藏缺口。本文区分“代码路径可处理这些字段”和“真实仪器数据已经科学验证”，两者不能混用。

## 1. 已落地的最小契约

| 层级 | 当前行为 | 明确边界 |
| --- | --- | --- |
| `Spectrum` 模型 | 新增 `isolation_target_mz`、`isolation_lower_offset`、`isolation_upper_offset`、`isolation_width`、`collision_energy`、`collision_energy_unit`、`activation_method` 可选一等字段，并校验数值与非空单位/活化标签 | `precursor_intensity`、多碰撞能列表仍未提升为一等字段；原始列表继续留在 metadata |
| rainbow reader | 从扫描表映射 precursor m/z、charge、显式 isolation target/lower/upper/width、collision energy、可选能量单位和 activation | 缺字段保持 `None`；不把 SIM/monitoring 改造成碎裂 MS/MS，也不猜测能量单位 |
| OpenARaw reader | 提升显式 precursor 字段；`target_mz` 可作为 isolation target，首个碰撞能及其显式单位进入模型 | 后端只给 isolation width 时不虚构上下偏移；缺能量单位保持 `None` |
| mzML writer | 写 `<isolationWindow>` 及 `MS:1000827/1000828/1000829`；模型 CE/activation 优先，metadata 向后兼容 | target/lower/upper 必须同时存在才写 isolationWindow；CID 使用精确 PSI-MS 名称，未知 activation accession 明确拒绝 |
| mzML 碰撞能单位 | 仅显式 eV 值写标准 `MS:1000045` + `UO:0000266` | 未知或非 eV 单位保留为 `source collision energy` / `source collision energy unit` 扩展 `userParam`，不冒充标准 eV 量 |
| mzML 不完整前体 | `ms_level>=2` 且 precursor m/z 缺失时抛出 `FormatError` | 不再无声写出没有 precursor identity 的 MSn 谱；真实 level=2 monitoring 样本因此不能走该 mzML 路径 |
| MGF writer | 对 MS/MS 写 `COLLISION_ENERGY`、`ACTIVATION` 和完整 `ISOLATION_*` 键 | 这些是带标签的扩展键，不冒充 MGF 统一标准；MS2/MSP/CSV 的 isolation/CE 限制仍未全部消除 |
| CLI `info` | 流式汇总 MS level 分布、precursor-bearing、isolation-window 和 collision-energy 谱数 | `info` 因而需要遍历谱图，不再只是 metadata 的常数时间打印 |
| golden manifest | orange、amber、silver 增加 `ms_semantics`，钉 MS level 分布和前体/隔离/碰撞能计数为 0 | silver 的 level=2 只表示 ICP-MS monitoring，不是碎裂 MS/MS |

ChemStation reader 继续维持 Scan/SIM 的 MS1 语义；没有证据时不生成 precursor 字段。

## 2. 真实样本仍不能证明碎裂 MS/MS

| 样本 | 扫描数 | 观测级别 | precursor / isolation / CE | 判定 |
| --- | ---: | --- | --- | --- |
| orange | 469 | MS1 | 均为 0 | ChemStation full-scan |
| amber | 500 | MS1 | 均为 0 | Q-TOF profile 切片；CE=0 是占位，不是碎裂证据 |
| silver | 1,861 | vendor level=2 | 均为 0 | ICP-MS 双通道 monitoring，**不是碎裂 MS/MS** |
| yellow / green | 2,616 / 587,680 | MS1 | 均为 0 | Scan/SIM 或多通道 monitoring |

其余现有 MS 切片也没有经过独立验证的 precursor-bearing 碎裂扫描。真实语料中尚无包含 precursor m/z、charge、isolation window、collision energy 的独立 DDA 或靶向 MS/MS 样本。因此：

- 可以说模型、合成 reader 映射和 writer 契约已经实现；
- 不能说真实 Agilent 碎裂 MS/MS 已完成科学验收；
- 不能把 silver 的 level 标签或 MS2 文本回读当作 precursor 链路验证；
- 新真实样本必须先记录来源、参考字段和采集模式，再做第二后端或厂商导出对拍。

## 3. 有损与拒绝边界

1. **不完整 isolation**：只有 width 时保留 width，不推测 lower/upper；mzML 需要完整三元组。
2. **MSn 缺 precursor m/z**：mzML 明确拒绝，避免产生语义残缺但看似有效的文件。
3. **文本格式不等价于 mzML**：MGF 扩展键可读性取决于下游；MS2、MSP、CSV 仍未完整承载全部 isolation/activation 语义。
4. **单位**：CE 保留来源值和显式单位；只有明确为 eV 时才映射标准 `MS:1000045` / `UO:0000266`。未知或非 eV 单位以扩展 `userParam` 保存，不能当成标准 collision energy 被下游解释。activation 仅对已知 accession 写精确 PSI-MS 名称，未知 accession 拒绝；未获得厂商映射前不擅自归一化为 CID。
5. **真实 monitoring**：level=2 不自动等价于碎裂，缺 precursor 的真实 monitoring 数据需要单独的 mzML 表达策略，不能靠补假 precursor 通过转换。

## 4. 正向契约锚点

- 模型：`test_model_has_first_class_isolation_window`、`test_model_has_first_class_collision_energy_and_activation`
- reader：`test_rainbow_reader_maps_precursor_semantics`、`test_openaraw_reader_promotes_isolation_and_collision_energy`
- mzML：`test_isolation_window_is_emitted_in_mzml`、`test_ms2_without_precursor_mz_is_rejected_loudly`、`test_mzml_precursor_contract_pyteomics_readback`
- MGF：`test_mgf_carries_isolation_window_and_collision_energy`
- CLI：`test_cli_info_reports_ms_level_and_precursor_summary`
- manifest：`test_manifest_captures_ms_level_and_precursor_reference`

这些测试使用合成记录或明确标注的真实 MS1/monitoring 参考，不是外部真实 MS/MS 科学验证。

## 5. 下一步科学验收条件

1. 获取权利清晰、带真实 precursor 列表和碎裂方法的 Agilent DDA/靶向 MS/MS `.d` 样本。
2. 在 manifest 钉扫描级 precursor m/z、charge、isolation、CE、activation 和采集模式。
3. 用第二独立后端或厂商导出参考逐项对拍，并记录缺失/不一致，而非只验证同 writer/reader 往返。
4. 对 pyteomics 回读 mzML 的 isolationWindow、selectedIon 和 activation 做独立断言。
5. 在 Linux 与 macOS 各跑同一真实样本；未运行平台不得标为通过。

## 6. 规范与实现依据

- mzML isolation window：`MS:1000827` target、`MS:1000828` lower offset、`MS:1000829` upper offset。
- selected ion / charge：`MS:1000744` / `MS:1000041`；activation / collision energy：`MS:1000044` / `MS:1000045`。
- PSI-MS CV：https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo
- 活化与碰撞能独立红队：[`MS2_ACTIVATION_SEMANTICS_REDTEAM.md`](MS2_ACTIVATION_SEMANTICS_REDTEAM.md)。
- 代码：`models.py`、`masshunter_rainbow.py`、`masshunter_openaraw.py`、`writers/mzml.py`、`writers/text.py`、`cli.py`。
- 真实样本证据：`tests/golden_manifest.json`、`artifacts/verification/all_real_samples.json`。
