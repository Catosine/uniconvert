# Fixture 数据再分发权审查（独立第二方案）

- 审查日期：2026-12-17（Asia/Shanghai）
- 审查对象：本仓库 `tests/fixtures/` 下的真实 Agilent 采集切片、由其派生的输出产物，以及打包/分发边界
- 上游来源：https://github.com/evanyeyeye/rainbow ，`tests/inputs/` 测试语料；固定上游提交 `64d45b034f74b3f004f6419ca54057178a37a2f2`（rainbow-api 1.10.0，见 `tests/golden_manifest.json` 的 `provenance.commit`）
- 审查性质：本文件是对 `docs/RELEASE.md` §4.1、`NOTICE.md`、`tests/fixtures/README.md` 既有结论的独立复核与补充盘点，不替代上述文件

> **免责声明**：本文件是工程侧的权利状态盘点与风险记录，**不是法律意见**，不构成对任何数据授权状态的法律认定。文中「未取得单独许可授权」是指**在所查材料中未发现明确的再分发许可证据**，不等于已判定侵权，也不等于已获得授权。任何公开发布前的权利处置，应由有权法务人员或外部律师确认。本仓库任何文档均不得表述为「fixture 数据已获 LGPL 授权」或「上游已许可再分发」。

## 1. 结论摘要

1. **代码与数据必须分开定性。** 上游 rainbow 的源码以 LGPL-3.0-or-later 发布；LGPL/GPL 是软件著作权许可，其授权对象是「库 / 程序」源码，**并不自动延伸到随仓库附带的测量采集数据**。所查上游材料中，未发现对这些 `.D` 采集数据的单独再分发许可、数据条款或第三方授权说明。
2. **本仓库已提交的 4 个真实采集切片（`orange.D`、`copper.D`、`gold.D`、`amber.D`）数据权利状态未决。** 它们当前仅适合内部/本地与受控 CI 测试使用；在取得明确授权、或替换为权属清晰的样本之前，不得随任何公开发布的 sdist / wheel / 公开仓库快照对外再分发。
3. **打包排除在当前树与已构建产物中基本到位。** 已实际解包核验：wheel 不含 fixture；sdist 仅含 `tests/fixtures/README.md` 来源说明，不含二进制载荷。但 git 历史中仍留存 fixture 二进制及由其派生的转换输出（mzML / ms1 / abf）与 Notebook 内嵌谱图图片；历史清理、改写或 force-push 不在本审查执行者权限内，须由负责人（CEO/维护者）决策。
4. **未决阻断项对应 B34**（见 `docs/BLOCKERS.md`）：公开再分发权利未单独厘清。本审查未发现可关闭该阻断项的新证据。

## 2. 审查范围与方法

- 读取本仓库：`LICENSE`、`NOTICE.md`、`README.md`、`MANIFEST.in`、`pyproject.toml`、`tests/fixtures/README.md`、`tests/golden_manifest.json`、`.github/workflows/ci.yml`、`tests/test_real_samples.py`、`docs/RELEASE.md`、`docs/BLOCKERS.md`、`docs/CEO_ACCEPTANCE.md`。
- 盘点当前工作区与 git 跟踪文件：fixture 目录、`artifacts/verification/` 派生输出、`notebooks/`、`.research/`、`tests/data/`、`dist/`。
- 解包核验已构建的 `dist/agilent_raw-0.1.0-py3-none-any.whl` 与 `dist/agilent_raw-0.1.0.tar.gz` 的实际内容。
- 在线核查上游仓库的许可文件、README、打包清单与 `tests/inputs/` 目录结构；上游固定提交通过其 `pyproject.toml` 可解析（版本 1.10.0、LGPL-3.0-or-later）。
- 本审查未访问上游私有 issue/邮件、未联系上游作者或数据原始权利人；GitHub issues 检索页在本环境不可达，相关结论见 §7 证据缺口。

## 3. 代码许可与数据权利的边界

### 3.1 适用概念（事实层面，非法律意见）

- **源码许可**：LGPL-3.0-or-later 约束的是上游库程序（`rainbow/` 包）的复制、修改与再分发；本仓库通过公开 Python API 使用 rainbow，未把上游源码 vendoring 进本仓库（见 `NOTICE.md`）。
- **测量数据**：`.bin` / `.MS` / `.CH` 等载荷是仪器采集得到的谱图与色谱信号，著作权/数据权利通常可能归属于采集实验室、仪器使用方或数据委托方，上游仓库维护者不一定是数据权利人。把代码许可证套用到附带数据集上，在许可文本上没有依据。
- **「放在公开仓库里」不等于许可授予**：公开可访问只是获取途径，不构成对数据的明示许可；若上游本身并非数据权利人，其托管行为也不能转授本仓库再分发的权利。
- **Copyleft 的适用范围**：LGPL 的义务针对被许可的库代码；本仓库自行实现的解析器源码为 MIT。测量数据与程序代码是不同类别的对象，数据侧的复制与再分发需按其自身权属状态单独判断。

### 3.2 本仓库源码许可

- `LICENSE`：MIT License，Copyright (c) 2026 agilent-raw contributors。该许可仅覆盖本项目原创源码；许可文本中没有对附带数据的授权条款。
- `pyproject.toml`：`license = "MIT"`；`license-files = ["LICENSE", "NOTICE.md"]`。

## 4. 上游逐条证据

> 以下 URL 均为 2026-12-17 可访问的上游公开位置；「判定」列是基于所读文本的工程判断，不是法律定性。

| # | 证据 | 来源 URL | 读到的内容 | 判定 |
|---|---|---|---|---|
| U1 | 上游仓库主页 | https://github.com/evanyeyeye/rainbow | 公开仓库；About 区标注 “LGPL-3.0, GPL-3.0 licenses found”；作者 Evan Shi、Eugene Kwan 及贡献者 | 许可标识指向代码许可，未在主页声明数据条款 |
| U2 | 上游包元数据 | https://github.com/evanyeyeye/rainbow/blob/main/pyproject.toml （raw: https://raw.githubusercontent.com/evanyeyeye/rainbow/main/pyproject.toml ） | `license = {text = "LGPL-3.0-or-later"}`；classifier `License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)`；`version = "1.10.0"` | 项目级代码许可声明；未在元数据中声明任何数据许可 |
| U3 | GPL-3.0 许可文本 | https://github.com/evanyeyeye/rainbow/blob/main/COPYING | GNU GPL v3 全文；序言将许可对象表述为 “a free program” / “work”（软件作品） | 软件 copyleft 文本，未授予任何数据集复制许可 |
| U4 | LGPL-3.0 许可文本 | https://github.com/evanyeyeye/rainbow/blob/main/COPYING.LESSER | LGPL v3 文本；定义 “The Library”/“covered work” 为受本许可约束的软件库；条款围绕目标代码、合并作品、对应源码展开 | 许可范围是库代码；不构成对捆绑测量数据的再分发授权 |
| U5 | 上游 README | https://github.com/evanyeyeye/rainbow/blob/main/README.md （raw: https://raw.githubusercontent.com/evanyeyeye/rainbow/main/README.md ） | “Contents” 一节说明 `rainbow/` 为库代码、`docs/` 为文档生成代码、`tests/` 为单元测试；全文无数据来源、数据许可、样本使用限制或致谢授权声明 | 未发现数据许可或权利人声明 |
| U6 | 上游测试输入目录 | https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs | 30+ 个颜色命名的 bundle（含 `amber.D`、`copper.D`、`gold.D`、`orange.D`、`cyan.D`、`magenta.D`、`silver.D`、`yellow.D` 等）；目录内仅有三份按格式分写的 README 说明 | Agilent `.D` bundle 没有独立的来源/许可说明文件 |
| U7 | 第三方格式样本说明（上游 `.prm` 测试文件 README） | https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs | 其中一份说明描述四个真实单针采集的同长度原位匿名化（样品名、方法名、用户名、主机名、序列号占位化）；未声明许可或再分发授权 | 记录了匿名化处理；未给出数据权利授予 |
| U8 | OpenLab 结果说明 | https://raw.githubusercontent.com/evanyeyeye/rainbow/main/tests/inputs/README_sirslt.md | 描述 `.sirslt` 匿名化；其中仅 `.amx` 采集方法注明来自 Ethan Bass 的 chromConverterExtraTests、以 CC0 1.0 发布；另有 p3bm 在 PR #82 分享的运行样本 “byte for byte as shared”，未注明许可 | 唯一明确的第三方数据许可（CC0 1.0）只覆盖部分 `.amx` 方法；本仓库复制的 Agilent `.D` 二进制采集数据不在该明确授权范围内 |
| U9 | 上游打包清单 | https://github.com/evanyeyeye/rainbow/blob/main/MANIFEST.in （raw: https://raw.githubusercontent.com/evanyeyeye/rainbow/main/MANIFEST.in ） | `prune tests`；注释说明测试套件 “reference large binary fixtures”，sdist 不打包测试；wheel 仅发布 `rainbow*` 包 | 上游自身也把测试与大二进制 fixture 排除在分发包之外；可作为分发边界参照，但不构成数据许可证据 |
| U10 | 上游发布说明 | https://raw.githubusercontent.com/evanyeyeye/rainbow/main/RELEASING.md | 全文未提及 fixture、测试输入或数据许可条款 | 未发现补充的数据权利条款 |
| U11 | 固定上游提交 | https://github.com/evanyeyeye/rainbow/tree/64d45b034f74b3f004f6419ca54057178a37a2f2 | 该提交可解析；其 `pyproject.toml` 为 `version = "1.10.0"`、`license = {text = "LGPL-3.0-or-later"}`，与 `tests/golden_manifest.json` 记录一致 | 来源提交锚点可复核；不改变数据权利未决的判断 |

### 4.1 上游材料中发现的明确许可子集（边界记录）

- CC0 1.0 声明仅见于上游 `README_sirslt.md` 转述的 `.amx` 方法：来源 https://github.com/ethanbass/chromConverterExtraTests ，许可文本 https://creativecommons.org/publicdomain/zero/1.0/ 。
- 本仓库 `tests/fixtures/` 内没有 `.amx` 文件；该 CC0 子集**不能**作为本仓库 4 个 `.D` bundle 的授权依据。

## 5. 本仓库数据清单与分发状态

### 5.1 已跟踪的真实采集 fixture（权利状态：未决）

路径前缀 `tests/fixtures/`；共 56 个文件，约 2.6 MB；随基线语料提交 `97728e1`（`chore: establish integration contract and real validation corpus`）进入 git 历史。

| Fixture | 格式族 | 主要载荷 | 用途 | 上游对应位置 |
|---|---|---|---|---|
| `orange.D` | ChemStation LC-MS | `MSD1.MS`、`ACQ.M/ACQ.MS`、`DA.M/ACQ.MS`、`ADC1A.CH` 及方法/寄存器旁文件 | 旧式大端 `.ms` 解码器与端到端 mzML 测试 | https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs/orange.D |
| `copper.D` | MassHunter AcqData | `MSScan.bin`、`MSPeak.bin`、`MSProfile.bin` | centroided 谱图、逐扫描 m/z 标签测试 | https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs/copper.D |
| `gold.D` | MassHunter AcqData | `MSScan.bin`、`MSPeak.bin`、`MSProfile.bin` | 第二个独立 centroided 布局测试 | https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs/gold.D |
| `amber.D` | MassHunter AcqData | `MSProfile.bin`、`MSScan.bin`、`MSMassCal.bin` | Profile/LZF 回退与回归测试 | https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs/amber.D |

### 5.2 fixture 旁文件中保留的采集元数据（事实记录）

`orange.D` 的旁车文本文件仍保留原始采集上下文（未做匿名化处理的记录可见）：

- `MSPARMS.txt`：采集路径 `C:\Chem32\1\DATA\11NOV2019_TEST 2019-11-14 15-07-42\002-0101.D`；Operator `Sample Analyst`；Instrument `LCMS_2-305A`；采集时间 `Thu Nov 14 15:11:33 2019`。
- `MSD1.MS` 头部：`Sample Analyst`、`14 Nov 19 3:08 pm -0500`、`LCMS_2-30`、方法名 `PURITY_HPLC.M`。
- `RUN.LOG`：vial 号、泵压、柱温与运行时间戳。

这些标识是否构成个人信息或实验室机密，需按数据来源语境评估；上游对这几个 `.D` bundle 没有像其他格式 bundle 的匿名化说明那样给出处理记录（见 U7、U8）。

### 5.3 由 fixture 派生、已跟踪的产物（派生数据，权利状态随源数据未决）

| 位置 | 内容 | 跟踪情况 | 打包情况 | 备注 |
|---|---|---|---|---|
| `artifacts/verification/redteam_work/<amber,copper,cyan,gold,magenta,silver>/` | 转换输出：`.mzML`、`.ms1`、`.abf` | 已跟踪于 git | `MANIFEST.in` `prune artifacts`；不进 sdist/wheel | 转换输出仍携带原始信号数组，属于源数据的派生复制；其中 cyan/magenta/silver 的输入 bundle 并未提交，仅派生输出留在库内 |
| `artifacts/verification/variant_mzml/` | 5 个 `.mzML` | 已跟踪 | 同上，不打包 | 派生谱图文件 |
| `artifacts/verification/amber.mzML` | amber.D 无损转换产物 | 已跟踪 | 同上，不打包 | 2.18 MB；哈希记录于 `amber_evidence.json` |
| `artifacts/verification/*.json` 证据文件 | 扫描数、峰数、TIC 最大值、SHA-256、平台与耗时等标量/哈希 | 已跟踪 | `prune artifacts`，不打包 | 未内嵌信号数组；风险等级低于二进制派生输出 |
| `notebooks/quickstart.ipynb` | 4 张内嵌 `image/png` 谱图（约 186 KB base64 前字节），由 fixture 渲染 | 已跟踪 | `MANIFEST.in` `recursive-include notebooks *.ipynb`，**进入 sdist** | 派生可视化产物；公开发布前应清空输出单元格或改用开放/合成样本重新生成 |
| `tests/golden_manifest.json` | 13 个样本的参考标量（扫描数、首末保留时间、TIC 最大值等）与来源锚点 | 已跟踪 | `recursive-include tests *.py *.json`，**进入 sdist** | 不含原始数组；provenance 记录了上游仓库、提交与局限声明 |

### 5.4 不入库 / 本地产物（已排除）

| 位置 | 内容 | 状态 |
|---|---|---|
| `.research/` | 上游仓库本地克隆（如 OpenARaw） | `.gitignore` 忽略；`MANIFEST.in` `prune .research`；git 未跟踪 |
| `tests/data/` | 下载的外部采集大包 | `.gitignore` 忽略；`MANIFEST.in` `prune tests/data`；当前工作区为空 |
| `logs/`、`.pytest_cache/`、`__pycache__/`、`*.egg-info/`、`build/`、`dist/`、`*.partial` | 运行日志、缓存、构建产物 | gitignore / MANIFEST 排除 |
| `benchmarks/` | 基准脚本与结果文档 | `MANIFEST.in` `prune benchmarks`；不含采集原始数据 |

### 5.5 已构建产物实际核验结果（2026-12-17）

- **wheel** `dist/agilent_raw-0.1.0-py3-none-any.whl`：24 个条目，仅 `agilent_raw/` 包源码与 dist-info（含 LICENSE、NOTICE.md）；无 tests、无 fixtures、无 `artifacts/` 输出。
- **sdist** `dist/agilent_raw-0.1.0.tar.gz`：104 个条目；fixture 相关条目仅 `tests/fixtures/README.md`；未发现 `.bin` / `.MS` / `.CH` 等 fixture 二进制载荷。sdist 内含 `notebooks/quickstart.ipynb` 与 `tests/golden_manifest.json`（见 §5.3）。
- `MANIFEST.in` 关键规则：`recursive-exclude tests/fixtures *` 后 `include tests/fixtures/README.md`；`prune artifacts`、`prune tests/data`、`prune .research`、`prune benchmarks`、`prune logs`。

### 5.5.1 测试与 CI 的本地/opt-in 解析路径

- 环境变量（见 `tests/test_real_samples.py` 模块文档与 `tests/golden_manifest.json`）：
  - `AGILENT_RAW_SAMPLE_ROOT`：样本 bundle 根目录；
  - `AGILENT_RAW_SAMPLE_<SAMPLE_ID>`：单个 bundle 绝对路径覆盖；
  - `AGILENT_RAW_SAMPLE_CACHE`：库外下载缓存目录；
  - `AGILENT_RAW_SAMPLE_DOWNLOAD=1`：允许在 bundle 缺失时按配置的来源 URL 下载；**默认关闭，清单中未提交任何来源 URL**；
  - `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1`：纳入 `default: false` 的大/非主覆盖样本；
  - `AGILENT_RAW_RUN_REAL=0/false/no`：显式跳过全部真实样本测试；
  - `AGILENT_RAW_TEST_BUNDLE`：CI 大包位置覆盖。
- CI（`.github/workflows/ci.yml`）：大语料任务仅手动触发；`CORPUS_FIXTURE_URL`、`CORPUS_FIXTURE_SHA256` 来自仓库 secrets，`CORPUS_FIXTURE_DIR` 来自仓库变量；仓库配置中不提交 fixture URL、令牌或校验和；下载落点为 gitignored 的 `tests/data/corpus.bundle`。
- manifest 13 个样本条目中，仅 4 个 bundle 存在于本地仓库；其余 9 个（yellow、green、cyan、magenta、silver、bronze、brown、pink、red）依靠环境变量或外部大包解析。

## 6. 风险与未决事项

1. **数据权属未决（阻断 B34）**：4 个提交切片的原始权利人未确认，上游是否有权转授未知；在所查材料中没有书面再分发许可。风险等级：公开发布前必须解除。
2. **派生输出仍在 git 历史中**：即使当前树与分发包排除 fixture 二进制，历史提交 `97728e1` 及其后续提交中的 fixture blob、mzML/ms1/abf 派生产物、Notebook 内嵌图片仍可从历史中取出。公开仓库的历史可见性等同于再分发渠道之一。
3. **推送状态本地无法确认**：`git remote -v` 记录 origin 为 `https://github.com/Catosine/uniconvert.git`，但本地无 `origin/main` 远程跟踪引用；是否已向远端推送、远端是否公开，本环境无法判定。需维护者核对远端与 forks/镜像。
4. **旁车元数据**：`orange.D` 保留了仪器名、操作员占位名、方法名、采集路径与时间戳；是否涉及第三方实验室信息或保密义务，未取得上游/来源方说明。
5. **sdist 中的 Notebook 图片**：当前打包规则未排除 `notebooks/*.ipynb` 的输出单元格；内嵌谱图属于 fixture 的派生可视化，随 sdist 分发。
6. **打包审计覆盖度**：`tests/test_docs_license.py` 现有断言检查的是 `MANIFEST.in` / NOTICE / README 的文本措辞，未直接打开构建后的 sdist/wheel 扫描载荷扩展名与样本名；文本规则正确不等于产物内容必然干净。
7. **证据外推风险**：fixture 均为缩减切片 / m/z 窗口（见 manifest `provenance.caveats`）；权利审查结论同样只覆盖已复制的这些切片，不覆盖上游语料中其他 bundle，也不覆盖未来可能下载的外部大包。

## 7. 可执行的安全替代方案

### 7.1 当前树与打包排除（保持并加固）

- 维持 `MANIFEST.in` 的 `recursive-exclude tests/fixtures *`（仅保留 `tests/fixtures/README.md`）与 `prune artifacts` / `prune tests/data` / `prune .research` / `prune benchmarks` / `prune logs`。
- 新增构建产物扫描测试：在打包后实际打开 wheel 与 sdist 归档，断言不含 fixture 扩展名（`.bin`、`.MS`、`.CH`、`.abf`）与 4 个 bundle 目录名；把 §5.5 的人工核验固化为自动化门禁。
- Notebook 在发布前清空输出单元格（不含内嵌 PNG），或在 `MANIFEST.in` 中排除带输出的 `.ipynb`；示例文档改由合成/开放样本重新渲染。
- 证据文件只保留标量、计数与哈希（现状已基本如此）；不要再把转换出的 mzML/ms1/abf 信号产物提交进仓库。

### 7.2 本地 opt-in 路径（不随发布物分发数据）

- 真实样本一律通过 `AGILENT_RAW_SAMPLE_ROOT` / `AGILENT_RAW_SAMPLE_<ID>` / `AGILENT_RAW_TEST_BUNDLE` 在本地或受控 CI 解析；库外缓存走 `AGILENT_RAW_SAMPLE_CACHE`。
- 下载开关 `AGILENT_RAW_SAMPLE_DOWNLOAD` 保持默认关闭；任何来源 URL、凭据、校验和只能经由 CI secrets / 本地配置注入，不写入仓库清单或打包输入。
- 缺样本时测试跳过（现状），不得以「仓库内已含等价 fixture」为由放行真实样本测试。

### 7.3 权利解除的三条路线（按优先级）

1. **取得书面授权**：联系上游维护者（rainbow-api 作者 Evan Shi、Eugene Kwan，见 U1/U2）并追溯原始采集数据的权利人，取得明确的再分发许可（许可范围、地域、是否允许派生转换输出、署名要求）；授权文本留存进 `NOTICE.md` 与本文件附录。
2. **替换为权属清晰的样本**：
   - 自生成合成 fixture：本仓库单元测试已按真实字节布局构造合成载荷，可扩充为完整的合成回归集；
   - 使用明确开放许可的公开语料（如 CC0 / 公有领域或明示 permissive 数据条款的数据集），逐条记录来源、许可与校验和；
   - 任何替换样本仍需在 `tests/fixtures/README.md` 登记 provenance。
3. **维持内部使用**：在授权落实前，fixture 仅用于本地开发与受控私有 CI；公开 Alpha / stable 发布物不携带未决数据。

### 7.4 历史与已推送副本的处理边界

- **本审查执行者不做以下操作**：不从工作区或历史中删除 fixture、不改写 git 历史、不执行 rebase/filter-repo、不推送、不 force-push；这些动作影响协作与远端可见性，须由负责人决策。
- 待负责人（CEO / 仓库维护者）确认事项：
  1. 核对 origin（`https://github.com/Catosine/uniconvert.git`）及任何镜像/fork 是否已经包含 fixture blob；
  2. 若历史已对外可见：评估历史改写、BFG/filter-repo 清理、关联仓库与缓存副本的同步处置，以及是否需要通知下游；
  3. 若确认无法取得授权：按 §7.3 路线 2 替换样本后，再决定历史清理范围。
- 在上述决策完成前，公开仓库快照、公开 sdist/wheel、公开镜像均不得包含未决数据。

## 8. 发布门禁清单（权利相关）

公开发布前逐项确认，任一项不满足即阻断发布：

- [ ] 4 个 `.D` bundle 的数据再分发许可已书面确认，或已从仓库与分发包移除并替换；
- [ ] 构建后的 wheel/sdist 经归档扫描，不含 fixture 二进制与派生信号产物；
- [ ] Notebook 输出单元格已清空，或内嵌图片来自开放/合成样本；
- [ ] `NOTICE.md`、`README.md`、`tests/fixtures/README.md` 未把 LGPL 代码许可表述为数据许可；
- [ ] 仓库中未提交 fixture 来源 URL、secrets 或凭据；
- [ ] 历史与远端推送状态已经负责人核对，未决数据的历史处置方案已定；
- [ ] 证据/基准产物只含标量与哈希，不含可还原的信号数组。

## 9. 证据缺口与未能确认的事项

- 未访问上游 issue tracker、私有邮件或 PR 讨论；是否曾在 issue 中说明样本来源或许可，本审查未能核实。
- 未联系上游作者或原始采集实验室；数据是否为作者自有、是否经第三方授权、样本是否含保密信息，均无书面材料。
- 上游 `tests/inputs` 中除少数带格式说明的 bundle 外（含本仓库复制的 4 个 `.D`）没有逐文件的来源记录；本审查无法判断每个 bundle 的原始采集背景。
- 远端仓库的实际推送与可见性状态，本地仓库无法证实。
- 本文件不构成法律意见；许可适用性、数据权利归属与发布合规性，以有权法务审查结论为准。

## 10. 相关本地索引

- 来源登记：`tests/fixtures/README.md`
- 第三方与数据权利声明：`NOTICE.md`
- 打包排除规则：`MANIFEST.in`
- 样本清单与上游锚点：`tests/golden_manifest.json`
- 阻断项记录：`docs/BLOCKERS.md`（B21 已关闭；B34 开放）
- 既有发布侧审查：`docs/RELEASE.md` §4.1
- 验收口径：`docs/CEO_ACCEPTANCE.md` §3.1、§10

## 11. B34 处置方案与当前状态（2026-12-17 更新）

### 11.1 维护者决策

- 路线：**代码公开；真实样本 opt-in 下载**，不随公开仓库或分发包携带未决数据。
- 上游固定提交：`64d45b034f74b3f004f6419ca54057178a37a2f2`（rainbow-api 1.10.0）。
- 下载命令（与 Notebook / 测试 agent 的契约）：

  ```
  python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
  ```

- 下载落点默认为 gitignored 的 `tests/fixtures/`；逐文件校验 relative path + SHA-256；已匹配则 skip，不匹配拒绝覆盖（除非显式 `--force`）；仅用标准库；下载先入隐藏临时目录，校验后原子落地。

### 11.2 分支侧已就位（本次准备范围）

- 分支索引与分支快照不含 4 个 `.D` bundle、不含派生信号（`.mzML` / `.ms1` / `.ms2` / `.abf`）、不含 `redteam_work/` 与 `.partial*`；门禁测试为 `tests/test_public_archive.py`（`git ls-files`，可用时另扫 `git archive HEAD`）。
- `.gitignore` 覆盖本地 fixture bundle、上述派生信号、`redteam_work/` 与 `.partial*`。
- 本地磁盘上的真实样本与派生产物保留未删，仅退出 git 跟踪；公开 index 中 `tests/fixtures/` 只留 README，下载器脚本位于 `scripts/`。

### 11.3 尚未完成（不在本次执行者权限内）

- **Git 历史未改写**：现有提交历史仍保留 fixture blob、派生转换输出与 Notebook 内嵌 PNG；须由主维护者决策并执行 filter-repo / BFG 清理，随后核对远端、fork、镜像与缓存副本。
- Notebook 输出单元格清空属 Notebook 负责人契约；当前跟踪的 `notebooks/quickstart.ipynb` 仍含 4 张内嵌真实 PNG，扫描测试以 xfail 记录该缺口，未在本次清理。
- 本执行者不执行 remote 推送、不 force-push、不删除本地真实样本。

### 11.4 B34 关闭标准（更新）

B34 仅在以下条件全部满足时方可关闭：

1. 公开分支 tip **与全部 git 历史**均不含未决数据（raw fixture bundle、派生信号产物、内嵌真实 PNG）；
2. 干净克隆按 `tests/fixtures/README.md` 文档执行下载命令后，逐文件 SHA-256 校验通过，相关测试可运行；
3. 远端、fork、镜像与本地缓存副本已核对，无未决数据残留。

**当前状态：仅完成分支侧准备；历史清理待主维护者 filter-repo，B34 仍保持开放。**
