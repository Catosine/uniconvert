# macOS GitHub Actions 执行核验

> 结论先行：**未观察到任何公开可访问的 macOS GitHub Actions 运行记录。** 远程仓库 `https://github.com/Catosine/uniconvert` 在匿名公开访问下全部返回 404，Actions 列表、job、日志、commit SHA 均不可见；因此无法记录真实 macOS 环境的 Python 版本/架构、通过/失败测试数量或失败信息。`.github/workflows/ci.yml` 中声明的 `macos-latest` 矩阵仅是 YAML 声明，**不构成任何通过证据**。

核验时间：2026-12-17 18:23 (+08:00)；本地检出路径：`/home/user/Doubao/chats/38461044007572994/agilent-raw`。
结构化数据见 `artifacts/verification/macos_actions.json`。

## 1. 核验范围与方法

- 目标仓库：`https://github.com/Catosine/uniconvert`（本地 `origin` 指向 `https://github.com/Catosine/uniconvert.git`）。
- 凭证状态：匿名访问；环境中的 `GITHUB_TOKEN` 为空，无可用 GitHub 凭证。
- 使用渠道：GitHub 网页（仓库主页、Actions、workflow badge、分支目录、commit、atom feed）、`raw.githubusercontent.com`、REST API（元数据 + 仓库搜索）、`git ls-remote` 匿名协议。
- 未改动任何 workflow 文件、remote 配置或分支引用，未执行 push。

## 2. 远程可见性探测结果

| 探测目标 | 渠道 | 结果 | 说明 |
| --- | --- | --- | --- |
| `github.com/Catosine/uniconvert` | 网页 | 404 | 通用 Page not found，无 301/302 重定向 |
| `…/actions` | 网页 | 404 | Actions 运行列表不可达 |
| `…/actions/workflows/ci.yml/badge.svg` | 网页 | 404 | 无 workflow 状态 badge |
| `…/tree/{main,master,develop,dev}` | 网页 | 均 404 | 候选分支均不可见 |
| `…/tree/main/.github/workflows` | 网页 | 404 | workflow 目录不可见 |
| `raw.githubusercontent.com/…/main/.github/workflows/ci.yml` | raw | 404 | 远程 workflow 文件取不回，无法与本地副本比对 |
| `…/commit/767d4ae…`（本地 HEAD） | 网页 | 404 | 本地 HEAD SHA 在远程不可解析 |
| `…/commits/main.atom` | 网页 | 404 | commit feed 不可达 |
| `git ls-remote origin` | git/HTTPS | 触发用户名质询 | 公开仓库可匿名列出 refs；此处要求认证，未取到任何远程 ref |

补充检索（REST 搜索接口仍有额度）：

- `user:Catosine uniconvert`：`total_count = 0`。
- 全局 `uniconvert`：149 个结果，均为无关项目（uniconvertor、UniConverter-Project 等），无 `Catosine/uniconvert`。
- 全局 `agilent-raw`：17 个结果，无对应该项目的仓库。
- `Catosine` 账号主页 HTTP 200（账号存在），公开仓库列表共 3 页，其中不存在 `uniconvert`。

### 2.1 权限/状态歧义（必须如实说明）

GitHub 对**不存在的仓库、私有仓库、已删除/改名仓库**返回相同的 404 页面。仅凭匿名证据无法区分以下三种情况：

1. 仓库为私有，匿名访问被拒绝；
2. 仓库已删除或改名；
3. 代码从未推送到该 URL。

未见 301 重定向削弱了“推送后改名”的假设，但不能排除改名后再删除。REST 核心接口在出口 IP `45.78.224.221` 上已耗尽匿名额度（0/60，重置于 2026-12-17 19:06:58 +08:00），`/repos/Catosine/uniconvert` 返回 403 限流，未能读到仓库元数据来进一步判别。

## 3. macOS 运行证据

| 项目 | 结果 |
| --- | --- |
| 公开可见的 macOS workflow run | 无（`run_count = 0`） |
| runner 操作系统/架构 | 未观测到，记为 `null` |
| Python 版本与架构 | 未观测到，记为 `null` |
| 通过/失败/跳过测试数 | 未观测到，记为 `null` |
| 失败用例与日志 | 无日志可取，记为 `null` |
| 结论 | 没有任何已执行的 macOS runner 结果可供提取 |

## 4. YAML 声明（不是通过记录）

本地 `.github/workflows/ci.yml`（workflow 名称 `CI`）声明的静态配置：

- 触发事件：push 到 `main`、pull_request 到 `main`、`workflow_dispatch`。
- 矩阵 OS：`ubuntu-latest`、`macos-latest`。
- 矩阵 Python：`3.10`、`3.12`、`3.13`。
- 声明的 macOS 条目：`macos-latest / 3.10`、`macos-latest / 3.12`、`macos-latest / 3.13`。
- 例行测试命令：`python -m pytest tests/ -q -m "not external and not slow"`。

`tests/test_ci_workflow.py` 仅用 PyYAML 解析该文件，断言矩阵包含 `macos-latest` 且 Python 集合为 3.10/3.12/3.13——这是**静态 YAML 解析检查**，不是 macOS 上的实际执行。远程 workflow 文件本身取不回（raw 404），因此远程 YAML 是否与本地一致也无法核对。

> 纪律：上述矩阵条目只能记为“声明”，不得在任何报告中表述为“macOS CI 通过”。本地 Linux 环境的执行结果不属于本次 macOS Actions 核验范围，未计入本表。

## 5. 触发评估

- 是否尝试公开 API 触发：**否**。
- 匿名公开 API 能否触发：**不能**。`POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches` 需要带 `workflow` 作用域的已认证凭证和仓库写权限；当前无凭证，且仓库匿名不可达，匿名请求将被 401/403 拒绝。
- 另注：workflow 中的 `large-corpus` 手动任务仅跑 `ubuntu-latest` 且依赖 secrets，不覆盖 macOS。

### 需要主 Agent / 仓库所有者执行的事项

1. 将仓库设为公开，或提供具备 `workflow` 作用域的 scoped token；
2. 在 Actions 页面手动 **Run workflow**（`workflow_dispatch`），或向 `main` 推送提交 / 发起 PR 以触发例行矩阵；
3. 触发后重新运行本核验，采集真实 macOS job 的 run URL、commit SHA、Python 版本/架构、测试总数与失败明细，回填 `artifacts/verification/macos_actions.json`。

## 6. 边界

- 本文件只记录 Actions 上的真实 macOS 执行核验；本地 Linux 运行、benchmark、样本回读等证据不在此列。
- 未修改 workflow、remote、分支或引用；未 push。
- 若后续取得凭证，应优先核对 REST 元数据（可见性、默认分支、最近 commit SHA）与 Actions runs 列表，再下结论。
