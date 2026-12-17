# MS2 / Precursor 语义差距分析（只读审计）

日期：2026-12-17
范围：reader `RawSpectrum` 契约、mzML writer、manifest / CLI 对 **MS level、precursor m/z、precursor charge、isolation window（隔离窗口）、collision energy（碰撞能）** 五个语义字段的当前支持情况。
本文件是下一阶段的差距与最小合成契约，**不重复 MS1 既有审计**；未改动任何 `src/` 文件，未产生 commit。

配套测试：`tests/test_ms2_precursor_contract_redteam.py`。其中 `test_*` 锁定当前成立的行为，`test_gap_*` 编码下一阶段应满足的最小契约；未实现的缺口以普通失败呈现，没有 `xfail` / `skip` 隐藏。

## 1. 结论先行

1. **模型层只把 `ms_level`、`precursor_mz`、`precursor_charge` 作为一等字段**；隔离窗口（target m/z / lower offset / upper offset）、碰撞能、活化方式（activation method）都没有模型字段，只能挂在自由形态的 `metadata` 上。
2. **三个 reader 的映射不一致**：
   - ChemStation reader 硬编码 `ms_level=1`，从不解析前体；
   - OpenARaw reader 映射 ms_level / precursor m/z / charge，但隔离宽度、碰撞能、活化方式只进 `metadata["precursor"]`；
   - rainbow 兜底 reader 映射 ms_level 与 precursor m/z，但 **charge 被硬编码为 `None`**，隔离窗口完全未读。
3. **mzML writer** 能回写 ms level、前体 m/z、电荷，以及从 metadata 取到的碰撞能；**完全没有 `<isolationWindow>` 元素**；`ms_level>=2` 但无前体 m/z 时不输出任何 precursor 选择块。
4. **文本方言（MS1/MS2、MGF、MSP、CSV）** 不带隔离窗口与碰撞能；MS2 writer 强制 `ms_level>=2`，MS1 writer 强制 `ms_level==1`；MGF/MSP 的前体字段按 ms level 门控。
5. **CLI 与 manifest 不承载 MS/MS 语义**：`info` 不输出 level 分布或前体计数；golden manifest 的参考值只钉扫描数 / RT / TIC，没有 ms_level 分布、前体、隔离窗口或碰撞能参考。
6. **真实语料中没有任何经过独立回读验证的 MS/MS 样本**：所有现存 MS2 / 前体往返证据都来自合成谱。唯一被打上 vendor `MSLevel=2` 标签的样本（silver，ICP-MS 监测通道）没有前体 m/z、电荷、隔离窗口或碰撞能，**不能当作 MS/MS 支持证据**。

## 2. 字段支持矩阵

图例：✅ 一等字段/路径已实现并可回读；🟡 仅存于自由形态 `metadata`，无模型契约；❌ 未实现；— 不适用。

| 层级 | 组件 | ms_level | precursor m/z | precursor charge | isolation window | collision energy |
| --- | --- | --- | --- | --- | --- | --- |
| 模型 | `models.Spectrum` | ✅ | ✅ | ✅ | ❌ 无字段 | ❌ 无字段 |
| reader | ChemStation `.ms` | ❌ 硬编码 1 | ❌ 恒为 None | ❌ 恒为 None | ❌ | ❌ |
| reader | MassHunter OpenARaw | ✅ 后端映射 | ✅ 后端映射 | ✅ 后端映射 | 🟡 `metadata["precursor"]["isolation_width"]` | 🟡 `metadata["precursor"]["collision_energies"]` |
| reader | MassHunter rainbow 兜底 | ✅ 后端映射 | ✅ 后端映射 | ❌ 硬编码 None | ❌ 未读 | 🟡 `metadata["collision_energy"]` |
| writer | mzML | ✅ `MS:1000511` | ✅ `MS:1000744` | ✅ `MS:1000041` | ❌ 无 `isolationWindow` | 🟡 仅从 metadata 取 `MS:1000045` |
| writer | MS2 文本方言 | ✅ 强制 ≥2 | ✅ `S` 行 | 🟡 `Z` 行（双字段齐备才写） | ❌ | ❌ |
| writer | MGF | ✅ `MSLEVEL` | ✅ `PEPMASS`（≥2 门控） | ✅ `CHARGE`（≥2 门控） | ❌ | ❌ |
| writer | MSP | ✅ | ✅ `PrecursorMZ:`（≥2 门控） | ✅ `Charge:`（≥2 门控） | ❌ | ❌ |
| writer | CSV | ✅ 列 | ✅ 列 | ✅ 列 | ❌ | ❌ |
| CLI | `info` / `convert` | ❌ 不汇总、不过滤 | ❌ | ❌ | ❌ | ❌ |
| manifest | golden 参考记录 | ❌ 未钉参考值 | ❌ | ❌ | ❌ | ❌ |

### 2.1 模型契约现状

`src/agilent_raw/models.py`

- 一等字段：`ms_level: int = 1`（L97）、`precursor_mz: float | None`（L100）、`precursor_charge: int | None`（L101）。
- 校验：`ms_level` 必须为正整数（L121–122）；`precursor_mz` 可选有限非负浮点（L127）；`precursor_charge` 可选正整数（L128–130）。
- 缺口：没有 `isolation_target_mz` / `isolation_lower_offset` / `isolation_upper_offset` / `isolation_width`，没有 `collision_energy` / `activation_method` / `precursor_intensity`。这些只能写进 `metadata`，writer 与下游无法按字段契约消费。

### 2.2 Reader 现状

**ChemStation `readers/chemstation_ms.py`**

- 谱图构造处 `ms_level=1` 硬编码（L642），未传任何前体字段；段头布局证据（模块 docstring）只有 Scan / SIM 扫描类型码（`1`=Scan，`3`=SIM），段头内无前体 m/z、电荷、隔离窗口或碰撞能字段。
- SIM（选择离子监测）是监测模式，**不等同于 MS/MS 碎裂**，不能凭扫描类型宣称 MS2。

**OpenARaw `readers/masshunter_openaraw.py`**

- ms_level 来自后端记录（L328–332、L375）；precursor m/z 取 `selected_mz` 或 `target_mz`，charge 转 int（L154–185、L378–379）。
- `isolation_width`、`activation`、`analyzer`、`ccs`、`collision_energies` 只复制进 `metadata["precursor"]`（L169–185）；模型上没有对应字段。后端未暴露独立的 lower / upper offset，目前只有一个合并宽度。

**rainbow 兜底 `readers/masshunter_rainbow.py`**

- ms_level 映射自扫描表（L676、L714）；precursor m/z 映射（L681–683、L717）；**`precursor_charge=None` 硬编码（L718）**，后端扫描表即使带电荷也不会被提升到模型。
- `collision_energy` 进 per-scan metadata（L695–697）；隔离窗口字段未读取。

### 2.3 mzML writer 现状

`src/agilent_raw/writers/mzml.py`

- ms level：`MS:1000511` 写出（L522）；`MS:1000579`（MS1）/ `MS:1000580`（MSn）按 level 选择（L523）。
- 前体块条件：`ms_level >= 2 and precursor_mz is not None`（L589）；`selectedIonList` 内写 `MS:1000744` selected ion m/z（L598–602）与 `MS:1000041` charge state（L604–607）。
- activation：父项 `MS:1000044` 恒写；具体活化方式与 `MS:1000045` collision energy 来自 `metadata["precursor"]` 的 `activation` / `collision_energy` / `collision_energies[0].value`，回退到谱图级 metadata `collision_energy`（L422–471）。
- 缺口：
  - **没有 `<isolationWindow>`**，未发 `MS:1000827`（隔离窗口目标 m/z）、`MS:1000828`（lower offset）、`MS:1000829`（upper offset）。
  - MS2 谱缺少前体 m/z 时，整个 `precursorList` 被跳过（L589），输出一条没有前体引用的 MSn 谱，writer 不报警。
  - 碰撞能只走 metadata；模型层无字段，调用方无法按契约传入。

### 2.4 文本 writer 现状

`src/agilent_raw/writers/text.py`

- 级别门控：MS2 writer 要求 `ms_level >= 2`（L369–373）；MS1 writer 要求 `ms_level == 1`（L374–378）。
- MS2 `Z` 行仅在电荷与前体 m/z 双字段齐备时写出（L341–348）；`D`（电荷相关中性丢失）无模型来源，不写。
- MGF `PEPMASS` / `CHARGE` 仅在 `ms_level >= 2` 时写（L498–502）；MS1 残留的模型前体字段不会泄漏进块。MSP `PrecursorMZ:` / `Charge:` 同样按级别门控（L556–560）。
- CSV 列含 `ms_level`、`precursor_mz`、`precursor_charge`（L114–118）。
- 缺口：所有方言都不转译隔离窗口、碰撞能、活化方式（模块 docstring L37–39 已声明此限制）；前体强度也不在模型上。

### 2.5 CLI 与 manifest 现状

**CLI `src/agilent_raw/cli.py`**

- 格式注册表把 `mzml / ms1 / ms2 / mgf / msp / csv` 标为 `spectra`，`abf` 为 `chromatogram`（L52–91）。
- `cmd_info`（L319–352）只输出 source / format / instrument / acquisition time / scan count / 色谱通道与 metadata extra；**没有 ms level 分布，没有前体 / 电荷 / 隔离 / 碰撞能汇总**。
- `convert` 把整条谱流交给 writer，没有按 ms level 筛选的 reader/writer 选项。

**Manifest `tests/golden_manifest.json`**

- 参考记录钉扫描数、RT 区间、TIC、峰数等；**没有任何 `ms_level` / `precursor_mz` / `precursor_charge` / `isolation_width` / `collision_energy` 参考键**（静态扫描零命中）。reader 输出的 MS/MS 语义没有可比对的基线。

## 3. 真实样本状态：哪些没有 MS2，不能宣称支持

证据来源：`artifacts/verification/all_real_samples.json`（2026-12-17 捕获，rainbow 1.10.0 参考），叠加本阶段对 `tests/fixtures/` 已提交切片的直接打开探测。证据记录本身**不采集任何前体字段**；下表前体列均为 0。

| 样本 | 家族 / 后端 | 扫描数 | ms level | 前体 m/z | 电荷 | 判定 |
| --- | --- | --- | --- | --- | --- | --- |
| orange-chemstation-ms | ChemStation LC full-scan | 469 | [1] | 0 | 0 | 纯 MS1，无 MS2 |
| yellow-chemstation-gc-ms | ChemStation GC Scan/SIM | 2616 | [1] | 0 | 0 | Scan/SIM 监测，非 MS/MS |
| green-chemstation-multi-ms | ChemStation 多 `.ms` 轨迹 | 587680 | [1] | 0 | 0 | 纯 MS1（大样本，默认不跑） |
| amber-masshunter-profile | MassHunter Q-TOF profile 切片 | 500 | [1] | 0 | 0 | 纯 MS1；metadata 中 `collision_energy=0.0` 是占位值，不是碎裂能 |
| cyan-masshunter-profile | Q-TOF profile 切片 | 3 | [1] | 0 | 0 | 纯 MS1 |
| magenta-masshunter-profile | Q-TOF profile 切片 | 3 | [1] | 0 | 0 | 纯 MS1；OpenARaw 拒其 LZF 段 |
| copper-masshunter-centroid | MassHunter centroid + profile | 4 | [1] | 0 | 0 | 纯 MS1；CE 占位 0.0 |
| gold-masshunter-centroid | MassHunter centroid + profile | 3 | [1] | 0 | 0 | 纯 MS1；CE 占位 0.0 |
| silver-masshunter-icpms | Agilent 8900 ICP-MS 监测通道 | 1861 | [2] | 0 | 0 | **vendor level=2 标签，但无前体身份；ICP-MS 监测，不是碎裂 MS/MS** |
| bronze-masshunter-dad | DAD UV 包 | 0 | [] | — | — | 无 MS 谱 |
| brown-chemstation-uv | UV 包 | 0 | [] | — | — | 无 MS 谱 |
| pink-chemstation-uv | DAD 包 | 0 | [] | — | — | 无 MS 谱 |
| red-chemstation-uv-cad | DAD / CAD 包 | 0 | [] | — | — | 无 MS 谱 |

### 3.1 必须收敛的对外口径

- **不能宣称“已支持 MS/MS 解析 / 前体定性”**：语料里没有带前体 m/z + 电荷 + 隔离窗口 + 碰撞能的真实碎裂样本；现存 MS2 往返记录来自合成谱（见 `docs/MZML_PORTABILITY_AUDIT.md` 的 S2 / S4）。
- **silver 不能作为 MS2 支持证据**：`docs/CEO_ACCEPTANCE.md` 中“silver 的 MS2 由 pyteomics.ms2 独立读回 1,861 谱”只是按 level 标签走 MS2 方言回读；该样本没有前体选择、电荷、隔离窗口或碰撞能，本质是 ICP-MS 双通道监测。引用该记录时只能说“level=2 标签的监测通道可被文本方言回读”，不能说“MS/MS 前体链路已验证”。
- `docs/FORMAT_SUPPORT.md` MassHunter 行的“MS1 / MS2 谱图、前体 m/z 与电荷”应理解为**模型与写出路径预留了字段**，不是真实语料已验证；rainbow 路径下电荷当前恒为 None。
- 已提交切片是完整采集的缩减窗口；即使将来加入 MS/MS 夹具，也必须先在 manifest 中钉前体参考值并通过独立回读，才能把对应样本计入 MS/MS 覆盖。

## 4. 下一阶段最小合成契约（建议，不在本次落地）

### 4.1 模型

在 `Spectrum` 上增加可选一等字段（或独立 `Precursor` 值对象），并给出校验：

- `isolation_target_mz: float | None`（非负）
- `isolation_lower_offset: float | None`、`isolation_upper_offset: float | None`（非负，单位 Da）
- `collision_energy: float | None`（有限；允许多能量列表时保留 `collision_energies`）
- `activation_method: str | None`（优先 PSI-MS accession，如 `MS:1000133` CID）
- `precursor_intensity: float | None`（可选）

保留 `metadata` 承载厂商私有字段，但上述语义不再只走 metadata。

### 4.2 Reader

- OpenARaw：把隔离目标 / 上下偏移、碰撞能、活化方式映射到新模型字段；补充后端字段缺失时的 `None` 边界。
- rainbow：从扫描表映射电荷（去掉 L718 的 `None` 硬编码）；读取隔离窗口与碰撞能并落到模型字段。
- ChemStation：维持 MS1 / SIM 语义；若将来遇到带碎裂段头的变体，再单独建模，不把 SIM 当 MS2。
- 校验边界：`ms_level>=2` 但前体身份缺失时，reader 应在 metadata 中显式标记 `precursor_incomplete`，而不是静默补默认值。

### 4.3 Writer

- mzML：在 `<precursor>` 内输出 `<isolationWindow>`，挂 `MS:1000827` / `MS:1000828` / `MS:1000829`；碰撞能从模型字段读取，metadata 作为回退。
- MS2 缺前体 m/z 的谱：要么拒绝并报 `FormatError`，要么输出显式空的 precursor 选择并标记不完整；不能无声写成无前体引用的 MSn。
- MGF：在模型提供碰撞能时补 `COLLISION=`（或方言等价字段）；MS2 / MSP 视需要补隔离窗口说明。
- 级别门控保持不变：MS1 writer 拒绝 MS2，MS2 writer 拒绝 MS1。

### 4.4 CLI / manifest / 语料

- `info` 输出 ms level 分布（如 `MS1: n, MS2: m`）、带前体的谱数、电荷 / 隔离 / 碰撞能可用情况。
- manifest 参考记录为 MS/MS 夹具钉 `ms_levels`、precursor m/z、charge、隔离窗口、碰撞能基线；reader 回读逐项比对。
- 取得一个真实 DDA / 靶向 MS/MS 包（带前体列表与碎裂方法）之前，对外材料保持“字段预留、未实测 MS/MS”的措辞。

## 5. 测试锚点映射

`tests/test_ms2_precursor_contract_redteam.py` 中各缺口对应的失败锚点（当前为普通失败，实现落地后应转绿）：

| 缺口 | 锚点测试 |
| --- | --- |
| 模型无隔离窗口字段 | `test_gap_model_has_no_first_class_isolation_window` |
| 模型无碰撞能 / 活化方式字段 | `test_gap_model_has_no_first_class_collision_energy_or_activation` |
| rainbow 不映射电荷 | `test_gap_rainbow_reader_does_not_map_precursor_charge` |
| reader 不把隔离 / 碰撞能提升到模型 | `test_gap_readers_do_not_promote_isolation_or_ce_to_the_model` |
| mzML 不输出 isolationWindow | `test_gap_isolation_window_is_not_emitted_in_mzml` |
| MS2 无前体身份时无声输出 MSn | `test_gap_ms2_without_precursor_mz_emits_no_precursor_selection` |
| 文本方言丢弃隔离 / 碰撞能 | `test_gap_text_dialects_carry_no_isolation_window_or_ce` |
| CLI info 无 level / 前体汇总 | `test_gap_cli_info_reports_no_ms_level_or_precursor_summary` |
| manifest 无 MS/MS 参考基线 | `test_gap_manifest_captures_no_ms_level_precursor_reference` |

已通过的行为锚点：模型字段校验、已提交夹具无前体、ChemStation 纯 MS1、MS2 前体 m/z / 电荷 mzML 往返、metadata 碰撞能往返、MS1 不发前体块、MS1 占位 0.0 碰撞能不写成 activation、文本 writer 级别互斥、MGF 前体级别门控、CSV 前体列、既有证据未采集前体字段、silver 为监测而非碎裂。

## 6. 证据与出处

- 源码：`src/agilent_raw/models.py`、`src/agilent_raw/readers/chemstation_ms.py`、`src/agilent_raw/readers/masshunter_openaraw.py`、`src/agilent_raw/readers/masshunter_rainbow.py`、`src/agilent_raw/writers/mzml.py`、`src/agilent_raw/writers/text.py`、`src/agilent_raw/cli.py`、`src/agilent_raw/registry.py`。
- 既有证据：`artifacts/verification/all_real_samples.json`、`tests/golden_manifest.json`。
- mzML 1.1.0 schema 与 CV：隔离窗口术语 `MS:1000827` / `MS:1000828` / `MS:1000829`，前体 `MS:1000744` / `MS:1000041`，活化 `MS:1000044`，碰撞能 `MS:1000045`；本体见 https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo 。
- 本审计未执行任何厂商二进制，未下载外部样本；只读了仓库内已提交切片与既有证据 JSON。
