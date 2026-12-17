# CI 语料下载安全红队（SEC-06 Independent Redteam）

- 轮换身份：SEC-06 独立红队，不复述 owner 既有 CI 守卫测试的结构断言。
- 审查时间：2026-12-17（+08:00）；环境 Python 3.12.11、pytest 9.2.0、Linux 本地。
- 交付物（本轮新增，均未提交、未推送）：
  - [`tests/test_ci_security_redteam.py`](../tests/test_ci_security_redteam.py)（18 项）
  - 本报告 `docs/CI_SECURITY_REDTEAM.md`
- 只读参考、**未修改**：`.github/workflows/ci.yml`、`tests/test_ci_workflow.py`；`tests/test_real_fixture_workflow.py` 已覆盖 real-fixtures.yml 结构，本轮不重复。
- 方法边界：静态 YAML 解析 + 测试内自带的守卫模拟器 + 临时目录脚本行为 + 本地 fixture 文本扫描；**未启动 GitHub Actions runner、未联网下载、未使用任何真实 secret**。不声称远端或 macOS 执行结果。

## 1. 结论先行

| 契约 | 红队结论 | 证据用例 |
| --- | --- | --- |
| corpus URL 为空必失败 | 通过（模拟器硬失败；静态 workflow 有空 URL 守卫先于 curl） | `test_empty_url_is_rejected`、`test_corpus_job_guards_empty_url_before_download` |
| corpus SHA-256 为空必失败 | 通过（模拟器硬失败；静态 workflow 有空 SHA 守卫，与 URL 守卫同形） | `test_empty_sha_is_rejected_when_required`、`test_corpus_sha_is_required_and_checked_unconditionally` |
| 非法 hash 在进入 pytest 前失败 | 通过（畸形 63/65 位、非 hex 字符先于摘要比对被拒；校验步骤排在 pytest 步骤之前） | `test_malformed_sha_is_rejected_before_checksum`、`test_checksum_verification_precedes_pytest_step` |
| 合法且匹配的 hash 才继续 | 通过（摘要归一化小写后放行；错配被拒） | `test_matching_hash_proceeds_and_normalizes_case`、`test_mismatched_hash_is_rejected` |
| 校验不可被 `[ -n ]` 跳过 | 通过（当前 `sha256sum -c -` 无条件执行，fetch run 内无 `[ -n` 可选分支） | `test_corpus_sha_is_required_and_checked_unconditionally` |
| 下载配置不内联、无硬编码凭证 | 通过（URL/SHA 取自 `secrets.*`，目录取自 `vars.*`；job 文本内无 `https://`、无 64-hex 摘要、无 token/私钥模式） | `test_corpus_config_arrives_from_secrets_or_vars_not_inline`、`test_no_hardcoded_credentials_in_ci_workflow` |
| pinned manifest 下载器自洽 | 通过（commit 40-hex、逐文件 64-hex 摘要良构；未知 fixture 退出码 2；篡改被分类为 mismatch；tar 成员拒绝绝对路径与 `..` 穿越） | manifest / classify / traversal 用例，见 §4 |
| 已提交 fixture 无 secrets，且不被二进制误伤 | 通过（43 个文本侧车扫描无命中；13 个厂商二进制按后缀跳过） | `test_committed_fixtures_contain_no_hardcoded_secrets`、`test_fixture_scanner_skips_measurement_binaries`、`test_real_fixture_workflow_carries_no_secrets` |

开放阻断：**0**。本轮未在 owner 的 workflow 实现上发现新的可利用缺口；当前工作树 `ci.yml` 已是「URL 必填、SHA 必填、下载后无条件校验、校验先于 pytest」的严格版本，红队独立复核该契约成立。

## 2. 对抗场景与判定口径

红队按下列攻击/失效路径逐一构造输入，判定标准是「失败发生在下载与测试之前，且不产生静默空结果或冒充通过」：

1. **空 URL**：`""`、纯空格、`None` → 必须拒绝，不得发起下载。
2. **空 SHA**：`""`、纯空格、`None` → 必须拒绝；不允许「未配置 secret 即跳过完整性校验」的可选分支。
3. **畸形 hash**：长度 63 / 65、含非 hex 字符 `g`/`z`、空串 → 在比对摘要之前判为格式非法。
4. **错配摘要**：下载字节与给定 SHA-256 不一致 → 必须 mismatch 失败。
5. **合法匹配**：摘要大小写不敏感，归一化小写后比对一致才放行。
6. **哈希省略/可选**：静态检查 fetch 脚本体内不存在以 `[ -n ... SHA256 ]` 包裹 `sha256sum` 的 opt-out。
7. **tar 路径穿越**：成员名绝对路径或以 `..` 开头 → 提取前被拒绝。
8. **凭证泄漏**：workflow 与已提交 fixture 文本扫描 GitHub token、PEM 私钥、`api_key/secret/token=...` 三类模式；厂商二进制不按文本解码，避免 raw 数据误报。

## 3. 静态 workflow 核对（`.github/workflows/ci.yml`，large-corpus job）

实测工作树关键行（行号以本地副本为准）：

- `133-135`：`CORPUS_FIXTURE_URL` / `CORPUS_FIXTURE_SHA256` 取自 `secrets.*`，`CORPUS_FIXTURE_DIR` 取自 `vars.*`；文件内无内联下载地址或摘要。
- `138-141`：URL 为空 → `::error::` 并 `exit 1`，守卫位于 `curl` 之前。
- `142-145`：SHA-256 为空 → 同形硬失败并 `exit 1`。
- `147`：`curl -fL --retry 3 -o tests/data/corpus.bundle "${CORPUS_FIXTURE_URL}"`。
- `148`：下载后无条件 `echo "${CORPUS_FIXTURE_SHA256}  tests/data/corpus.bundle" | sha256sum -c -`；脚本头 `set -euo pipefail`，校验失败即中止。
- `154`：pytest 步骤（`python -m pytest tests/ -q`）在 fetch/校验步骤之后。

红队独立复核要点：pytest 步骤的识别以 `python -m pytest` 为准，避免把依赖安装步骤里的 `pip install pytest` 误判为测试步骤；fetch 步骤索引必须小于 pytest 步骤索引。

## 4. 证据清单（测试 → 断言内容）

### 4.1 守卫模拟器（测试内自有，编码 SEC-06 契约，无网络）

| 测试 | 输入 / 行为 | 期望 |
| --- | --- | --- |
| `test_empty_url_is_rejected` | URL = `""` / `"   "` / `None`，SHA 合法 | `CorpusRejection`，消息指向 URL |
| `test_empty_sha_is_rejected_when_required` | URL 合法，SHA = `""` / `"   "` / `None` | `CorpusRejection`，消息指向 SHA256 |
| `test_malformed_sha_is_rejected_before_checksum` | 63/65 位、含 `g`/`z`、空串 | 格式非法拒绝，不进入摘要比对 |
| `test_matching_hash_proceeds_and_normalizes_case` | 字节摘要大写传入 | 归一化小写后放行，配置返回小写 digest |
| `test_mismatched_hash_is_rejected` | 下载字节与错误摘要 | `CorpusRejection`，消息 mismatch |

### 4.2 静态 workflow 检查

| 测试 | 断言 |
| --- | --- |
| `test_corpus_job_guards_empty_url_before_download` | URL 变量在 run 内；含 `[ -z` 与 `exit 1`；守卫位置先于 `curl` |
| `test_checksum_verification_precedes_pytest_step` | fetch 步骤先于 `python -m pytest` 步骤；run 含 `sha256sum -c` 与 `set -euo pipefail` |
| `test_corpus_sha_is_required_and_checked_unconditionally` | 存在 `[ -z ... CORPUS_FIXTURE_SHA256` 守卫与 `exit 1`；run 内无 `[ -n`；含 `sha256sum -c -` |
| `test_corpus_config_arrives_from_secrets_or_vars_not_inline` | job 文本含 `secrets.CORPUS_FIXTURE_URL`、`secrets.CORPUS_FIXTURE_SHA256`、`vars.CORPUS_FIXTURE_DIR`；无 `https://`、无 64-hex 内联摘要 |
| `test_no_hardcoded_credentials_in_ci_workflow` | ci.yml 原文不命中 token / 私钥 / 键值凭证三类正则 |

### 4.3 pinned manifest 下载器行为（`scripts/fetch_rainbow_fixtures.py`，临时目录、无网络）

| 测试 | 断言 |
| --- | --- |
| `test_manifest_digests_and_commit_are_well_formed` | `COMMIT` 为 40-hex；manifest 内每条文件摘要为 64-hex |
| `test_fetch_rejects_unknown_fixture_without_network` | 未知 fixture id → `fetch(...)` 返回码 2 |
| `test_sha256_digest_is_deterministic_and_tamper_aware` | 同一文件两次摘要一致且良构；改动字节后摘要变化 |
| `test_classify_flags_missing_and_tampered_entries` | 暂存随机字节的已存在文件被归类 mismatch；其余缺失条目归入 missing；无 ok 项 |
| `test_tarball_member_traversal_is_rejected` | `../escape.bin`、`/etc/passwd`、`a/../../b.bin` 抛 `ValueError`；正常嵌套成员保持在 bundle 内 |

manifest 现状（来自脚本常量，未联网）：上游 commit `64d45b034f74b3f004f6419ca54057178a37a2f2`；bundle `amber.D` 5 文件、`copper.D` 6、`gold.D` 6、`orange.D` 38，合计 55 条钉死摘要。

### 4.4 已提交 fixture 与 real-fixtures workflow 扫描

| 测试 | 断言 |
| --- | --- |
| `test_real_fixture_workflow_carries_no_secrets` | `real-fixtures.yml` 不含 `secrets.`、`CORPUS_FIXTURE_URL`、`CORPUS_FIXTURE_SHA256` |
| `test_committed_fixtures_contain_no_hardcoded_secrets` | `tests/fixtures` 下文本侧车解码扫描，无凭证模式命中；并确认扫描到了非零文本文件 |
| `test_fixture_scanner_skips_measurement_binaries` | 厂商二进制后缀（`.bin`/`.ms`/`.ch`/`.msp`）被跳过；实测存在 `.bin` 9、`.ms` 3、`.ch` 1 |

扫描口径：56 个已提交文件中，13 个测量二进制按后缀跳过，43 个文本侧车（`.xml/.xsd/.reg/.mth/.ini/.txt/.log/.mac/.bak/.md`）解码后扫描；二进制不做文本解码，避免 raw 数据字节流产生误报。

## 5. 定向测试结果

```bash
# 本轮红队套件
python -m pytest tests/test_ci_security_redteam.py -q
# → 18 passed in 0.77s

# 与既有 CI 守卫套件并排回归（不改动其断言）
python -m pytest tests/test_ci_workflow.py \
                 tests/test_real_fixture_workflow.py \
                 tests/test_ci_security_redteam.py -q
# → 40 passed in 1.03s
```

- 本轮新增：**18 passed**，无 `xfail`、无 skip、无 warning 级跳过用例。
- 并排回归：**40 passed**（既有 CI / real-fixtures 守卫 22 + 红队 18）。

## 6. 归属、未覆盖与边界

- **未改动** owner 实现：`.github/workflows/ci.yml`、`tests/test_ci_workflow.py` 本轮零写入；未通过禁用 lzf、删真实断言或 `xfail` 让测试变绿。
- **未操作**：未 push remote、未创建 commit；未在仓库 Settings 核对 `environment: corpus` 的保护规则（必需评审人/等待计时器/受限 secret），该项只能在仓库网页侧确认。
- **未验证**：远端 Actions 上的真实运行记录；当前结论基于本地 `main` 副本的静态解析与本地模拟，不构成 hosted runner 或 macOS 执行证据。
- **残留观察（非阻断，不在本轮扩大范围）**：`curl -L` 跟随重定向且未限制响应体积；如未来接入不可信来源，可加 `--max-filesize`。上游 tarball 整体未哈希固定，但清单外成员不解包、清单内文件逐件校验，残余风险低。Action 主版本标签固定与依赖锁定属供应链加固项，由 SEC-04 / SEC-05 跟进，本报告不复述。
- 本报告只覆盖 CI 语料获取与凭证面；平台矩阵、用例回读、性能等由既有测试与验收文档负责。
