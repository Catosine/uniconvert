# 小时发布证据索引（本轮独立证据）

- 快照日期：2026-12-17（Asia/Shanghai）
- 仓库 HEAD（2026-12-17 21:21 +0800，git 现场重取）：`ffc6f1e941519757ca66d430b9ffc54974d9e6c6`（`docs(verification): distinguish stale pytest cache from regressions`），分支 `main`；请求保护基线 `9a14151e2257ca1e1c17c35ada54c936294737b8`。
- 本文件只做**证据索引与口径分类**，不复述旧全量套件计数（942 开发检出 / 928 干净克隆 / 93 无产物可复核均属并行修复期旧语境，不在本索引内引用为当前 HEAD 证据，见 `docs/RELEASE_CLAIMS_AUDIT.md`）。
- 远端状态：origin `https://github.com/Catosine/uniconvert.git` 尚未经认证 push；本地 `refs/remotes/*` = 0，从未 fetch / push；匿名探针不可区分私有 / 不存在 / 删除改名 / 从未推送。见 `artifacts/verification/github_remote_state.json`。
- 工作树含未提交共享 WIP（convert.py / abf.py 及未跟踪红队套件）；其中偶发失败不是最终 HEAD 结论。**当前 HEAD 完整套件仍在独立 worktree 执行中，无最终全套绿结论**；开放项、执行中项与 20 槽分工以 `docs/INTEGRATION_MANIFEST.md`、`docs/AGENT_ROTATION_ROSTER.md` 为准。

## 0. 分类口径

| 标记 | 含义 |
|---|---|
| **Linux 实测** | 在本机 Linux 沙箱实际执行（隔离 venv / 干净克隆树 / 新鲜内核），计数来自对应日志或 JSON 产物。 |
| **静态推导** | 只读 git 历史、YAML/元数据、源码/AST 检查或语法/依赖解析；**不是** runner 执行结果。 |
| **macOS 未执行** | 仅有静态/合成用例或 YAML 声明，未在 macOS / Darwin 真机或托管 macOS runner 上跑过。 |

> 所有 Linux 实测均为本机沙箱结果，不等于托管 CI 通过；除标注外 Python 为 3.12.11、平台 Linux x86_64。

## 1. 本轮独立证据清单

### 1.1 Public 历史净化审计

- 产物：`artifacts/verification/public_history_audit.json`；对照旧基点 `artifacts/verification/public_history_scan.json`（`ffad345`）
- 基点 HEAD：审计记录 `b4f7b385fd055dc50de2bd64d5e29211901da7ea`（`9a14151` 的直接祖先）
- 类别：**静态推导**（本地 git 只读遍历，未改写历史）
- 实测/扫描数：62 commits、520 对象、245 blobs、156 条历史路径；禁用 fixture/派生信号路径命中 **0**；二进制 blob **0**；Notebook 内嵌真实 PNG **0**；verdict `clean`。
- 边界：仅覆盖当前 HEAD 可达对象与本地对象库；远端、fork、镜像是否含改写前历史，待首次推送后核对。

### 1.2 干净克隆树 writer 双解析器回读

- 产物：`artifacts/verification/clean_clone_writer.json`
- 环境：Linux，干净克隆 public 发布树，Python 3.12.11；pymzml 2.6.1 / pyteomics 5.0.2 / pyabf 2.3.8 / rainbow-api 1.10.0
- 类别：**Linux 实测**（干净克隆树）
- 实测数：2 个 fixture（amber、orange），**42 checks passed / 0 failed**。
  - amber：500 scans / 103000 peaks；payload SHA-256 `ee55fe7682dcf30e52a1f0028614223c6eebe2178d823a1903e84ed5b52d941f`；mzML 由 pyteomics 与 pymzML 双回读，500 spectra / 103000 peaks 一致。
  - orange：469 scans / 282512 peaks；双解析器回读一致。
- 边界：单轮干净克隆复验；上游固定提交 `64d45b034f74b3f004f6419ca54057178a37a2f2`，逐文件 SHA-256 校验。

### 1.3 Notebook 新鲜内核执行

- 产物：`notebooks/quickstart.ipynb`；测试 `tests/test_notebook.py`、`tests/test_notebook_acceptance.py`
- 类别：**Linux 实测**（强制合成模式、新鲜内核；不读真实采集数据）
- 实测数：**18 个 code cell**，执行计数 1–18，**0 error**；Notebook 实现与独立验收合计 **14 passed**。
- 边界：合成样本路径；Notebook 内嵌真实 PNG 已清空（见 1.1）。

### 1.4 Wheel 隔离环境 amber 转换与 pyteomics 回读

- 产物：`artifacts/verification/wheel_real_output.json`
- 环境：Linux，wheel 构建产物装入隔离 venv（`repo_src_on_sys_path=False`），Python 3.12.11，包版本 0.1.0
- 类别：**Linux 实测**（wheel 隔离环境，非工作树可编辑安装）
- 实测数：amber.D **500 scans / 103000 peaks**；计数匹配参考；pyteomics 回读 spectra 500 / peaks 103000，RT、数组全部一致，`mismatch_count=0`；耗时 3.295 s。wheel SHA-256 `b6091462ad6c26fca975979f4c0297cd6c4ee7f56e409b2924b95ba63b6f8548`。
- 边界：审计 venv 中手动补装 psims 1.4.0（pyteomics PSI 读取的传递依赖，未在 wheel `validation` extra 声明，见该 JSON `packaging_notes`）；不重复仓库 real-output 十二项套件。

### 1.5 Core 可选依赖隔离红队

- 产物：`artifacts/verification/core_optional_dep_audit.json`
- 环境：Linux，`<scratch>/audit_venv`，Python 3.12.11；openaraw / rainbow / lzf / pymzml / pyteomics / pyabf / matplotlib 均 **未安装**
- 类别：**Linux 实测**（隔离 venv 导入与导出断言）
- 实测数：**13 checks passed / 0 failed**；核心包在无可选后端下可导入，导出 11 项公共符号。

### 1.6 Python 3.10 下限

- 产物：`artifacts/verification/python310_floor_audit.json`
- 环境：Linux，CPython **3.10.12**（GCC 11.4.0），独立 uv venv
- 类别：**Linux 实测**（3.10 解释器运行）+ **静态推导**（3.10 语法 compileall、extra 下界 dry-run 解析）
- 实测数：2 个矩阵单元（NumPy 1.26.4 / 2.2.6）各 **6 checks passed / 0 failed**，合计 12 项；两单元解码 orange.D 结果一致（469 scans、1 TIC、float64、首峰 m/z 150.2 / 强度 3083.0，CSV 字节一致）。
- 边界：声明 `requires-python >=3.10`；numpy 1.26.x 下界未单独固定实跑，2.2.6 满足声明区间。

### 1.7 mzML 可移植性

- 产物：`artifacts/verification/mzml_portability_audit.json`
- 环境：Linux，从仓库源码构建 wheel 装入隔离 venv，Python 3.12.11；pymzml 2.6.1 / pyteomics 5.0.2 / psims 1.4.0
- 类别：**Linux 实测**
- 实测数：**34 total / 34 passed / 0 failed / 0 skipped**；seekable bytesIO、路径、不可 seekable 流三种落点字节一致；mzML 1.1.0 XSD（SHA-256 `141877fd…14a206`）校验通过。

### 1.8 Auxiliary 通道独立抽检

- 产物：`artifacts/verification/auxiliary_case_audit.json`
- 环境：Linux，Python 3.12.11；记录 `repo_head = b4f7b38`
- 类别：**Linux 实测**（独立脚本抽检；提交内路由 pytest 套件本轮**未**在此复跑）
- 实测数：**23 passed**，**4 boundary recorded**（loose `.cg/.sp/.cd/.sd` 被 `open_raw` 路由到 auxiliary，但 `AgilentChromatographyReader` 仅接受 `.ch/.uv` 或 `.d`，抛 `UnsupportedFormatError`）。
- 边界：仅 standalone 交叉核对；4 条为待路由决策的边界记录，不计为通过覆盖。

### 1.9 Green 大样本流式性能

- 产物：`artifacts/verification/green_streaming_performance.json`；对照 `docs/PERFORMANCE_REDTEAM_HOURLY.md`
- 环境：Linux，Python 3.12.11，2 vCPU；green.D 约 39 MB（4 条部分 MS 迹线 + DAD1.UV，默认排除）
- 类别：**Linux 实测**（单遍区间计时，非稳定基线）
- 实测数：参考与解码均 **587680 scans**，扫描计数匹配；流式单遍 e2e 14.112 s，保留遍 14.964 s；进程 RSS 高水位 424.84 MB（`high_water=false`，RSS 为整进程口径）。
- 边界：未重复计时取中位数；未与 openaraw/rainbow 竞速；**不计算、不报告任何跨后端倍率，不支撑 100× 或头条提速宣称**；DAD1.UV 辅助通道未由 MS 读取器解码；SIM 迹线 peak_count 与 scan_count 相同，peak-rate 口径需注意。

### 1.10 CI 静态安全审查与工作流静态断言

- 产物：`artifacts/verification/ci_security_audit.json`、`docs/CI_SECURITY_AUDIT.md`；测试 `tests/test_ci_workflow.py`
- 基点 HEAD：`9a14151`；范围只读，未改 Main 工作流、未 fetch/push、未建 commit
- 类别：**静态推导**（工作流 YAML / 触发事件 / 密钥与产物泄露面审查；`test_ci_workflow.py` 为 YAML 解析与元数据断言）
- 实测数：静态测试 **17 passed**；审查 10 条发现：6 pass、1 fixed（SEC-06）、3 条非阻断加固建议（SEC-04/05/08），**0 blocking**。
- 边界：远端工作流文件取不到（匿名 404），无法与本地 main 副本比对远端状态；静态审查不证明 hosted runner 作业通过。

### 1.11 Real-fixture Linux 预演（非托管 CI）

- 产物：`logs/real_fixture_ci_rehearsal.log`；工作流 `.github/workflows/real-fixtures.yml`、契约测试 `tests/test_real_fixture_workflow.py`
- 环境：Linux 本地沙箱，Python 3.12.11
- 类别：**Linux 本地预演**（非托管 runner）
- 实测数：**58 passed / 4 skipped**；4 个 skip 为默认关闭的 green 大样本/次级用例（需 `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1`）。
- 边界：这是本地彩排证据，不构成托管 Actions（含 macOS）执行证据；远端目前无对应 run。

## 2. macOS 边界（未执行）

- `docs/DARWIN_BINARY_AUDIT.md`：Darwin 可移植性结论为**静态**源码/AST 推导 + Linux 沙箱内合成 POSIX 原语；对应 `tests/test_darwin_static_portability.py` **39 passed**，不读真实采集数据。
- CI 中 `macos-latest` 矩阵条目仅为 YAML 声明；`real-fixtures.yml` 的 macOS 作业尚未在托管 runner 运行。
- 阻断项 **B36 未关闭**：无托管 macOS runner 执行证据（本地 Mac 离线，匿名 Actions 探针不可见）。静态 YAML、Linux 结果、合成用例均不得记为 macOS 通过。

## 3. 在途缺陷与待办

### 3.1 本轮已落 Main（提交口径见 `docs/INTEGRATION_MANIFEST.md` §2）

- 性能红队 `D1` / `D2` / `D3` —— fixed，提交 `f8e40b6`；证据时点绑定提交 `4018747`（留存日志 46 passed / 1 skipped）。
- CI 安全审查 `SEC-06` —— fixed，提交 `16f56ac`。
- validation extras 自包含（psims 声明 / NOTICE）—— 提交 `5768613`；mzML 源位置可移植 —— 提交 `94e3739`。
- reader 显式 profile / centroid 请求门控（L1）—— 提交 `95c976e`；casefold（A1/B1）—— 提交 `80f9ded`。

### 3.2 开放 / 在途（未关闭，不得记为已解决）

| 编号 | 来源 | 严重度 | 事项 |
|---|---|---|---|
| D4 | `ATOMIC_OUTPUT_REDTEAM.md`；convert / abf | WIP | 同目标并发提升 / 覆盖契约、flock 重试时序与成对锁释放；工作树未提交，偶发失败非 HEAD 结论。 |
| ABF | `AUXILIARY_ABF_METADATA_REDTEAM.md` | WIP | sidecar provenance 基线在工作树转绿；非有限 native_metadata / 波长值的清洗或丢弃对抗用例仍失败。 |
| L1-residual | `OPENARAW_CENTROID_DEFAULT.md` | WIP | reader 侧已提交 `95c976e`；openaraw 适配默认 / 时序回退分类与文档边界待对齐。 |
| F-01 | `macos_ci_redteam.json`；`REAL_FIXTURE_SKIP_GUARD.md`；槽 `s_000zqAGg180` | High · **执行中** | parser 只取最后一个合法 terminal 摘要并校验节点总数；守卫脚本 / 测试就位，`if: always()` 守卫步骤尚未接入 Main workflow；hosted 运行证据未返回。 |
| F-02 | 同上 | Medium | 依赖仅声明下界，无 lockfile。 |
| F-03 | 同上 | Medium | openaraw 后端路径无 CI 执行覆盖。 |
| F-04 | 同上；`LZF_CHANNEL_REDTEAM.md`；槽 `s_000zqAGg180` | Medium · **执行中** | macOS 缺 python-lzf 时 profile 通道静默降级；reader 请求门控已在 `95c976e` 修正；runner 侧 import lzf + amber profile 通道存在 / scans=500 / peaks=103000 硬断言正在接，arm64 wheel 与 macOS 运行证据待 F01 槽一并闭合。 |
| F-05 | 同上 | Low | real-fixtures pytest 未 deselect external/slow。 |
| F-06 | 同上 | Low | 仅归档日志，解码产物与证据 JSON 未保留。 |
| F-07 | 同上 | Low | pyabf 经 validation 安装，但该作业未 exercise。 |
| AUX-1..4 | `auxiliary_case_audit.json` | boundary | loose `.cg/.sp/.cd/.sd` 路由与 auxiliary 读取器接受后缀不一致，待路由决策。 |
| O1–O5 | `performance_redteam_hourly.json` | observation | 速率口径、回读仅比计数、RSS 注释一致性、旧 benchmark 报告口径、SIM peak=scan 等观察项。 |
| push | `github_remote_state.json` | Open | 未认证；0 remote ref，从未 fetch / push。 |
| green 全量 mzML | `MOONSHOT.md` §5；`green_export_resource.json`；槽 `s_000zqAG7bnc` | Open · **执行中（非 deferred）** | 约 1.04 GiB 派生 mzML 正在 pyteomics 流式逐谱回读；回读 JSON / 报告尚未写出，结果未返回，不得记为回读通过。 |
| MS2 | `MS2_PRECURSOR_GAP.md`；槽 `s_000zqAG7QUX` | WIP | MS2 仅 silver 为真实 MS2；gap reader 隔离窗口 / CE / 前体 m/z 提升与文本 / mzML / CLI / manifest 透出仍在 WIP；失败用例普通保留，未 xfail / skip。 |
| B36 | `docs/BLOCKERS.md` | Open | 托管 macOS runner 执行证据缺失。 |

### 3.3 未覆盖 / 外推限制

- 本索引证据只覆盖所列样本与单元；不覆盖上游语料其他 bundle，也不覆盖未来下载的外部大包。
- 数据法律授权仍未取得书面许可；B34 关闭仅指分发通道隔离（不提交、opt-in 下载），不构成授权结论（见 `docs/FIXTURE_DATA_RIGHTS.md`）。
- 远端、fork、镜像与缓存副本是否含改写前历史，待首次认证推送后核对。

## 4. 证据产物索引

| 证据 | 产物路径 |
|---|---|
| Public 历史审计 | `artifacts/verification/public_history_audit.json` |
| 旧净化基点扫描 | `artifacts/verification/public_history_scan.json` |
| 干净克隆 writer 回读 | `artifacts/verification/clean_clone_writer.json` |
| Wheel 隔离 amber 回读 | `artifacts/verification/wheel_real_output.json` |
| Core 可选依赖隔离 | `artifacts/verification/core_optional_dep_audit.json` |
| Python 3.10 下限 | `artifacts/verification/python310_floor_audit.json` |
| mzML 可移植性 | `artifacts/verification/mzml_portability_audit.json` |
| Auxiliary 抽检 | `artifacts/verification/auxiliary_case_audit.json` |
| Green 流式性能 | `artifacts/verification/green_streaming_performance.json` |
| CI 静态安全审查 | `artifacts/verification/ci_security_audit.json`、`docs/CI_SECURITY_AUDIT.md` |
| Real-fixture Linux 预演 | `logs/real_fixture_ci_rehearsal.log` |
| Darwin 静态可移植性 | `docs/DARWIN_BINARY_AUDIT.md`、`tests/test_darwin_static_portability.py` |
| 远端可见性状态 | `artifacts/verification/github_remote_state.json` |
