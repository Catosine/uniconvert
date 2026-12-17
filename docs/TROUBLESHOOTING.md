# 故障排查与当前状态

## 先做这一步

先用 `info` 子命令确认容器是否被识别、读取到哪些通道：

```bash
agilent-raw info path/to/run.d
```

`info` 不报依赖错误时，再尝试转换。把命令、输入路径、后端名、完整报错文本和 Python / 平台版本一并留存，便于定位。

## 常见症状

| 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| `DependencyError`：缺少 `openaraw` / `rainbow` | 可选后端未安装 | `pip install -e .[masshunter]`；仅色谱兜底可装 `.[rainbow]`。核心 ChemStation 自研路径不依赖这两个包 |
| `DependencyError`：LZF / python-lzf | profile 通道为 LZF 压缩，缺压缩解码依赖 | `pip install -e .[lzf]`。缺该依赖时 profile 自动降级、保留 centroid；两类通道都不可用才报错 |
| `UnsupportedFormatError`：未识别的容器 / 后缀 | 既非 `.d/AcqData`，也无 `data.ms` / `MSD1.MS` / `*.ch`，或后缀不在输出注册表内 | 核对布局；输出格式用 `-f/--format` 显式指定。未列出的格式本工具不支持 |
| `FormatError`：空文件 / 空目录、数组长度不一致、非有限值、负 m/z | 采集截断、损坏，或读取结果与清单声明不符 | 用原始采集重新导出；本工具对这类输入直接报错，不产生静默空结果 |
| `FormatError`：ABF 时间网格不等间隔 / 通道网格不一致 / 通道数超限 | ABF1 要求统一等间隔网格，最多 16 通道 | 改用 mzML 或 CSV 导出谱图；色谱通道如需均匀网格，先在上游重采样。本工具不做插值重采样 |
| 谱图转 ABF 被拒绝 | ABF 没有 m/z 谱图容器 | 谱图请导出 mzML / MGF / CSV 等；ABF 只承载色谱通道或派生 TIC |
| 输出已存在（退出码 3） | 目标文件已在磁盘上 | 加 `--overwrite`；代码侧传 `writer_options={"overwrite": True}` |
| 无法从后缀推断输出格式（退出码 4） | 输出后缀不在已知列表 | 显式传 `-f/--format` |
| 输入不存在（退出码 7） | 路径写错或挂载未就绪 | 核对路径；目录与单文件 `.ms` / `.ch` 均支持 |

### CLI 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 2 | 用法错误（缺子命令、未知 flag、非法格式取值） |
| 3 | 输出已存在，未授权覆盖 |
| 4 | 不支持的输入 / 输出格式 |
| 5 | 可选依赖缺失 |
| 6 | 格式错误（截断、不一致、网格不合规等） |
| 7 | 输入不存在 |
| 130 | 键盘中断 |

## 平台与 CI 状态

| 平台 | 状态 | 说明 |
| --- | --- | --- |
| Linux x86_64 | 本环境实跑过 | 兼容检查用例通过（路径、句柄释放、mmap、流式内存、语法与依赖自检）。两套套件计数分属不同环境：开发检出默认全套 942 passed / 0 failed / 5 skipped；清理历史后的干净公开克隆 928 passed / 0 failed / 19 skipped。见下节与 `docs/CEO_ACCEPTANCE.md` |
| macOS | CI 待验 | `.github/workflows/ci.yml` 已配置 `macos-latest` 矩阵（Python 3.10 / 3.12 / 3.13），但本环境未实际执行过 macOS 运行；在 macOS 通过之前，不表述为“macOS 已验证” |
| Windows | 不在契约范围 | 代码未做 Windows 适配与测试 |

CI 日常任务只跑入库夹具；外部大样本由手动触发的 `large-corpus` 任务校验，需要在仓库 secrets / variables 中配置样本来源与校验和。

## 真实样本测试

定位规则（环境变量）：

| 变量 | 作用 |
| --- | --- |
| `AGILENT_RAW_SAMPLE_ROOT` | 样本根目录（默认值见 `tests/golden_manifest.json`） |
| `AGILENT_RAW_SAMPLE_<SAMPLE_ID>` | 单个样本的绝对路径覆盖 |
| `AGILENT_RAW_SAMPLE_CACHE` | 仓库外缓存目录 |
| `AGILENT_RAW_SAMPLE_DOWNLOAD=1` | 允许按清单 URL 下载缺失样本（默认关闭） |
| `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1` | 纳入标记为非默认的大包 |
| `AGILENT_RAW_RUN_REAL=0` | 显式跳过全部真实样本用例 |

样本缺失或可选依赖缺失时，对应用例**跳过并给出原因**，不会用合成谱图顶替；比对失败则如实报错。参考值来自独立的 rainbow 1.10.0 读取结果，容差与字段见清单。

## 当前验收状态与未覆盖边界（Alpha 开发快照）

最终同一默认全套的通过 / 失败 / 跳过计数与测试 HEAD 以
`docs/CEO_ACCEPTANCE.md` 为准；原子落盘的完整日志是
`logs/acceptance_full_suite_20261217.log`。早期 `integration_latest.log`、
`full_suite_20261217_174406.log` 和 `linux_compat_*.log` 仅用于追溯，不能当作当前结果。

复跑命令：

```bash
PYTHONPATH=src python3 -m pytest tests/ -q
bash scripts/run_acceptance.sh
```

工程回归通过不等于所有科学校验边界都已解除：macOS 尚无实际 runner 证据；
B34 分两层——本地历史卫生已完成（树内与历史扫描 0 禁入、干净克隆 928 passed /
0 failed / 19 skipped），但 fixture 数据再分发授权未取得书面许可，远端/fork/镜像
副本尚未核对（origin 未推送），仍阻断可再分发的公开稳定发布；OpenARaw 对现有
MassHunter 变体未成功解码；100×、冷缓存和 msconvert 对比未测；ABF1 的
signed-int16 量化与可选线性插值均为 lossy，不得称为原始强度或无损导出。

### 已留存的记录性证据

`artifacts/verification/amber_evidence.json` 记录了 amber.D 一次独立校验：500 张谱图、103000 个峰；适配器与 rainbow 逐点一致；导出 mzML 后经 pyteomics 读回，逐点一致；耗时 3.806s（Linux x86_64、Python 3.12.11，2026-12-17）。

该证据的适用边界已写入其 `scope_note`：只证明该夹具上的身份一致性、适配器透明性与 mzML 无损转换；不覆盖所有 Agilent 变体，也不替代 BioConfirm 级别的真值考核。

## 性能与内存

- 读取与写出均为逐条流式，兼容检查中以 10 万条记录验证过驻留内存增量上限；没有针对厂商规模采集的基准测试。
- `benchmarks/` 目录为基准脚本与方法说明（解码基准可跑，写出基准阻断中）；**没有实测过任何提速倍数**，文档与宣传中不出现 “100×” 之类的倍率说法。
- 大样本行为以手动大语料任务的实测记录为准。

## 线索位置

| 内容 | 位置 |
| --- | --- |
| 格式契约与数据模型 | `INTERFACE_CONTRACT.md`、`src/agilent_raw/models.py` |
| 输出格式细则 | [FORMAT_SUPPORT.md](FORMAT_SUPPORT.md)、`src/agilent_raw/writers/` |
| 架构与后端选择 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 第三方许可与来源 | `NOTICE.md` |
| 样本参考值与来源 | `tests/golden_manifest.json`、`tests/fixtures/README.md` |
