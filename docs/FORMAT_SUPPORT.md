# 格式支持矩阵

本文件只列本工具实际实现的输入与输出。未列出的格式不在承诺范围内，**不提供任意格式互转**。

## 状态标注

| 标注 | 含义 |
| --- | --- |
| 已实现 | 源码、API / CLI 入口存在 |
| 组件测试 | 仓库内自动化用例覆盖该路径 |
| 记录性实测 | 对真实采集做过独立比对，证据留存于 `artifacts/verification/` |
| 待验 | 流程或样本已配置，但本环境尚未实际通过 / 尚未执行 |

各路径的当前未通过项与复现方式见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。

## 输入格式（读取）

| 输入 | 典型位置 | 读取后端 | 覆盖内容 | 状态 |
| --- | --- | --- | --- | --- |
| ChemStation legacy GC/LC-MSD | `data.ms`、`MSD1.MS`，或 `.d` 包内同名二进制 | 纯 Python + NumPy 自研解码（不依赖厂商 DLL） | 全扫描 / SIM 的 m/z–强度峰表、保留时间、TIC | 已实现；组件测试覆盖；入库 orange.D 切片；与 rainbow 参考值的全量比对仍有未通过项 |
| MassHunter AcqData | `.d/AcqData/`：`MSScan.bin` 索引 + `MSProfile.bin`（HRMS profile）/ `MSPeak.bin`（centroid / MRM） | OpenARaw wheel 优先，rainbow-api 兜底（`auto` / `openaraw` / `rainbow`）；窄范围 MSScan 语义补充 | `ms_level`、极性、profile / centroid 标记、原生元数据；`precursor_mz` / `precursor_charge`、`parent_scan_id`、isolation target/lower/upper/width、CE/单位与 activation 为一等可选字段；缺失保持 `None`；唯一 AutoMS2 ramp 且逐谱公式匹配时可标 CE 源单位 V | 已实现；组件测试覆盖；amber.D 有逐点一致与 mzML 往返证据；PRIDE PXD030293 Sample19 真实 Q-TOF 在 Linux 上完成 4,616 谱、500 张 MS2 与 PRIDE MGF 对拍及 mzML 独立回读，500/500 CE 标为经公式验证的 V，500/500 ChargeState 与 PRIDE 一致、500/500 DDScanID 链接到更早 MS1；完整 isolation、activation、跨样本 CE 单位和 macOS 仍未闭合；当前精确 220-byte Q-TOF 布局已由适配器的临时 XSD 规范化实现 rainbow 兼容读取，并与 OpenARaw/PRIDE 对拍，其他布局不外推 |
| 辅助色谱通道 | `.d` 包内 `.ch` / `.uv` 等非 MS 文件 | rainbow-api | UV/DAD、FLD、FID、CAD、ELSD、RID 通道；时间、强度、波长、厂商检测器标签 | 已实现；组件测试覆盖。CAD / ELSD / RID 在共享模型中归为 `other`，厂商原标签保留在 `metadata` |

### 读取侧已知限制

- OpenARaw 2.0.0 不覆盖全部 profile stride / LZF 压缩变体；此类文件由 rainbow 兜底，两者都不可解码时抛出聚合错误，不返回空采集。
- LZF 压缩的 `MSProfile.bin` 需要 python-lzf（`lzf` extra）。缺该依赖时 profile 通道降级、保留 centroid 通道；两类通道都不可用时抛 `DependencyError`。
- 入库夹具是真实采集的缩减切片 / 质量窗口，不是完整原始运行；通过这些夹具不等于覆盖所有仪器与固件版本。
- 辅助读取器不生成 m/z 数组；纯辅助包 `iter_spectra()` 为空。

### MS2 / 前体语义口径（发布边界）

- **一等字段与实测范围分开。** 模型已有 `ms_level`、precursor m/z/charge、`parent_scan_id`、isolation target/lower/upper/width、CE/单位与 activation 可选字段。PRIDE PXD030293 Sample19 在 Linux 上实测为 4,116 MS1 + 500 MS2；500 个 MS2 的 precursor target 与 CE 数值已读出，峰表和 RT 已与同项目独立 MGF 对拍。
- **charge 与父扫描只从原始 MSScan 补充，不从 MGF 反填。** 对精确 XSD 字段签名、224-byte schema 与实际 220-byte 几何相符的记录，校验缺失的 `NumOfActualsPerScan`、ScanID/ScanTime/MSLevel、MSPeak 块边界以及 OpenARaw scan_number/MS level 后，读取 `ChargeState` 与 `DDScanID`。Sample19 的 500/500 charge 与 PRIDE 独立参考一致，500/500 DDScanID 均指向更早的 MS1；mzML 写为标准 charge state 和 precursor `spectrumRef`。不匹配此窄布局的变体保持未知或明确拒绝矛盾记录。
- **Rainbow 当前窄布局兼容已实测。** 上游 1.10 会把 220-byte 实际记录误选为 352-byte；适配器只在完整字段签名和几何精确匹配时生成临时 XSD，省略实际未写入的 `NumOfActualsPerScan`，其他文件只读链接且原始采集不变。后端扫描数、逐谱 RT、MS level 与峰数均和原始 MSScan 对齐后才放行。Sample19 的 rainbow 路径已与 OpenARaw/PRIDE 及 mzML 回读对拍；其他 stride/schema 继续不猜测。
- **真实 MS/MS 仍有明确缺口。** lower/upper offset 和 activation 未解出；500 个 CE 已用唯一 ramp 公式逐谱验证为源单位 V，但 V 不冒充标准 eV，公式缺失、歧义或不匹配时保持未知。macOS 未实跑，其他仪器/固件变体不能由单一样本外推。
- **silver 只是 level=2 标签方言，不是 MS/MS 证据。** `silver-masshunter-icpms` 是 Agilent 8900 ICP-MS 两个监测 m/z 通道；vendor `MSLevel=2` 仅被文本方言按 MS2 回读，样本本身没有前体 m/z、电荷、隔离窗口或碰撞能证据，不计入 MS/MS 覆盖。
- 完整字段支持矩阵、真实数字与剩余验收条件见 [docs/MS2_PRECURSOR_GAP.md](MS2_PRECURSOR_GAP.md)。

## 输出格式（写出）

| 输出 | 适用数据 | 携带内容 | 主要限制 | 状态 |
| --- | --- | --- | --- | --- |
| mzML 1.1.0 | 质谱谱图 | 非索引文档，逐条谱图流式写出；PSI-MS 命名空间与 CV 术语；m/z / 强度按 32 或 64 位小端浮点编码，可选 zlib 压缩后 base64；保留时间以秒标注；前体 m/z、电荷、isolation target/offset、CE 与 activation 按已解码字段写出 | 只承载谱图，不导出色谱图；isolation target 可单独存在，lower/upper 必须成对；MSn 缺 precursor m/z 拒绝；只有显式 eV 才写标准 CE，未知或非 eV 来源单位用扩展 `userParam` | 已实现；组件测试覆盖；amber.D 与真实 PXD030293 Sample19 有 pyteomics 独立回读，后者 4,616 谱、58,753 峰逐值一致，macOS 未实跑 |
| MS1 | MS1 峰表 | McDonald 2004 统一文本格式，`H` / `S` / `I` / 峰行；`convert()` 从混合采集筛选 MS1 | 无受控词表；不转译隔离/活化/CE 等完整前体语义；文本按既定精度舍入，不称无损 | 已实现；组件测试覆盖；真实 Sample19 筛出 4,116 谱、18,503 峰，pyteomics 回读通过 |
| MS2 | MS2 峰表（级别 ≥2） | 同 MS1 方言，另加 `Z` 行；`convert()` 从混合采集筛选 MS/MS | `Z` 行第二字段用观测前体 m/z；`D` 无模型来源，不写出；不带完整隔离/活化/CE 语义；文本有舍入 | 已实现；组件测试覆盖；真实 Sample19 筛出 500 谱、40,250 峰，pyteomics 回读通过 |
| MGF | MS1/MS2 峰列表 | `BEGIN IONS` / `PEPMASS` / `CHARGE` 块；`RTINSECONDS` 写秒；MS/MS 可写 CE、activation 与 `ISOLATION_*` 扩展键 | 极性无标准参数；profile / centroid 无法表达；扩展键不冒充统一 MGF 标准；target 可单独存在，lower/upper 成对；文本有舍入 | 已实现；组件测试覆盖；真实 Sample19 写出 4,616 块（其中 500 MS2），pyteomics 回读通过，并与 PRIDE 独立 MGF 完成 500 MS2 对拍 |
| MSP | NIST 谱库条目 | `Name:` / `PrecursorMZ:` / `Charge:` / `Num Peaks:` 头与峰行，条目间空行分隔；前体字段按 ms level 门控 | 无标准保留时间字段；`RetentionTime:` 以秒作为非标准扩展写出；`Ion_mode:` 为自由文本；不带完整隔离/活化/CE 语义；文本有舍入 | 已实现；组件测试覆盖；真实 Sample19 写出 4,616 条目、58,753 峰，结构回读通过 |
| CSV | 质谱峰表 | 长表，每个峰一行，列名显式标注 `retention_time_sec` | 返回值是写出的**峰点数**，不是谱图数 | 已实现；组件测试覆盖 |
| ABF1 | 色谱通道 / 派生 TIC | 每个色谱图一个 ADC 通道；gap-free 连续采集、单 episode、16 位有符号整数；通道单位按类型默认（TIC/BPC/XIC/FLD/other→counts，UV→mAU，FID→pA） | 仅 ABF1；**ABF2 不写**；最多 16 通道；所有通道必须共享同一严格递增、等间隔的时间网格；谱图一律拒绝 | 已实现；组件测试覆盖 |

### ABF 特别说明

- ABF 是电生理多通道时间序列容器，**没有可变长度的 m/z–强度谱图表示**。谱图转 ABF 会被 `UnsupportedFormatError` 明确拒绝；谱图的无损容器是 mzML。
- 非等间隔时间网格、通道间网格不一致、单样本轨迹、超过 16 通道、采样率与网格推算值矛盾：均抛 `FormatError`，不插值、不降级伪成功。
- 没有原生色谱通道时，转换流程可由谱图派生一条 TIC；该 TIC 的扫描时间网格仍须通过上述等间隔检查，否则拒绝写出。
- 本工具不做时间轴重采样；需要均匀网格时应在上游完成重采样后再导出。

## 转换路径对照

| 输入 ↓ / 输出 → | mzML | MS1 | MS2 | MGF | MSP | CSV | ABF1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ChemStation `.ms` / `MSD1.MS` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 派生 TIC（网格合规时） |
| MassHunter `.d/AcqData` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 原生通道或派生 TIC（网格合规时） |
| 辅助 `.ch` 色谱通道 | — | — | — | — | — | — | ✅ |

✅ = 写入器路径已实现并有组件测试；真实 PXD030293 Sample19 的六格式 Linux 实测范围见上文，✅ **不代表所有 Agilent MS/MS 变体、电荷、完整前体语义或 macOS 均已实测**。“派生 TIC（网格合规时）”表示仅在时间网格通过等间隔检查时可写；`—` = 该数据类型不进入此输出格式。

## 明确不支持

- 未在上表出现的厂商格式（其他 vendor 原始目录、色谱工作站自有二进制等）。
- 谱图 → ABF、任意文件 → 任意文件的通用互转。
- ABF2 写出。
- 在本工具内完成谱图解析、定性定量、对齐、重采样等分析后处理。
- Windows 平台运行支持（契约平台为 Linux / macOS）。
