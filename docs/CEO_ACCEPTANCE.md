# CEO 验收报告 — 0.1.0 Alpha development snapshot

**结论：当前 Linux 工程回归为 0 failed；真实样本扩展、独立格式回读、公开归档扫描和实际执行的 CEO Notebook 均有通过证据。B34 的公开历史清理与 clean-clone 复验已关闭；版本仍为 Alpha，不是稳定发布。B36 的真实 macOS 执行尚未完成，GitHub 也尚未推送，因此不能宣称公开发布或全部平台验证完成。**

## 1. 验收身份与最终工程计数

- 当前产品/测试代码 HEAD：`a2b8495e7744ccc4f8bf7a9f27b241b4b0bebdd3`；该提交只修复真实 fixture 的 opt-in 测试门控，产品源码与 `39ca4f1` 相同。后续文档状态同步提交只更新说明，不回填或伪造其他 HEAD 的测试证据。
- 平台：Linux x86_64，Python 3.12.11。
- 复验方式：从上述纯提交建立 detached worktree，以本地 opt-in 真实目录或只读目录符号链接提供 fixtures；PRIDE 原始 `.d` 与独立 MGF 通过 `AGILENT_RAW_SAMPLE_ROOT` 提供。所有 fixture 与符号链接均不进入提交。
- 默认全套命令：`PYTHONPATH=src AGILENT_RAW_SAMPLE_ROOT=<local-sample-root> python -m pytest tests/ -q`。
- **完整套件：1498 passed / 0 failed / 0 errors / 5 skipped / 0 xfailed / 0 xpassed，143.98 秒**。JUnit 为 1503 tests（含 5 skip）、累计 143.945 秒，与 pytest 墙钟分开记录。原始 log、JUnit XML、真实双后端/分发 log/JSON 与复跑脚本随本轮 CEO 小时报交付；该 wall-clock 不是性能基准。
- 5 个 skip 均为显式非默认覆盖：1 个大型性能组合、4 个 green 大样本用例。它们不在默认套件中计为通过；green 的历史扩展结果为 15 passed，但不与本轮默认全套相加。
- **无 fixture 干净克隆门控：1343 passed / 0 failed / 149 skipped，57.90 秒**；JUnit 为 1492 tests、累计 57.860 秒。修复前 `266c6d2` 的相同检查为 1348 passed / 45 failed / 99 skipped；失败来自真实 fixture 缺失时未 skip 及一个错误要求测量二进制入库的安全测试。修复只跳过缺少对应输入的 `real` 用例，合成测试继续执行；样本注入后，受影响文件与写回 benchmarks 定向复验为 **228 passed / 0 skipped / 7.20 秒**，完整真实全套恢复为上述 1498 passed / 5 skipped。
- PRIDE Q-TOF 真实集成测试包含在上述 1498 个通过项中；产品基线 `39ca4f1` 的 wheel 隔离环境另完成双后端、PRIDE 峰表/charge 对拍、原始 parent-link 校验、rainbow→mzML 独立回读和原始 MSScan/XSD 哈希保护。本测试基础设施提交未重新构建 wheel/sdist。
- B34 的公开历史清理验证基点仍为 `ffad3458a9fdef59ceafd8f4f5ede7886cb9adeb`；928 passed / 19 skipped 是该历史清理基点的旧结果，不是当前 HEAD 计数。

历史日志中的 785/1/9、811/5、873/10/3 xfail、942/928 等均为并行修复或历史清理期间的快照，不能作为当前结果。当前通过数不外推到 macOS、未执行样本、未启用扩展或未测格式变体。

## 2. 真实样本与独立科学证据

### 2.1 全真实样本扩展

命令：

```bash
PYTHONPATH=src \
AGILENT_RAW_SAMPLE_ROOT=<rainbow-corpus-root> \
AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 \
python3 -m pytest tests/test_real_samples.py -q -ra
```

结果：**15 passed / 0 failed / 0 skipped**。日志：`artifacts/verification/real_samples_include_all.log`；逐样本记录：`artifacts/verification/all_real_samples.json` 与 `docs/ALL_REAL_SAMPLES.md`。

- 13 个 bundle 全部在盘并读取正常：7 个有 MS 数值参考并 verified，6 个辅助通道样本读取正常但无 MS 数值参考。
- green 为 4 个 SIM/monitoring 通道，合计 **587,680** 条；按 `source_file` 与 monitoring 选择后 4/4 通过，每通道扫描数、RT、TIC 和首峰均命中 manifest。yellow 两路 2/2 通过。
- green 实测未发生内存耗尽；大样本 mzML/CSV 全量导出按 manifest 策略 deferred，未写成回读通过。
- bronze/brown/pink/red 等纯辅助采集没有 MS 谱，写 mzML 被 `Acquisition contains no mass spectra` 正确拒绝，属于格式边界而非读取失败。

### 2.2 五样本独立格式回读

`artifacts/verification/real_output_evidence.json`：`all_roundtrips_match=true`、`findings=0`、25 个导出 ok、5 个预期格式边界、0 个意外 blocked。`tests/test_real_output_readback.py` 为 12 passed。

- orange/copper/gold/amber/silver 的 mzML/MS1/MGF/MSP/CSV 按输入 MS level 回读；silver 的 1,861 张 level=2 标签谱由 pyteomics.ms2 文本方言独立读回（3,722 峰）。**silver 是 Agilent 8900 ICP-MS 双通道监测，样本内没有前体 m/z、电荷、隔离窗口或碰撞能证据；这次回读只是级别标签的方言适配，不构成 MS/MS 前体链路验证。**
- copper 的第 4 张真实空扫描由 CSV metadata-only sentinel 保留，独立 parser 回读 4/4，峰数仍为 0。
- silver 的 scan 174/177/178、m/z=12、intensity=-1 原样保留，并与厂商导出 CSV 一致；没有 clip 或普遍非负校验。
- orange 的可恢复 `InstrumentType=LCMS_2-30` 已传入 MS1/MGF/MSP 头部；不可获得的仪器或极性保持未知/省略，不猜测。

### 2.3 七变体红队回读

`artifacts/verification/redteam_variant_evidence.json`：

- reader：7/7 ok；mzML：7/7 经 pyteomics 与 pymzML 双读者一致。
- MS1：6 个 match，silver 的 level=2 标签输入被 MS1 writer 正确拒绝，0 error。
- ABF：4 个 `ok_quantized`，3 个非等间隔输入被严格模式正确拒绝，0 error。
- ABF1 的 signed-int16 量化是 lossy；严格模式只表示不重采样，不再声称 raw/lossless。sidecar 披露量化方法、每通道最大量化误差、近零舍入与 clipping。显式 `resample=True` 另做线性插值，也同样标为 lossy/non-raw。

### 2.4 证据边界

- amber：500/500 scans、103000/103000 peaks，适配器与 rainbow 逐点一致，mzML 独立回读一致；`mzml_spectra_written=500`、`mzml_spectra_read_back=500`、`mzml_peaks_read_back=103000`。
- amber `MSScan.bin` SHA256：`f60c1647469b64fb5f241fa4ae69002f8d9476f8b2751a803054e542df100859`；scientific payload SHA256：`ee55fe7682dcf30e52a1f0028614223c6eebe2178d823a1903e84ed5b52d941f`。原始证据：`artifacts/verification/amber_evidence.json`。
- 真实样本选择基准：`tests/golden_manifest.json`。
- cyan/magenta/gold/copper/silver 的适配器对照是 **same-backend transparency**，不是双解码器科学互证；OpenARaw 2.0.0 对这些旧变体的支持边界不因新样本而消失。
- 只有 silver 有厂商 CSV 独立数值参考；gold/copper 尚缺独立厂商数值真值。任何相同样本回读均不外推为所有 Agilent 变体的仪器科学正确性。

### 2.3 真实 Q-TOF 碎裂 MS/MS 新增证据

- CC0 PRIDE `PXD030293/180814-Sample19.d` 经固定 MD5/SHA-256 校验。OpenARaw 路径实际读出 **4,616 谱（4,116 MS1 + 500 MS2）、58,753 峰，其中 MS2 为 40,250 峰**；500/500 MS2 有 precursor m/z、isolation target 和 CE 数值。`AcqMethod.xml` 唯一 AutoMS2 ramp 为 slope=3.6、offset=-4.8，500/500 逐谱公式残差均在两位小数舍入范围内，因此 CE 源单位标为 V；数值不改写。
- 同项目 PRIDE MGF 按专用 checksum 清单校验。500/500 scanId 与逐谱峰数一致；m/z 最大绝对差 `4.996e-7`、强度最大绝对差 `5.003e-11`、RT 最大绝对差 `5.69e-14` 秒，差异处于参考文本的小数舍入量级。
- 真实样本曾暴露 mzML/MGF 错拒 target-only isolation、混合级别未筛选 MS1/MS2 三个缺陷；均以修复前失败、修复后通过的测试锁定。修复后 mzML 经 pyteomics 回读 4,616 谱、58,753 峰逐值一致；MS1 为 4,116 谱/18,503 峰，MS2 为 500 谱/40,250 峰，MGF/MSP/CSV 也完成对应回读。文本格式按声明精度舍入，不称无损。
- **新增恢复与剩余边界：**在完整 XSD 字段签名、schema 224-byte 与实际 220-byte 几何、MSPeak 边界和 OpenARaw 扫描对齐均通过时，原始 MSScan 补充恢复 500/500 precursor charge 与 500/500 DDScanID parent link；charge 分布为 2+:292、3+:165、4+:42、5+:1，与 PRIDE 逐谱 500/500 一致。全部 parent link 指向更早的 MS1，只有 168/500 恰好为前一张扫描，mzML 写出 500 个 charge state 和 500 个 precursor spectrumRef。MS2 charge=0 仍表示未知；lower/upper offset 和 activation 未解出。500 个 CE 均为 `source collision energy unit=V` 扩展字段，0 个 unknown、0 个标准 eV；V 不自动换算或冒充 eV，其他采集公式缺失、歧义或逐谱不匹配时仍保持未知。PRIDE MGF 不含 CE 或原始 parent link，不能独立证明这两项。上游 Rainbow 1.10 对该样本误选 352-byte × 2,885 记录，真实布局为 220-byte × 4,616；当前适配器对精确匹配的窄布局使用临时 XSD 规范化，原始采集不变，并逐记录交叉核对扫描数、RT、MS level 与峰数。Rainbow 路径现已解出 4,616 谱、58,753 峰，与 OpenARaw 的 m/z 最大绝对差约 `2.274e-13`、强度/RT 差为 0；500 charge、500 parent link、500 isolation target 与 CE 值匹配，PRIDE 对拍及 mzML 回读通过。**该兼容不外推到其他布局，也不等于上游 Rainbow 已修复。** 当前只有 Linux 实测，**macOS 未通过**。详见 `docs/MS2_PRECURSOR_GAP.md` 与 `tests/test_real_qtof_msms.py`。

## 3. CEO Notebook、打包与公开树

- `notebooks/quickstart.ipynb` 已在强制合成模式用新鲜内核实际执行并保存文本输出：18 个 code cell，执行计数 1–18，0 error；当前提交的 Notebook 验收包含在上述完整套件中，最终全套为 0 failed。
- 产品基线 `39ca4f1` 的独立五轮 fresh-kernel 压力诊断曾出现 **3 passed / 2 failed**，失败均为 pyteomics 回读 cell 的 180 秒超时；随后未修改 Notebook 的基线复验为 **5/5 通过、0 失败，单轮 10.061–11.350 秒**。`266c6d2` 干净 clone 的另五轮 fresh-kernel 也为 **5/5 通过**，单轮 10.129–13.604 秒，运行后工作树干净且 Notebook blob 与 HEAD 完全一致。逐轮 JSON 与原始日志均保留，间歇性内核问题根因尚未定位，不能称可靠性已完全闭合；这些耗时不是性能基准。
- 无 fixture 的 clean clone 默认使用明确标注的合成 fallback；`AGILENT_RAW_NOTEBOOK_FETCH=1` 才调用固定 commit 下载器。真实 orange/copper/gold 路径由独立测试在本机样本上执行。
- 公开 Notebook 不含真实谱图 PNG/base64，也不含旧严格 ABF“无损”口径；真实路径不会被合成输出冒充。
- `scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold` 从固定 rainbow commit 下载到 gitignored `tests/fixtures/`，逐文件校验 SHA-256；下载器已做联网、重复 skip、篡改拒绝与 force 恢复 smoke。
- `tests/test_public_archive.py`：3 passed；当前 index 与 HEAD archive 不含 4 个权利未决 `.D`、派生 mzML/MS1/MS2/ABF 或 Notebook 内嵌真实 PNG。
- 当前产品提交 `39ca4f1` 的 wheel/sdist 均已从纯提交构建，并分别在全新 Linux 虚拟环境安装 MassHunter 后端与独立回读依赖后完成真实双后端 Q-TOF 解码和 mzML 独立回读：4,616 谱、500 MS2、58,753 峰、500 charge、500 parent link、500 isolation target、500 个来源 V，mzML 数组逐值一致。wheel 为 100,357 字节，SHA-256 `af9790f5019bf04c9fadcde9839f3b76a3f4e4856f245131858b365f76856fdd`；sdist 为 803,502 字节，SHA-256 `89cb8b936a8bbc27b766f0075024105033d74131c0ef8ec66b87086e673eca8c`。两种包默认路径生成的 mzML SHA-256 均为 `3122b255f56fae6ab83e29bfab1ecc91786669401b4b6afdd89f03f60460168f`；wheel 另通过 PRIDE、rainbow→mzML 和原始文件哈希保护复验。核心运行依赖仅 NumPy，后端和独立验证库为 extras。

## 4. 性能与未覆盖边界

- benchmark 三组：57 passed、1 个大型组合 skip、0 xfail/xpass。
- `artifacts/verification/bench_orange_20261217.json` 的 orange warm 单轮记录：agilent 469 scans / 282512 raw-pairs，rainbow 469 scans / 248409 binned-grid-nonzero；OpenARaw 为 blocked，原因含 `AcqData directory not found`。synthetic 数字只验证管线，标记 `provisional`。
- Linux 兼容性历史组件证据为 **18 passed**，见 `logs/linux_compat_20261217_174510.log`。
- 同委派后端与跨 peak-basis 组合标为 not comparable；无 cold-cache 权限时记 unsupported，不生成 cold 时间；RSS 区分 peak 与 current whole-process sample。
- **100× 未测量、未达成；不提供普遍提速结论。冷缓存与 msconvert 对比未测。**
- macOS **未执行**；核心 CI 矩阵与真实样本 `real-fixtures` 工作流均已配置。真实样本流程在 Linux 的精确预演为 58 passed / 4 skipped（4 个 green 大样本默认关闭），日志为 `logs/real_fixture_ci_rehearsal.log`；这不构成托管 macOS runner 证据。本地 Mac 离线，匿名仓库/Actions 核验无可用 job 证据。B36 未关闭。
- B34 已关闭：公开仓库全部历史扫描 449 个对象路径，权利未决 fixture、派生 mzML/MS1/MS2/ABF 和 red-team 信号路径均为 0；Notebook 历史仅保留一个无嵌入真实 PNG 的清理版本。随后从该仓库重新 clone，按文档下载并逐文件校验 4 个样本，全套件 928 passed / 0 failed。证据：`artifacts/verification/public_history_scan.json` 与 `logs/public_clean_clone_suite.log`。origin 尚未成功推送。

## 5. 发布判断与团队实数

- 可以表述：**0.1.0 Alpha 开发快照；Linux 默认工程套件 0 failed，公开历史清理与干净克隆复验已完成，保留上述科学与平台边界。**
- 不得宣称稳定版、生产可用、全变体科学正确或已经推送 GitHub；100× 未测量、未达成，macOS 未执行。
- 团队治理：平台硬并发上限为 **20**，最后可核实的实名快照为 20 working；本小时最新实名名册与 `39ca4f1`、本测试修复提交 `a2b8495` 的具名独立红队结论尚未完整返回，因此不宣称 22 个同时活跃或独立红队已通过。收尾采用提交波次，不虚报人数或审查结论。

B01–B35、B37 已由普通通过测试闭合；B36 macOS 实跑仍为发布阻断，逐条修复 commit 见 `docs/BLOCKERS.md`。
