# 架构说明

面向需要判断能力边界的读者，以及需要复现与扩展的工程人员。代码事实
以 `src/uniconvert/` 为准，本文不重复实现细节之外的承诺。

## 分层总览

```
CLI (cli.py)  ──►  Python API (__init__.py: open_raw / convert)
                         ▲
                         │
桌面 UI (ui/app.py)      │
  MainWindow ─► TaskManager (tasks.py, Qt 无关)
                    │  on_event 不可变快照，经 Qt Signal 编组到主线程
                    ▼
              worker.py  适配：元数据预检、进度/阶段、协作取消、错误归类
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
        UniConvertError ─┬─ UnsupportedFormatError
                         ├─ FormatError
                         └─ DependencyError (同时继承 ImportError)
```

## 读取链路

1. `open_raw(path, **options)` 先做路径存在性检查，再由 `detect_reader`
   只看容器布局判断读取器，不提前导入后端。
2. `load_reader_class` 按注册表惰性导入对应模块；可选后端缺失时抛
   `DependencyError`，不会静默返回空采集。
3. 读取器实现 `RawReader` 接口：`metadata`、`iter_spectra()`、
   `iter_chromatograms()`、`close()`；支持上下文管理器，`__iter__`
   等价于 `iter_spectra()`。
4. 迭代器逐条产出 `Spectrum` / `Chromatogram`，不在读取侧整批缓存。

### 容器判定顺序

`detect_reader` 只看容器布局，按证据优先级判定：

1. 顶层存在 legacy `*.ms`（`data.ms` / `MSD1.MS` / `dataSim.ms` …）
   → `chemstation_ms`；legacy 证据优先于同包内并存的 `AcqData/` 副本目录。
2. 仅有 `AcqData/` 目录、无 legacy `*.ms` → `masshunter_openaraw`。
3. 仅有 `*.ch` 色谱通道 → `auxiliary`。

混合包（legacy `.ms` 与 `AcqData/` 并存）默认按 legacy 布局读取：`.ms`
是仪器原始写入的采集，`AcqData/` 可能是带自身 stride / 压缩变体的再
导出副本。确需对混合包强制 MassHunter 时，用
`open_raw(path, reader="masshunter_openaraw")` 指定注册表键。注意
`reader`（容器读取器层级）与 MassHunter 读取器自身的 `backend`
（`auto` / `openaraw` / `rainbow` 引擎层级）是两个不同参数，后者作为
普通读取器选项透传。

### MassHunter 后端选择

`MassHunterReader`（注册表键 `masshunter_openaraw`）三种模式：

| `backend` 取值 | 行为 |
| --- | --- |
| `auto`（默认） | 先试 OpenARaw；若尚未产出谱图即失败，回退 rainbow |
| `openaraw` | 只用 OpenARaw，失败直接抛出，不静默切换 |
| `rainbow` | 只用 rainbow-api |

回退有一条明确约束：OpenARaw 已经产出谱图后中途失败，不会重启改用
rainbow，避免扫描重复。OpenARaw 不覆盖全部 profile stride / LZF 变体，
这是保留 rainbow 兜底的原因。

## 共享数据模型

所有读取器与写入器之间只交换 `models.py` 中的四个数据类：

| 模型 | 关键字段 | 校验规则 |
| --- | --- | --- |
| `Spectrum` | `scan_id`、`index`、`retention_time`、`mz_array`、`intensity_array`、`ms_level`、`polarity`、`centroid`、`precursor_mz`、`precursor_charge`、`parent_scan_id`、isolation/CE/activation 可选字段、`metadata` | m/z 与强度等长、一维 float64、数值有限、m/z 非负；极性 ∈ positive / negative / unknown；parent link 仅允许 MS2+ |
| `Chromatogram` | `id`、`times`、`intensities`、`kind`、`wavelength`、`metadata` | 时间与强度等长、一维 float64、有限值；kind ∈ TIC / BPC / UV / FLD / FID / XIC / other |
| `RunMetadata` | `source`、`format_name`、`instrument`、`acquisition_time`、`scan_count`、`extra` | 字段类型与非空检查 |
| `ConversionResult` | `input_path`、`output_path`、`output_format`、`spectra_written`、`chromatograms_written`、`elapsed_seconds` | 计数非负、耗时有限非负 |

**时间单位统一为秒**（不是分钟）。rainbow 后端给出的分钟值在读取侧
换算为秒。

`precursor_mz` / `precursor_charge` / `parent_scan_id`、隔离窗口、碰撞能
及活化方式均为模型一等可选字段；没有原始证据时保持 `None`。完整口径
与通用边界见 [FORMAT_SUPPORT.md](FORMAT_SUPPORT.md)。

## 转换与写出

`convert()` 编排一次转换：

- **流式**：谱图逐条经生成器交给写入器，写入侧逐条追加，不把整次
  采集驻留在内存。
- **原子写出**：先写 `.{name}.{pid}.partial`，成功后 `os.replace`
  替换目标；任何异常都会删除临时文件，不留半成品。
- **空采集拒绝**：谱图输出写不到任何谱图时抛 `FormatError`；ABF 在
  既无原生色谱通道、也无可派生 TIC 时抛 `FormatError`。
- **ABF 分流**：ABF 只接收色谱通道；没有原生通道时由谱图流派生一条
  TIC。谱图本身永远不进入 ABF。
- 输出已存在且未声明覆盖时抛 `FileExistsError`（CLI 退出码 3）。

## 桌面界面层（UI）

`src/uniconvert/ui/` 是可选的 Qt Widgets 桌面界面，分为"Qt 无关后端"与"Qt 前端"两部分：

- **`tasks.py`（Qt 无关）**：任务状态机、`ThreadPoolExecutor` 线程池、心跳/无响应监视、
  速率与 ETA 推导、不可变快照事件、滚动持久化日志与关闭排空。事件为 frozen dataclass 副本，
  工作/监视线程不直接触碰控件。
- **`worker.py`（Qt 无关）**：界面与核心之间的适配层，只调用公开核心 API
  （`open_raw` / `convert`）；负责元数据预检取扫描数作为进度分母、转发进度与阶段、
  轮询协作取消谓词、归类错误，以及本地打开/定位结果的平台帮助函数。
- **`feedback.py`（Qt 无关）**：诊断快照收集、脱敏、清单与 ZIP 原子打包；不含样本、
  产物或源码。`feedback_dialog.py` 是其 Qt 前端。
- **`main_window.py` / `widgets.py` / `theme.py`**：主窗口、设置控件、拖放区、
  表格模型与绘制代理、主题令牌与 QSS。工作线程产出的快照经 Qt Signal 投递给主线程刷新。

线程与取消边界：转换在工作线程执行，取消为协作式（核心在谱图边界、ABF 物化前后与
产物提交前轮询）；原生解码块在飞时不能被强杀，只能在下一个 Python 边界释放。慢任务
不会被监视线程自动杀死。界面不重复实现解码或写入，所有数据仍经 `models.py` 交换。

界面功能、日志与反馈条目、脱敏限制与开发启动见 [UI.md](UI.md)。

## 模块加载与依赖边界

- 包首次导入时不加载读取器与写入器；这些模块在首次调用时惰性导入，
  核心 API 在缺少可选后端时仍可导入。
- 核心运行依赖：NumPy ≥ 1.26、filelock（跨平台建议锁，用于原子产物提交）。
  可选依赖按 extras 划分（见 `pyproject.toml`）：
  - `masshunter`：OpenARaw wheel；rainbow-api 仅在 Python ≥ 3.11 时解析。
  - `rainbow`：rainbow-api（≥ 3.11）。
  - `lzf`：python-lzf，解压 LZF 压缩的 `MSProfile.bin`。
  - `validation`：pymzML / pyteomics / pyabf，仅用于独立校验导出产物，
    不是运行依赖。
  - `ui`：PySide6-Essentials（Qt Widgets 绑定），仅桌面界面需要；核心安装
    不拉入 Qt，界面模块惰性导入。
- 后端峰表通过其公开 Python API 访问；代码不调用下载来的厂商二进制。

## 异常层级

| 异常 | 触发情形 |
| --- | --- |
| `UniConvertError` | 本工具全部错误的基类，可统一捕获 |
| `UnsupportedFormatError` | 容器布局 / 后缀未识别，或输出格式无对应写入器 |
| `FormatError` | 文件截断、数组长度不一致、非有限值、空采集、ABF 网格不合规等 |
| `DependencyError` | 可选后端或其压缩依赖缺失；同时是 `ImportError` |

CLI 把异常映射为明确退出码：0 成功、2 用法错误、3 输出已存在、4
不支持格式、5 依赖缺失、6 格式错误、7 输入不存在、130 中断。

## 明确不在本架构内的内容

- 不做谱图去卷积、峰检测、定性 / 定量等分析层处理。
- 不对色谱时间轴做隐式重采样；ABF 对非等采样网格默认拒绝，只有显式
  `resample=True` 才执行并记录线性插值。
- 不包含 Windows 平台适配；契约平台为 Linux 与 macOS。

测试组织、真实样本环境变量与数据安全规则见 [CONTRIBUTING.md](../CONTRIBUTING.md)。
