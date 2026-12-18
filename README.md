# agilent-raw

**把安捷伦 ChemStation / MassHunter 原始采集读取并转换到 mzML、文本峰表或 ABF 色谱通道，供下游质谱与色谱分析复用。**

- 当前版本：`0.1.0`（**Alpha 开发快照**，非稳定版、未发布，不用于生产环境）
- 运行环境：Python 3.10+，Linux / macOS（契约定义；macOS 尚未在真实 runner 上跑通）；核心依赖仅 NumPy
- 本工具只覆盖下列输入与输出格式，**不承诺任意格式互转**

## 能做什么

| 方向 | 内容 |
| --- | --- |
| 读取 | ChemStation legacy `.ms` / `MSD1.MS`；MassHunter `.d/AcqData`；目录内或独立 `.ch` / `.uv` 等非 MS 色谱通道；无 MS payload 的 DAD-only AcqData |
| 转换输出 | mzML；MS1 / MS2 / MGF / MSP / CSV 峰表；ABF1 色谱通道导出 |
| 调用方式 | Python API 或命令行；流式逐条读取与写出，不整批载入内存 |

## 不做什么

- 不读取或执行任何 Agilent 厂商 DLL、SDK、可执行程序；仓库内不含厂商二进制。
- 不把质谱谱图转成 ABF（ABF 没有 m/z 谱图容器，这类请求会被明确拒绝）。
- 不覆盖清单之外的仪器固件变体；入库 Rainbow fixtures 是缩减切片或质量窗口，外部 PRIDE PXD030293 Sample19 是单独登记、校验和 opt-in 的真实 Q-TOF 采集，均不能外推为全部变体。
- 不把级别标签为 2 的监测通道（如 ICP-MS MRM）当作已验证的 MS/MS 碎裂解析；无前体身份证据时不宣称前体定性或 MS/MS 链路支持。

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
| 目录内或独立 `.ch` / `.uv`；UV / FLD / FID / CAD / ELSD / RID；DAD-only AcqData | ABF1（通道或派生 TIC，signed-int16 量化；严格模式不重采样，显式 `resample=True` 才线性插值） |

> MS2 / MGF / MSP 是已实现的文本方言。除合成谱组件测试外，PRIDE PXD030293 Sample19 已在 Linux 完成 4,616 谱（4,116 MS1 + 500 MS2）、58,753 峰的真实读取、六格式写出与独立回读；500 张 MS2 已与 PRIDE MGF 对拍。该样本 500 个 CE 经唯一 AutoMS2 ramp 公式逐谱验证为源单位 V，但不写成标准 eV；500/500 precursor charge（原始 ChargeState）与 PRIDE 一致，500/500 DDScanID 链接到更早的 MS1，并在 mzML 写为 charge state 与 precursor spectrumRef。此补充仅限通过完整 XSD/220-byte 几何和后端对齐校验的变体；完整 isolation window、activation、macOS 与其他变体仍未闭合。详见 [docs/FORMAT_SUPPORT.md](docs/FORMAT_SUPPORT.md) 与 [docs/MS2_PRECURSOR_GAP.md](docs/MS2_PRECURSOR_GAP.md)。

## 如何验收

1. 公开分支不携带权利未决的真实 `.D` 或派生信号。需要真实样本测试时，从固定上游 commit 下载并逐文件校验 SHA-256；文件进入 gitignored 的 `tests/fixtures/`：

   ```bash
   python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
   ```

   不下载也可以运行默认单元测试，但对应真实 fixture 用例会明确 skip；合成样本不得被表述成真实样本通过。

2. 运行同一默认全套，或运行带稳定日志原子落盘与独立证据核对的 wrapper：

   ```bash
   PYTHONPATH=src python3 -m pytest tests/ -q
   bash scripts/run_acceptance.sh
   ```

   最终通过 / 失败 / 跳过计数与 HEAD 记录在 `docs/CEO_ACCEPTANCE.md`，完整日志为 `logs/acceptance_full_suite_20261217.log`。

3. 外部全语料扩展套件（包括 green 四通道 587,680 条记录，不是缺失样本跳过）：

   ```bash
   PYTHONPATH=src \
     AGILENT_RAW_SAMPLE_ROOT=/path/to/rainbow/tests/inputs \
     AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 \
     python3 -m pytest tests/test_real_samples.py -q -ra
   ```

4. `notebooks/quickstart.ipynb` 默认在无 fixture 时使用明确标注的合成数据，保证 clean clone 可执行；设置 `AGILENT_RAW_NOTEBOOK_FETCH=1` 才会调用上述下载器。公开 Notebook 不嵌入真实谱图，真实路径由独立测试和 JSON 证据验收。

5. amber 证据为 500 张谱、103,000 个峰，适配器与 rainbow 逐点一致，mzML 经 pyteomics 回读一致。该证据只证明此切片的适配器透明度与 mzML 保真，**不证明所有 Agilent 变体的仪器科学正确性**。

6. 真实碎裂 MS/MS 使用 CC0 PRIDE `PXD030293/180814-Sample19.d` 与同名 MGF。将两者放在 `$AGILENT_RAW_SAMPLE_ROOT/PXD030293/` 后运行 `pytest tests/test_real_qtof_msms.py -q`；样本和参考同时存在才执行，缺失时明确 skip。当前 Linux 证据为 4,616 谱、58,753 峰，500 张 MS2 的 40,250 个峰与 PRIDE 参考匹配，mzML 独立回读逐值一致；文本格式存在声明的十进制舍入。

## 当前状态

最近完整复验的产品/测试代码 HEAD：`a2b8495e7744ccc4f8bf7a9f27b241b4b0bebdd3`。该提交只修复真实 fixture 的 opt-in 测试门控，产品源码与 `39ca4f1` 相同。从该纯提交建立 detached worktree，注入本地 opt-in fixtures 与 PRIDE Q-TOF 样本后：

- **完整套件：1498 passed / 0 failed / 0 errors / 5 skipped / 0 xfailed / 0 xpassed，143.98 秒**；JUnit 为 1503 tests（含 5 skip）、累计 143.945 秒，与 pytest 墙钟分开记录。5 个 skip 为 1 个非默认大型性能组合和 4 个 green 非默认大样本用例，不计为通过。耗时不是性能基准。
- **无 fixture 干净克隆门控：1343 passed / 0 failed / 149 skipped，57.90 秒**；JUnit 为 1492 tests、累计 57.860 秒。修复前同一 `266c6d2` 干净克隆为 1348 passed / 45 failed / 99 skipped；45 个失败来自真实 fixture 缺失时未 skip 及一个错误要求测量二进制入库的安全测试。现在仅缺失对应输入的 `real` 用例 skip，合成测试继续执行；注入相同样本后，受影响文件与写回 benchmarks 定向复验为 **228 passed / 0 skipped / 7.20 秒**，防止靠扩大 skip 制造绿色。
- 真实 PRIDE Q-TOF 集成测试包含在上述全套中；产品基线 `39ca4f1` 的 wheel 隔离环境另完成双后端、PRIDE 和 rainbow→mzML 独立验收：4,616 谱、58,753 峰逐值一致，500 个 CE 来源单位 V、0 个 unknown、0 个标准 eV。本测试基础设施提交没有重新构建或冒充新分发。
- 原始 MSScan 补充恢复 500 个 precursor charge 和 500 个 DDScanID parent link；当前精确 220-byte 布局的 rainbow 规范化路径与 OpenARaw 的 m/z 最大绝对差为 `2.2737367544323206e-13`、强度/RT 差为 0，500 个 charge、parent link 和 isolation target 全部匹配。该结果只适用于通过完整 schema、几何、原始记录和后端对齐校验的当前布局。
- 产品基线 `39ca4f1` 的 wheel（100,357 字节，SHA-256 `af9790f5019bf04c9fadcde9839f3b76a3f4e4856f245131858b365f76856fdd`）与 sdist（803,502 字节，SHA-256 `89cb8b936a8bbc27b766f0075024105033d74131c0ef8ec66b87086e673eca8c`）均在全新 Linux 虚拟环境完成隔离安装、真实双后端解码、charge/parent 和 mzML 独立回读；两种包默认路径生成的 mzML SHA-256 相同。
- 最终全套中的 Notebook 用例均通过；独立五轮压力诊断曾出现 **3 passed / 2 failed**，失败均为 pyteomics 回读 cell 的 180 秒超时。随后未修改 Notebook 的基线复验 **5/5 通过**，单轮 10.061–11.350 秒；`266c6d2` 干净 clone 的另五轮 fresh-kernel 也为 **5/5 通过**，单轮 10.129–13.604 秒，运行后树和 Notebook blob 均未改变。间歇性内核问题根因仍未定位，不能称可靠性已完全闭合，也不把这些耗时当作性能基准。
- 本轮原始日志、JUnit、结构化 JSON 与复跑脚本随 CEO 小时报交付；早期 1494/1483/942/928 等计数仅是历史快照，不代表当前 HEAD。

详细证据见 `docs/CEO_ACCEPTANCE.md`。

能力按四个层次标注，避免把“已写代码”说成“已验证”：

| 层次 | 含义 |
| --- | --- |
| 已实现 | 源码与 CLI / API 入口存在 |
| 组件测试 | 仓库内单元测试、静态检查覆盖并通过 |
| 记录性实测 | 对真实采集做过独立比对，证据留存可查 |
| CI 待验 | 流程已在 CI 配置中定义，但本环境尚未实际跑通 |

科学边界与发布阻断见 [docs/BLOCKERS.md](docs/BLOCKERS.md) 和 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)。macOS 核心矩阵和真实样本 `real-fixtures` 工作流均已写入 CI；托管 runner 尚未执行，因此仍不表述为“macOS 已验证”。性能没有 100× 或普遍提速证据；冷缓存与 msconvert 对比未测。OpenARaw 在 amber 和 PRIDE Q-TOF 上已提供实测解码路径，但并非所有 MassHunter 变体都成功。上游 rainbow 1.10 在此 Q-TOF 样本上会误选 352-byte 记录而真实布局为 220-byte；当前适配器对完整字段签名与实际几何精确匹配的窄布局，在临时目录移除 XSD 中未写入二进制的 `NumOfActualsPerScan` 声明，其他文件只读链接、原始采集不变，并逐记录核对扫描数、RT、MS level 和峰数。该样本已由 rainbow 解出 4,616 谱、58,753 峰，与 OpenARaw 和 PRIDE 对拍通过；**这不外推到其他 stride/schema，也不等于上游 rainbow 已修复**。

## 文档索引

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 分层、数据流、模型与后端选择
- [docs/FORMAT_SUPPORT.md](docs/FORMAT_SUPPORT.md) — 输入 / 输出格式矩阵与限制
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — 故障排查、平台状态与已知边界

## 许可证与来源

- 本项目原创源码：MIT License，见 [LICENSE](LICENSE)。
- 可选后端与验证工具的许可和来源见 [NOTICE.md](NOTICE.md)：OpenARaw（Apache-2.0）、rainbow-api 上游源码（LGPL-3.0-or-later）、NumPy（BSD-3-Clause）；pymzML / pyteomics / pyabf 仅用于校验，不是核心运行依赖。
- 真实测量数据不因上游源码许可证而自动获得再分发权。公开树只保留下载器、校验清单和说明；本地真实样本、派生信号与临时输出均 gitignore。B34 需分两层看：
  - **本地历史卫生（已完成）**：公开树与已改写历史中权利未决 fixture、派生信号与 Notebook 内嵌真实图均为 0；干净克隆按文档下载样本后复验 **928 passed / 0 failed / 19 skipped**，证据见 `artifacts/verification/public_history_scan.json` 与 `logs/public_clean_clone_suite.log`。
  - **数据授权与远端核对（仍未解除）**：fixture 测量数据的再分发尚未取得书面授权；远端、fork、镜像与本地缓存副本尚未核对（origin 尚未推送）。在授权落实或样本替换为权属清晰的自生成/许可样本前，不构成可再分发的公开稳定发布。
