# 分发产物（sdist / wheel）内容、元数据与安装审计

- 生成时间：2026-12-17（UTC+8）
- 检出路径：`<workspace-root>/uniconvert-public`
- 审计 HEAD：`79f5529c27ba6e5e53bb8403fc0ab5b9a2a9a039`（`test(release): verify committed worktree completeness`，分支 `main`；构建基于工作树副本，HEAD 在审计期间可能继续前进）
- 结构化原始记录：`artifacts/verification/distribution_artifact_audit.json`
- 构建物目录：`artifacts/dist/`（sdist 与 wheel，未 commit、未 push）

> 本审计只负责**分发产物内容、元数据与安装**：隔离环境构建、归档清单、许可/NOTICE 来源、pyproject 与 wheel 元数据/extras 一致性、本机路径与真实样本/派生物泄漏扫描、wheel 干净环境安装后的最小 CLI 与合成 writer smoke。
>
> **范围边界**：本审计不运行 psims / pyteomics / pyabf 等校验参考解析器回读，也不打开任何真实 amber / orange / copper / gold 采集样本；针对真实样本的科学保真度验证由独立任务负责。smoke 全部使用内存合成的 `Spectrum` / `Chromatogram`。

## 1. 结论（先读）

- 共 **46** 项检查（静态归档 28 + 安装 smoke 18）：**全部通过，0 未通过**。
- 上一轮唯一未通过项 **D1（sdist 随附文档/notebook 残留具体检出根绝对路径与会话标识）已闭合**：文档路径已替换为确定性占位符，新增 docs/notebook 路径卫生守卫，从工作树干净副本重建后对全部 69 个 `.md` 与 1 个 `.ipynb` 成员复扫，本机 home / 会话 id / 工作区 / sandbox 主机 / `/tmp` 临时目录 / `.sessions/<id>` 命中为零。
- 隔离构建成功：wheel 为纯 Python（`Root-Is-Purelib: true`，`py3-none-any`）；sdist 162 个成员、wheel 24 个成员。
- 干净 venv 安装 wheel 后，控制台脚本 `agilent-raw` 与 `python -m agilent_raw` 入口可用；缺失输入按契约退出码 `7` 报错。
- 合成 writer smoke 通过：MS1、CSV、mzML（zlib / 64-bit）、ABF1 均落盘；mzML 为良构 XML，源位置为可移植的 `./`；ABF1 魔数 `ABF ` 正确；合成输出中无本机路径。

## 2. 环境与复现

| 项 | 值 |
|---|---|
| Python | 3.12.11 |
| 平台 | Linux-6.6.95.bck.4-rc6-amd64-x86_64（glibc 2.35） |
| 构建后端（隔离环境） | setuptools 84.2.1，wheel 0.48.0 |
| smoke venv 安装 | `agilent-raw==0.1.0`，`numpy==2.5.5` |
| 源码来源 | 工作树干净副本：按 `git ls-files` 只复制已跟踪文件到 `<scratch>/clean-copy`；未跟踪对抗文档、`artifacts/`、`benchmarks/`、`logs/` 及其他被 prune 的树均排除 |

> D1 文档脱敏与 notebook 清理属于**未提交的工作树状态**，因此本次重建有意使用工作树干净副本，而不是 `git archive HEAD`。工作树中其他 owner 的并发未提交 src/test/doc 修改也会反映在本次构建中；审计时 HEAD 可能已在构建之后继续前进。

复现命令：

```bash
# 1. 从已跟踪文件生成干净副本（排除未跟踪与 prune 树）
git ls-files -z | xargs -0 cp --parents -t <scratch>/clean-copy

# 2. PEP 517 隔离构建（sdist + wheel），产物落入 artifacts/dist
cd <scratch>/clean-copy
python -m build --sdist --wheel --outdir dist

# 3. 干净 venv 安装 wheel
python -m venv <scratch>/venv-smoke2
<scratch>/venv-smoke2/bin/pip install <workspace-root>/uniconvert-public/artifacts/dist/agilent_raw-0.1.0-py3-none-any.whl

# 4. CLI 与合成 writer smoke
<scratch>/venv-smoke2/bin/agilent-raw formats
<scratch>/venv-smoke2/bin/python <scratch>/smoke2.py

# 5. docs/notebook 路径卫生守卫
PYTHONPATH=src python -m pytest tests/test_distribution_path_hygiene.py -q
```

## 3. 构建产物

| 文件 | 字节 | SHA-256 | 成员数 |
|---|---:|---|---:|
| `agilent_raw-0.1.0.tar.gz`（sdist） | 724,755 | `0b475ba58ea1ad91e0053847498230b7aac297dabd15eba4b00d2cb6695d60b0` | 179 |
| `agilent_raw-0.1.0-py3-none-any.whl`（wheel） | 89,440 | `4d314e755568287d4c4c6cc78a226606f49f249874f4a06f1309f06f4f3f76e5` | 24 |

sdist 随附：79 个 `docs/*.md`、1 个 `notebooks/*.ipynb`。

## 4. 归档内容审计

### 4.1 sdist 包含边界

- 必备元数据齐全：`LICENSE`、`NOTICE.md`、`README.md`、`CHANGELOG.md`、`pyproject.toml`、`MANIFEST.in`、`PKG-INFO`。
- 按 `MANIFEST.in` 随附：`docs/*.md`、`notebooks/*.ipynb`、`tests/*.py`、`tests/golden_manifest.json`，以及 `tests/fixtures/README.md`（来源说明）。
- 以下树/产物**未进入** sdist：`.research`、`tests/data`、`artifacts/`、`benchmarks/`、`logs/`、`.pytest_cache`、`.venv*`、`build/`、`dist/`、`__pycache__`、`*.py[cod]`、`*.egg-info`。
- `tests/fixtures/` 下除来源 README 外无任何 fixture 二进制载荷；归档成员中无 `.so/.dll/.dylib/.exe/.bin` 等厂商二进制或共享对象。
- 归档成员中无真实样本/大派生物后缀（`.ms1/.ms2/.mzML/.abf/.ch/.uv/.ms/.b/.y/.bin/.raw/.dta`）；最大成员为 `tests/golden_manifest.json`（54,273 字节，测试清单），无巨型派生信号或日志归档。

### 4.2 wheel 包含边界

- 仅含 `agilent_raw/` 包（17 个 `.py`）与 `agilent_raw-0.1.0.dist-info/`；不含 `tests/`、`docs/`、`notebooks/`、`scripts/`、`benchmarks/`、`artifacts/`、`logs/`。
- 许可文件随附于 `dist-info/licenses/LICENSE` 与 `dist-info/licenses/NOTICE.md`；sdist 与 wheel 内的 `NOTICE.md` 字节一致。
- wheel 内无厂商二进制、无样本/派生物成员。

### 4.3 NOTICE 与依赖来源覆盖

`NOTICE.md` 记录了核心与可选依赖的上游许可与来源：NumPy（BSD-3-Clause）、OpenARaw（Apache-2.0）、rainbow-api（LGPL-3.0-or-later，仅外部 API 调用）、python-lzf（BSD）、pymzml（MIT）、pyteomics（Apache-2.0）、pyabf（MIT）、psims（Apache-2.0），以及 psims / pymzml / pyabf 传递依赖的许可备注。pyproject 声明的每个额外依赖在 NOTICE 中均可对照到条目。

## 5. 元数据与 extras 一致性

| 检查项 | 结果 |
|---|---|
| 包名 / 版本 / Python 下限 | `agilent-raw` / `0.1.0` / `>=3.10`；版本与 `agilent_raw.__version__` 一致 |
| 核心依赖 | `numpy>=1.26,<3`；可选后端/校验器均未进入核心依赖 |
| 声明 extras | `masshunter`、`rainbow`、`lzf`、`validation`、`notebook`、`all` |
| `validation` extra | `pymzml>=2.6`、`pyteomics>=5.0`、`pyabf>=2.3`、`psims>=1.4` |
| 条件标记 | `rainbow-api>=1.10` 在 `masshunter` / `rainbow` 中带 `python_version >= "3.11"` 标记 |
| extras 元数据 | wheel `Provides-Extra` 集合与 pyproject 完全一致 |
| sdist/wheel 元数据 | PKG-INFO 与 METADATA 头部字段（Name/Version/Requires-Python/Requires-Dist/Provides-Extra/Classifier/License-File）逐项一致 |
| 控制台脚本 | `agilent-raw = agilent_raw.cli:main`（`entry_points.txt`） |
| wheel 标签 | `Wheel-Version: 1.0`，`Root-Is-Purelib: true`，`Tag: py3-none-any` |

## 6. 安装与 smoke（合成数据）

干净 venv 仅安装 wheel 及其核心依赖 NumPy；以下可选模块确认未安装：`openaraw`、`rainbow`、`lzf`、`pymzml`、`pyteomics`、`pyabf`、`psims`。

| 检查项 | 结果 |
|---|---|
| `agilent-raw formats`（控制台脚本） | 退出码 0；列出全部 7 种格式（abf/csv/mgf/ms1/ms2/msp/mzml） |
| `python -m agilent_raw formats` | 退出码 0 |
| `agilent-raw info <缺失路径>` | 退出码 7（输入缺失契约码），stderr 明确报错 |
| 公共 API 表面 | `open_raw`、`convert`、`Spectrum`、`Chromatogram`、`RunMetadata`、`ConversionResult`、异常族均导出 |
| 包解析位置 | 解析到 venv `site-packages`，未回退到检出 `src/` |
| MS1 writer | 1 张合成 MS1 谱落盘（240 字节） |
| CSV writer | 3 个峰行落盘（234 字节；CSV 返回峰行数，非谱图数） |
| mzML writer | 2 张合成谱（MS1+MS2）落盘（6,672 字节，zlib / 64-bit） |
| ABF1 writer | 1 条均匀网格 TIC 通道落盘（6,656 字节），sidecar JSON 1,495 字节 |
| mzML 良构性 | XML 解析通过，根标签 `mzML`，谱图数 2；`sourceFile location` 为 `./`（可移植） |
| ABF 魔数 | 头 4 字节 `41424620`（`ABF `） |
| 合成输出路径卫生 | MS1/CSV/mzML/ABF/sidecar 中均无本机路径命中 |

## 7. D1 闭合记录

### D1（原发布前需处理；仅文档/notebook，非运行时代码）— 已闭合

- **原现象**：首轮审计在 sdist 随附的 8 个文档与 notebook 已保存输出中检出具体检出根绝对路径（home 目录 + 会话工作区目录）与会话标识；wheel 包代码、运行时导入与合成输出当时即为干净。
- **处置**：
  1. 将已跟踪文档中的检出根 / home / 会话 / scratch / sandbox 主机字符串替换为确定性占位符（`<workspace-root>`、`<workspace-root>/uniconvert-public`、`<home>`、`<session-id>`、`<scratch>/...`、`<repo-root>`、`<workspace-artifact>`、`<rainbow-corpus-root>`、`<sandbox-host>`），数值与结论保持不变。
  2. 新增 `tests/test_distribution_path_hygiene.py`：枚举 sdist 绑定的 `docs/*.md` 与 `notebooks/*.ipynb`（与 `MANIFEST.in` 对齐），按脱敏器同款边界规则拒绝具体 home、会话 id、工作区、sandbox 主机、scratch 临时目录与 `.sessions/<id>` 路径；尖括号占位符、公网 URL 内的 scratch 同名路径段、home 用户名邻接边界（`/home/user2`）以及尾数/十六进制/裸整数中的会话数字串均不误伤；`tests/` 下故意的合成 fixture 字符串不在扫描范围内。守卫当前 **84 项用例全部通过**。
  3. 从工作树干净副本重建 sdist/wheel，对每个随附 md/ipynb 成员复扫：具体 home/session/tmp/主机命中为零。
- **残留说明**：
  - 卫生测试文件在审计时为未跟踪状态，**未进入本次 sdist**；提交后才会随包分发。
  - 已提交 HEAD 中的 `notebooks/quickstart.ipynb` 仍携带旧的烘焙输出；工作树 notebook 已由其 owner 另行重执行/清理，重建 sdist 取的是清理后的工作树版本。
  - 部分文档仍在记录版本旁保留解释器前缀 `/opt/python3.12/bin/python3`；这不属于 home/会话/scratch 泄漏，不在 D1 门禁范围内。
  - `tests/` 中出现的 `/home/operator/...`、`<scratch>/sample.d` 等字符串是脱敏器单元测试输入与正则守卫，属允许的合成 fixture，不是可复用证据。
  - `docs/EVIDENCE_SANITIZER_ADVERSARIAL.md` 是脱敏器对抗规则说明书，正文引用合成用户名（`/home/user2/...`）、合成 sandbox 主机名、尾数/十六进制/裸整数中的会话数字串与示例 scratch 路径；守卫对该文件只复核真实检出根复合路径，这些规则示例属故意 fixture 字符串。是否将内部红队报告排除出公共 sdist，属打包 owner 的取舍，本审计仅标注。

## 8. 观察与限制

- 核心安装仅解析 NumPy；可选后端与校验器均为懒加载，核心路径不触发导入。
- sdist 由 `python -m build` 先生成、再从 sdist 构建 wheel；未单独执行 `pip install <sdist>` 直装 smoke。
- 可选 extras 仅做声明式元数据核对；本审计未在解析器环境中实装 `.[validation]` / `.[masshunter]`。
- 仅在 Linux x86_64 / Python 3.12.11 上验证；3.10 安装下限未在本审计中实测。
- 本次重建基于工作树（D1 修复尚未提交）；其他 owner 的并发未提交改动会反映在产物中，HEAD 在构建后可能继续前进。
- 新增卫生守卫在审计时未跟踪，其进入 sdist 要等提交后才能复核。
- 审计期间 `tests/test_evidence_path_hygiene.py` 有 2 例失败，定位在 `logs/real_fixture_ci_rehearsal.log` 的脱敏幂等/残留标记；`logs/` 已被 `MANIFEST.in` 排除出 sdist，属证据脱敏 owner 的并发进行中事项，不在本次分发产物审计范围内，本审计未改动其脚本或证据。
- 其他 owner 在审计期间持续提交新文档；sdist 以构建时刻的工作树跟踪文件为准，构建后新提交的文档不反映在本批产物中（已对当前树复跑卫生守卫，均无真实检出路径）。
