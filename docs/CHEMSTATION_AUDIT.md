# ChemStation MS 解码科学语义独立审计

- 审计日期：2026-12-17
- 审计对象：`src/agilent_raw/readers/chemstation_ms.py`（legacy Agilent ChemStation `.ms` 解码器）、目录/工厂路由 `src/agilent_raw/registry.py`
- 独立性：本审计只读取实现与既有测试，**未修改实现、未修改既有测试**；新增独立对抗测试 `tests/test_chemstation_scientific.py` 与本报告。判据由两路独立证据交叉得出：
  1. 直接解析二进制的独立字节走查（不复用解码器内部函数）；
  2. 已安装的 `rainbow-api 1.10.0` 参考解析器作为外部 oracle。
- 实测日志：`docs/evidence/chemstation_scientific_audit_20261217.log`
- 夹具来源：`tests/fixtures/orange.D`（提交入库）；`yellow.D`、`green.D` 位于仓库外样本目录（`AGILENT_RAW_SAMPLE_YELLOW` / `AGILENT_RAW_SAMPLE_ROOT` 可覆盖）。

## 1. 结论速览

| # | 议题 | 判定 | 证据状态 |
|---|------|------|----------|
| A1 | orange 首谱 m/z 输出顺序 | **保留升序输出**，不应把 golden 断言改成降序；golden“首非零峰”定义在升序轴上。m/z 与强度必须在同一置换中一起重排。 | 已实测验证（见 §3） |
| A2 | yellow 2616 构成 | 1307 条 Scan（`data.ms`）+ 1309 条 SIM（`dataSim.ms`）；两通道 RT 窗口交错，**不是重复轨迹**。 | 已实测验证（§4） |
| A3 | 通道保留策略 | 目录打开默认保留全部 `.ms` 通道；支持按 `monitoring` / `scan_types` 过滤；**不得默认丢弃 SIM**。 | 实现已具备，测试已钉住（§4） |
| A4 | 目录 / 单文件 / 多文件语义 | 显式 `.ms` 文件 = 单通道；目录 = 目录内全部 `.ms`，每通道独立出 TIC；通道身份写入谱图元数据。 | 1 / 2 / 4 通道夹具均验证（§4、§5） |
| A5 | GC / LC 计数端序 | LC 读 BE `>I` @0x116；GC 读 LE `<H` @0x142，与 rainbow 参考实现一致。**但现有 GC 夹具两端序取值相同，端序判别缺乏夹具级证据**（G6）。 | 部分验证（§5） |
| A6 | footer 索引与顺序 | footer 摘要按声明扫描数截断；偏移严格递增、RT/TIC 与段头一致才采信，否则回退顺序走查。orange 的 520 槽位中 469 条有效、51 条零填充占位。 | 已实测验证（§5） |
| A7 | RT 单位与单调性 | 契约报告**秒**；单调性在**单通道内**成立。合并流按通道拼接，跨通道边界 RT 不单调；不重排不丢弃（G2 已固化）。 | 已实测验证（§4、G2） |
| A8 | 强度公式 / m/z 网格 | 强度 = `base * 8**power`（power = 编码高 2 位）；m/z = 原始 short / 20（0.05 Da 网格）。三夹具共 44.8 万名义质量 bin，与 rainbow 逐点对比 0 个 >5% 偏差。 | 已实测验证（§2） |
| A9 | 空 / 截断 / 越界长度 | 空文件、段内截断、pair count 越界均抛 `FormatError`；声明数大于正文不伪造扫描；空 pair 谱图输出空数组；文本魔数拒绝。 | 已实测验证（§6） |

## 2. 逐点对比结果（解码器 vs rainbow 1.10.0）

名义质量 bin：m/z 按最近整数归 1 Da 桶（与 rainbow 默认 `bin_width=1.0` 一致），桶内强度求和后逐格对比。

| 夹具 / 通道 | 扫描数（本解 / rb） | RT 范围（min） | RT 最大偏差 | TIC 最大值 / 下标 | TIC 总和（本解 = rb） | 对比 bin 数 | >5% 偏差格 |
|---|---|---|---|---|---|---|---|
| orange `MSD1.MS`（LC, Scan） | 469 / 469 | 0.023667 – 2.976733 | 4.44e-16 min | 1,530,353 / idx 390 | 415,735,340 | 248,409 | 0 |
| yellow `data.ms`（GC, Scan） | 1307 / 1307 | 0.095550 – 8.493833 | 1.78e-15 min | 700,220 / idx 403 | 307,807,852 | 196,981 | 0 |
| yellow `dataSim.ms`（GC, SIM） | 1309 / 1309 | 0.093533 – 8.504667 | 1.78e-15 min | 18,409 / idx 403 | 8,924,134 | 2,618 | 0 |

补充实测：

- 三夹具每通道 RT 均非递减；扫描类型与 rainbow `scan_type` / `monitoring` 标志完全一致（orange 469 Scan；data.ms 1307 Scan；dataSim.ms 1309 SIM / monitoring=True）。
- footer 记录的仪器 TIC 与解码强度求和存在小幅差异（相对最大偏差 orange 0.04%、data.ms 0.03%、dataSim.ms 0.22%）；manifest 中的 `tic_max` / `tic_total` 取自 rainbow 行和，不是 footer TIC（见 G7）。
- `green.D` 为 magic=0 的中断采集（partial）：4 通道共 587,680 扫描；MSD1.MS 147,192 条，RT 与 rainbow 一致（最大偏差 2.84e-14 min）。

## 3. orange 排序语义判定（议题 A1）

### 3.1 实测事实

orange 首谱（RT 1.420 s，768 对）在文件中的原始顺序为**高质量到低质量降序**：

- 文件序前 5 对：1000.0/1287, 997.3/202, 993.3/570, 985.1/1016, 976.6/224
- 文件序末 5 对：152.4/6822, 152.1/9041, 151.3/2133, 151.1/2310, 150.2/3083
- 文件序首非零峰：**1000.0 / 1287**；升序轴首非零峰：**150.2 / 3083**（与 golden 期望一致）。

独立字节走查与解码器输出按 m/z 分组比对：768 对的 m/z–强度多重集合完全一致，无串列、无丢失、无重复；全谱范围内未出现重复原始 m/z（tie 未被夹具覆盖，由合成对抗测试补充）。

### 3.2 判定与建议

1. **输出轴保持升序**。PSI-MS / mzML 惯例与 rainbow 归一化后的名义轴都是升序；golden `first_scan_nonzero_peak`（最低质量端首个非零峰）只有在升序轴上才有确定语义。不应为了迁就文件存储顺序而把断言改成降序，也不应在解码器里保留降序后让上层各自排序。
2. **重排必须配对进行**。排序索引同时作用于 m/z 与强度数组；禁止对两个数组分别独立排序。稳定排序在同 m/z tie 上保持文件序。
3. **断言写法**：比较谱图时先按 m/z 排序（或直接比较分组后的多重集合），再核对配对值；不要假设“数组第 0 个就是首峰”而不看轴方向。
4. **名义标签 vs 网格原值**：rainbow 列标签是 1 Da 名义质量（150.0），ChemStation 二进制是 0.05 Da 网格原值（150.2）。二者差 0.2 Da 是分箱结果，不是解码错误；m/z 容差需覆盖该归一化偏差（manifest 已记 `bin_note`，容差 0.5 Da）。

## 4. yellow.D 多通道语义（议题 A2 / A3 / A4）

### 4.1 实测事实

| 通道 | 角色 | 扫描数 | RT 范围（min） | 峰表宽度 | 首非零峰 |
|---|---|---|---|---|---|
| `data.ms` | 全扫描 Scan | 1307 | 0.09555 – 8.49383 | 每谱 100+ 峰 | 101.0 / 1080 |
| `dataSim.ms` | 选择离子监测 SIM | 1309 | 0.09353 – 8.50467 | 每谱 2 离子 | 131.0 / 10243 |

- 合计 2616；SIM 点落在 Scan RT 区间内的比例 0.998，两通道窗口互相覆盖 → 同时采集、RT 交错，不是同一轨迹的两份拷贝。
- 通道间峰表宽度差异显著（Scan 百级峰，SIM 固定 2 离子），方法/监测离子不同，不可合并成一张峰表。
- 目录默认打开：2616 条全部保留，`channels=['data.ms','dataSim.ms']`；`monitoring=True` → 1309 SIM；`monitoring=False` → 1307 Scan；`scan_types=[3]` → 1309 SIM；`main_only=True` → 仅 1307 Scan。
- `green.D` 目录 4 个 `.MS` 通道合计 587,680 扫描，目录级多通道语义在 1 / 2 / 4 通道三种形态上均成立。

### 4.2 建议的目录 / 单文件 / 多文件语义

- **显式 `.ms` 文件路径**：只打开该文件，单通道；不推断同目录其他通道。
- **`.D` 目录路径**：枚举目录内全部 `*.ms`（大小写不敏感），默认全部保留；主标记优先级 `data.ms` → `MSD1.ms`，其余按文件名排序。
- **通道身份**：每条谱图携带来源通道名与采集模式（Scan/SIM、monitoring 标志），过滤是视图层行为，不改变底层通道集合。
- **过滤**：`monitoring`（bool）与 `scan_types`（原始码白名单，1=Scan，3=SIM）作为 reader 选项；默认不过滤。
- **色谱图**：每个通道独立出一条 TIC，`id` 带通道名；通道长度与该通道扫描数对齐。
- **交错视图（可选增强）**：若上层需要单一时间轴流，应按 RT 合并交错，并保留通道标签；当前实现按通道块拼接（见 G2）。

## 5. 二进制格式核验

### 5.1 文件头（大端，除注明外）

| 偏移 | 字段 | 实测 |
|---|---|---|
| 0x00 | 魔数 `>I` = `0x01320000`；0 = 中断采集 | 三夹具均为标准魔数；`green.D` 为 0 |
| 0x04 | 长度前缀 ASCII 类型串 | `MSD Spectral File`（LC）/ `GC / MS Data File`（GC） |
| 0x104 | footer 起始字（shorts），字节偏移 = `value*2 - 2`；0 = 无 footer | orange 1143934；yellow data.ms 831528；dataSim.ms 52892 |
| 0x10A | 头长度字（shorts），正文偏移 = `value*2 - 2`；0 → 回退 0x2F2 | orange 754；yellow 5768 |
| 0x116 | LC 扫描数 `>I` | orange 469；yellow 两文件 1307 / 1309 |
| 0x142 | GC 扫描数 `<H`（小端） | yellow 两文件 1307 / 1309（与 BE 取值相同） |

### 5.2 段布局

18 字节段头 + `n` 个 4 字节对（m/z `>H`，强度编码 `>H`）+ 10 字节段尾：

- 偏移 2:6：RT（ms）；偏移 9：扫描类型码（1=Scan，3=SIM）；偏移 12:14：对数；段尾 6:10：TIC `>I`。
- 段头前 2 字节的段长（shorts）仅作信息字段，导航不信任它（实测 orange 首段 1550 shorts = 3100 字节，与 `18+768*4+10` 一致）。

### 5.3 footer 扫描索引

- 每条 12 字节：段偏移（shorts）、RT（ms）、TIC，均 `>III`。
- 校验：偏移落在正文内、严格递增；段头 RT/TIC 与摘要一致；声明数与解析条数一致。任一不满足即弃用 footer，回退顺序走查。
- orange footer 磁盘上有 520 个槽位：前 469 条有效，后 51 条为零填充占位（偏移 -2、RT 0、TIC 0）；索引按声明数 469 截断，未误入占位区。

## 6. 边界与对抗行为实测

| 输入 | 行为 | 结果 |
|---|---|---|
| 0 字节文件 | 抛 `FormatError` | 通过 |
| 段内截断（pair 体切走） | 抛 `FormatError`（段越界） | 通过 |
| pair count 篡改为 60000 | 抛 `FormatError`（`segment_end > stop`） | 通过 |
| 声明扫描数 9999，正文仅 1 条 | 走查得到 1 条，不伪造其余扫描 | 通过 |
| 0 pair 扫描 | m/z、强度均为 `(0,)` 空数组，RT 正常 | 通过 |
| 文本文件魔数 `0x5B536967`（`[Sig`） | 抛 `UnsupportedFormatError` | 通过 |
| partial（magic 0，无头长度字） | 从 0x2F2 顺序走查；green 4 通道计数/RT 与 rainbow 一致 | 通过（护栏见 G9） |

## 7. 问题清单（按优先级）

### G1 目录路由：legacy `.ms` 优先于 AcqData 副本 —— 已修复

- 现象（审计初期）：`yellow.D` 同时含 `AcqData/` 与原生 `data.ms`/`dataSim.ms`；工厂先按 AcqData 路由到 MassHunter 适配层，openaraw 与 rainbow 均拒绝该副本，`open_raw` 整体抛错，原生 `.ms` 虽可解码却不可达。
- 现状：`registry.detect_reader` 已改为目录内存在顶层 `.ms` 时优先返回 `chemstation_ms`；`open_raw(yellow.D)` 实测返回 `ChemStationMSReader`，2616 条可达。
- 保留要求：回归测试 `test_open_raw_directory_reaches_chemstation_legacy_reader` 钉住该优先级。

### G2 合并流按通道块拼接，跨通道 RT 非单调 —— 已按方案 1 固化

- 实测：合并流在第 1307 条处换通道，RT 由 509.63 s 跳回 5.612 s；单通道内 RT 非递减，整段流不单调。
- 影响：对整流断言“RT 单调”会失败；TIC/BPC 若按整流取基峰也会混入通道边界伪影。
- **决策（方案 1）**：保持通道块拼接，文档化“RT 单调性/时间轴判据仅在单通道内成立”，上层按通道分组后再做时序分析。解码器**不重排、不丢弃**跨通道乱序扫描；通道内非递减，跨通道允许非全局单调。未提供按 RT 交错的合并视图。
- 不建议把两通道峰表合并到一张共享 m/z 轴（Scan 百级峰 vs SIM 2 离子，采样网格不同）。

### G3 来源通道元数据键不统一 —— 已修复

- 原现状：ChemStation 解码器写 `metadata["source_file"]`；manifest / `test_real_samples` 选择器按 `native_file` 拆分通道；rainbow 适配层写 `native_file`。选择器在 ChemStation 流上匹配不到，子集为空。
- 现状：契约键为 `source_file`，同时输出同义别名 `native_file`，二者值相同；manifest/rainbow 任一选择器均可匹配。原 xfail 测试已转为普通测试，并由 `tests/test_chemstation_semantic_repair.py` 的合成回归覆盖。

### G4 过滤后色谱图未跟随过滤 —— 已修复

- 原实测：`monitoring=True` 只出 1309 条 SIM 谱图，但 `iter_chromatograms` 仍输出未过滤的两条全通道 TIC（1307 / 1309）。
- 现状：TIC 跟随当前过滤视图——只保留通过 `monitoring` / `scan_types` 过滤的段；被过滤整通道的通道不出色谱图；每条 TIC 的点数与该通道保留的扫描数对齐。元数据注明 `filtered` 标志与 `n_points`。

### G5 单通道谱图缺来源通道名 —— 已补齐

- 原实测：`main_only` 目录打开与显式单文件打开时，谱图元数据不含 `source_file`；仅多通道时填充。
- 现状：只要 reader 知道来源文件名就始终填充 `source_file` / `native_file`，显式单文件、`main_only`、多通道三种形态一致。

### G6 GC 扫描数端序缺乏夹具级判别 —— 证据缺口

- 现状：GC 走 LE `<H` @0x142，与 rainbow 参考实现一致；但 yellow 两个 GC 文件 BE@0x116 与 LE@0x142 取值相同，现有夹具无法判别端序对错。
- 建议：补一个 BE/LE 取值不同的 GC 夹具，或在文档中标注“LE 选择来自参考实现而非本仓库夹具证据”。

### G7 footer TIC 与解码强度求和不可断言相等 —— 语义提示

- 实测相对最大偏差：orange 0.04%、data.ms 0.03%、dataSim.ms 0.22%。footer TIC 是仪器上报值，受编码饱和/取整影响；manifest 的 `tic_max` / `tic_total` 取自解码行和。
- 建议：测试按行和核对 TIC 统计；footer TIC 仅作元数据保留，不断言其等于强度求和。

### G8 名义 m/z 标签与 0.05 Da 网格 —— 容差提示

- 1 Da 分箱标签与网格原值最大可差 0.2 Da；m/z 断言容差不得小于该偏差（manifest 已用 0.5 Da 并记 `bin_note`）。逐点配对比较应在网格原值上做，不要在名义标签上反查强度。

### G9 partial 走查段头合理性护栏 —— 已硬化

- 原残余风险：green partial 走查结果与 rainbow 一致（147,192 条），但顺序走查主要依赖 count 字段；未校验扫描类型码 ∈ {1,3}、RT 合理区间、段长字段一致性。遇到损坏的 partial 文件可能在垃圾对齐上走出大量伪扫描。
- 现状：顺序/partial 走查对每个段头做 sanity 检查——扫描类型码 ∈ {1,3}、RT ∈ [0, 24 h]、段长字段与 pair 计数自洽（`18 + 4n + 10` 字节）；pair 体越界仍按既有边界检查拒绝。首个段即异常抛 `FormatError`；已解出若干好段后遇到异常则停在最后一条好段，不伪造后续扫描。footer 索引路径受摘要交叉校验保护，不走该 sanity 门槛。合成对抗回归见 `tests/test_chemstation_semantic_repair.py`。

## 8. 新增独立测试

`tests/test_chemstation_scientific.py`：

- 合成层：配对随排序一起重排（含同 m/z tie）、8 幂强度表与 m/z 网格边界、空 pair、空文件、段内截断、越界 count、声明数溢出不伪造、文本魔数拒绝、目录全通道保留与三类过滤拆分。
- 真实夹具：orange 头字段/footer 截断、独立走查配对一致性、升序首峰、rainbow 逐点对比；yellow 双通道保留、过滤拆分、交错非重复判定、按通道 rainbow 逐点对比；目录工厂可达性。
- G3 元数据键统一已转为普通测试；G3/G4/G5/G9 与生命周期硬化的合成回归见 `tests/test_chemstation_semantic_repair.py`。

运行：

```bash
PYTHONPATH=src python3 -m pytest tests/test_chemstation_scientific.py -v
# 外部样本位置：AGILENT_RAW_SAMPLE_YELLOW=/path/to/yellow.D
# 或 AGILENT_RAW_SAMPLE_ROOT=/path/to/inputs
```

## 9. 未覆盖与边界声明

- 未执行任何 vendor DLL / SDK / 可执行文件；解码全部基于公开二进制布局与 rainbow 公共 Python API。
- AcqData 副本（`MSScan.bin` 等）的 OpenARaw / rainbow 几何解析失败已在 manifest `backend_status` 记录，不属于本 legacy `.ms` 解码器范围。
- 本审计未覆盖 `.ch` 模拟通道（UV/FLD/FID）、mzML/ABF 写出路径与并发/重复迭代之外的性能问题。
