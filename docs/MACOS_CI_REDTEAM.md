# macOS / CI 独立红队审查（real-fixtures 与 ci.yml 分工）

> 审查对象：`<workspace-root>/uniconvert-public`
> 工作树 HEAD：`9a14151e2257ca1e1c17c35ada54c936294737b8`（`ci(macos): add verified real-fixture decoding and readback job`）
> 审查日期：2026-12-17（UTC+8）
> 方法边界：仅做静态 YAML 解析、`pytest --collect-only` 收集推演与源码/测试交叉阅读；**未跑全套测试、未触发或推送 remote、未 commit**。本报告不含任何 hosted macOS runner 的执行通过证据。

## 1. 结论

独立 workflow `.github/workflows/real-fixtures.yml` 在结构上满足 Main 提出的主要要求：ubuntu + macOS、Python 3.12、安装 `rainbow/lzf/validation` extras、固定 commit + 逐文件 SHA-256 的公开 fixture 下载、四样本真实解码、独立回读解析器、日志 artifact、无 secrets。与原 `ci.yml` 的 job 不存在重复的真实解码路径：例行 job 不装 extras、不下 fixture，真实用例在其上整体 skip；`large-corpus` 仅手动、ubuntu、secrets 门控。

但仍存在若干可能让 macOS 跑成“近似合成/降级绿灯”的缺口（见 §5），其中最需要先处理的是：**没有 skip/覆盖下限守卫**（F-01）、**依赖只写下界无锁定**（F-02）、**`python-lzf` 在 macOS 上缺失时 profile 通道静默降级**（F-04）、**openaraw 后端路径在所有 CI job 均无执行覆盖**（F-03）。

需要强调：以下判断来自本地静态解析与收集推演；macOS 是否真的在 runner 上跑过、回读是否通过，仍以 GitHub Actions 上传的 macOS 日志为准（与 `artifacts/verification/macos_actions.json` 的远程可达性结论互补，不重复其探测）。

## 2. 审查范围与只读约束

- 只读、未修改：`.github/workflows/ci.yml`、`tests/test_ci_workflow.py`（另一 owner 持有）；`real-fixtures.yml`、`tests/test_real_fixture_workflow.py`、`tests/test_darwin_static_portability.py` 同样只审查。
- 交叉核对的文件：`scripts/fetch_rainbow_fixtures.py`、`scripts/verify_real_outputs.py`、`pyproject.toml`、`tests/golden_manifest.json`、`tests/test_real_samples.py`、`tests/test_real_output_readback.py`、`tests/test_masshunter_rainbow.py`、`tests/test_integration_regressions.py`、`tests/test_standalone_channels.py`、`docs/CI.md`。
- 本地环境说明：当前 Linux 沙箱内已装 rainbow-api / openaraw / python-lzf / pymzml / pyteomics / pyabf 且四样本地在；CI 实际行为以 workflow 声明为准，本地收集只用于清点用例类别，不作为 runner 通过证据。

## 3. 主要要求核对矩阵

| 要求 | real-fixtures.yml 证据 | 结论 |
| --- | --- | --- |
| ubuntu + macOS | matrix `os: [ubuntu-latest, macos-latest]`（real-fixtures.yml:28-30） | 满足 |
| Python 3.12 | matrix `python-version: ["3.12"]`（:31-32），`fail-fast: false`（:26） | 满足 |
| 安装 extras | `pip install -e ".[rainbow,lzf,validation]"`（:48） | 满足所列三个 extra；**刻意不含 `masshunter`/openaraw**（见 F-03） |
| 固定 fixture 下载 | `fetch_rainbow_fixtures.py --fixtures amber orange copper gold`（:52）；脚本固定上游 commit `64d45b03…37a2f2`（fetch:33-36），逐文件内嵌 SHA-256（fetch:45-121），staging + `os.replace` 原子落位（fetch:191-196），hash 不符退出码 2/3 且拒绝覆盖（fetch:213-226, 251-256），tar 成员路径穿越拒绝（fetch:162-169） | 满足 |
| 真实样本解码 | 五个测试文件（:59-63）；四样本覆盖见 §4 | 满足，附 F-01/F-04 降级风险 |
| 独立回读 | `validation` extra 提供 pymzml / pyteomics / pyabf；审计回读 mzML 走 pyteomics 主读 + pymzml 次读，level=2 标签谱走 pyteomics.ms2 方言（verify_real_outputs.py:310-379, 626-632）。该回读不含真实 MS/MS 前体验证：语料无前体 m/z / 电荷 / 隔离窗口 / 碰撞能记录 | 满足；pyabf 未被本 workflow 使用（F-07） |
| artifact 日志 | `actions/upload-artifact@v4`，`if: always()`，`if-no-files-found: error`（:66-72） | 满足，但仅日志（F-06） |
| 无 secrets | job 内无 `secrets.` 引用；`permissions: contents: read`（:18-19）；下载走 Python urllib，无 curl/wget | 满足 |

## 4. 四样本覆盖矩阵

审计 `SCOPE_SAMPLES`（verify_real_outputs.py:85-90）：orange / copper / gold / amber（committed）+ silver（external，未下载）。

| 样本 ID / 目录 | 布局 | 解码覆盖（测试） | 独立回读 | 备注 |
| --- | --- | --- | --- | --- |
| `orange-chemstation-ms` / `orange.D` | 遗留 ChemStation `*.ms` | `test_real_samples.py::test_real_sample_read_and_invariants[orange-…]`、`test_mzml_roundtrip_readback[orange-…]`；`test_integration_regressions.py::test_open_raw_real_chemstation_ms`；`test_standalone_channels.py::test_real_orange_standalone_channel_opens_only_target` | 审计 orange：mzML(pyteomics+pymzml)、MS2 边界、文本自解析器 | 无后端 extra 依赖（核心自解析路径） |
| `amber-masshunter-profile` / `amber.D` | MassHunter AcqData，profile | `test_real_samples.py[amber-…]` 读 + roundtrip + oracle 快照；`test_masshunter_rainbow.py::test_real_amber_profile_bundle`；审计 amber | 审计 amber 同上 | profile 通道依赖 `lzf`；缺失时降级见 F-04 |
| `copper-masshunter-centroid` / `copper.D` | MassHunter AcqData，centroid | `test_masshunter_rainbow.py::test_real_copper_centroid_bundle`；`test_integration_regressions.py::test_open_raw_real_acqdata_and_decode_first_scan`；审计 copper | 审计 copper 同上 | manifest 标记 `default: false`，但本样本不在 `test_real_samples.py` 的参数化列表内（见 §6 注） |
| `gold-masshunter-centroid` / `gold.D` | MassHunter AcqData，centroid | `test_masshunter_rainbow.py::test_real_gold_centroid_bundle`；审计 gold | 审计 gold 同上 | 未出现在 integration regressions；覆盖少于 copper |

收集清点（`PYTHONPATH=src`，`--collect-only`，不执行）：五个文件共 **62** 条用例 —— integration 4、masshunter_rainbow 16、real_samples 15、real_output_readback 12、standalone_channels 15；其中 `external` 1 条（`test_standalone_channels.py::test_bronze_dad_only_acqdata_routes_auxiliary`），`slow` 0 条。

## 5. 缺口与分级

分级：High = 可能让真实证据在 CI 上缺失而仍绿灯；Medium = 覆盖/可复现性受限；Low = 改进项；Observation = 设计内但需在文档中显式标注的边界。

### F-01（High）无 skip / 真实覆盖下限守卫
workflow 的 pytest 步骤（:56-64）只列文件，没有任何“真实用例必须实际执行多少”的断言。fixture 下载失败会让 job 硬失败（fetch 非零退出），但**测试层 skip 不会失败**：后端/解析器在 runner 上缺位、某通道降级时，剩余合成/fake-graph 用例通过即可绿灯。`test_masshunter_rainbow.py` 大量 fake rainbow 对象图用例与真实 fixture 用例同模块，模块级 skipif 只看 rainbow 是否可导入，不保证四样本真被解码。

#### F-01 精确建议（供 Main 实施；本次不改 workflow、不 commit）

目标：real-fixtures job 上，凡标记 `real` 的用例必须实际执行并通过；除显式 allowlist 的外部样本外，出现任何 skip 都让 job 失败。可落地的最小方案（三选一或组合）：

1. **JUnit XML + skip 计数门**：pytest 增加 `--junitxml=artifacts/ci/results.xml`；步骤末尾用一个 stdlib 小脚本解析 XML，统计五个目标文件中带 `<skipped/>` 的 `<testcase>` 数量。allowlist 仅含外部样本（`silver`/`yellow`/`bronze` 等 external 用例）；其余 skip 计数 > 0 即 `exit 1`。不要只解析 `-q` 终端汇总里的 `N skipped`（无法按样本/标记区分）。
2. **marker 级下限**：用 `-m "real"` 单独跑真实样本子集并要求 `--coalesce`/无 skip；或用 `pytest --collect-only -m real` 得到预期真实用例集合，与 XML 中实际执行集合对账，缺一个即失败。
3. **逐样本硬断言**：在 `verify_real_outputs` 审计结果里对 amber/orange/copper/gold 四个 committed 样本逐个断言 `status == "ok"` 且回读 `count_match/peaks_match/rt_match` 为真；任一样本落到 `blocker`/跳过/缺谱图，门脚本失败。当前 `test_ok_exports_roundtrip_*` 只对 `ok` 单元格断言，不阻止其余样本被记为 blocker。

配套：
- 把四样本各自打开后产生的谱图数 / 选用通道（centroid vs profile）写进上传日志，便于区分“真解码”与“降级 centroid-only”（关联 F-04 与 `docs/LZF_CHANNEL_REDTEAM.md` 的 L-1/L-2）。
- 门控应放在 artifact 上传之前；`if-no-files-found: error` 已能兜底日志缺失，但不能替代 skip 计数。
- 不建议用 `--ignore` 或放宽 marker 过滤来“消除 skip”；缺口应通过补齐 runner 依赖/ fixture 解决。

### F-02（Medium）依赖只写下界，无锁定/无锁定文件
`pyproject.toml` extras：`rainbow-api>=1.10`、`python-lzf`（无版本）、`pymzml>=2.6`、`pyteomics>=5.0`、`pyabf>=2.3`。golden manifest 快照对照的是 rainbow-api 1.10.0（manifest/reader 注释）。runner 每次解析到满足下界的最新版，上游 API/谱图语义若变化，可能与快照漂移或被宽容放过；macOS 与 Linux 解析到的版本也可能不同。
- 建议：至少把 `rainbow-api` 锁到快照验证过的版本（如 `==1.10.0`），把实际解析到的 pymzml/pyteomics/pyabf 版本写进上传日志。

### F-03（Medium）openaraw 后端路径在所有 CI job 均无执行覆盖
`test_real_fixture_workflow.py:51` 静态守卫显式禁止 workflow 出现 openaraw（“portable rainbow path”）；ci.yml 例行 job 只装核心依赖，`large-corpus` 也只 `pip install -e .`。`MassHunterOpenArawReader`（openaraw wheel 适配层）在任何 runner 上都没有被真实样本 exercised。这是刻意的范围选择，但属覆盖盲区：openaraw 路径的兼容性问题只能等到集成方环境暴露。
- 建议：文档中显式登记该残留风险；如条件允许，加一个可选 openaraw job（手动/非阻塞）覆盖该后端。

### F-04（Medium）`python-lzf` 在 macOS 上缺失会静默降级 profile 通道
`python-lzf` 是 C 扩展；`macos-latest`（arm64）是否有预编译 wheel 未在 CI 内验证。rainbow reader 在 profile 通道因缺 lzf 无法解码时，会重试关闭 profile、保留 centroid 通道（`masshunter_rainbow.py` 模块 docstring 的 Optional python-lzf 段）。后果：amber 作为 profile 样本，可能在 macOS 上以 centroid-only 形态通过，profile 通道实际未被验证。
- 建议：job 内显式 import `lzf` 并在预期 profile 样本（amber）上断言 profile 通道存在；缺 lzf 时该样本 fail 而非降级 skip。

### F-05（Low）real-fixtures pytest 未排除 external / slow
ci.yml 例行 job 用 `-m "not external and not slow"`（ci.yml:67），real-fixtures 步骤未传 marker 过滤。所列文件内有 1 条 `external`（bronze DAD，缺样本时运行时 skip）。若 runner 环境意外残留外部样本，该用例会被纳入执行。
- 建议：与例行 job 对齐，加 `-m "not external and not slow"`，或在文档说明保留理由。

### F-06（Low）只归档日志，不归档解码产物 / 回读证据
artifact 路径仅 `artifacts/ci/*.log`（:71）。转换产物（mzML/ms1/ms2/mgf/msp/csv）与审计证据 JSON 在 tmp 工作目录生成后丢弃；日志保留 passed/skipped 计数，但无法事后检查数组级回读产物。
- 建议：在 fixture 数据权利允许前提下，把审计证据 JSON（标量）或回读产物作为独立 artifact 上传。

### F-07（Low）`validation` extra 的 pyabf 在本 workflow 未被使用
五个文件均不 import pyabf（已 grep 确认）；ABF 独立回读位于 writer 套件（`test_abf_writer.py`、`test_redteam_writers.py`、`test_resample_scientific.py` 等），未列入 real-fixtures 步骤。即 `validation` extra 中 pyabf 这一路在本 job 未被 exercised。
- 建议：若目标是完整 validation 覆盖，补入 ABF 回读写套件；否则在文档注明本 job 只用 pymzml/pyteomics。

### F-08（Observation）例行 ci.yml 的 macOS 矩阵只产出核心/合成证据
例行 `test` job 不装 extras、不下 fixture；真实/oracle/回读用例在其上因缺后端与样本而 skip。macOS 例行绿不能被引用为“macOS 真实解码通过”的证据，真实证据完全依赖 real-fixtures.yml。此为分工设计，需在对外结论中分开表述。

### F-09（Observation）manifest 默认样本根是 Linux 本机绝对路径
`golden_manifest.json` 的 `sample_root_default` 为 `<home>/…/artifacts/samples`，runner 上不存在；测试解析顺序优先 committed `tests/fixtures`（test_real_samples.py:132-139）兜底，但该回退根在 macOS 上无效，解析顺序一旦改动会失效。

### F-10（Observation）静态守卫硬编码排练数字，且仅 Linux 排练
`test_real_fixture_workflow.py:77` 要求文档出现 `58 passed` / `4 skipped`；`docs/CI.md` 同样写明该数字。套件用例数变动会使守卫易碎；且该数字来自 Linux 本地排练（`logs/real_fixture_ci_rehearsal.log`：58 passed, 4 skipped，4 条均为 opt-in 的 green.D），不是 hosted macOS 结果。

## 6. 与 ci.yml 的 job 重复审查

| 维度 | ci.yml `test` | ci.yml `large-corpus` | real-fixtures.yml `real-fixtures` |
| --- | --- | --- | --- |
| 触发 | push / PR / dispatch | 仅 `workflow_dispatch`（ci.yml:105） | push / PR / dispatch |
| 平台 / Python | ubuntu+macos × 3.10/3.12/3.13 | ubuntu, 3.12 | ubuntu+macos, 3.12 |
| 依赖 | pytest/pyyaml/psutil/build + 核心（numpy） | 同例行 + 核心 | rainbow + lzf + validation |
| fixture | 无下载 | secrets URL + 可选 SHA256，`REQUIRE_CORPUS=1` | 固定 commit + 内嵌 SHA256 公开下载 |
| 用例选择 | `-m "not external and not slow"`，全 `tests/` | 全量 pytest | 五个明确文件，无 marker 过滤 |
| artifact | 无 | 无 | 日志 always 上传 |
| secrets | 无 | 有（corpus URL/摘要） | 无 |

结论：
- 不存在重复的真实解码 job：例行 job 上五文件被收集但真实用例 skip（无 fixture、无后端）；`large-corpus` 手动且 secrets 门控；公开四样本真实解码只在 real-fixtures.yml。
- 静态 workflow 守卫（`test_ci_workflow.py`、`test_real_fixture_workflow.py`）在例行 job 内运行，real-fixtures job 不重复跑这些结构检查，分工合理。
- 两个 workflow 都在 push/PR main 触发，矩阵成本叠加；这是成本问题，不是正确性重复。

补充：copper/gold 在 manifest 中为 `default: false`，但它们并未进入 `test_real_samples.py` 的参数化样本列表（该模块参数化 orange/yellow/green/amber/cyan/magenta/silver），因此 real-fixtures 步骤未设置 `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1` 不会跳过 copper/gold；这两个 centroid 样本由 masshunter_rainbow、integration、readback 审计直接按 `tests/fixtures` 目录解析覆盖。`INCLUDE_ALL` 缺失只影响 green.D（有意 opt-in，与排练 4 条 skip 一致）。

## 7. 未证实事项与后续

- 未在本环境触发 GitHub Actions；macOS runner 是否执行、四样本回读是否在 arm64 通过，需待 hosted run 上传的 `real-fixtures-macOS-py3.12.log` 检查（B36 类门控）。
- 未验证 `python-lzf` / rainbow-api / pyabf 在 macos-latest arm64 的 wheel 可用性（F-02/F-04）。
- 本审查未修改任何 src 或 owner 测试/ workflow 文件，未 commit、未推送。
