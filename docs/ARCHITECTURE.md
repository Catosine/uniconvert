# 架构说明

面向两类读者：需要判断能力边界的产品 / 管理人员，以及需要复现与扩展的工程人员。代码事实以 `src/agilent_raw/` 为准，本文不重复实现细节之外的承诺。

## 分层总览

```
CLI (cli.py)  ──►  Python API (__init__.py: open_raw / convert)
                         │
                         ▼
              convert.py  流式编排：逐条读取、计数、计时、原子写出
                         │
                         ▼
              registry.py  open_raw → detect_reader → load_reader_class
                         │            （读取器惰性导入）
        ┌────────────────┼────────────────────────────┐
        ▼                ▼                            ▼
 readers/              models.py                   writers/
  chemstation_ms       Spectrum                    mzml
  masshunter_          Chromatogram                 text: ms1 / ms2 / mgf / msp / csv
    openaraw           RunMetadata                 abf
  masshunter_          ConversionResult
    rainbow
  auxiliary
        └────────────────┼───────────────────────────┘
                          ▼
                   exceptions.py
        AgilentRawError ─┬─ UnsupportedFormatError
                         ├─ FormatError
                         └─ DependencyError (同时继承 ImportError)
```

## 读取链路

1. `open_raw(path, **options)` 先做路径存在性检查，再由 `detect_reader` 只看容器布局判断读取器，不提前导入后端。
2. `load_reader_class` 按注册表惰性导入对应模块；可选后端缺失时抛 `DependencyError`，不会静默返回空采集。
3. 读取器实现 `RawReader` 接口：`metadata`、`iter_spectra()`、`iter_chromatograms()`、`close()`；支持上下文管理器，`__iter__` 等价于 `iter_spectra()`。
4. 迭代器逐条产出 `Spectrum` / `Chromatogram`，不在读取侧整批缓存。

### 容器判定顺序

`detect_reader` 只看容器布局，按证据优先级判定：

1. 顶层存在 legacy `*.ms`（`data.ms` / `MSD1.MS` / `dataSim.ms` …）→ `chemstation_ms`；legacy 证据优先于同包内并存的 `AcqData/` 副本目录。
2. 仅有 `AcqData/` 目录、无 legacy `*.ms` → `masshunter_openaraw`。
3. 仅有 `*.ch` 色谱通道 → `auxiliary`。

混合包（legacy `.ms` 与 `AcqData/` 并存，例如 `yellow.D`）默认按 legacy 布局读取：`.ms` 是仪器原始写入的采集，`AcqData/` 可能是带自身 stride / 压缩变体的再导出副本。确需对混合包强制 MassHunter 时，用 `open_raw(path, reader="masshunter_openaraw")` 指定注册表键。注意 `reader`（容器读取器层级）与 MassHunter 读取器自身的 `backend`（`auto` / `openaraw` / `rainbow` 引擎层级）是两个不同参数，后者作为普通读取器选项透传。

### MassHunter 后端选择

`MassHunterReader`（注册表键 `masshunter_openaraw`）三种模式：

| `backend` 取值 | 行为 |
| --- | --- |
| `auto`（默认） | 先试 OpenARaw；若尚未产出谱图即失败，回退 rainbow |
| `openaraw` | 只用 OpenARaw，失败直接抛出，不静默切换 |
| `rainbow` | 只用 rainbow-api |

回退有一条明确约束：OpenARaw 已经产出谱图后中途失败，不会重启改用 rainbow，避免扫描重复。OpenARaw 2.0.0 不覆盖全部 profile stride / LZF 变体，这是保留 rainbow 兜底的原因。

## 共享数据模型

所有读取器与写入器之间只交换 `models.py` 中的四个数据类：

| 模型 | 关键字段 | 校验规则 |
| --- | --- | --- |
| `Spectrum` | `scan_id`、`index`、`retention_time`、`mz_array`、`intensity_array`、`ms_level`、`polarity`、`centroid`、`precursor_mz`、`precursor_charge`、`parent_scan_id`、isolation/CE/activation 可选字段、`metadata` | m/z 与强度等长、一维 float64、数值有限、m/z 非负；极性 ∈ positive / negative / unknown；parent link 仅允许 MS2+ |
| `Chromatogram` | `id`、`times`、`intensities`、`kind`、`wavelength`、`metadata` | 时间与强度等长、一维 float64、有限值；kind ∈ TIC / BPC / UV / FLD / FID / XIC / other |
| `RunMetadata` | `source`、`format_name`、`instrument`、`acquisition_time`、`scan_count`、`extra` | 字段类型与非空检查 |
| `ConversionResult` | `input_path`、`output_path`、`output_format`、`spectra_written`、`chromatograms_written`、`elapsed_seconds` | 计数非负、耗时有限非负 |

**时间单位统一为秒**（不是分钟）。rainbow 后端给出的分钟值在读取侧换算为秒。

`precursor_mz` / `precursor_charge` / `parent_scan_id`、隔离窗口、碰撞能及活化方式均为模型一等可选字段；没有原始证据时保持 `None`。真实 PRIDE Q-TOF 已验证峰表、charge、DDScanID→MS1 链接和 CE 源单位，但仅限文档记录的窄变体；完整口径与缺口见 [docs/MS2_PRECURSOR_GAP.md](MS2_PRECURSOR_GAP.md)。

## 转换与写出

`convert()` 编排一次转换：

- **流式**：谱图逐条经生成器交给写入器，写入侧逐条追加，不把整次采集驻留在内存。
- **原子写出**：先写 `.{name}.{pid}.partial`，成功后 `os.replace` 替换目标；任何异常都会删除临时文件，不留半成品。
- **空采集拒绝**：谱图输出写不到任何谱图时抛 `FormatError`；ABF 在既无原生色谱通道、也无可派生 TIC 时抛 `FormatError`。
- **ABF 分流**：ABF 只接收色谱通道；没有原生通道时由谱图流派生一条 TIC。谱图本身永远不进入 ABF。
- 输出已存在且未声明覆盖时抛 `FileExistsError`（CLI 退出码 3）。

## 模块加载与依赖边界

- 包首次导入时不加载任何读取器、写入器与 `convert`；这些模块在首次调用时惰性导入，核心 API 在缺少可选后端时仍可导入。
- 核心运行依赖：NumPy ≥ 1.26。可选依赖按 extras 划分（见 `pyproject.toml`）：
  - `masshunter`：OpenARaw wheel；rainbow-api 仅在 Python ≥ 3.11 时解析。
  - `rainbow`：rainbow-api（≥ 3.11）。
  - `lzf`：python-lzf，解压 LZF 压缩的 `MSProfile.bin`。
  - `validation`：pymzML / pyteomics / pyabf，仅用于独立校验导出产物，不是运行依赖。
- 后端峰表通过其公开 Python API 访问；Q-TOF `ChargeState` / `DDScanID` 的窄补充由本项目直接校验 MSScan XSD 与二进制记录。代码不调用下载来的厂商二进制。

## 异常层级

| 异常 | 触发情形 |
| --- | --- |
| `AgilentRawError` | 本工具全部错误的基类，可统一捕获 |
| `UnsupportedFormatError` | 容器布局 / 后缀未识别，或输出格式无对应写入器 |
| `FormatError` | 文件截断、数组长度不一致、非有限值、空采集、ABF 网格不合规等 |
| `DependencyError` | 可选后端或其压缩依赖缺失；同时是 `ImportError` |

CLI 把异常映射为明确退出码：0 成功、2 用法错误、3 输出已存在、4 不支持格式、5 依赖缺失、6 格式错误、7 输入不存在、130 中断。

## 测试与验证布局

| 位置 | 作用 |
| --- | --- |
| `tests/` | 单元 / 组件 / 集成 / 红队边界用例；标记 `real`、`external`、`slow` |
| `tests/golden_manifest.json` | 真实样本清单与 rainbow 1.10.0 参考值（扫描数、RT 范围、首峰、TIC 等） |
| `tests/fixtures/` | 入库的四个缩减真实切片：orange.D、copper.D、gold.D、amber.D |
| `artifacts/verification/` | 留存的独立比对证据（含 amber mzML 往返） |
| `logs/` | 本地兼容检查与套件运行日志 |

CI 流程见 `.github/workflows/ci.yml` 与既有 `docs/CI.md`：日常矩阵跑 Ubuntu / macOS、Python 3.10 / 3.12 / 3.13；大语料校验仅手动触发。macOS 矩阵条目存在于配置中，但本环境未实际执行过 macOS 运行。

## 明确不在本架构内的内容

- 不做谱图去卷积、峰检测、定性 / 定量等分析层处理。
- 不做色谱时间轴重采样；ABF 对非等采样网格直接拒绝，不插值伪成功。
- 不包含 Windows 平台适配；契约平台为 Linux 与 macOS。
