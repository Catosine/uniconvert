# F-01 真实 fixture skip / 覆盖下限守卫（REAL FIXTURE SKIP GUARD）

- 轮换目标：为 real-fixture 流程补一道「真实用例必须实际执行并通过、后端缺位导致的大面积 skip 必须失败」的终端汇总守卫。
- 状态：**F-01 仍为 OPEN。** 守卫脚本与定向测试已就绪并本地通过，但**尚未接线进 Main workflow**；本轮换未修改任何 workflow 文件，未创建提交，未推送 remote。
- 交付物（本轮新增，未跟踪、未提交）：
  - [`scripts/check_real_fixture_log.py`](../scripts/check_real_fixture_log.py) — stdlib-only 日志守卫
  - [`tests/test_real_fixture_log_guard.py`](../tests/test_real_fixture_log_guard.py) — 15 个测试函数 / 19 个用例
- 只读参考：`.github/workflows/real-fixtures.yml`（未改）、`logs/real_fixture_ci_rehearsal.log`（Main 58 passed + 4 skipped Linux 预演日志，阳性基线）。
- 边界：本轮只解析终端 pytest 汇总与短摘要 `SKIPPED` 行；未启动 Actions runner、未联网下载 fixture、未使用真实 secret。

## 1. 背景与缺口（F-01，High）

real-fixture job 的 pytest 步骤只列出测试文件，没有「真实用例必须实际执行多少」的断言。fixture 下载失败会让 job 硬失败，但**测试层 skip 不会失败**：reader/oracle 后端在 runner 上缺位、某通道降级或 bundle 缺失时，剩余合成 / 对象图用例通过即可绿灯。详见 [`MACOS_CI_REDTEAM.md`](MACOS_CI_REDTEAM.md) §5 F-01。

本守卫在 pytest 产出日志之后、artifact 上传之前拦截这类「近似绿灯」：

| 规则 | 判定 |
| --- | --- |
| passed 下限 | `passed < 58`（Linux 预演基线）→ 退出 1：真实目标未被实际执行 |
| skip 预算 | `skipped > 4`（固定 4 项）→ 退出 1：后端缺位被记成 skip |
| skip 白名单 | 仅允许 opt-in 大样本（`tests/test_real_samples.py` 中 `non-default (large/secondary)` / `AGILENT_RAW_SAMPLE_INCLUDE_ALL` 标记）；其余 skip 一律退出 1 |
| 失败 / 错误 | `failed > 0` 或 collection/setup `errors > 0` → 退出 1，不允许被 skip 掩盖 |
| 汇总缺失 | 日志中解析不到任何 pytest 计数（截断 / 非 pytest 输出）→ 退出 1，不当作干净通过 |

退出码：`0` 守卫通过；`1` 守卫违规；`2` 用法 / 日志不可读。

### 白名单口径

白名单按**文件 + 理由标记**匹配，不绑源码行号（行号会随快照漂移）。允许的唯一理由族是默认关闭的大 / 次级样本：

- `tests/test_real_samples.py`，理由含 `non-default (large/secondary)` 或 `AGILENT_RAW_SAMPLE_INCLUDE_ALL`。

以下后端缺位理由**不在白名单**，出现即判违规：reader 包不可导入、backend/oracle 未安装、bundle 缺失、manifest 不全、evidence JSON 缺失、独立通道缺席等。

## 2. 证据

### 2.1 阳性：Main 58 + 4 Linux 预演日志

`logs/real_fixture_ci_rehearsal.log`（58 passed, 4 skipped，4 条均为 opt-in green 大样本）：

```text
guard: passed=58 skipped=4 failed=0 errors=0 (floor 58, skip budget 4)
guard: OK — all exercised real targets passed; skips stay within the whitelist
```

- `parse_summary`：passed=58、skipped=4、failed=0、errors=0。
- `parse_skips`：1 个分组节点 `[4]`，文件 `tests/test_real_samples.py`，命中白名单。
- CLI：`scripts/check_real_fixture_log.py logs/real_fixture_ci_rehearsal.log` → 退出 0。

### 2.2 阴性：构造日志（写入 `tmp_path`，不落仓库）

| 场景 | 构造 | 守卫结果 |
| --- | --- | --- |
| 后端缺位全 skip | `0 passed, 12 skipped`，`sample not present` 节点 | 退出 1：低于 passed 下限 + 超 skip 预算 + 非白名单 skip |
| 新增意外 skip | `58 passed, 5 skipped`：4 条白名单 + 1 条 `test_real_output_readback.py::test_readback` reader 不可导入 | 退出 1：非白名单 skip + 超预算 |
| 真实目标失败 | `50 passed, 1 failed, 3 skipped` | 退出 1：failed 未被掩盖 + 低于下限 |
| 截断日志 | 无任何汇总计数 | 退出 1：未发现 pytest 汇总计数器 |
| 日志文件不存在 | 路径不可读 | 退出 2（I/O / 用法错误） |

### 2.3 定向测试结果

环境：Python 3.12.11、pytest 9.2.0、Linux 本地。

```bash
python -m pytest tests/test_real_fixture_log_guard.py -q
# → 19 passed（15 个测试函数，含 5 条参数化后端缺位理由）

# 与既有 CI / real-fixture 守卫并排回归
python -m pytest tests/test_real_fixture_log_guard.py \
                 tests/test_ci_security_redteam.py \
                 tests/test_ci_workflow.py \
                 tests/test_real_fixture_workflow.py -q
# → 59 passed
```

无 `xfail`、无 skip、无被删除的真实断言；阈值与预算常量 `DEFAULT_MIN_PASSED=58`、`DEFAULT_MAX_SKIPPED=4` 由测试钉住。

## 3. Main workflow 仅需增加的一行（尚未接线）

守卫脚本就绪后，Main workflow（`.github/workflows/real-fixtures.yml`）在「Run real decoding and independent read-back」步骤、artifact 上传步骤**之前**，追加一个步骤调用同一日志：

```yaml
- name: Guard real-fixture log against silent skips
  run: python scripts/check_real_fixture_log.py "artifacts/ci/real-fixtures-${{ runner.os }}-py${{ matrix.python-version }}.log"
```

- 该步骤读取上一步 `tee` 产出的同一日志文件；守卫退出非 0 即中断 job，不会走到上传。
- 本轮**未把这一行写入** `real-fixtures.yml`；在接线并在 runner 上实测之前，F-01 保持 OPEN。
- 若后续把守卫复用到 `ci.yml` 的 `large-corpus` job，调用行相同，仅日志路径按该 job 的产物路径替换。

## 4. 残留限制（F-01 未完全闭环）

1. **终端汇总粒度有限。** `-q` 汇总的 `N skipped` 与短摘要行只能按文件 / 理由区分，无法按 `real` marker 或逐样本对账；本守卫是第一道下限 + 白名单门。更强的闭环仍需 F-01 建议中的 JUnit XML 统计 / marker 级下限 / 逐样本硬断言（见 `MACOS_CI_REDTEAM.md` §5 选项 1–3），本轮未实现。
2. **阈值绑定 Linux 预演基线。** passed 下限 58、skip 预算 4 取自本地 Linux 彩排；测试集增减需同步调整常量，否则守卫会易碎。这两个常量刻意集中在脚本顶部，便于评审后修改。
3. **未验证托管 runner。** 本地通过不构成 GitHub Actions（含 macOS）执行证据；接线后需回看上传日志确认守卫在 runner 上的实际退出码。
4. 未改动 `ci.yml` / `real-fixtures.yml` / 既有测试；未推送 remote，未创建提交。
