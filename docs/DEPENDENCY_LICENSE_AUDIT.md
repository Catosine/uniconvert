# 依赖 / 许可门禁审计：`.[rainbow,lzf,validation]`（fresh-resolver 复核 + NOTICE 闭环）

- 审计日期：2026-12-17
- 审计基线：本轮取证起始于 `9a14151e2257ca1e1c17c35ada54c936294737b8`（`main`）；期间 Main 由并发的 benchmark/readers 提交推进到 `f8e40b6e6714aa1e40036d7acf2af43b6da0edd2`，这些提交未触及 packaging/NOTICE/本审计文件。闭包依据工作区 `pyproject.toml` 解析，本审计产物均未提交。
- 配套机器可读结果：`artifacts/verification/dependency_license_audit.json`
- 方式：先建联网隔离 venv、由 resolver 重新解析闭包并逐包读 dist-info LICENSE/METADATA 取证；随后在 NOTICE 闭环唯一运行时缺口。未复用共享解释器版本，未跑文档 33 项断言。
- 约束：未改 `pyproject.toml`；NOTICE 仅补自有条目；未 commit、未 push、未触碰 remote。

## 结论（先给）

**核心 MIT 分发不阻断（blocking = false），运行时 NOTICE 归属缺口已清零。** 干净 resolver 解析出 **26 个第三方分发**；运行时闭包内唯一 copyleft 仍是 `rainbow-api`（LGPL-3.0-or-later，外部 API 使用、未 vendored，NOTICE 已记）。其余运行时成员均为 MIT / BSD / Apache-2.0 / PSF / MIT-CMU(HPND 系) / 双重宽松许可，未检出 GPL/AGPL/强 copyleft。

本轮闭环：

- **运行时缺口已补**：`typing-extensions` 4.16.0（PSF-2.0）作为 SQLAlchemy（psims 链）运行时依赖，已并入 NOTICE 的 psims/SQLAlchemy 传递依赖摘要，附上游出处。
- **测试工具链不入 NOTICE（策略性排除，非本项目 runtime 依赖）**：`pytest` 9.2.0(MIT)、`iniconfig` 2.3.1(MIT)、`pluggy` 1.7.0(MIT)、`Pygments` 2.21.0(BSD-2-Clause) 仅因 `pyabf` 2.3.8 把 `pytest>=3.0.7` 声明为普通（非 extra）依赖而进入环境；它们是 **pyabf 上游测试工具链**，不被 agilent-raw 读取/校验路径导入，也不打包进本项目 wheel，因此不作为本项目第三方 NOTICE 条目，仅在本审计文档留痕。
- **pillow 措辞已更正**：按干净 13.0.0 随包 LICENSE，更正为 MIT-CMU（HPND 系 PIL 许可）。

## 审计环境（fresh resolver 证据）

- 隔离 venv：`<scratch>/license-venv`，Python 3.12.11，联网可达 PyPI。
- 安装命令：仓库根目录 `pip install .[rainbow,lzf,validation]`（非 editable）；`agilent-raw 0.1.0` 本地构建，第三方依赖由 resolver 解析。
- 许可核实：逐包读干净环境 dist-info 的 METADATA（License 字段 / Classifier）与随包 LICENSE；`metadata` = 字段/Classifier 证实，`bundled-license` = 随包 LICENSE 文本证实。无裸假定项。
- 排除：`[masshunter]`（openaraw）、`[notebook]` extra；pip/setuptools/wheel 与宿主包不计入第三方闭包。
- 快照口径：`pyproject.toml`/`NOTICE.md` 取工作区当前内容；validation extra 中 `psims>=1.4` 及其 NOTICE 行仍是其他 worker 的未提交 WIP，不属于固定 HEAD `9a14151` 快照。

## 直接声明依赖（`pyproject.toml`，只读，未改）

| extra | 声明依赖 |
|---|---|
| core | numpy |
| rainbow | rainbow-api (`python_version>=3.11`) |
| lzf | python-lzf |
| validation | pymzml, pyteomics, pyabf, psims |

## 干净 resolver 闭包逐项核对（26 个）

角色：`runtime` = 运行时/校验读取路径相关；`test-tooling` = pyabf 上游测试工具链（策略性不入 NOTICE）。覆盖：`covered` = NOTICE 逐包列名+许可；`covered-summary` = 深层栈摘要条目；`excluded-testtool` = 测试工具链，按策略不入 NOTICE。

| 包 | 干净版本 | 角色 | 许可（核实来源） | 核实依据 | NOTICE |
|---|---|---|---|---|---|
| numpy | 2.5.5 | runtime | BSD-3-Clause | bundled-license | covered |
| rainbow-api | 1.10.0 | runtime | LGPL-3.0-or-later | metadata | covered |
| python-lzf | 0.2.6 | runtime | BSD (OSI BSD) | metadata | covered |
| pymzml | 2.6.1 | runtime | MIT | metadata | covered |
| pyteomics | 5.0.2 | runtime | Apache-2.0 | bundled-license | covered |
| pyabf | 2.3.8 | runtime | MIT | metadata | covered |
| psims | 1.4.0 | runtime | Apache-2.0 | metadata | covered |
| regex | 2026.12.10 | runtime | Apache-2.0（新增/改动）；核心派生自 CPython `re`，CNRI Python 1.6 基 | bundled-license | covered |
| lxml | 6.2.1 | runtime | BSD-3-Clause；PSF-2.0 派生部分；GPL `test.py` 仅测试、不在运行时 wheel | metadata | covered |
| six | 1.17.0 | runtime | MIT | metadata | covered |
| SQLAlchemy | 2.1.10 | runtime | MIT | bundled-license | covered |
| typing-extensions | 4.16.0 | runtime | PSF-2.0 | bundled-license | covered |
| matplotlib | 3.11.2 | runtime | PSF-2.0；捆绑 OFL-1.1 字体、Qhull、FreeType FTL/GPL-2.0 双许可、HarfBuzz MIT-Modern-Variant、libraqm MIT、ColorBrewer/SheenBidi Apache-2.0、Solarized MIT、JSXTools CC0-1.0、Yorick BSD 系 | metadata | covered |
| contourpy | 1.4.0 | runtime | BSD-3-Clause | bundled-license | covered-summary |
| cycler | 0.12.1 | runtime | BSD-3-Clause | metadata | covered-summary |
| fonttools | 4.69.1 | runtime | MIT；外部 LICENSE 文件列 OFL 测试字体 | metadata | covered-summary |
| kiwisolver | 1.5.1 | runtime | Modified BSD-3-Clause | metadata | covered-summary |
| pillow | 13.0.0 | runtime | MIT-CMU（HPND 系 PIL 许可） | bundled-license | covered-summary |
| packaging | 26.4 | runtime | Apache-2.0 OR BSD-2-Clause（双重） | bundled-license | covered-summary |
| pyparsing | 3.3.4 | runtime | MIT | bundled-license | covered-summary |
| python-dateutil | 4.0.0 | runtime | Apache-2.0 | bundled-license | covered-summary |
| tzdata | 2026.6 | runtime | Apache-2.0 | metadata | covered-summary |
| pytest | 9.2.0 | test-tooling | MIT | bundled-license | excluded-testtool |
| iniconfig | 2.3.1 | test-tooling | MIT | bundled-license | excluded-testtool |
| pluggy | 1.7.0 | test-tooling | MIT | metadata | excluded-testtool |
| Pygments | 2.21.0 | test-tooling | BSD-2-Clause | bundled-license | excluded-testtool |

## 测试工具链为何不入 NOTICE

`pyabf` 2.3.8 的普通 Requires-Dist 含 `pytest>=3.0.7`（未挂 extra），干净安装因此拉入 pytest 及其依赖 `iniconfig`、`pluggy`、`Pygments`；`colorama`/`exceptiongroup`/`tomli` 等平台标记依赖在 3.12/Linux 未解析装入。这些包是 pyabf 上游的测试运行工具，不属于 agilent-raw 的运行时或校验读取路径，也不会随本项目 wheel 再分发；按 NOTICE“本项目再分发的第三方代码归属”口径，不列为项目 NOTICE 条目，仅在此审计留痕。建议持续跟踪上游是否把 pyabf 的 pytest 移到 extra。

## 版本漂移（离线快照 → 干净 resolver）

| 包 | 离线快照 | 干净 resolver |
|---|---|---|
| numpy | 1.26.4 | 2.5.5 |
| lxml | 6.1.3 | 6.2.1 |
| matplotlib | 3.11.0 | 3.11.2 |
| contourpy | 1.3.3 | 1.4.0 |
| fonttools | 4.68.0 | 4.69.1 |
| packaging | 26.3 | 26.4 |
| pillow | 10.4.0 | 13.0.0 |
| pyparsing | 3.3.3 | 3.3.4 |

其余成员两版版本一致。

## 核实要点

- **typing-extensions**：随包 LICENSE 为 PSF 许可文本；上游出处 https://github.com/python/typing_extensions 。
- **regex**：新增/改动 Apache-2.0，核心派生自 CPython `re`（CNRI Python 1.6）；非单一 PSF。
- **pillow 13.0.0**：随包 LICENSE 自述 MIT-CMU（HPND 系 PIL 许可），NOTICE 摘要已按此更正。
- **SQLAlchemy / pyteomics / packaging / pyparsing / dateutil / iniconfig / pytest / Pygments**：wheel METADATA 字段缺失，均以随包 LICENSE 文本核实。
- **lxml**：6.2.1 LICENSES.txt 复核 BSD 主体 + PSF 派生部分 + 仅测试用 GPL `test.py`，与既有 NOTICE 表述一致。

## 残余事项（不阻断）

- 跟踪上游 pyabf 的 pytest 作为普通运行时依赖这一打包气味；若其移入 extra，测试工具链将不再出现在干净安装中。
- 公开发布前按锁定版本复跑本审计；若再分发二进制 wheel，随附 matplotlib 捆绑组件声明（OFL-1.1 字体、Qhull、FreeType 双许可、HarfBuzz、libraqm、CC0 等）并保留各随包 LICENSE。

## 范围外但已记录

- `openaraw`（`[masshunter]` extra）：NOTICE 记 Apache-2.0，公开 API 使用、未 vendored；不在本轮 extras 解析范围，未计入闭包。

## 未做 / 边界

- 本轮未运行 `tests/test_docs_license.py` 的 33 项文档断言（按要求）；定向复跑结果见回报。
- 未改 `pyproject.toml`；NOTICE 仅补 typing-extensions 条目并更正 pillow 措辞。
- 未联网核对上游仓库远端发布状态；版本为本次 resolver 结果，最终以锁定发布版为准。
- 工作区其他 worker 的未提交改动与未跟踪 scratch 未纳入审计；结论对应取证时 `9a14151` 跟踪快照叠加本轮 NOTICE 补充，Main 后续并发推进至 `f8e40b6`（未触及本审计范围）。
