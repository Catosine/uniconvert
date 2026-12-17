# F-01 真实夹具日志解析器对抗红队报告

> 审查对象：`scripts/check_real_fixture_log.py`（F-01 guard：真实夹具 pytest 日志的 passed/skip/失败 守卫）
> 新增用例：`tests/test_real_fixture_log_parser_adversarial.py`
> 边界：**未修改** parser 本身及其实现测试 `tests/test_real_fixture_log_guard.py`；未运行 pytest 下载夹具、未触网；未 commit、未动 remote。
> 定向复测：`python -m pytest tests/test_real_fixture_log_parser_adversarial.py -q`
> 本地结果（2026-12-17，Python 3.12.11，pytest 9.2.0，Linux）：**13 passed, 11 failed**；11 条失败为可复现缺口 A-1…F-1，全部为普通断言，**未使用 `xfail`、未 skip**。
>
> **Owner 修复状态（2026-12-17 复测）**：A-1…F-1 已在 `scripts/check_real_fixture_log.py` 闭合；本模块复测 **24 passed**（13 锁定边界 + 11 缺陷回归），无 `xfail`、无 skip。闭合口径见 [`REAL_FIXTURE_SKIP_GUARD.md`](REAL_FIXTURE_SKIP_GUARD.md) §2。
> 回归核对：既有 `tests/test_real_fixture_log_guard.py` 仍 **19 passed**；`git diff` 对 parser 与该实现测试为空。

## 1. 范围与判定原则

围绕 guard 的三条判定路径做对抗：终端摘要计数提取（`parse_summary`）、短摘要区 SKIPPED 节点解析与白名单匹配（`parse_skips` / `is_whitelisted`）、守卫裁决（`evaluate` / CLI 退出码）。

判定口径：

- **合理边界（锁定回归）**：现有正确行为被合成日志锁定，后续修复不得回退。
- **缺陷（静默放行 / 计数污染 / 对账缺失）**：守卫应当拒绝而当前放行了红色运行，或计数被非摘要文本污染，或对账被抑制。
- 失败用例编码的是**期望契约**，当前按现状失败；修复 owner 处理后应重跑本模块定向复测。

合成日志均为脚本拼接的 pytest 形状文本，不含真实 vendor 载荷；结论针对解析与裁决逻辑，不代表真实 runner 上后端 / 夹具的可用性。

## 2. 场景矩阵与当前判定

| # | 对抗场景 | 构造要点 | 当前行为 | 判定 |
| --- | --- | --- | --- | --- |
| A-1 | 多个旧 terminal 摘要 | 先 stale 绿块（白名单 skip + `58 passed, 4 skipped`），后真实红块（`0 passed, 12 skipped`） | 取先出现的绿块计数，`evaluate` 无违规，CLI 退出 0 | **缺陷：红块被旧绿块压制** |
| A-2 | 前文引用 58/4 基线 | 注释行引用基线 `58 passed, 4 skipped` + 白名单 skip 行，后接 `0 passed, 12 skipped` | 引用行被当作活摘要，退出 0 | **缺陷：prose 引用污染摘要** |
| A-3 | 重复 passed/skipped 跨块 | 块1 `58 passed, 12 skipped`，块2 `46 passed, 4 skipped` | 每个 token 各自取首次命中，块间计数不保持一致 | **缺陷：无单一连贯摘要块概念** |
| B-1 | 伪终端：计数出现在 skip 原因里 | SKIPPED 原因含 `expected 58 passed, 4 skipped`，真实摘要 `46 passed, 4 skipped` | passed 被原因里的 58 污染 | **缺陷：摘要区文本未排除** |
| B-2 | 伪终端：ANSI 转义插在数字与 token 之间 | `58\x1b[32m passed` | passed 丢失为 0，`present` 仍为 True（半解析） | **缺陷：转义未剥离 / 未判缺失** |
| B-3 | 伪终端：CR 覆写进度行 | `58 passed, 4 skipped\r0 passed, 12 skipped` | 保留先写值 58/4；终端重放显示的是后写值 | **缺陷：CR 覆写未按末次取值** |
| C-1 | 截断：skipped token 不完整 | `58 passed, 4 sk` | skipped 默认 0，无违规，退出 0 | **缺陷：残缺摘要被当干净运行** |
| C-2 | 截断：failed token 不完整 | `58 passed, 1 fail` | failed 默认 0，无违规，退出 0 | **缺陷：失败 token 被静默吞掉** |
| D-1 | 总和不一致：计数 vs 全部已解析节点 | 计数 `skipped=3`，节点合计 2（白名单 1 + 非白名单 1） | 仅逐条报非白名单节点；计数-总数对账被抑制 | **缺陷：对账只比白名单合计** |
| E-1 | 额外非白名单 skip：原因引用白名单 marker | 原因 `bundle absent; AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 unset` | marker 子串命中，`is_whitelisted=True`，退出 0 | **缺陷：子串匹配放行后端缺失 skip** |
| F-1 | 失败日志：`xpassed` | `58 passed, 4 skipped, 1 xpassed` | xpassed 已解析但 `evaluate` 从不引用，无违规 | **缺陷：预期失败意外通过未入判** |
| — | 干净 58/4 + 白名单 skip | 合成排练形状；提交排练日志 | `evaluate` 为空，CLI 退出 0 | 合理边界 ✓ |
| — | `failed=1` / `errors=2` / 两者共存 | 失败与集合/安装错误计数 | 均产生违规，CLI 退出 1 | 合理边界 ✓ |
| — | skip 预算溢出 `skipped=5` | 超固定预算 | 报超过预算，退出 1 | 合理边界 ✓ |
| — | marker 原因越出白名单文件 | 其他测试文件带白名单原因 | 文件后缀拦截，判非白名单 | 合理边界 ✓ |
| — | 白名单文件内后端缺失原因 | reader 不可导入 | 判非白名单 | 合理边界 ✓ |
| — | 计数 vs 分组节点数不符 | 计数 4，节点 `[5]`；或两个 `[4]` 合计 8 | 报对账不符 | 合理边界 ✓ |
| — | 完全无计数的截断日志 | 仅进度点 + 无摘要文本 | `present=False`，报无摘要计数 | 合理边界 ✓ |
| — | 计数在、skip 区被截断 | `58 passed, 4 skipped` 但无 SKIPPED 节点 | 报白名单合计 0 的对账不符 | 合理边界 ✓ |
| — | 分组非白名单 skip | `[3]` reader 不可导入 | 逐条报非白名单 | 合理边界 ✓ |

## 3. 已锁定的正确行为（13 passed）

- `test_clean_rehearsal_shape_passes_guard`：合成 58/4 + 白名单 skip → `evaluate` 空，CLI 0。
- `test_committed_rehearsal_log_still_passes`：提交的 `logs/real_fixture_ci_rehearsal.log` 解析为 58 passed / 4 skipped，单节点 count=4，白名单命中，无违规。
- `test_failure_log_with_failed_count_fails_guard`：`failed=1` → 违规，CLI 1。
- `test_collection_errors_fail_guard`：`errors=2` → 违规，CLI 1。
- `test_skip_budget_overflow_rejected`：`skipped=5` → 超预算违规，CLI 1。
- `test_non_whitelisted_file_rejected_even_with_marker_reason`：白名单原因不能跨文件越界。
- `test_backend_missing_reason_in_whitelisted_file_rejected`：白名单文件内后端缺失原因不放行。
- `test_counter_vs_grouped_node_count_mismatch_reported`：计数 4 / 节点 [5] 报对账不符。
- `test_two_grouped_nodes_overcount_is_reported`：两个 [4] 节点合计 8 vs 计数 4 报不符。
- `test_no_counter_present_in_truncated_log_rejected`：无任何计数 → `present=False`，CLI 1。
- `test_skip_section_cut_after_counters_reported_as_mismatch`：计数在、skip 区缺失 → 对账不符，CLI 1。
- `test_grouped_non_whitelisted_skip_is_flagged`：分组非白名单 skip 逐条报出。
- `test_failed_and_errors_coexist_both_reported`：failed 与 errors 共存时两条均报。

## 4. 可复现缺口（11 failed，普通断言，无 xfail）

### A-1（FAILED）旧绿色摘要块压制后续真实红色块

- 用例：`test_latest_summary_block_wins_over_stale_earlier_block`。
- 现象：日志前半段是完整旧绿块（`SKIPPED [4] ...` + `58 passed, 4 skipped in 1.0s`），后半段是真实红块（`0 passed, 12 skipped in 1.0s`）；guard 退出 0，红块被忽略。
- 根因（只读定位，未改）：`parse_summary`（`check_real_fixture_log.py:120-142`）对每个 token 用 `re.search(text)` 取**全文首次命中**，没有“最后一个连贯摘要块”的概念；旧块的白名单 skip 节点又让计数-节点对账恰好成立，于是整条放行。
- 期望契约：以最后一个完整 pytest 摘要块为准；存在更晚的红色块时不得被更早的绿色块掩盖。

### A-2（FAILED）前文引用的基线 58/4 被当作活摘要

- 用例：`test_prefix_baseline_quote_is_not_treated_as_live_summary`。
- 现象：注释/说明行写明 “Rehearsal baseline: 58 passed, 4 skipped”，随后真实运行 `0 passed, 12 skipped`；计数取引用行，guard 退出 0。
- 根因：同 A-1；prose、traceback、说明文字与终端摘要行在提取时不做区分。
- 期望契约：计数只来自终端摘要行（pytest 末段计数行），前文引用基线不得参与裁决。

### A-3（FAILED）重复计数跨块按 token 各取首次命中

- 用例：`test_repeated_counters_do_not_mix_across_blocks`。
- 现象：块1 `58 passed, 12 skipped`，块2 `46 passed, 4 skipped`；解析结果 58/12，两个 token 不保证来自同一个块。
- 根因：`_SUMMARY_TOKENS` 逐个独立 `search`，块边界丢失；既可能跨块混搭，也可能整体取到旧块。
- 期望契约：锁定单一连贯摘要块（默认取最后一块），块内计数自洽。

### B-1（FAILED）skip 原因内引用的计数污染摘要

- 用例：`test_counter_tokens_quoted_in_skip_reason_do_not_pollute_summary`。
- 现象：SKIPPED 原因文本 `expected 58 passed, 4 skipped`，真实摘要 `46 passed, 4 skipped`；passed 被原因里的 58 占据。
- 根因：全文搜索未排除 short test summary info 之外/之内的非计数行；原因文本与摘要行共用同一套计数正则。
- 期望契约：计数提取限定在终端计数行；skip 原因、traceback、文档字符串中的数字不进入计数器。

### B-2（FAILED）ANSI 转义插在数字与 token 之间导致计数丢失

- 用例：`test_ansi_escape_between_digit_and_token_is_recovered_or_rejected`。
- 现象：`58\x1b[32m passed\x1b[0m, 4 skipped` 解析为 passed=0、skipped=4、`present=True`；passed 被静默置零。
- 根因：正则 `(\d+)\s+passed` 要求数字与词之间是空白；转义序列打断匹配；缺失 token 回落 0，而 `present` 只要任一 token 命中即为 True，形成半解析状态。
- 期望契约：匹配前剥离 ANSI 转义；若摘要行无法完整解析，应判 `present=False`（按截断拒绝），不得丢一个 token 仍按干净运行处理。

### B-3（FAILED）CR 覆写进度行保留先写值

- 用例：`test_carriage_return_overwritten_line_uses_last_value`。
- 现象：`58 passed, 4 skipped\r0 passed, 12 skipped\n`；终端重放只显示 `\r` 之后的末次值，解析却保留先写的 58/4。
- 根因：首次命中 + 未处理 `\r` 覆写语义。
- 期望契约：按行内末次取值，或把 CR 段视为覆写；至少不应让覆写前的值进入计数。

### C-1（FAILED）截断的 incomplete skipped token 默认为 0 并判干净通过

- 用例：`test_incomplete_skipped_token_is_not_treated_as_clean`。
- 现象：`58 passed, 4 sk`（日志在 skipped 词中途截断）→ skipped=0，违规列表为空，CLI 退出 0。
- 根因：token 未命中即回落 0；没有“摘要行残缺/不完整”的健全性检查。
- 期望契约：摘要行被截断（词不完整）时按截断拒绝（`present=False` 或明确违规），不得用 0 补全缺失计数。

### C-2（FAILED）截断的 incomplete failed token 同样被吞掉

- 用例：`test_incomplete_failed_token_is_not_treated_as_clean`。
- 现象：`58 passed, 1 fail` → failed=0，退出 0；末尾的失败计数被截断后不可见。
- 根因：同 C-1。
- 期望契约：同 C-1；残缺的失败计数不得静默归零。

### D-1（FAILED）计数 vs 全部已解析节点总数的对账被非白名单节点抑制

- 用例：`test_counter_vs_total_parsed_nodes_mismatch_reported_even_with_non_whitelist`。
- 现象：摘要 `skipped=3`，解析出的节点合计 2（白名单 1 + 非白名单 1）；仅逐条报非白名单节点，计数-总数差额 1 未报。
- 根因：`evaluate`（`check_real_fixture_log.py:218-225`）只把计数与**白名单节点合计**比对；当存在任一非白名单节点时，分支 `any(v.startswith("non-whitelisted skip"))` 直接跳过整条对账。
- 期望契约：计数应与**全部已解析节点**合计对账；非白名单逐条上报之外，计数-总数不符仍须单列。

### E-1（FAILED）后端缺失原因引用白名单 marker 子串仍被放行

- 用例：`test_marker_substring_in_backend_missing_reason_is_not_whitelisted`。
- 现象：原因 `bundle absent; AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 unset`（描述 bundle 缺失，marker 仅作为被否定的上下文引用）→ `is_whitelisted=True`，`evaluate` 无违规，CLI 退出 0。
- 根因：`is_whitelisted`（`check_real_fixture_log.py:172-179`）对白名单原因用 `regex.search` 子串匹配、未锚定；第二分支 `AGILENT_RAW_SAMPLE_INCLUDE_ALL` 单独命中任何提到该变量的 adverse 原因。
- 期望契约：白名单原因须命中明确的 opt-in 标记语义（如肯定句式的 non-default/large-secondary 说明）；被否定、被引用、出现在后端缺失描述里的 marker 文本不得命中。

### F-1（FAILED）`xpassed` 已解析但从未纳入守卫裁决

- 用例：`test_xpassed_is_flagged_as_a_guard_violation`。
- 现象：`1 xpassed`（预期失败意外通过）解析进 `Summary.xpassed`，`evaluate` 不引用该字段，无违规。
- 根因：`Summary.xpassed`（`check_real_fixture_log.py:62,81`）有解析无判定；裁决段只查 failed / errors。
- 期望契约：`xpassed` 至少应显式纳入策略（默认按违规处理，或在白名单/策略中显式豁免），不允许静默忽略。

## 5. 观察项（未转成失败用例，供 owner 决策）

- **O-1 `xfailed` 同样只解析不判定**：`Summary.xfailed` 进入计数但 `evaluate` 不引用。预期失败在多数策略下可接受，但应是显式策略，而不是默认静默通过。
- **O-2 缺少 collected 总数对账**：日志里的 `collected N items` 未被解析；passed/skipped/failed/errors/xfailed/xpassed 之和未与 collected 总数核对，计数互相矛盾时无法发现。
- **O-3 file:line 形式原因内含 ` - ` 会错切**：`parse_skips`（`:155-158`）先按 ` - ` 切 location/reason，再回退冒号；原因中带 ` - ` 时 location 被多切一段，`_location_file` 无法还原干净路径，文件后缀白名单可能失效。
- **O-4 `errors?` 正则同样会命中 prose**：文本中普通叙述里的 “N errors” 也会计入 errors；当前多为失败方向（误报），但与 A-1/A-2 同属“非摘要文本未隔离”问题。
- **O-5 白名单原因第二分支过宽**：`AGILENT_RAW_SAMPLE_INCLUDE_ALL` 作为独立 alternation 分支，任何提到该变量的原因文本都能命中（见 E-1）；建议收紧为完整 opt-in 句式。

## 6. 修复方向（供 owner，非本次改动）

1. **摘要块定位**：先按行识别终端计数行（末段、含 `passed`/`skipped` 等计数词），默认取最后一个完整块；禁止 prose / traceback / skip 原因参与计数（A-1、A-2、A-3、B-1、O-4）。
2. **残缺摘要健全性**：剥离 ANSI 后匹配；计数行词不完整、token 缺失时按截断拒绝，不用 0 补全（B-2、C-1、C-2）。
3. **CR 覆写**：解析前按 `\r` 取每段末次内容（B-3）。
4. **全量节点对账**：计数与全部已解析节点（白名单 + 非白名单）合计比对，非白名单逐条上报不抑制总数对账（D-1）；可选接入 collected 总数（O-2）。
5. **白名单原因收紧**：锚定肯定句式 marker；否定/引用语境不命中；核查 O-3 的 location 错切。
6. **xpassed / xfailed 策略显式化**：`xpassed` 默认入判；`xfailed` 按文档化策略决定是否豁免（F-1、O-1）。

## 7. 复测命令

```bash
cd /home/user/Doubao/chats/38461044007572994/uniconvert-public
python -m pytest tests/test_real_fixture_log_parser_adversarial.py -q
python -m pytest tests/test_real_fixture_log_guard.py -q   # 回归：应仍 19 passed
```
