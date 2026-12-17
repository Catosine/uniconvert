# F-01 / F-04 真实 fixture CI 门：日志守卫、lzf 与 amber profile 硬断言

- 轮换目标：为 real-fixture 流程补两道闸门——(F-01)「真实用例必须实际执行并通过、后端缺位导致的大面积 skip 必须失败」的终端汇总守卫；(F-04) lzf codec 显式可导入、amber profile 通道身份与 500 scans / 103000 peaks 硬断言，避免缺 LZF 静默降级仍绿。
- 状态：**守卫已接线进 `.github/workflows/real-fixtures.yml`**；parser 对抗缺口（A-1…F-1）与 F-04 主缺口（W-1/W-2a/W-2b/W-3a/W-4a）在本地静态测试与 Linux 真实 fixture 预演中闭合。未创建提交，未推送 remote。
- 交付物（本轮修改 / 新增）：
  - [`scripts/check_real_fixture_log.py`](../scripts/check_real_fixture_log.py) — stdlib-only 日志守卫（parser 加固 + 裁决）
  - [`scripts/download_public_samples.py`](../scripts/download_public_samples.py) — CI 固定下载器入口（委托既有的 SHA-256 清单实现 `fetch_rainbow_fixtures.py`，单一事实源）
  - [`tests/test_real_fixture_log_guard.py`](../tests/test_real_fixture_log_guard.py) — 守卫实现测试（19 用例）
  - [`tests/test_real_fixture_log_parser_adversarial.py`](../tests/test_real_fixture_log_parser_adversarial.py) — parser 对抗红队测试（24 用例，含原 11 条缺陷回归）
  - [`tests/test_real_fixture_workflow.py`](../tests/test_real_fixture_workflow.py) — workflow 静态契约测试（11 用例）
  - [`.github/workflows/real-fixtures.yml`](../.github/workflows/real-fixtures.yml) — 接线守卫、lzf/amber 硬断言、早期日志目录与证据上传
- 只读参考：`logs/real_fixture_ci_rehearsal.log`（fixture-only 54/4/6 钉锚基线）、`logs/real_fixture_ci_rehearsal_fixture_only.log`（同一份预演留证）；`logs/real_fixture_ci_rehearsal_marker_root.log` 为历史对照（外部全样本根 58/4，**不得**再冒充 hosted 供给基线）。
- 边界：未启动 hosted Actions runner、未使用真实 secret；macOS 行为以上传的 runner 日志为准（见 §6）。

## 1. 守卫裁决规则（F-01）

| 规则 | 判定 |
| --- | --- |
| passed 下限 | `passed < 54`（fixture-only Linux 复测基线）→ 退出 1：真实目标未被实际执行 |
| skip 预算 | `skipped > 4`（固定 4 项）→ 退出 1：后端缺位被记成 skip |
| skip 白名单 | 仅允许 opt-in 大样本（`tests/test_real_samples.py` 中肯定句式 `non-default (large/secondary)` 标记）；其余 skip 一律退出 1 |
| 失败 / 错误 | `failed > 0` 或 collection/setup `errors > 0` → 退出 1，不允许被 skip 掩盖 |
| xpassed | `xpassed > 0` → 退出 1：预期失败意外通过不是干净运行；`xfailed` 为显式接受策略（`ALLOW_XFAILED = True`） |
| 计数对账 | `skipped` 计数与短摘要区**全部已解析节点**（白名单 + 非白名单）合计不一致 → 退出 1；若日志打印 `collected N items`，结果节点总数须与 collected 一致 |
| 汇总缺失 | 解析不到任何连贯 pytest 汇总行（截断 / 非 pytest 输出 / 半解析）→ 退出 1，不当作干净通过 |

退出码：`0` 守卫通过；`1` 守卫违规；`2` 用法 / 日志不可读。脚本仅用标准库，不运行 pytest、不下载 fixture、不触网。

### 白名单口径

白名单按**文件 + 肯定句式理由标记**匹配，不绑源码行号。允许的唯一理由族是默认关闭的大 / 次级样本：

- `tests/test_real_samples.py`，理由命中 `non-default (large/secondary)`。

被否定、被引用、出现在后端缺失描述里的 marker 文本（如 `bundle absent; AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 unset`）**不命中**；独立的环境变量名不再作为 alternation 分支。以下后端缺位理由不在白名单：reader 包不可导入、backend/oracle 未安装、bundle 缺失、manifest 不全、evidence JSON 缺失、独立通道缺席等。

## 2. Parser 加固契约（消化 parser 对抗 11 缺口）

对抗报告见 [`REAL_FIXTURE_PARSER_ADVERSARIAL.md`](REAL_FIXTURE_PARSER_ADVERSARIAL.md)。修复口径：

1. **末块裁决（A-1/A-2/A-3/B-1）**：计数只来自**最后一个连贯终端汇总行**。按物理行（`\n`）自底向上扫描；早先的旧绿块、注释 / traceback / skip 原因里引用的基线数字、跨块重复计数都不参与裁决。
2. **终端行语法**：普通汇总行必须同时含结果计数词与尾随时长（`in 1.0s` / `in 145.52s`）；prose、warning 块、skip 原因、traceback 不满足语法即排除。
3. **ANSI / CR（B-2/B-3）**：匹配前剥离 ANSI 转义；`\r` 覆写进度行取末次段。ANSI 夹在数字与 token 之间时先剥离再匹配；若行无法完整解析，按截断拒绝（`present=False`），不丢一个 token 仍按干净运行处理。
4. **截断健全性（C-1/C-2）**：词不完整（`4 sk`、`1 fail`）不构成合法 token；残缺汇总不用 0 补全缺失计数，整体按截断拒绝。
5. **全量节点对账（D-1）**：`skipped` 计数与全部已解析节点合计比对；非白名单节点逐条上报之外，计数-总数差额不被抑制。
6. **白名单收紧（E-1）**：锚定肯定句式 marker；否定 / 引用语境不命中。
7. **xpassed 入判（F-1）**：`xpassed` 显式纳入违规策略；`xfailed` 为文档化的接受策略。
8. **附加边界（O-3）**：node-id 形式（`file::node - reason`）按 ` - ` 切分，`file:line` 形式按末位冒号切分，避免原因内的 ` - ` 错切 location。

## 3. Workflow 闸门（消化 F-04 主缺口）

静态红队报告见 [`REAL_FIXTURE_LZF_PROFILE_ADVERSARIAL.md`](REAL_FIXTURE_LZF_PROFILE_ADVERSARIAL.md)。`.github/workflows/real-fixtures.yml` 步骤顺序：

1. checkout → setup-python → **早建 `artifacts/ci` 日志目录**（W-4a）。
2. 安装 `.[rainbow,lzf,validation]`。
3. **显式 `import lzf`**（W-1）：安装后、解码前验证 codec 可导入，输出 tee 到 `artifacts/ci/prerequisites.log`；extra 解析成功不等于编译扩展在该平台可导入。
4. 固定下载器 `scripts/download_public_samples.py --fixtures amber orange copper gold`（W-4a：stdout/stderr tee 到 `artifacts/ci/fetch.log`，下载 / 环境阶段失败留有可上传诊断日志）。
5. **amber profile 硬断言（W-2a/W-2b）**：断言 `AcqData/MSProfile.bin` 磁盘通道存在；经 `open_raw(..., backend="rainbow")` 解码后，选中通道 `native_file` 集合恰为 `{MSProfile.bin}`（通道身份，而非仅谱级 `centroid is False` 标志）；`scan_count == 500`；峰总数 `== 103000`；全部谱非 centroid。任一不符步骤硬失败。
6. pytest：五个 real-fixture 测试文件，`-m "not external and not slow"`，`tee` 落盘日志。
7. **守卫步骤（W-3a）**：`if: always()` 运行 `scripts/check_real_fixture_log.py` 读取同一份 tee 日志；守卫退出非 0 即中断 job。步骤无 `|| true`、无 `continue-on-error`，上传步骤不重置 job 结论。
8. **证据上传（W-4b 部分）**：`if: always()` 上传 `artifacts/ci/*.log` 与 `artifacts/verification/*.json`；`if-no-files-found: warn`。

### 明确边界（未在本轮闭合）

- **W-2c manifest 峰数快照**：`tests/golden_manifest.json` amber reference 未钉 `peak_count`，`compare_manifest_reference` 不校验总峰数。本轮峰数闸门由步骤 5 的独立硬断言承担；把 `peak_count: 103000` 补进 manifest 快照并接入对照函数属于 manifest fixture 改动，留在后续轮次。
- **W-3b JUnit 聚合**：未导出 `--junitxml`；CI 裁决由守卫步骤针对 tee 日志完成，skip 策略 / 计数对账在流水线内执行，而非事后人工翻日志。JUnit XML 聚合留后续。
- **W-4b tmp_path 中间产物**：pytest `tmp_path_factory` 内的中间导出（部分 mzML / MS1 / MS2）不进入 workspace，无法作为 artifact 归档；本轮归档仓库内写出的审计 JSON 与全部文本日志。tmp 中间产物归档留后续。
- **样本供给口径**：hosted runner 仅经下载器供给 amber/orange/copper/gold 四个公开 bundle；yellow/cyan/magenta/silver 等未供给的外部 corpus 用例在 `tests/test_real_samples.py` 显式打 `external` marker，由 `-m "not external and not slow"` 反选 **deselect**（不是删用例、不是 xfail、不是 skip）。full suite 不带 marker 时这些用例仍照常执行。静态回归 `test_unsupplied_corpus_cases_are_external_and_public_bundles_run` 锁定四变体带 `external`、公开四不带。
- **O-1 env 策略**：CI 未设置 `AGILENT_RAW_SAMPLE_INCLUDE_ALL`，green 大样本恒跳过（即白名单内 4 项）；这是显式策略，与 54/4 基线一致。
- **O-2 `python-lzf` 未钉版本**：跨平台 wheel 可用性只在实际 runner 上暴露，本地静态审查无法验证。

## 4. 证据与复测

### 4.1 Linux 真实 fixture 预演（hosted 供给口径复测基线）

环境：Python 3.12.11、pytest 9.2.0、Linux 本地；**不设** `AGILENT_RAW_SAMPLE_ROOT`，只解析下载器供给的四个公开 bundle，模拟 hosted runner 供给口径。

```bash
cd <workspace-root>/uniconvert-public
PYTHONPATH=src python -m pytest \
  tests/test_integration_regressions.py \
  tests/test_masshunter_rainbow.py \
  tests/test_real_samples.py \
  tests/test_real_output_readback.py \
  tests/test_standalone_channels.py \
  -m "not external and not slow" -q
```

- 日志路径：`logs/real_fixture_ci_rehearsal.log`（钉锚），留证副本 `logs/real_fixture_ci_rehearsal_fixture_only.log`
- 真实结果：**54 passed, 4 skipped, 6 deselected, 0 failed, 0 errors**（2837 warnings，213.89s）。
- 4 条 skip 均为 green opt-in 分组（`tests/test_real_samples.py`，`non-default (large/secondary)`）。
- 6 deselected = 5 个新标 `external` 的未供给变体节点（yellow×2、cyan、magenta、silver）+ 既有 bronze standalone external。
- 守卫 CLI：`python scripts/check_real_fixture_log.py logs/real_fixture_ci_rehearsal.log` → 退出 0。

历史对照：外部全样本根（`AGILENT_RAW_SAMPLE_ROOT=../artifacts/samples`）下同集跑出 58 passed / 4 skipped / 1 deselected（`logs/real_fixture_ci_rehearsal_marker_root.log`），那是外部样本冒充 hosted 供给，**不得**作为基线；标记前不带根的负例为 53 passed / 9 skipped，守卫退出 1（低于地板、超预算、4 条非白名单 skip 逐条报出）。阈值 `DEFAULT_MIN_PASSED=54`、`DEFAULT_MAX_SKIPPED=4` 取自本次 fixture-only 复测，未沿用上一轮快照硬编码。

### 4.2 聚焦静态测试

```bash
python -m pytest tests/test_real_fixture_log_guard.py -q
# → 19 passed

python -m pytest tests/test_real_fixture_log_parser_adversarial.py -q
# → 24 passed（原 13 条锁定边界 + 11 条已闭合缺陷回归）

python -m pytest tests/test_real_fixture_workflow.py -q
# → 11 passed

python -m pytest tests/test_ci_workflow.py tests/test_ci_security_redteam.py \
  tests/test_lzf_channel_redteam.py -q
# → 41 passed
```

无 `xfail`、无 skip、无被删除的真实断言；守卫不为只警告（非零退出码即中断 job）。

## 5. 未改动范围

- 未改动 `src/` 下 D4/L1 读取 / 写入源码；未改动 `ci.yml`、`golden_manifest.json` 及其他无关测试。
- 未 commit、未 push；工作树内其他并行改动不属于本轮范围。

## 6. 残留限制

1. 终端汇总粒度仍有限：`-q` 汇总的 `N skipped` 与短摘要行按文件 / 理由区分，不按 `real` marker 或逐样本对账；更强闭环仍需 JUnit XML / marker 级下限（见 W-3b）。
2. 阈值绑定本次 Linux 复测基线；测试集增减需同步调整集中在脚本顶部的常量。
3. 未验证托管 runner：本地通过不构成 GitHub Actions（含 macOS）执行证据；接线后需回看上传日志确认守卫在 runner 上的实际退出码、lzf wheel 可用性与 amber 硬断言结果。
