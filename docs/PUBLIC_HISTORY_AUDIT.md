# Public 历史审计报告

- 审计日期：2026-12-17（Asia/Shanghai）
- 审计对象：公开候选仓库 `uniconvert-public` 全部可达历史；本地开发仓库 `agilent-raw` 仅作对照基线。
- 机器可读结果：`artifacts/verification/public_history_audit.json`

## 1. 范围与边界

本次审计回答一个问题：**公开候选仓库的全部历史中，是否仍残留未决的真实 fixture、派生信号产物或内嵌真实 PNG？**

执行边界（严格遵守）：

- 两个仓库均按**只读**处理：未 commit、未 rewrite history、未 rebase/filter-repo/BFG、未 force push、未执行任何 remote 写操作。
- 在公开仓库中唯一写入的文件是本报告与 `artifacts/verification/public_history_audit.json`。
- 未发起任何 GitHub 登录；`gh` 保持未认证。其他 agent 已有的工作区改动未触碰。

## 2. 双仓库基线

| 项目 | public（公开候选） | raw（本地开发，对照） |
|---|---|---|
| HEAD | `b4f7b385fd055dc50de2bd64d5e29211901da7ea` | `47c1f2e1dd45c9dfbfdf6464f00a423ff4ef6f5b` |
| HEAD 说明 | `docs(release): close public-history and clean-clone gate` | `test(release): retain Linux compatibility evidence in public archive` |
| 分支 | `main` | `main` |
| origin | `https://github.com/Catosine/uniconvert.git` | `https://github.com/Catosine/uniconvert.git` |
| 可达提交数 | 62 | 61 |
| 对象总数（commit/tree/blob） | 520（62 / 213 / 245） | 654（73 / 260 / 321） |
| 历史唯一路径数 | 156 | 230 |
| 扫描 blob 数 | 245 | 321 |
| 扫描字节数 | 4,095,709 | 37,014,216 |
| 文本 blob / 二进制 blob | 245 / **0** | 286 / **35** |

> raw 的 commit 对象数 73 多于可达提交数 61，差额为不可达/悬挂对象；不影响公开结论。

## 3. 扫描方法与命令

扫描覆盖历史中的**每一个可达 commit、tree 和 blob**，分路径名与 blob 内容两层：

```
git rev-list --all --count
git rev-list --all --objects
git cat-file --batch-all-objects --batch-check=%(objecttype) %(objectname)
git cat-file --batch
git for-each-ref refs/remotes refs/tags
git branch -vv
git config branch.<branch>.remote
git rev-parse --abbrev-ref @{upstream}
gh auth status
git ls-remote origin
```

禁用路径类别：

| 类别 | 匹配规则 |
|---|---|
| `fixture_bundle` | 路径含 `amber/copper/gold/orange/cyan/magenta/silver/yellow/green/bronze/brown/pink/red.D` bundle 目录 |
| `fixture_payload_suffix` | `tests/fixtures/` 下 `.bin` / `.MS` / `.CH` 载荷后缀 |
| `derived_signal_suffix` | `.mzML` / `.ms1` / `.ms2` / `.abf` 派生产物后缀 |
| `redteam_work` | `redteam_work/` 工作目录 |
| `partial_sidecar` | `.partial*` / `*.partial` 下载暂存侧车 |

内容标记：JSON 键 `image/png`、base64 PNG 头 `iVBORw0KG`、原始旁车字符串 `C:\Chem32` / `Sample Analyst` / `LCMS_2-30`、`<mzML` 标记。Notebook blob 额外逐修订解析 JSON，统计输出单元格中的 `image/png` 数据。

## 4. 扫描结果

| 指标 | public | raw（对照） |
|---|---:|---:|
| 禁用路径命中总数 | **0** | 99 |
| — fixture_bundle | 0 | 46 |
| — fixture_payload_suffix | 0 | 10 |
| — redteam_work | 0 | 25 |
| — derived_signal_suffix | 0 | 18 |
| 二进制 blob | **0** | 35 |
| base64 PNG 载荷 blob（`iVBORw0KG`） | **0** | 2 |
| Notebook 历史修订数 | 1 | 3 |
| 含内嵌 PNG 输出的 Notebook 修订 | **0** | 1（`ad1364e8`，4 张 PNG） |
| 含标记字符串的 blob（散文/代码引用，见 OBS-1） | 20 | 34 |

### public Notebook 核查

- 历史仅 1 个 Notebook 修订：`87df2b3ec398…`（提交 `ffad3458`，sanitized 可执行 quickstart）。
- 该修订 28 个单元格、34 个输出，输出 `data` 中**无任何 `image/png`**；全部输出数据键为空。
- 历史中不存在携带内嵌 PNG 的旧 Notebook 修订。

## 5. public 观察项（非阻断）

- **OBS-1（信息性）**：20 个 blob 含标记字符串，但均为散文、门禁测试源码或写出代码，不是载荷：`image/png` 字面量出现在权利审查文档、归档守卫测试与 Notebook 验收文档中；`<mzML` 仅出现在 mzML writer 源码；原始旁车字符串仅以引用形式出现在 `docs/FIXTURE_DATA_RIGHTS.md`，或以标量仪器元数据形式出现在证据 JSON 中。
- **OBS-2（信息性）**：证据 JSON 保留代表性标量 m/z/强度点与逐扫描峰计数；未发现任何 m/z/强度**数值数组**。符合既往策略：标量与哈希可跟踪，信号数组不可跟踪。
- **OBS-3（信息性）**：工作树中 `tests/fixtures/*.D` 为 gitignored 的 opt-in 本地副本，不出现在任何历史修订中。

## 6. 远端与认证状态

- public 分支 `main` **未配置上游跟踪**：`branch.main.remote` 为空，`@{upstream}` 解析失败；`refs/remotes/` 下 0 个远程引用，0 个标签；本地从未 fetch 过远端 ref。
- `gh` 已安装但**未登录**（`gh auth status` 退出码 1：`You are not logged into any GitHub hosts.`）；本次未登录、未配置凭据。
- `git ls-remote origin` 匿名访问被服务端要求用户名，未能列出任何远端 ref。远端实际推送状态在本地不可核实；详见 `artifacts/verification/github_remote_state.json`。本报告仅证明**本地公开克隆的历史**是干净的。

## 7. 对照结论：raw 开发仓库

`agilent-raw` 历史仍保留未决数据：99 条禁用路径命中（46 条 fixture bundle 路径、25 条 redteam_work、18 条派生信号后缀，bundle 与载荷后缀两类有重叠）、35 个二进制 blob、2 个 base64 PNG blob，以及旧 Notebook 修订 `ad1364e8` 的 4 张内嵌 PNG。该仓库不得原样发布；其历史清理属维护者 filter-repo 决策，不在本次只读审计范围内。

## 8. 结论

公开候选 HEAD `b4f7b385`：62 个可达提交、213 棵树、245 个 blob（4,095,709 字节，0 二进制）全部扫描通过。**fixture/派生信号路径命中 0，base64 PNG 载荷 0，内嵌 PNG 的 Notebook 修订 0。** 本地公开克隆历史未见未决数据残留。本次审计未执行任何历史改写、推送或登录操作。
