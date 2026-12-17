# CI 发布安全审计（CI Security Audit）

- 审计时间：2026-12-17 20:40 (+08:00)；SEC-06 修复复核：2026-12-17 20:55 (+08:00)
- 审计性质：初版为只读静态审查；复核轮仅修改归属范围内的 `.github/workflows/ci.yml` 与 `tests/test_ci_workflow.py`，并同步 `docs/CI.md` 中同一句描述。未改 `real-fixtures.yml`，未操作 remote，未创建提交。
- 审计对象（本地 `main` 检出，HEAD `9a14151e2257`）：
  - [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)
  - [`.github/workflows/real-fixtures.yml`](../.github/workflows/real-fixtures.yml)
  - 关联下载器 [`scripts/fetch_rainbow_fixtures.py`](../scripts/fetch_rainbow_fixtures.py)
- 基线边界：远程仓库匿名不可达（见 [`../artifacts/verification/github_remote_state.json`](../artifacts/verification/github_remote_state.json) 的 `remote_classification`），本次只能核对本地 `main` 副本；远端 YAML 是否与本地一致无法验证。
- 本审计只看发布安全面：权限范围、目标触发事件与脚本注入、Action 版本固定、下载内容校验、产物夹带。不复述 workflow 功能测试覆盖；既有静态守卫测试（`tests/test_ci_workflow.py`、`tests/test_real_fixture_workflow.py`）已锁定的结构项不再重复断言。

## 1. 结论先行

| 级别 | 数量 | 编号 |
| --- | --- | --- |
| 开放阻断 | 0 | — |
| 已修复（本地静态实测） | 1 | SEC-06 |
| 非阻断加固项 | 3 | SEC-04、SEC-05、SEC-08（附注） |
| 通过 / 已合规 | 6 | SEC-01、SEC-02、SEC-03、SEC-06b、SEC-07、SEC-09 |

- **SEC-06 已修复**：`ci.yml` 手动大样本 job 现在对 URL 与 SHA-256 都做非空硬失败，bundle 下载后无条件 `sha256sum -c` 校验，校验通过前不进入 pytest；守卫由 `tests/test_ci_workflow.py::test_corpus_job_requires_url_and_sha256_before_pytest` 锁定，本地静态套件 22 passed。
- 未发现 `pull_request_target`、`workflow_run`、`repository_dispatch` 等高风险触发事件；未发现硬编码凭证；产物上传范围限定为日志 glob。
- 平台边界不变：macOS runner 真实执行仍无记录（B36 开放），本次修复与复测均为 Linux 本地静态检查，不构成 macOS 执行证据。

## 2. 逐项发现

### SEC-01 触发事件类型 — 通过

- 位置：`ci.yml:14-19`；`real-fixtures.yml:7-12`。
- 现状：两个 workflow 均为 `push`（main）、`pull_request`（main）、`workflow_dispatch`；全目录扫描无 `pull_request_target`、`workflow_run`、`repository_dispatch`、`schedule`。
- 评估：`pull_request` 事件检出的是 PR 合并提交，fork PR 的 `GITHUB_TOKEN` 为只读且不注入仓库 secret；不存在目标事件把可信上下文借给不可信 PR 的通道。
- 阻断：否。

### SEC-02 权限范围 — 通过

- 位置：`ci.yml:25-26`；`real-fixtures.yml:18-19`。
- 现状：顶层声明 `permissions: contents: read`；job 级无权限覆盖；未声明 `actions: write`、`packages: write`、`id-token: write`、`contents: write`。
- 评估：最小权限声明在位。附注：`real-fixtures.yml:68` 的 `upload-artifact` 依赖 `actions` 范围的默认写权限；顶层只收窄了 `contents`，未显式锁定其余 scope，建议在权限模型明确后补声明。
- 阻断：否。

### SEC-03 脚本注入面 — 通过

- 位置：两个 workflow 全部 `run:` / `name:` / `env:` / `with:` 段。
- 现状：进入 shell 的上下文表达式只有 `matrix.os`、`matrix.python-version`（YAML 内硬编码矩阵值）、`runner.os`（runner 提供）、`secrets.*` / `vars.*`（仅手动 job，管理员配置）。未发现 `github.event.pull_request.title/body`、`github.head_ref`、`github.event.issue.*` 等 PR 可控字符串被拼进 `run:` 脚本或产物名。
- 残留说明：`pull_request` 运行会执行 PR 分支上的 `pyproject.toml`、`scripts/` 与测试代码，这是 PR CI 的标准面；该 job 不接收 secret，风险限于 PR 自身环境。
- 阻断：否。

### SEC-04 Action 版本固定 — 非阻断加固项

- 位置：`ci.yml:44,47,109,112`；`real-fixtures.yml:36,39,68`。
- 现状：`actions/checkout@v4`、`actions/setup-python@v5`、`actions/upload-artifact@v4` 均按主版本标签引用，未固定到不可变 commit SHA；未使用任何第三方 marketplace action。
- 风险：主版本标签可被维护者移动；对第一方 `actions/*` 风险较低，但发布加固通常要求钉全量 SHA。
- 建议：发布前将六个 action 引用改为 commit SHA（保留版本注释）。
- 阻断：否。

### SEC-05 依赖锁定 — 非阻断加固项

- 位置：`ci.yml:59,62`；`real-fixtures.yml:47-48`；`pyproject.toml:43-93`。
- 现状：`pip install pytest pyyaml psutil build` 与 `pip install -e .[extras]` 在运行时解析最新兼容版本；依赖声明为 `>=` 范围（仅 numpy 带上限 `<3`）；仓库内无 lockfile（无 `requirements*.txt`、`uv.lock`、`poetry.lock`）。
- 风险：PR CI 按分支上的 manifest 解析未锁定的传递依赖，供应链可复现性弱；不同轮次安装的 wheel 版本可能不同。
- 建议：发布路径补依赖锁定文件或 hashed wheel 约束；至少固定 CI 工具链（pytest/build/psutil/pyyaml）版本。
- 阻断：否。

### SEC-06 下载内容完整性（手动大样本 job） — 已修复（本地静态实测）

- 位置：`ci.yml:125-148,150-154`。
- 修复前问题：`CORPUS_FIXTURE_URL` 为空硬失败，但 `CORPUS_FIXTURE_SHA256` 校验被 `if [ -n ... ]` 包裹；secret 未配置时跳过完整性校验，bundle 直接进入全量 pytest。
- 修复后现状：
  - `ci.yml:138-140`：URL 为空硬失败退出；
  - `ci.yml:142-144`：`CORPUS_FIXTURE_SHA256` 为空同样硬失败退出；
  - `ci.yml:147`：`curl -fL --retry 3 -o tests/data/corpus.bundle "${CORPUS_FIXTURE_URL}"`；
  - `ci.yml:148`：下载后无条件执行 `echo "${CORPUS_FIXTURE_SHA256}  tests/data/corpus.bundle" | sha256sum -c -`；
  - 校验步骤位于 pytest 步骤（`ci.yml:150-154`）之前，任一缺失或不匹配都不会进入测试。
- 守卫测试：`tests/test_ci_workflow.py::test_corpus_job_requires_url_and_sha256_before_pytest` 断言两个非空守卫、`exit 1` 计数、校验无 `if [ -n ... ]` 包裹、`sha256sum -c -` 在位且校验步骤先于 pytest。
- 实测证据：`PYTHONPATH=src python3 -m pytest tests/test_ci_workflow.py tests/test_real_fixture_workflow.py -q` → **22 passed**（Python 3.12.11，Linux 本地；静态解析，未启动 Actions runner）。
- 残留（非阻断，不在本轮扩大范围）：`curl -L` 跟随重定向、未限制响应体积；如后续接入不可信来源可再加 `--max-filesize`。本轮未做 action SHA 固定与依赖锁定（见 SEC-04、SEC-05）。
- 阻断：否（开放阻断已关闭；远端 job 是否按此配置运行仍属未验证，见 §4）。

### SEC-06b 公开 fixture 下载器 — 通过

- 位置：`real-fixtures.yml:50-52`；`scripts/fetch_rainbow_fixtures.py:33-36,45-121,157-162,169-188,191-196,251-255`。
- 现状：下载目标为固定 commit 的 codeload URL；仅提取允许清单内的 bundle 文件；逐文件对照内嵌 SHA-256 清单，不符即拒绝；tar 成员路径拒绝绝对路径与 `..` 穿越；暂存目录下载、校验后原子落盘，失败不留 partial 目标。
- 残留：上游 tarball 本身未整体哈希固定，但清单外成员不解包、清单内文件逐件校验，残余风险低。
- 阻断：否。

### SEC-07 产物夹带（raw fixture / 派生信号 / secret） — 通过

- 位置：`real-fixtures.yml:66-72`；`.gitignore:16,23,26-29`；测试输出路径。
- 核查：
  - 上传 glob 仅 `artifacts/ci/*.log`（`real-fixtures.yml:71`），`if-no-files-found: error`；未上传 `tests/fixtures/`、`tests/data/` 或 bundle 目录。
  - fixture bundle 位于 gitignored 的 `tests/fixtures/*.D/`；派生信号文件（`*.mzML/*.ms1/*.ms2/*.abf`）按 `.gitignore` 排除；测试回读写入 pytest 临时目录（`tmp_path_factory` / `tmp_path`），不进入上传路径。
  - `real-fixtures` job 不声明任何 secret（既有守卫 `tests/test_real_fixture_workflow.py` 断言 `secrets.` 不出现），日志不存在 secret 环境注入来源。
  - `ci.yml` 没有任何 artifact 上传步骤；`dist/` 构建产物与 `tests/data/` 均不归档。
- 残留：日志仍可能在回溯中打印文件路径或环境片段；保持上传 glob 收窄，后续若在 job 中传入 secret，应加 masking。
- 阻断：否。

### SEC-08 Secret 与环境配置 — 通过（附注）

- 位置：`ci.yml:106,130-133,148`。
- 现状：secret / var 仅出现在手动 `large-corpus` job；routine `test` job 不引用 secret；workflow 文件内无硬编码 token / 私钥（既有正则守卫 `tests/test_ci_workflow.py:142-152`）。
- 附注：`environment: corpus` 的保护规则（必需评审人、等待计时器、受限 secret）无法从 YAML 核对，需在仓库 Settings → Environments 中确认。
- 阻断：否。

### SEC-09 缓存 — 通过

- 位置：`ci.yml:50,115`；`real-fixtures.yml:42`（`cache: pip`）。
- 现状：使用 pip 缓存；无 lockfile 时缓存键粒度有限（见 SEC-05），未发现缓存投毒配置面。
- 阻断：否。

## 3. 复核方式（只读）

```bash
# 静态核对本审计引用的行号与表达式
python -m pytest tests/test_ci_workflow.py tests/test_real_fixture_workflow.py -q
# 人工扫描目标事件与 secret 引用
grep -nE "pull_request_target|workflow_run|repository_dispatch|secrets\.|permissions:" .github/workflows/*.yml
```

## 4. 未覆盖与边界

- **B36 未执行边界保持不变**：macOS runner 真实运行仍无记录；本轮修复与复测均为 Linux 本地静态检查，不构成 macOS 或远端 Actions 执行证据。
- 未验证远端 Actions 上的实际运行记录；远程匿名不可达，本地副本不能代表远端 YAML 状态。修复后的 workflow 尚未在 hosted runner 上跑过。
- 未审查第三方 wheel 的供应链历史（见 SEC-05）；未做 secret 扫描之外的密钥泄露检索。
- 本审计不重复功能测试结论：平台矩阵、用例清单、回读覆盖等由既有测试与验收文档负责。
- 复核轮改动仅限 `ci.yml`、`test_ci_workflow.py` 与同步描述的 `docs/CI.md`；`real-fixtures.yml` 未改；未推送 remote，未创建提交。
