# agilent-raw

**把安捷伦 ChemStation / MassHunter 原始采集读取并转换到 mzML、文本峰表或 ABF 色谱通道，供下游质谱与色谱分析复用。**

- 当前版本：`0.1.0`（**Alpha 开发快照**，非稳定版、未发布，不用于生产环境）
- 运行环境：Python 3.10+，Linux / macOS（契约定义；macOS 尚未在真实 runner 上跑通）；核心依赖仅 NumPy
- 本工具只覆盖下列输入与输出格式，**不承诺任意格式互转**

## 能做什么

| 方向 | 内容 |
| --- | --- |
| 读取 | ChemStation legacy `.ms` / `MSD1.MS`；MassHunter `.d/AcqData`；`.ch` 等非 MS 色谱通道 |
| 转换输出 | mzML；MS1 / MS2 / MGF / MSP / CSV 峰表；ABF1 色谱通道导出 |
| 调用方式 | Python API 或命令行；流式逐条读取与写出，不整批载入内存 |

## 不做什么

- 不读取或执行任何 Agilent 厂商 DLL、SDK、可执行程序；仓库内不含厂商二进制。
- 不把质谱谱图转成 ABF（ABF 没有 m/z 谱图容器，这类请求会被明确拒绝）。
- 不覆盖清单之外的仪器固件变体；现有真实样本均为缩减切片或质量窗口，不是完整原始运行。

## 30 秒快速上手

安装（核心路径仅需 NumPy）：

```bash
pip install .
# 需要 MassHunter / rainbow 后端时：
pip install .[masshunter]
```

查看一次采集的元数据：

```bash
agilent-raw info path/to/run.d
```

转换为 mzML（格式可从输出后缀推断，也可用 `-f/--format` 指定）：

```bash
agilent-raw convert path/to/run.d run.mzml --progress
agilent-raw convert path/to/run.d run.mgf
```

列出本安装支持的输出格式：

```bash
agilent-raw formats
```

模块入口等价于 `python -m agilent_raw ...`。

Python 调用：

```python
from agilent_raw import open_raw, convert

# 读取：上下文管理器负责关闭文件句柄
with open_raw("path/to/run.d") as reader:
    print(reader.metadata.instrument, reader.metadata.scan_count)
    for spectrum in reader:
        # spectrum.mz_array / spectrum.intensity_array / spectrum.retention_time
        ...

# 转换：返回写入计数与耗时
result = convert("path/to/run.d", "run.mzml", output_format="mzml")
print(result.spectra_written, result.chromatograms_written, result.elapsed_seconds)
```

## 支持格式一览

完整矩阵、各格式携带的字段与限制，见 [docs/FORMAT_SUPPORT.md](docs/FORMAT_SUPPORT.md)。

| 输入 | 输出 |
| --- | --- |
| ChemStation `.ms` / `MSD1.MS` | mzML、MS1、MS2、MGF、MSP、CSV |
| MassHunter `.d/AcqData`（OpenARaw 优先，rainbow 兜底） | mzML、MS1、MS2、MGF、MSP、CSV |
| `.ch` / UV / FLD / FID / CAD / ELSD / RID 色谱通道 | ABF1（通道或派生 TIC） |

## 如何验收

1. 运行测试套件：

   ```bash
   PYTHONPATH=src python3 -m pytest tests/ -q -m "not external and not slow"
   ```

   通过 / 失败计数以集成者最终复跑回填的 `logs/integration_latest.log` 为准；本 README 不固化任何快照计数，历史快照日志仅作追溯。

2. 真实采集比对以 `tests/golden_manifest.json` 为基准，参考值来自独立的 rainbow 1.10.0 读取结果；外部大包默认跳过，按清单环境变量定位。
3. 已留存的单次无损转换证据：`artifacts/verification/amber_evidence.json`（amber.D，500 张谱图、103000 个峰；适配器与 rainbow 逐点一致，mzML 往返经 pyteomics 读回逐点一致；Linux x86_64、Python 3.12.11，记录于 2026-12-17）。该证据只证明该切片上的夹具一致性与无损转换，**不证明覆盖所有 Agilent 变体的科学正确性**。

## 当前状态

能力按四个层次标注，避免把“已写代码”说成“已验证”：

| 层次 | 含义 |
| --- | --- |
| 已实现 | 源码与 CLI / API 入口存在 |
| 组件测试 | 仓库内单元测试、静态检查覆盖并通过 |
| 记录性实测 | 对真实采集做过独立比对，证据留存可查 |
| CI 待验 | 流程已在 CI 配置中定义，但本环境尚未实际跑通 |

已知边界与当前未通过项见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)。macOS 矩阵已写入 CI，但本环境只在 Linux 上实跑过；在 macOS 实际通过之前，不表述为“macOS 已验证”。性能方面仅有流式内存边界的兼容检查，没有厂商规模基准，不提供任何提速倍数宣传。

## 文档索引

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 分层、数据流、模型与后端选择
- [docs/FORMAT_SUPPORT.md](docs/FORMAT_SUPPORT.md) — 输入 / 输出格式矩阵与限制
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — 故障排查、平台状态与已知未通过项

## 许可证与来源

- 本项目原创源码：MIT License，见 [LICENSE](LICENSE)。
- 可选后端与测试夹具的第三方许可、来源与免责声明见 [NOTICE.md](NOTICE.md)：OpenARaw（Apache-2.0）、rainbow-api 上游源码（LGPL-3.0-or-later）、NumPy（BSD-3-Clause）；测试夹具**数据**未取得单独许可授权，再分发状态以 NOTICE.md 记录为准。验证工具 pymzML / pyteomics / pyabf 仅用于校验，不是核心运行依赖。
