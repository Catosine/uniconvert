# mzML 可移植性审计报告（合成谱 × 隔离安装 × 第三方读取器回读）

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`（`<workspace-root>/uniconvert-public`）
- 归属文件：本报告 `docs/MZML_PORTABILITY_AUDIT.md`、证据 JSON `artifacts/verification/mzml_portability_audit.json`、可复现脚本 `scripts/verify_mzml_portability.py`
- 审计对象：`agilent_raw.writers.mzml.write_mzml` 产出的 mzML 1.1.0 文档
- 证据级别：**Linux 隔离 venv 实跑**（ wheel 安装，非源码树 `sys.path` 导入）；合成谱，未使用真实厂商原始数据

## 1. 结论摘要

| 指标 | 值 |
| --- | --- |
| 检查总数 | 34 |
| 通过 | 34 |
| 失败 | 0 |
| 跳过 | 0 |
| 合成谱数量 | 4（MS1、MS2、空 MS1、空 MS2） |
| 输出文档变体 | 3（可 seek 的 `BytesIO`、可 seek 的文件路径、不可 seek 的写-only 流） |

在隔离安装环境中，合成的 MS1 / MS2 / 空谱文档全部通过 mzML 1.1.0 XSD 校验；pyteomics 5.0.2 与 pymzML 2.6.1 两个独立读取器逐点回读峰数组、母离子、电荷、碰撞能与 RT；RT 全部以秒（`UO:0000010`）标注；空谱不输出数组列表；可 seek 与不可 seek 两种汇流路径产出 c14n 等价、原始字节一致的文档。

## 2. 执行环境（隔离 venv 实测）

| 项 | 值 | 来源 |
| --- | --- | --- |
| 操作系统 | Linux x86_64（内核 6.6.95.bck.4-rc5，glibc 2.35） | `platform.platform()` |
| 解释器 | Python 3.12.11 | `sys.version` |
| 隔离环境 | `<scratch>/mzml_audit_venv` | `sys.prefix` |
| 安装方式 | 由仓库源码构建 wheel，装入隔离 venv（`pip install wheel`），脚本运行时导入的是 site-packages 中的包，非 `src/` | 实跑 |
| agilent-raw | 0.1.0 | importlib.metadata |
| numpy | 2.5.5（新 venv 解析结果；基础开发环境为 1.26.4） | importlib.metadata |
| pymzML | 2.6.1 | importlib.metadata |
| pyteomics | 5.0.2（解析 PSI 格式依赖 `psims` 1.4.0） | importlib.metadata |
| psims | 1.4.0 | importlib.metadata |
| lxml | 6.2.1 | importlib.metadata |

XSD 来源与完整性：

| 项 | 值 |
| --- | --- |
| 本地路径 | `<scratch>/mzML1.1.0.xsd` |
| sha256 | `141877fd774653617ad1c067533bc74d51e63fb9f19f78558faff50a3e14a206` |
| 下载地址 | `https://raw.githubusercontent.com/HUPO-PSI/mzML/master/schema/schema_1.1/mzML1.1.0.xsd` |
| 文档内 `schemaLocation` | `http://psidev.info/files/ms/mzML/xsd/mzML1.1.0.xsd`（307 跳转至上述 GitHub 镜像） |

> 说明：XSD 为单文件，无 `xs:import` / `xs:include`；校验直接以本地副本加载，不依赖运行时联网解析 schemaLocation。

## 3. 合成谱设计

| 序号 | MS 级 | 极性 | 峰数 | RT (s) | 母离子 / 电荷 | activation 元数据 |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | 1 | positive | 3（m/z 100.0, 200.25, 300.5；强度 120.0, 540.5, 33.0） | 30.5 | — | — |
| S2 | 2 | positive | 3（m/z 150.1, 260.05, 400.0；强度 80.0, 210.0, 15.5） | 31.25 | 524.286 / 2 | `MS:1000133`（CID），碰撞能 25.0 |
| S3 | 1 | positive | 0 | 32.0 | — | 无 TIC 上报 |
| S4 | 2 | positive | 0 | 33.0 | 300.1 / 3 | 无 activation 元数据 |

S3 覆盖“空 MS1、RT 存在、无上报 TIC”；S4 覆盖“空 MS2：母离子与 activation 仍输出，但无数组”。

## 4. 检查结果总览

| 类别 | 检查数 | 通过 | 失败 | 对应检查编号 |
| --- | ---: | ---: | ---: | --- |
| write（汇流行为） | 3 | 3 | 0 | W-01 ~ W-03 |
| xsd（1.1.0 schema 校验） | 10 | 10 | 0 | X-01 ×3、X-02 ×3、X-03 ~ X-06 |
| rt-unit（RT 单位语义） | 1 | 1 | 0 | U-01 |
| activation（碎裂方式语义） | 4 | 4 | 0 | A-01 ~ A-04 |
| empty-array（空数组语义） | 2 | 2 | 0 | E-01 ~ E-02 |
| reader-pyteomics | 6 | 6 | 0 | R-01 ~ R-06 |
| reader-pymzml | 5 | 5 | 0 | R-07 ~ R-11 |
| stream-seekable（可 seek 差异） | 3 | 3 | 0 | S-01 ~ S-03 |
| **合计** | **34** | **34** | **0** | — |

## 5. 分项验证

### 5.1 mzML 1.1.0 XSD 校验

- **X-01**：三个汇流路径产出的文档均可解析为良构 XML（文档大小均为 8586 字节）。
- **X-02**：三份文档均通过本地 mzML 1.1.0 XSD 校验，`schema.error_log` 错误数为 0。
- **X-03**：根元素命名空间为 `http://psi.hupo.org/ms/mzml`，`version="1.1.0"`。
- **X-04**：`cvList count="2"`，声明 `MS` 与 `UO` 两个本体引用。
- **X-05**：`spectrumList` 的 count 占位槽最终回填为 4（固定 12 位补零形式 `000000000004`，XSD 整数校验接受）。
- **X-06（阴性对照）**：加载的 XSD 必须拒绝一个最小伪造 `<mzML/>`；实测 `schema-valid=False`，错误数 1。该对照确保通过的校验不是“schema 未真正生效”的空跑。

### 5.2 第三方读取器回读

**pyteomics 5.0.2（R-01 ~ R-06）**

- 读到 4 条谱，ms level 序列 `[1, 2, 1, 2]`。
- 非空谱 m/z 与强度数组逐点 `allclose` 一致；两条空谱数组长度为 0。
- RT 数值回读：`[30.5, 31.25, 32.0, 33.0]`（秒）。
- S2 母离子 m/z 524.286、电荷 2 回读一致；碰撞能 25.0 回读一致。

**pymzML 2.6.1（R-07 ~ R-11）**

- 读到 4 条谱，ms level 序列 `[1, 2, 1, 2]`。
- 峰数组形状：非空 `(3, 2)`，空谱 `(0, 2)`，数值逐点一致。
- RT 以 `(值, 'second')` 形式回读，四条单位均为 `second`，数值正确。
- S2 母离子 m/z 524.286、电荷 2 回读一致。

### 5.3 RT 单位语义（U-01）

四条谱的 `MS:1000016`（scan start time）`cvParam` 均携带 `unitAccession="UO:0000010"`、`unitName="second"`；文档中未出现 `UO:0000031`（minute）。包内时间统一以秒存储，未发生秒/分单位互换。

### 5.4 activation 语义（A-01 ~ A-04）

- MS1 谱不输出 `precursorList`；每条 MS2 母离子下均存在 `<activation>` 元素（schema 对母离子的必需子元素）。
- S2：activation 包含父项 `MS:1000044`（dissociation method）、具体方法 `MS:1000133`（CID）与 `MS:1000045`（collision energy = 25.0）。
- S4（无 activation 元数据的 MS2）：activation 仅含父项 `MS:1000044`，不臆造碎裂方式。
- 碰撞能 25.0 在 XML 层与 pyteomics 回读层均保持一致。

### 5.5 空数组语义（E-01 ~ E-02）

- 空谱（S3、S4）：`defaultArrayLength="0"`，不输出 `binaryDataArrayList`（即不写两条空数组），也不凭空计算 TIC；未上报 TIC 时不含 `MS:1000285`。
- 非空谱（S1、S2）：`defaultArrayLength="3"`，数组列表正常输出。
- 两个读取器对空谱分别回读为长度 0 的数组 / `(0, 2)` 峰矩阵，未产生 NaN 或隐式填充。

### 5.6 可 seek 与不可 seek 汇流差异（W-02、W-03、S-01 ~ S-03）

| 行为 | 可 seek 汇流（`BytesIO` / 文件路径） | 不可 seek 汇流（写-only 流） |
| --- | --- | --- |
| count 占位处理 | 写入时记录占位槽字节偏移，关闭时 `seek` 回填 | 无法 seek/tell，header 与各谱块先缓存在内存，关闭时一次性替换 count 并整体写出 |
| seek/tell 调用 | 正常使用 | 包装流记录到 `seek_calls=0`、`tell_calls=0`，writer 未向其发起定位调用 |
| 流归属 | 调用方拥有的流不被关闭 | 同上，`closed=False` |

- **S-01**：三种汇流产出的文档经 C14N 规范化后逐字节相等（c14n sha256 前 16 位均为 `17770520c95bf09f`）。
- **S-02**：可 seek 与不可 seek 路径的原始字节一致（均 8586 字节）。
- **S-03**：不可 seek 文档中 count 为回填后的 `000000000004`，占位符未残留。

## 6. 观察、限制与未覆盖项

1. **读取器本体的字段裁剪**：pyteomics 5.0.2 的解析字典丢弃单位属性与 activation 的 CV accession（`dissociation method` 仅返回值列表）；因此 RT 单位与方法 accession 在原始 XML 层核验（U-01、A-02），数值层由读取器回读。这是读取器表达能力限制，不是写出文档缺陷。
2. **pymzML 本体查找告警**：隔离 venv 未打包 PSI-MS obo，pymzML 输出 `term not found (MS:1000031)` 告警；属非致命的本体查找提示，CV accession 本身已在 XML 层核验。
3. **numpy 版本**：新 venv 解析到 numpy 2.5.5，本审计的数组往返在 2.5.5 下通过；基础开发环境锁定 1.26.4。全套行为在 numpy 2.x 下的覆盖面仍以既有测试为准。
4. **合成谱边界**：本审计只使用构造的 4 条谱，不代表真实厂商原始数据的往返保真度；真实样本回读证据见 `artifacts/verification/amber_evidence.json` 与既有验证脚本。
5. **非索引文档**：writer 产出非索引 mzML（无 `indexList`）；两个读取器均可在无索引条件下顺序读取。本审计未评估随机访问 / 索引重建路径。
6. **未覆盖的写出模式**：32/64 位精度、zlib/无压缩矩阵、极性与谱形往返、各类非法输入守卫、XML 转义，归属既有测试套件（见第 7 节），本审计不重复。

## 7. 与既有测试套件的边界

- `tests/test_mzml_writer.py`（writer32，32 个用例）：覆盖头结构、精度/压缩矩阵、MS1/MS2 往返、极性/谱形、空谱元数据覆盖、错误守卫、流归属、生成器输入、非 seekable 计数回填、XML 转义。
- redteam 套件（`tests/test_redteam_writers.py` 50 个用例、`tests/test_redteam_core.py` 55 个用例，即既有 redteam 轮次）：覆盖 pymzML / pyteomics 点往返、极性往返、profile/centroid 往返、MS2 母离子双读取器核对与核心路径对抗用例。

本审计新增的是上述套件未承担的维度：**1.1.0 XSD schema 级校验（含阴性对照）、隔离安装下的双读取器回读、RT 单位与 activation accession 的 XML 层语义核验、空谱在两个读取器中的数组形态、三种汇流路径的 c14n/字节等价性**。

## 8. 本地复现

```bash
# 1. 构建 wheel 并装入隔离 venv（不在仓库内 editable 安装）
python3 -m venv <scratch>/mzml_audit_venv
<scratch>/mzml_audit_venv/bin/pip install <scratch>/mzml_audit_wheels/agilent_raw-0.1.0-py3-none-any.whl \
    "pymzml>=2.6" "pyteomics>=5.0" "psims" "lxml>=5.0"

# 2. 准备 XSD（脚本在缺失时自动从记录 URL 下载；也可手动放置）
curl -L -o <scratch>/mzML1.1.0.xsd \
  https://raw.githubusercontent.com/HUPO-PSI/mzML/master/schema/schema_1.1/mzML1.1.0.xsd

# 3. 在仓库根目录运行审计（使用隔离 venv 解释器）
cd <workspace-root>/uniconvert-public
<scratch>/mzml_audit_venv/bin/python scripts/verify_mzml_portability.py
```

产物：`artifacts/verification/mzml_portability_audit.json`（环境版本、XSD 摘要、逐条检查状态与证据、备注）。退出码 0 表示无失败检查；非 0 表示存在失败项，失败明细见 JSON `checks[*].status == "fail"`。

## 9. 变更约束留档

- 本次审计未编辑 `src/` 下任何源码；审计过程产生的构建缓存（`build/`、`*.egg-info`）已清理。工作树中 `src/` 既有的未提交改动属于其他并行工作，不在本审计范围内。
- 未执行任何 remote 操作（无 fetch / push / PR）。
- 未提交 commit；本审计新增文件仅为本报告、证据 JSON 与复现脚本。
