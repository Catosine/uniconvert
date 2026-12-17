# 发布声明独立审计（RELEASE CLAIMS AUDIT）

- 审计日期：2026-12-17（Asia/Shanghai）
- 审计性质：只读独立审计。未修改 `src/`、`tests/`（除本审计后续独立红队分区外）、`scripts/`、`.github/`、`benchmarks/` 或其他 worker 的文档；未触碰 remote、未 commit。
- 目标仓库：`<workspace-root>/uniconvert-public`；本地 HEAD `b4f7b385fd055dc50de2bd64d5e29211901da7ea`；origin `https://github.com/Catosine/uniconvert.git`，未推送。
- 环境：Linux x86_64（6.6.95.bck.4-rc5-amd64），Python 3.12.11，pytest 9.2.0。
- 机器可读证据：`artifacts/verification/release_claims_audit.json`。

## 0. 审计范围与排除

扫描：`README.md`、`CHANGELOG.md`、`docs/CEO_ACCEPTANCE.md`、`docs/BLOCKERS.md`、`.github/workflows/ci.yml`、`docs/CI.md`、`docs/OKR.md`、`docs/OKR_EVIDENCE.md`、`docs/RELEASE.md`、`docs/TROUBLESHOOTING.md`、`docs/FORMAT_SUPPORT.md`、`docs/FIXTURE_DATA_RIGHTS.md`、`docs/GITHUB_RELEASE_RUNBOOK.md`、`docs/PORTABILITY_AUDIT.md`、`docs/MACOS_EXECUTION.md`、`docs/LINUX.md`、`docs/DOCUMENTATION_AUDIT.md`、`docs/PERFORMANCE_AUDIT.md`、`docs/ALL_REAL_SAMPLES.md`、`docs/VARIANT_EVIDENCE.md`、`docs/NOTEBOOK_ACCEPTANCE.md`、`docs/CHEMSTATION_AUDIT.md`、`docs/CLI_TESTING.md`、`docs/GREEN_STREAMING_PERFORMANCE.md`、`pyproject.toml`、`INTERFACE_CONTRACT.md`、`artifacts/verification/*.json`、`logs/*.log`。

核查的声明类别：

1. macOS 未执行被写成通过；
2. B34 状态混淆；
3. 100× / 任意格式 / 稳定发布类夸大；
4. 942 / 928 / 93 计数适用上下文错误。

**排除**：不重复 `test_docs_license.py` 文档许可/打包清单的 33 项（B21–B27 范围）； those 归属文档许可 owner。

## 1. 结论摘要

| 类别 | 结论 |
| --- | --- |
| macOS 写成通过 | **未发现**发布性误写；所有 macOS 表述均带静态/CI 矩阵/未实跑限定（见 §5）。仅两处元数据/环境行缺限定（MAC-02，low）。 |
| 100× / 任意格式 / 稳定发布 | **未发现**承诺性夸大。100× 仅为 stretch 且未测量；格式为封闭清单；全仓库标 Alpha，无生产就绪/GA 表述（见 §6）。 |
| B34 状态 | **存在跨文档状态混淆（medium 为主）**：台账标 Closed，但历史改写已完成、数据授权未取得、远端未核对三件事被合并；另有多处文档仍按开放/待重写历史的旧口径表述（见 §3）。 |
| 计数上下文 | 942（开发检出）与 928（干净克隆）在 README/CHANGELOG 未区分；`93/93` 无日志/命令可复核；多处“未全绿/未通过项”与 942/0 failed 验收日志冲突（见 §4）。 |

证据基线（取自已登记日志/JSON，本次未重跑套件）：

- 开发检出默认全套：`logs/acceptance_full_suite_20261217.log`、`artifacts/verification/acceptance_wrapper.log` —— **942 passed / 0 failed / 5 skipped**；证据检查 19 passed。
- 干净公开克隆：`logs/public_clean_clone_suite.log`、`artifacts/verification/public_history_scan.json`（基点 `ffad3458`，449 个历史对象路径，0 禁入）—— **928 passed / 0 failed / 19 skipped**。
- 扩展真实样本：`artifacts/verification/real_samples_include_all.log`、`all_real_samples.json` —— **15 passed / 0 skipped**；干净克隆 writer 检查 `clean_clone_writer.json` —— **42/42**。
- 本地历史复核：62 个提交；全历史名清单中无 fixture `.D/` blob、无 `*.mzML/*.ms1/*.ms2/*.abf`、无 `redteam_work/`、`variant_mzml/`；HEAD notebook 内嵌 `image/png` 计数为 0。
- macOS：`macos_actions.json` run_count 0，远端 workflow raw 404，无 darwin 执行记录。
- 远端：`github_remote_state.json` 无 `refs/remotes/origin/*`、无 tag，工作树干净；匿名探针无法区分私有/不存在/已删/从未推送。

## 2. 计数核对（算术）

- 942 + 5 = 947 收集总数；928 + 19 = 947 收集总数。两套收集总数一致，差异来自可选扩展/性能 skip。
- 扩展套件登记口径：15 passed（real-sample include-all）；42/42（clean-clone writer）。**93/93 未在任何日志或 JSON 中找到对应命令或计数明细**（见 CNT-01 / B34-09）。

## 3. B34 状态混淆（findings B34-01 … B34-08）

### B34-01（medium）台账把两类门禁合并标为 Closed

- 文件：`docs/BLOCKERS.md:40`
- 现状：行标题是“测量数据再分发权利未单独留档”，但关闭证据列的是历史对象扫描 + 干净克隆测试（归档卫生），没有任何再分发授权或许权替代样本的记录。`docs/FIXTURE_DATA_RIGHTS.md` §9 与 `NOTICE.md:21-29` 仍记载数据授权未决。
- 问题：“数据已移出公开树/历史”与“再分发权利已厘清”被混成一行 Closed。
- 建议：拆成两行——(a) 归档/历史卫生：凭 `ffad3458` 扫描 + 928 干净克隆证据关闭；(b) fixture 数据再分发授权：在取得书面授权或替换为权属清晰/自生成样本前保持 Open，并继续作为公开再分发门禁。

### B34-02（medium）CEO 称 B34 已关闭，同段承认 origin 未推送

- 文件：`docs/CEO_ACCEPTANCE.md:3,85,89`
- 现状：line 3「B34 的公开历史清理与 clean-clone 复验已关闭」；line 85「B34 已关闭……全套件 928 passed / 0 failed。……origin 尚未成功推送」。
- 问题：`FIXTURE_DATA_RIGHTS.md` §11.4 关闭条件 3 要求远端、fork、镜像、本地缓存副本核对；仓库从未推送（`remote_tracking_refs 0`，远端 404/403），该条件无法核实。Closed 表述未区分本地历史门禁与远端发布门禁。
- 建议：改为「本地历史清理与 clean-clone 复验已完成；远端/fork/镜像核对与数据授权仍未解除，origin 尚未推送」。不要把 B34 表述为公开发布意义上的完全关闭。

### B34-03（medium）README 仍用未来条件句描述 B34

- 文件：`README.md:138`
- 现状：「B34 只有在公开分支及全部历史完成清理、且干净克隆按文档下载并复验后才能关闭。」
- 问题：读起来是未满足的未来门禁，与 `BLOCKERS.md:40` 的 Closed、`CEO_ACCEPTANCE.md:85` 的历史扫描 0 禁入 + 928 通过口径相反。
- 建议：按拆分后的实际状态改写；若台账保持 Closed，删除“才能关闭”的待办条件；若保留 Open/Closed 定义，需在 README、CHANGELOG、BLOCKERS、CEO、FIXTURE_DATA_RIGHTS 五处统一。

### B34-04（medium）CHANGELOG 仍把 B34 写成待执行的历史重建

- 文件：`CHANGELOG.md:69-73`
- 现状：「branch-tip cleanup is prepared, but the public branch and all history must be purged … The maintainer will rebuild history; wheel/sdist exclusion alone is not closure.」
- 问题：按 `public_history_scan.json` 与本地 git 历史复核，本地历史已在 `ffad3458` 改写完成：449 路径 0 禁入，Notebook 已恢复无真实 PNG 版本。“will rebuild history”为过期将来时。真正未决的是权利授权与远端/副本核对，不是本地重写。
- 建议：改写为：本地历史已改写并经干净克隆复测（附证据指针）；再分发授权与远端副本核对仍未完成；保留“仅排除 wheel/sdist 不构成关闭”的提醒。

### B34-05（medium）RELEASE.md 保留两套未决口径，未与 Closed 台账对齐

- 文件：`docs/RELEASE.md:100-109, 192-193`
- 现状：100-109「History handoff (not actioned by the packaging worker): The fixture binaries are already tracked in the git history from the baseline corpus commit.」；192-193「The unresolved fixture-data authorization (B34) independently blocks any claim of a redistributable stable release.」
- 问题：100-109 的历史交接“未执行”表述相对 `ffad3458` 改写已过期；192-193 的权利阻断仍然成立。文档未说明 B34 哪一半关闭、哪一半仍开放。
- 建议：§4.1 历史交接段落更新为已改写的本地历史状态（或标注被 `public_history_scan.json` 取代）；§8 权利阻断保留；引用 B34-01 的拆分定义。

### B34-06（medium）FIXTURE_DATA_RIGHTS 审查记录“历史未改写、B34 开放”，与已核实干净历史冲突

- 文件：`docs/FIXTURE_DATA_RIGHTS.md:15,126,193,219,231`
- 现状：15「本审查未发现可关闭该阻断项的新证据」；193「B21 已关闭；B34 开放」；219「Git 历史未改写：现有提交历史仍保留 fixture blob、派生转换输出与 Notebook 内嵌 PNG」；231「仅完成分支侧准备；历史清理待主维护者 filter-repo，B34 仍保持开放」。
- 问题：复核当前 62 提交历史，无 fixture `.D` blob、无派生 mzML/ms1/ms2/abf、无 `redteam_work/`/`variant_mzml/`，HEAD notebook 无内嵌 PNG。219/231 的“历史未改写”已过期；15/126/193 的“权利未决”仍然成立。两类信息混在一起，使阻断状态看起来建立在已被取代的证据上。
- 建议：补一段日期附录：历史已改写、干净克隆已复测（`ffad3458`）；§11.3/§11.4 删除“历史改写待办”；权利授权缺口与远端/fork/镜像核对保留为 B34 剩余开放部分。不做法律定性。

### B34-07（low）TROUBLESHOOTING 仍称 B34 需清理历史并完成 clean-clone 复验

- 文件：`docs/TROUBLESHOOTING.md:80`
- 现状：「B34 仍需清理公开历史并完成 clean-clone 下载复验」。
- 问题：两项待办均已有本地证据：历史扫描 0 禁入（`public_history_scan.json`），干净克隆 928/0/19（`public_clean_clone_suite.log`）。剩余的是授权与远端核对。
- 建议：替换为拆分后的 B34 状态，附两个证据产物与剩余开放门禁。

### B34-08（medium）发布运行手册 §2.2 断言历史仍残留 fixture/派生信号

- 文件：`docs/GITHUB_RELEASE_RUNBOOK.md` §2 第 2 条
- 现状：「git 历史仍残留 fixture 二进制与派生产物……历史中仍有 fixture 二进制、派生 mzML/ms1/abf 与 notebook 内嵌谱图图片。」
- 问题：所引用的 `public_history_scan.json` 实际记录 449 历史对象路径中 0 禁入、0 内嵌真实 PNG；git 历史复核一致。残留历史的句子过期。§2 第 1 条（数据权利未决）仍然成立。
- 建议：§2 第 2 条改为：本地历史与 head 树按扫描结果干净；推送前在待推送 HEAD 上重跑归档扫描并核对远端/fork/镜像副本；第 1 条权利门禁保留。

### B34-09（medium）关闭证据 `93/93 extended real-corpus checks` 无可复核产物

- 文件：`docs/BLOCKERS.md:40`；`artifacts/verification/public_history_scan.json:27`
- 现状：「93/93 extended real-corpus checks separately passed」/「passed 93/93 with zero skips」。
- 问题：没有日志、命令或 JSON 产物支撑 93 这一计数。已登记的扩展运行只有 real-sample include-all **15 passed**（`real_samples_include_all.log`）与 clean-clone writer **42/42**（`clean_clone_writer.json`）。93 与两者都对不上；不能用不可复现的计数锚定一个 Closed 阻断项。
- 建议：补出 93 项检查的命令、日志路径与逐项明细；否则把 93/93 替换为已登记的 15/15 与 42/42，并核对该计数是否与 real-sample 套件、writer 回读、辅助/红队 fixture 用例混记。

## 4. 942 / 928 / 93 计数上下文（CNT-01 … CNT-04）

### CNT-01（medium）942 被写成通用 Linux 默认全套，未区分开发检出与干净公开克隆

- 文件：`README.md:115`；`CHANGELOG.md:7,54`
- 现状：README「Linux 默认全套：942 passed / 0 failed / 5 skipped」；CHANGELOG「Default suite: 942 passed / 0 failed / 5 skipped」。
- 问题：`CEO_ACCEPTANCE.md:11-12` 明确两个上下文：**942/0/5 是带本地夹具的开发检出**；**928/0/19 是清理历史后的干净公开克隆**。README/CHANGELOG 未带“开发检出”标注，也未引用 928，发布读者可能误以为公开树跑的是 942、仅 5 skip。收集总数相同（均 947），但两套环境不等价。
- 建议：把 942 标注为开发检出计数，补上干净克隆 928/0/19 及其日志；按 CEO §1 写明每个套件计数所属环境。

### CNT-02（medium）多处“未全绿/存在未通过项”与 942/0 failed 验收日志冲突

- 文件：`docs/RELEASE.md:183-186,194`；`docs/TROUBLESHOOTING.md:44`；`docs/FORMAT_SUPPORT.md:14,20,21,35`
- 现状：RELEASE「not all green in this parallel-development snapshot」「routine test run is not all green」；TROUBLESHOOTING「套件完整复跑存在未通过项」；FORMAT_SUPPORT「仍有未通过项」「部分 centroid/profile 样本的参考值比对当前未通过」「当前套件有 1 项时间戳格式用例未通过」。
- 问题：稳定验收日志记录 942 passed / 0 failed / 5 skipped。未全绿/未通过项句子是并行开发快照措辞，留在发布面向文档中；FORMAT_SUPPORT 20/21/35 点名的未决比对与那个失败时间戳用例，最终证据不再支持。
- 建议：逐条对照 942/0 日志：把“not all green”替换为已登记的 Linux 开发检出结果与 928 干净克隆结果，或明确标注为带日期的历史快照；除非仍可复现，删除点名失败的时间戳用例。

### CNT-03（low）多个 HEAD/基点 SHA 分散，未注明各计数归属提交

- 文件：`README.md:115`；`docs/CEO_ACCEPTANCE.md:8`；`artifacts/verification/github_remote_state.json` `local_head`
- 现状：README 引产品 HEAD `5e3dff3` + 验收日志提交 `737e0d`；CEO 引清理历史基点 `ffad3458`；remote state 记本地 HEAD `b4f7b38`。
- 问题：四个 SHA 未映射到各自证据；紧邻计数出现的提交应可在该提交上复现。
- 建议：在 CEO/README 为每个证据产物标明归属提交：942 套件对应测试代码 HEAD，928 干净克隆对应 `ffad3458`，当前 HEAD `b4f7b38`；若 README SHA 早于当前 HEAD，刷新引用。

### CNT-04（low）OKR 台账保留 17:53 快照的 296p/13f/5s 与 🔴 KR 状态，易与最终 942/0 混用

- 文件：`docs/OKR_EVIDENCE.md:32,114-159,176-183`；`docs/OKR.md:38,53,81,89,111,119,127,138,199,220,236,244`
- 现状：台账自标识为 2026-12-17 17:53 快照，含 F-1…F-13 失败清单与多个 🔴/🟡 KR 状态；§8 有复核刷新规则。
- 问题：这些状态早于最终 942/0 failed 证据；OKR 循环外的发布读者可能把快照状态当作当前状态。
- 建议：追加一段带日期的最终证据节， supersede 快照计数与 KR 状态；或把旧行明确标注「17:53 快照，被 CEO_ACCEPTANCE §1 取代」。保留快照历史，不要删除。

## 5. macOS 核查（MAC-01 干净；MAC-02 low）

### MAC-01（note）未发现把 macOS 未执行写成通过

- 覆盖行：`README:6,126`；`CEO:84,90`；`BLOCKERS:42`；`CHANGELOG:74`；`CI:64-77`；`MACOS_EXECUTION:3,46-69`；`PORTABILITY_AUDIT:10-18,152-166`；`OKR:161-167`；`OKR_EVIDENCE:140,165`。
- 结论：所有 macOS 表述均限定为契约定义/CI 矩阵静态检查/未实跑；`macos_actions.json` run_count 0、远端 workflow 404。已有守卫测试 `test_report_states_macos_not_executed`、`test_macos_claims_are_qualified_as_ci_or_static_not_local_run`。
- 处置：无需改动；后续发布说明保留 B36 Open 与无 macOS 证据的备注。

### MAC-02（low）打包元数据 macOS 分类与 RELEASE §1 环境行缺限定

- 文件：`pyproject.toml:30`；`docs/RELEASE.md:18`
- 现状：分类器 `Operating System :: MacOS`；RELEASE「Linux and macOS only; no Windows-only stdlib module is imported.」
- 问题：分类器与环境行把 macOS 列为支持平台，未在邻近位置附“仅静态/契约、无 darwin 执行”的限定。分类器是元数据而非测试结论，但可读成平台支持。
- 建议：要么在 README/RELEASE 明确 macOS 仅契约/静态核对、未实跑，要么在真实 runner 通过前移除 MacOS 分类器；RELEASE.md:18 行补上静态限定。

## 6. 100× / 任意格式 / 稳定发布核查（均干净，PERF-01 / FMT-01 / REL-01）

### PERF-01（note）未发现 100× 倍率或普遍性能承诺

- 覆盖行：`OKR:23,177,182`；`PERFORMANCE_AUDIT:11,67-73,136-139`；`CHANGELOG:77`；`CEO:83,90`；`TROUBLESHOOTING:93`；`README:126`；`GREEN_STREAMING_PERFORMANCE:13`；`benchmarks/README:128-129`。
- 结论：100× 仅作远期 stretch，明确未测量、无基线；orange 2.7× 单 fixture、warm cache、跨轮波动、峰口径不可比，已披露；未发布写吞吐，写出基准在回读闭环前挂起。
- 处置：无需改动；外部引用 2.7× 时必须附带 `PERFORMANCE_AUDIT §3` 的 warm/单 fixture/跨口径限定。

### FMT-01（note）未发现任意格式/全厂商格式互转宣称

- 覆盖行：`README:7`；`FORMAT_SUPPORT:3,62-65`；`CHANGELOG:78`。
- 结论：格式为封闭清单；明示“不提供任意格式互转”“未在上表出现的厂商格式”；未发现任何非 Agilent 厂商容器/格式的支持宣称。无需改动。

### REL-01（note）未发现稳定版/生产就绪宣称，Alpha 口径一致

- 覆盖行：`README:5`；`CHANGELOG:5`；`CEO:3,89,90`；`RELEASE:190-193`；`pyproject:28`。
- 结论：0.1.0、Development Status :: 3 - Alpha、“not a stable or published release”、无 tag/PyPI 上传；B36 与 B34 门禁已列出；未发现 production-ready/GA 措辞。无需改动。

## 7. 未决与证据边界

- 93/93 对应的测试子集待补充日志或删除（B34-09）。
- fixture 数据再分发授权：无书面授权或许权替代样本记录；这是独立于归档卫生的公开发布门禁。
- 远端/fork/镜像副本核对：仓库未推送；匿名探针无法区分私有/不存在/已删/从未推送。
- macOS 执行：无 darwin job 日志或产物，B36 Open。
- 本次审计未重跑 pytest 套件；所引计数均来自 §1 已登记日志/JSON。

## 8. 附：核查通过的算术与产物

| 项 | 登记值 | 核对 |
| --- | --- | --- |
| 开发检出套件 | 942 passed / 5 skipped / 0 failed | 942+5=947，与验收日志、wrapper 一致 |
| 干净克隆套件 | 928 passed / 19 skipped / 0 failed | 928+19=947，与克隆日志、扫描 JSON 一致 |
| real-sample include-all | 15 passed / 0 skipped | 日志与 JSON 一致 |
| clean-clone writer 检查 | 42/42 | `clean_clone_writer.json` 一致 |
| Linux 排练套件 | 58 passed / 4 skipped | `logs/real_fixture_ci_rehearsal.log`，正确限定为本地 Linux，非托管 CI |
| Linux 兼容组件 | 18 项收集 | `linux_compat_20261217_174510.log` 一致 |

## 9. 守卫定向复测记录（2026-12-17）

- `test_docs_do_not_claim_other_vendor_formats`（docs_license 厂商格式守卫）：初次扫描命中本报告 MD 内一段非 Agilent 厂商枚举字样。处置：MD 改为中性表述（“未发现任何非 Agilent 厂商容器/格式的支持宣称”），厂商名不进入文档；规则编号与判断摘录只保留在 `artifacts/verification/release_claims_audit.json`。**未放宽、未删除该测试**。
- 复测结果：定向用例 1 passed；`tests/test_docs_license.py` 全量 **33 passed**（2026-12-17，Linux，Python 3.12.11）。
- 同类扫描复核：文档内无自宣倍率匹配 `\d+[×x](faster|times faster|倍速|提速)` 模式。

## 10. 修复回写记录（2026-12-17，发布文档 owner）

本轮仅修改四份发布面向文档：`README.md`、`CHANGELOG.md`、`docs/RELEASE.md`、`docs/TROUBLESHOOTING.md`。未改 Main workflow（`.github/workflows/ci.yml`）、`docs/OKR.md`、`docs/OKR_EVIDENCE.md`、`docs/FIXTURE_DATA_RIGHTS.md`、`docs/GITHUB_RELEASE_RUNBOOK.md`；未改动任何历史日志；未 commit、未触碰 remote。

### 10.1 口径修复对照

| 审计编号 | 处置 | 落点 |
| --- | --- | --- |
| B34-03（README 未来条件句） | 已修复 | `README.md` 许可段拆为“本地历史卫生已完成 / 授权与远端核对未解除”两层，不再使用“才能关闭”条件句 |
| B34-04（CHANGELOG 待重写历史） | 已修复 | `CHANGELOG.md` Open boundaries B34 改为拆分状态：历史卫生完成（928/0/19），授权与远端核对仍开放；删除 “will rebuild history” 旧口径 |
| B34-05（RELEASE 历史交接未执行） | 已修复 | `docs/RELEASE.md` §4.1 改为“本地历史卫生已完成 / 授权未决”两段；§8 保留权利阻断但注明仅为 B34 未闭合的一半 |
| B34-07（TROUBLESHOOTING 待清理历史） | 已修复 | `docs/TROUBLESHOOTING.md` 平台表与边界段改为拆分状态，引用 928/0/19 证据 |
| CNT-01（942/928 环境未分） | 已修复 | 四份文档均区分“开发检出 942/0/5”与“干净公开克隆 928/0/19”，各自附日志；942 不再作为通用默认全套表述 |
| CNT-02（旧“未全绿/未通过项”） | 已修复 | `docs/RELEASE.md` §7/§8 与 `docs/TROUBLESHOOTING.md` Linux 行：未全绿表述移除或标注为历史并行快照；当前计数以两套登记日志为准 |
| MAC-02（RELEASE 环境行缺限定） | 部分修复 | `docs/RELEASE.md` §1 已补“契约/静态核对范围、macOS 无本地 runner 证据”；`pyproject.toml` 的 MacOS 分类器不在本轮四份文件范围内，仍待 owner 处理 |

### 10.2 未在本轮范围、仍待对应 owner

| 审计编号 | 状态 | 归属 |
| --- | --- | --- |
| B34-01（台账行拆分两类门禁） | 未改 | `docs/BLOCKERS.md`（台账 owner） |
| B34-02（CEO Closed 表述与 origin 未推送并存） | 未改 | `docs/CEO_ACCEPTANCE.md`（验收 owner） |
| B34-06（FIXTURE_DATA_RIGHTS 历史未改写/B34 开放旧口径） | 未改 | `docs/FIXTURE_DATA_RIGHTS.md`（权利审查 owner，本轮明示禁改） |
| B34-08（RUNBOOK 历史残留断言） | 未改 | `docs/GITHUB_RELEASE_RUNBOOK.md`（发布手册 owner，本轮明示禁改） |
| B34-09 / CNT 侧 `93/93` 无独立日志 | 四份文档已不再引用 93/93；`docs/BLOCKERS.md` 与 `artifacts/verification/public_history_scan.json` 中的 93/93 仍待补日志或撤下 | 台账 / 证据产物 owner |
| CNT-03（HEAD/基点 SHA 映射） | 未改 | `README.md` 保留原 SHA 引用；提交归属映射待验收 owner 补充 |
| CNT-04（OKR 台账 17:53 快照状态） | 未改 | `docs/OKR_EVIDENCE.md`（OKR owner，本轮明示禁改） |

### 10.3 定向测试复测（2026-12-17，Linux，Python 3.12.11）

- `tests/test_docs_license.py` + `test_public_archive.py` + `test_ci_workflow.py` + `test_packaging.py` + `test_acceptance_evidence.py`：**93 passed**。
- `tests/test_notebook.py` + `test_notebook_acceptance.py` + `test_ci_security_redteam.py`：**32 passed**。
- 四份修改文档复核：无外部厂商格式字样命中；无自宣倍率匹配；macOS 表述保持未实跑限定。
