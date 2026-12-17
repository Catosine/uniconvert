# D4 最终独立集成门（Final Independent Integration Gate）

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`
- 门控日志：`logs/d4_final_independent_20261217.log`
- 证据台账：`artifacts/verification/d4_final_independent_20261217.json`
- 审计角色：独立复核槽，不复述 D4 实现结论；本轮未修改 `src/`，未 commit，未访问 remote

## 1. 结论

**集成门通过：9 个模块联合 collected 235 项，235 passed / 0 failed / 0 errors / 0 skipped，pytest 退出码 0，耗时 85.55 s。**

门控前后对 `src/agilent_raw/convert.py` 与 `src/agilent_raw/writers/abf.py` 记录 sha256，post-run 与 baseline 一致（`sha256sum -c` 两文件均 `OK`，`SHA_MATCH=yes`）。被测源码字节在运行期间未发生变化，本轮结果有效，未触发“源码漂移即判无效并重跑”的规则。

| 指标 | 值 |
| --- | ---: |
| 收集条目 | 235 |
| 通过 | 235 |
| 失败 | 0 |
| 错误 | 0 |
| 跳过 | 0 |
| 退出码 | 0 |
| 耗时（s） | 85.55 |

## 2. 环境与基线

| 项 | 值 |
| --- | --- |
| 解释器 | Python 3.12.11（Linux x86_64） |
| pytest | 9.2.0 |
| numpy | 1.26.4 |
| pyabf | 2.3.8 |
| 平台 | Linux-6.6.95.bck.4-rc6-amd64-x86_64-with-glibc2.35 |
| git HEAD（门控时点） | `40187479b69fa64cf6607ee7a2468d6baa53fb13` |
| 代码基线 | 以工作树当前 `src/` 运行（测试模块自行把 `src/` 加入 `sys.path`）；工作树含未提交的 owner 改动，门控用 sha256 固定被测字节。门控结束后分支 HEAD 被并发提交推进，这些提交只涉及 readers / tests / docs，未改动 `convert.py` 与 `abf.py`；完整性以两个源文件的 sha256 对为准，不以提交 SHA 为准 |

## 3. 源码完整性核对方法

1. 联合运行前，对两个 D4 源文件计算并留存 sha256 baseline，写入门控日志头部。
2. 联合 pytest 跑完后，再次计算 post-run 摘要，与 baseline 逐字节比对。
3. 任一文件前后摘要不一致：本轮门控判 **无效**，须在源码稳定后重跑并重新留存 baseline/post-run 摘要。本轮比对结果：

| 源文件 | sha256（pre = post） | 摘要一致 |
| --- | --- | --- |
| `src/agilent_raw/convert.py` | `03539cdfc611231e0ef049673b80c0c9504da2ea9d4515cb0d60ba9691445020` | 是 |
| `src/agilent_raw/writers/abf.py` | `a99400c2f83890bda13844ff36ddd56d7c46b0a640beb871d71659f4a5b4299c` | 是 |

## 4. 模块矩阵

| 测试模块 | 收集 | 通过 | 失败 | 错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `tests/test_atomic_output_redteam.py` | 43 | 43 | 0 | 0 | 0 |
| `tests/test_atomic_output_concurrency.py` | 15 | 15 | 0 | 0 | 0 |
| `tests/test_auxiliary_abf_metadata_redteam.py` | 12 | 12 | 0 | 0 | 0 |
| `tests/test_auxiliary_abf_metadata_adversarial.py` | 29 | 29 | 0 | 0 | 0 |
| `tests/test_darwin_static_portability.py` | 39 | 39 | 0 | 0 | 0 |
| `tests/test_convert_error_contract.py` | 16 | 16 | 0 | 0 | 0 |
| `tests/test_notebook_acceptance.py` | 9 | 9 | 0 | 0 | 0 |
| `tests/test_abf_writer.py` | 29 | 29 | 0 | 0 | 0 |
| `tests/test_resample_scientific.py` | 43 | 43 | 0 | 0 | 0 |
| **合计** | **235** | **235** | **0** | **0** | **0** |

覆盖维度：原子输出暂存/配对提交与 fcntl 锁契约、并发互斥、ABF 辅助通道 provenance 红队与对抗复核、Darwin 静态可移植性守卫、convert 错误契约、notebook 验收、ABF1 写入器回归、strict/resample 科学语义与 convert 配对。

## 5. 复现命令与日志留存

```bash
cd <repo-root>
python3 -m pytest \
  tests/test_atomic_output_redteam.py \
  tests/test_atomic_output_concurrency.py \
  tests/test_auxiliary_abf_metadata_redteam.py \
  tests/test_auxiliary_abf_metadata_adversarial.py \
  tests/test_darwin_static_portability.py \
  tests/test_convert_error_contract.py \
  tests/test_notebook_acceptance.py \
  tests/test_abf_writer.py \
  tests/test_resample_scientific.py -ra
```

完整命令、环境头、pre/post sha256、pytest 输出与比对结论留存于 `logs/d4_final_independent_20261217.log`；结构化计数与完整性记录见 `artifacts/verification/d4_final_independent_20261217.json`。

## 6. 边界与约束

- 本轮未修改 `src/agilent_raw/convert.py`、`src/agilent_raw/writers/abf.py`，未改动 owner 既有测试、CI、OKR 与 runbook。
- 未使用 `xfail`，未删除或跳过任何失败用例；本门控 0 失败、0 跳过。
- 未执行 commit，未访问 remote（无 fetch / push / PR）。
- Darwin 条目为 POSIX/静态守卫，未在 macOS runner 实跑；fcntl.flock 为 POSIX Unix 原语，Windows 不在契约范围。
- 日志与台账已按证据路径卫生规范处理：不含构建机主目录、会话标识、沙箱主机名或临时 scratch 路径痕迹；JSON 可解析且 sanitizer 幂等。

## 7. 开放项

无。 provenance 对抗复核中初轮记录的非有限数（NaN / Infinity）泄漏缺口 ADV-01 / ADV-02 已在工作树闭合，并由 `test_auxiliary_abf_metadata_adversarial.py` 4 条参数化用例在本门控中复测通过。
