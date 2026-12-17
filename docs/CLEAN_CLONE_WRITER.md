# Clean-Clone 发布包 Writer 独立回读核验（CLEAN-CLONE WRITER）

- 生成时间：2026-12-17T20:31:19+0800
- 检出路径：`<workspace-root>/uniconvert-public`（公开发布包克隆）
- HEAD：`b4f7b385fd055dc50de2bd64d5e29211901da7ea`（`docs(release): close public-history and clean-clone gate`）
- 结构化原始记录：`artifacts/verification/clean_clone_writer.json`
- 派生信号工作目录：`artifacts/verification/clean_clone_work/`（`.gitignore` 覆盖，不入库）

> 本核验在**发布包克隆**中进行，不复用开发源树 `agilent-raw` 的 942 全套测试；不修改 `src/` 产品代码，不执行 commit，不触碰 remote。

## 1. 结论（先读）

- 两个已固定 fixture（amber、orange）从发布包克隆中经 `open_raw` → `convert` 生成 mzML 与 MS1，再用**独立第三方读者**回读逐点比对：**42 项检查全部通过，0 失败，0 未决**。
- mzML 由 **pyteomics 5.0.2** 与 **pymzML 2.6.1** 两套读者独立回读；MS1 由 **pyteomics 5.0.2（ms1 方言）** 回读。扫描数、峰数、逐点 m/z、强度、保留时间、MS 层级、极性与谱形（profile/centroid）均与源读取一致。
- amber：500 张 MS1 谱、103,000 个峰，negative、profile；orange：469 张 MS1 谱、282,512 个峰，polarity `unknown`、centroid。orange 的极性缺失是源数据 `unknown` 的如实映射，**不是 writer 缺陷**。
- 证据范围仅限于这两个固定切片的 writer/reader 保真度；**不证明所有 Agilent 变体的仪器科学正确性**，也不覆盖 ABF 重采样 sidecar、MS2 activation 语义等本核验未触及的路径。

## 2. 环境与依赖

| 项 | 值 |
|---|---|
| Python | 3.12.11 |
| 平台 | Linux-6.6.95.bck.4-rc5-amd64-x86_64-with-glibc2.35 |
| NumPy | 1.26.4 |
| pymzML | 2.6.1（校验用，非核心运行依赖） |
| pyteomics | 5.0.2（校验用） |
| pyabf | 2.3.8（校验用） |
| rainbow-api | 1.10.0 |
| lxml | 6.1.3 |

运行方式：`PYTHONPATH=src python3 …`（未做 editable install，按发布包源码路径导入 `agilent_raw`）。转换调用 `convert(input, output, output_format, writer_options={"overwrite": True})`；读取调用 `open_raw(path)`，未传后端关键字参数。

## 3. Fixture 校验

下载/校验脚本：`scripts/fetch_rainbow_fixtures.py`；上游仓库 `evanyeyeye/rainbow`，固定 commit `64d45b034f74b3f004f6419ca54057178a37a2f2`；逐文件以内嵌 manifest 的 SHA-256 字节级比对。

| Fixture | 布局 | manifest 文件数 | 校验通过 | 缺失 | 哈希不符 | 状态 |
|---|---|---:|---:|---:|---:|---|
| amber | MassHunter `AcqData/` | 5 | 5 | 0 | 0 | verified |
| orange | ChemStation `ACQ.M/`（含 `DA.M/` 副本） | 38 | 38 | 0 | 0 | verified |

关键文件哈希（节选，全量见 JSON `variants[].key_hashes`）：

| Fixture | 文件 | SHA-256 |
|---|---|---|
| amber | `AcqData/MSScan.bin` | `f60c1647469b64fb5f241fa4ae69002f8d9476f8b2751a803054e542df100859` |
| orange | `ACQ.M/ACQ.MS` | `62a2fe50154d22c9a976af28a76144795354d87fe5c14ad038f800adf66f7e32` |

## 4. 方法与容差

对每个 fixture，先在发布包内读取源谱（`iter_spectra`），记录扫描数、峰数、层级、极性、谱形、RT 区间与源负载摘要哈希（`payload_sha256`）；随后分别转换为 mzML 与 MS1，再由独立读者回读，与源谱逐谱、逐峰比对。

- mzML（f64 存储，无损）：m/z `rtol=1e-6, atol=1e-6`；强度 `rtol=1e-6, atol=1e-6`；RT `abs=1e-6 s`。
- MS1（六位小数 m/z、强度六位有效数字的文本约定）：m/z `rtol=1e-6, atol=1e-4`；强度 `rtol=1e-5, atol=0.01`；RT `abs=1e-6 s`。MS1 文本不是无损浮点 round-trip，容差按该文本精度设定。
- 0-peak 谱在 pyteomics 中缺少数组键，回读时按空数组处理。

## 5. 逐变体结果

### 5.1 amber（MassHunter，negative，profile）

源读取：500 张谱 / 103,000 峰；MS1；RT 2.452 – 252.154 s；源负载摘要 `ee55fe7682dcf30e…`。

| 产物 | 路径 | 字节 | 写入谱数 | 回读读者 | 回读谱数 | 回读峰数 |
|---|---|---:|---:|---|---:|---:|
| mzML | `artifacts/verification/clean_clone_work/amber.mzML` | 2,184,384 | 500 | pyteomics | 500 | 103,000 |
| mzML | 同上 | — | — | pymzML | 500 | 103,000 |
| MS1 | `artifacts/verification/clean_clone_work/amber.ms1` | 1,567,477 | 500 | pyteomics.ms1 | 500 | 103,000 |

产物哈希（JSON 内为全量）：mzML `5aed44a1e8599b6d…`；MS1 `386cb09351c089aa…`。

### 5.2 orange（ChemStation，unknown，centroid）

源读取：469 张谱 / 282,512 峰；MS1；RT 1.420 – 178.604 s；源负载摘要 `313da1186c4a03d8…`。

| 产物 | 路径 | 字节 | 写入谱数 | 回读读者 | 回读谱数 | 回读峰数 |
|---|---|---:|---:|---|---:|---:|
| mzML | `artifacts/verification/clean_clone_work/orange.mzML` | 2,796,761 | 469 | pyteomics | 469 | 282,512 |
| mzML | 同上 | — | — | pymzML | 469 | 282,512 |
| MS1 | `artifacts/verification/clean_clone_work/orange.ms1` | 4,389,587 | 469 | pyteomics.ms1 | 469 | 282,512 |

产物哈希：mzML `159ebf9544d64cb0…`；MS1 `f7be9d737e8b0f66…`。

orange 源极性为 `unknown`：mzML 中既不写 positive 也不写 negative CV 参数，MS1 文本不写 polarity 行；回读比对按此契约处理，结果一致。

## 6. 检查明细（42 项，全部 pass）

| Fixture | 格式 | 读者 | 检查项 | 数量 | 结果 |
|---|---|---|---|---:|---|
| amber | mzML | pyteomics | scan_count, peak_count, mz_pointwise, intensity_pointwise, rt_seconds, ms_level, polarity, representation | 8 | pass |
| amber | mzML | pymzML | scan_count, peak_count, mz_pointwise, intensity_pointwise, rt_seconds, ms_level | 6 | pass |
| amber | MS1 | pyteomics.ms1 | scan_count, peak_count, mz_pointwise, intensity_pointwise, rt_seconds, representation, polarity | 7 | pass |
| orange | mzML | pyteomics | 同上 8 项 | 8 | pass |
| orange | mzML | pymzML | 同上 6 项 | 6 | pass |
| orange | MS1 | pyteomics.ms1 | 同上 7 项 | 7 | pass |

汇总：`checks_total=42`，`checks_passed=42`，`checks_failed=0`；逐条状态与 `detail` 见 JSON `checks` 数组。运行耗时约 10.07 s（含两次格式转换与三套读者回读）。

## 7. 边界与未外推

- 本证据只覆盖 amber、orange 两个固定切片；amber 的结论不外推到 orange，两者结论也不外推到 copper、gold 或其他未纳入本次的 Agilent 变体。
- 读者与适配器一致，只证明 writer/reader 在这些切片上的透明度与保真；**不等于**对原始仪器测量值、定量精度或科学正确性的独立证明。
- 本次两个 fixture 均为 MS1 单层级；未触发 MS2 precursor / activation 回读，也未走 ABF 重采样与 sidecar 路径。已知遗留边界（mzML 空/非数值数组 schema、MS2 activation 语义；convert 侧 sidecar 孤儿化）不在本 clean-clone 回读核验范围内，不因此次通过而关闭。
- 环境告警（pymzML `No index found` / `term not found (MS:1000031)`）为读者侧术语表/索引提示，不影响本次逐点数值比对结果。

## 8. 约束声明

- 未修改 `src/` 下任何产品代码；未运行 `git commit`；未添加、删除或推送任何 remote 引用。
- 派生 `.mzML` / `.ms1` 仅保留在被 gitignore 的工作目录；入库证据仅为本报告与标量 JSON。
- 本报告不转述开发源树 942 全套测试的通过口径；该口径的证据归属源树验收文档。
