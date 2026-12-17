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
| MassHunter AcqData | `.d/AcqData/`：`MSScan.bin` 索引 + `MSProfile.bin`（HRMS profile）/ `MSPeak.bin`（centroid / MRM） | OpenARaw wheel 优先，rainbow-api 兜底（`auto` / `openaraw` / `rainbow`） | `ms_level`、极性、profile / centroid 标记、原生元数据；模型预留 `precursor_mz` / `precursor_charge` 字段（rainbow 兜底路径电荷恒为 `None`）；隔离窗口、碰撞能、活化方式仅作 metadata 透传，无一等字段 | 已实现；组件测试覆盖；amber.D 有逐点一致与 mzML 往返的记录性证据；**MS/MS 前体链路未经真实样本实测**——真实语料中没有带前体 m/z / 电荷 / 隔离窗口 / 碰撞能的独立碎裂样本；部分 centroid / profile 样本的参考值比对当前未通过 |
| 辅助色谱通道 | `.d` 包内 `.ch` / `.uv` 等非 MS 文件 | rainbow-api | UV/DAD、FLD、FID、CAD、ELSD、RID 通道；时间、强度、波长、厂商检测器标签 | 已实现；组件测试覆盖。CAD / ELSD / RID 在共享模型中归为 `other`，厂商原标签保留在 `metadata` |

### 读取侧已知限制

- OpenARaw 2.0.0 不覆盖全部 profile stride / LZF 压缩变体；此类文件由 rainbow 兜底，两者都不可解码时抛出聚合错误，不返回空采集。
- LZF 压缩的 `MSProfile.bin` 需要 python-lzf（`lzf` extra）。缺该依赖时 profile 通道降级、保留 centroid 通道；两类通道都不可用时抛 `DependencyError`。
- 入库夹具是真实采集的缩减切片 / 质量窗口，不是完整原始运行；通过这些夹具不等于覆盖所有仪器与固件版本。
- 辅助读取器不生成 m/z 数组；纯辅助包 `iter_spectra()` 为空。

### MS2 / 前体语义口径（发布边界）

- **字段预留不等于实测支持。** 模型与写出路径预留了 `ms_level`、`precursor_mz`、`precursor_charge`；隔离窗口（target m/z / lower / upper offset）、碰撞能、活化方式没有模型一等字段，只能进入自由形态 `metadata`。这些字段在真实采集上的字段级一致性尚未对拍。
- **真实语料没有独立 MS/MS 样本。** 已提交与在证据 JSON 中登记的 MS 样本均为 MS1（含 GC Scan/SIM、ICP-MS 监测通道）；现存 MS2 / 前体往返证据全部来自仓库内合成谱（见 `docs/MZML_PORTABILITY_AUDIT.md` 的 S2 / S4）。在取得权属清晰的碎裂 MS/MS 样本并完成字段级回读比对前，不得表述为“已验证 MS/MS 解析 / 前体定性”。
- **silver 只是 level=2 标签方言，不是 MS/MS 证据。** `silver-masshunter-icpms` 是 Agilent 8900 ICP-MS 两个监测 m/z 通道；vendor `MSLevel=2` 仅被文本方言按 MS2 回读，样本本身没有前体 m/z、电荷、隔离窗口或碰撞能证据，不计入 MS/MS 覆盖。
- 完整字段支持矩阵、缺口清单与下一阶段最小契约见 [docs/MS2_PRECURSOR_GAP.md](MS2_PRECURSOR_GAP.md)。

## 输出格式（写出）

| 输出 | 适用数据 | 携带内容 | 主要限制 | 状态 |
| --- | --- | --- | --- | --- |
| mzML 1.1.0 | 质谱谱图 | 非索引文档，逐条谱图流式写出；PSI-MS 命名空间与 CV 术语；m/z / 强度按 32 或 64 位小端浮点编码，可选 zlib 压缩后 base64；保留时间以秒标注；前体 m/z（`MS:1000744`）与电荷（`MS:1000041`）按模型字段写出，碰撞能（`MS:1000045`）从 metadata 取 | 该写入器只承载谱图，不导出色谱图；**不输出前体隔离窗口 `<isolationWindow>`**（无 target / lower / upper offset CV）；MS2 谱缺前体 m/z 时不产生 precursor 选择块 | 已实现；组件测试覆盖（前体 / 电荷 / 碰撞能往返仅在合成谱上验证）；amber.D 往返有记录性实测证据；真实 MS/MS 未实测 |
| MS1 | MS1 峰表 | McDonald 2004 统一文本格式，`H` / `S` / `I` / 峰行 | 无受控词表；无 profile / centroid 字段；不转译扫描窗口、隔离宽度、活化方式、碰撞能、离子迁移 / CCS、逐峰电荷 / S/N，也不含色谱图 | 已实现；组件测试覆盖 |
| MS2 | MS2 峰表（级别 ≥2） | 同 MS1 方言，另加 `Z` / `D` 行 | `Z` 行第二字段用观测前体 m/z（模型无预测质子化母质量）；`D`（电荷相关中性丢失）无模型来源，不写出；不带隔离窗口与碰撞能 | 已实现；组件测试覆盖（合成谱）；真实 MS/MS 样本未实测 |
| MGF | MS2 峰列表（级别 ≥2） | `BEGIN IONS` / `PEPMASS` / `CHARGE` 块；`RTINSECONDS` 写秒；前体字段按 ms level 门控，MS1 不写 `PEPMASS` / `CHARGE` | 极性无标准参数；profile / centroid 无法表达；前体强度、隔离窗口、碰撞能不在模型上 | 已实现；组件测试覆盖（合成谱）；真实 MS/MS 样本未实测 |
| MSP | NIST 谱库条目 | `Name:` / `PrecursorMZ:` / `Charge:` / `Num Peaks:` 头与峰行，条目间空行分隔；前体字段按 ms level 门控 | 无标准保留时间字段；`RetentionTime:` 以秒作为非标准扩展写出；`Ion_mode:` 为自由文本；不带隔离窗口与碰撞能 | 已实现；组件测试覆盖（合成谱）；真实 MS/MS 样本未实测 |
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

✅ = 写入器路径已实现并有组件测试；矩阵里的 MS2 / MGF / MSP ✅ 表示该文本方言写出路径可用，**不代表 MS/MS 前体语义已在真实采集上实测**（见上文“MS2 / 前体语义口径”）。“派生 TIC（网格合规时）”表示仅在时间网格通过等间隔检查时可写；`—` = 该数据类型不进入此输出格式。

## 明确不支持

- 未在上表出现的厂商格式（其他 vendor 原始目录、色谱工作站自有二进制等）。
- 谱图 → ABF、任意文件 → 任意文件的通用互转。
- ABF2 写出。
- 在本工具内完成谱图解析、定性定量、对齐、重采样等分析后处理。
- Windows 平台运行支持（契约平台为 Linux / macOS）。
