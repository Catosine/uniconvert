# 双仓库公开可复现性审计：agilent-raw ↔ uniconvert-public

> 只读审计。未 commit、未 push，未修改两仓库任何已跟踪文件。
> 机读证据：`artifacts/verification/public_reproducibility.json`。
> 审计对象为两个固定提交的 **HEAD 跟踪快照**；工作区里其他 worker 遗留的
> 未提交改动/未跟踪文件**不属于固定 HEAD 快照**，不计入快照异常，仅在 JSON
> `working_tree_status_lines` 留痕。
> 内部仓库 `agilent-raw` 中早先一份同名交付物保留未动；本文件与 JSON 为公开仓库
> `uniconvert-public` 在最新 HEAD `9a14151` 下的重新取证版本。

## 1. 结论先行

1. **产品源码、测试、脚本、打包配置在两快照间逐字节一致**：`src/` 17 个、
   `tests/` 46 个、`scripts/` 9 个、`benchmarks/` 4 个、`notebooks/` 1 个、
   `.github` 公共工作流 1 个及全部根配置文件 blob 哈希相同。
2. 138 个共同文件中 **134 个一致、4 个不同**；内部仓库独有文件 **0 个**，
   公开仓库独有文件 **5 个**。
3. 差异分两类，**均非产品源码分叉**：
   - **Main 提交 `9a14151` 的公开侧预期演进**（独立 real-fixtures 工作流）：
     改动共同文件 `README.md`、`docs/CEO_ACCEPTANCE.md`、`docs/CI.md`；新增
     `.github/workflows/real-fixtures.yml`、`tests/test_real_fixture_workflow.py`、
     `logs/real_fixture_ci_rehearsal.log`。按要求保留 Main 提交，不列作异常。
   - **历史净化前后的状态/证据口径漂移**：共同文件 `docs/BLOCKERS.md`；
     公开独有门控证据 `artifacts/verification/public_history_scan.json`、
     `logs/public_clean_clone_suite.log`。
4. **净化后的公开历史未被脏历史覆盖**：公开全部 63 个提交中，权利未决夹具、
   派生信号、partial 侧车路径 **0 条**；无 merge 提交；Notebook 历史仅保留 1 个
   无嵌入真实谱图的净化版本。对照内部历史有 84 条此类路径。
5. 两快照跟踪树中 **无临时 `.partial` / `.tmp` / work 目录**；重研究缓存、
   虚拟环境、`redteam_work/` 均为 gitignore 忽略项，未入库。
6. 残留观察项（两仓库共有、非仓间差异）：38 个证据/文档文件仍含构建机本地绝对
   路径，公开另 2 个自身日志含同类路径；**未发现私钥、口令或凭证**，唯一
   `PRIVATE KEY` 字样出现在 CI 静态测试的正则字面量里。

## 2. 快照指纹

| 项 | 内部 `agilent-raw` | 公开 `uniconvert-public` |
|---|---|---|
| 审计提交 | `47c1f2e1dd45c9dfbfdf6464f00a423ff4ef6f5b` | `9a14151e2257ca1e1c17c35ada54c936294737b8` |
| HEAD 与目标提交一致 | 是 | 是 |
| 分支 | `main` | `main` |
| 跟踪文件数 | 138 | 143 |
| 提交数 | 61 | 63 |
| 作者 | `agilent-raw maintainers <maintainers@localhost>` | 同左 |
| 配置的 origin | `https://github.com/Catosine/uniconvert.git` | 同左 |
| merge 提交数 | 0 | 0 |
| Notebook 历史提交数 | 3 | 1（净化版） |

公开 HEAD 在本轮由 Main 前进到 `9a14151`（`ci(macos): add verified
real-fixture decoding and readback job`），其上保留前序净化提交
`b4f7b38`、`ffad345`。

## 3. 文件净内容比对

### 3.1 汇总

| 类别 | 数量 | 说明 |
|---|---:|---|
| 共同文件 | 138 | 两快照都存在 |
| 共同且 blob 一致 | 134 | 逐字节相同 |
| 共同但 blob 不同 | 4 | 3 个属 Main 演进，1 个属状态口径漂移 |
| 仅内部存在 | 0 | — |
| 仅公开存在 | 5 | 3 个属 Main 新增，2 个属公开门控证据 |

### 3.2 按顶层目录相等矩阵

| 目录 | 一致文件 | 不同文件 |
|---|---:|---|
| `src/` | 17 | 0 |
| `tests/` | 46 | 0（Main 新增的 `test_real_fixture_workflow.py` 为公开独有，见 3.4） |
| `scripts/` | 9 | 0 |
| `benchmarks/` | 4 | 0 |
| `notebooks/` | 1 | 0 |
| `artifacts/` | 10 | 0 |
| `docs/` | 36 | 3（`README.md` 根文件单列；`docs/` 内 `BLOCKERS.md`、`CEO_ACCEPTANCE.md`、`CI.md`） |
| `logs/` | 2 | 0（Main 预演日志为公开独有，见 3.4） |
| `.github/` | 1 | 0（Main 工作流为公开独有，见 3.4） |
| 根配置/元数据（`README.md` 除外：`pyproject.toml`、`pytest.ini`、`LICENSE`、`NOTICE.md`、`CHANGELOG.md`、`INTERFACE_CONTRACT.md`、`MANIFEST.in`、`.gitignore`） | 8 | 0 |

### 3.3 差异清单（共同但 blob 不同）

| 路径 | 内部 blob | 公开 blob | 归类 |
|---|---|---|---|
| `README.md` | `b9c0d6099a…` | `d223d0cc77…` | **Main 演进**：补充 real-fixtures 工作流与 Linux 预演口径；B34 关闭表述 |
| `docs/CI.md` | `f9739dbb09…` | `9469913e8a…` | **Main 演进**：新增 real-fixtures 矩阵小节（Ubuntu/macOS、固定夹具下载与 SHA-256 校验、日志上传） |
| `docs/CEO_ACCEPTANCE.md` | `0821dae831…` | `430d031c30…` | **Main 演进 + 状态漂移**：写入 real-fixtures Linux 预演 58 passed / 4 skipped；B34 已关闭、B36 仍未执行 |
| `docs/BLOCKERS.md` | `911857405f…` | `862f6f0c07…` | 预期状态漂移：B34 由 Open 改为 Closed，记录历史重写与干净克隆复验结果 |

`README.md`、`docs/CI.md`、`docs/CEO_ACCEPTANCE.md` 的改动来自 Main 提交
`9a14151`；源码与测试逻辑未参与该差异。

### 3.4 仅公开仓库存在的文件

| 路径 | blob | 归类 |
|---|---|---|
| `.github/workflows/real-fixtures.yml` | `c9e1e21ee6…` | **Main 新增**：独立 real-fixtures 解码/回读工作流 |
| `tests/test_real_fixture_workflow.py` | `ffae74307e…` | **Main 新增**：工作流静态/契约测试 |
| `logs/real_fixture_ci_rehearsal.log` | `a5771568d7…` | **Main 新增**：Linux 预演日志（58 passed / 4 skipped） |
| `artifacts/verification/public_history_scan.json` | `a2fdae2c54…` | 公开门控证据：历史扫描（449 路径、0 违规、干净克隆 928/0/19） |
| `logs/public_clean_clone_suite.log` | `c550790389…` | 公开门控证据：干净克隆全套件日志 |

## 4. 历史重写 vs 真实差异

### 4.1 提交主题集合差异

仅内部出现的提交主题：

- `chore(b34): untrack fixture bundles and derived signal outputs from branch tip`
  — `8e79c6193130756bbcbda95a9a7392f6b38c5e59`；该"事后取消跟踪"提交在重写后的
  公开历史中被折叠移除（净化后历史从未跟踪这些数据）。
- `docs(notebook): align ABF strict mode with c14d0df int16 lossy/non-raw contract`
  — 引用内部旧哈希 `c14d0df`。

仅公开出现的提交主题：

- `ci(macos): add verified real-fixture decoding and readback job`
  — `9a14151e2257ca1e1c17c35ada54c936294737b8`（Main 本轮新增，预期保留）。
- `docs(notebook): restore sanitized executable quickstart`
  — `ffad3458a9fdef59ceafd8f4f5ede7886cb9adeb`；恢复净化后的可执行 Notebook。
- `docs(release): close public-history and clean-clone gate`
  — `b4f7b385fd055dc50de2bd64d5e29211901da7ea`；关闭公开历史/克隆门控。
- `docs(notebook): align ABF strict mode with 7555c2b int16 lossy/non-raw contract`
  — 引用重写后的新哈希 `7555c2b`。

### 4.2 重写前后提交哈希对应（同一变更，哈希因历史过滤而改变）

| 变更角色 | 内部提交 | 公开提交 |
|---|---|---|
| ABF int16 量化/lossy/非原始标记修复 | `c14d0df3c87ae3832e2ec4471dc4097fe3bbdcab` | `7555c2bddbec3fb52e3e84f552673df8b2fc0066` |
| Notebook 对齐 ABF 严格模式契约 | `83720644c737833b26775057db06677ec35fee69` | `9415b472062a822fc61d62abb42ecd13f0f9a11f` |

提交作者身份两仓库一致；被过滤重写的提交哈希均改变，属预期历史重写，不是内容分叉。

### 4.3 净化历史核验（未被脏历史覆盖）

对**全部分支历史**按添加路径扫描违规类别（原始夹具 bundle、`redteam_work/`、
`variant_mzml/`、`*.mzML/*.ms1/*.ms2/*.abf`、`.partial`）：

| 违规类别 | 内部历史 | 公开历史 |
|---|---:|---:|
| 原始夹具 bundle（`tests/fixtures/{amber,orange,copper,gold}.D/`） | 55 | 0 |
| `redteam_work/` 派生信号/侧车 | 23 | 0 |
| `variant_mzml/` 派生信号 | 5 | 0 |
| 独立派生信号文件 | 1 | 0 |
| **合计违规历史路径** | **84** | **0** |

- 公开历史无 merge 提交，不存在把内部脏历史合并回来的路径。
- Notebook 在公开历史中仅 1 个提交（`ffad345`，净化版，无嵌入真实 PNG）；
  内部历史有 3 个 Notebook 提交。
- 公开 `tests/fixtures/` 历史只添加过 `README.md`，原始夹具为按需下载、
  逐文件 SHA-256 校验，未入库。

## 5. 临时 partial / work 目录核查

- 两快照跟踪树中：`.partial`、`.tmp`、`.orig`、`.bak`、`__pycache__`、
  `.egg-info`、work 目录 **均为 0 个跟踪条目**。
- 内部工作区磁盘上存在但被 gitignore 忽略、未入库的重目录：
  `.research/`、`.venv-sdist/`、`.venv-smoke/`、`artifacts/verification/redteam_work/`。
- 公开工作区磁盘上的原始夹具 bundle 同样未跟踪（gitignore 覆盖）。
- 历史扫描确认：内部历史曾入库过 `.partial.json` 侧车（计入 `redteam_work/` 23 条），
  公开历史中此类暂存侧车为 0。

## 6. 工作区未提交文件的口径说明

- 本审计比对的是 **HEAD 跟踪快照**。两个仓库工作区当前都存在其他 worker 的
  未提交改动与未跟踪文件（公开仓库 37 条状态行，明细见 JSON
  `working_tree_status_lines`）。这些文件**不属于固定 HEAD 快照**，既不计入
  仓间差异，也不作为异常上报；Main 已提交进 `9a14151` 的文件在第 3 节单列。
- 未对任何未跟踪/已修改的工作区文件做读取之外的改动，未 stage、未 commit、
  未 push。

## 7. 残留观察项（非仓间差异，建议后续净化）

- 构建机本地绝对路径：内部 38 个文件、公开 40 个文件；其中 **38 个两仓库共有且
  blob 一致**，公开多出的 2 个是自身日志（`public_clean_clone_suite.log`、
  `real_fixture_ci_rehearsal.log`，skip/警告信息里含构建机路径）。典型位置：
  `INTERFACE_CONTRACT.md`、`artifacts/verification/*.json`、
  `docs/evidence/*.log`、`notebooks/quickstart.ipynb`、`tests/golden_manifest.json`。
  这些是证据/日志里的机器路径，不是产品代码路径。
- 凭证扫描：未发现私钥块、云 access key、口令或 token；CI 中的
  `${{ secrets.CORPUS_FIXTURE_URL }}` 等为占位引用。

## 8. 边界与未决

- 未联网核对远端 `origin` 状态；两个仓库配置的 origin 相同，是否已推送、远端
  分支与本地是否一致，需在有权限的环境另行核对。
- Main `9a14151` 的 real-fixtures 工作流目前只有 Linux 本地预演证据
  （58 passed / 4 skipped）；托管 macOS runner 是否执行需后续在 GitHub Actions
  核验，本审计不据此宣称 macOS 已验证。
- 本地绝对路径是否在公开发布前统一脱敏，属发布/文档 owner 决策，本报告
  只取证、未改文件。
