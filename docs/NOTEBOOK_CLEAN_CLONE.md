# Notebook 干净克隆验收 — `notebooks/quickstart.ipynb`

- 验收时间：2026-12-17（Asia/Shanghai）
- 验收对象：`notebooks/quickstart.ipynb`
- 检出基线：本轮干净克隆 HEAD `9a6472fa212ecfef7484025acdc3e6e13b263c9d`
  （`docs(validation): retain clean-venv psims and amber readback`）；精确锚点以
  `artifacts/verification/notebook_clean_clone.json` 的 `head_sha` 为准
- 结构化原始记录：`artifacts/verification/notebook_clean_clone.json`
- 静态验收测试：`tests/test_notebook_path_hygiene.py`
- 执行方式：从已提交 HEAD 建立本地干净 clone，nbclient 新鲜内核实际执行；未修改 `src/` 产品代码，未执行 commit，未触碰 remote。

> 本核验在**发布包干净克隆**中进行：工作树中的未提交改动与未跟踪 fixture 均不进入克隆。
> 克隆里 `tests/fixtures/` 只跟踪 `README.md`，四个 `<color>.D` 采集包按 B34 被 gitignore，
> 因此离线克隆只能走内置合成样本路径，不伪造成真实采集。

## 1. 结论（先读）

- 干净克隆中 fresh-kernel 实际执行 **18 个代码单元，0 错误**，34 路文本输出
  （stdout/stderr，计数以证据 JSON `execution.stream_outputs` 为准）；
  内存中渲染的 4 张 matplotlib 图在保存前剥离（tracked notebook 不内嵌 PNG，图在执行时重渲染）。
- 三个演示样本（orange / copper / gold）全部以 `mode=synthetic` 跑通 mzML、MS1 导出；
  ABF 严格模式下 orange / copper 因非等间隔网格被 `FormatError` 拒绝，gold 严格模式写出；
  orange / copper 的 `resample=True` 重采样 ABF 写出并经 pyabf 回读。
- 三路独立回读一致：pymzML 谱图数 12 / 5 / 4（与源一致）；pyteomics 首帧峰数 8 / 6 / 6；
  gold ABF 经 pyabf 回读为 1 通道 `TIC`、单位 `counts`、4.000 Hz、4 点。
- 路径卫生审计通过：notebook 源码、保存输出与元数据中均无本机 home 目录、agent session id、
  sandbox hostname 或临时工作目录绝对路径；证据 JSON 同样通过该审计。

## 2. 环境与依赖

| 项 | 值 |
|---|---|
| Python | 3.12.11 |
| 平台 | Linux-6.6.95.bck.4-rc6-amd64-x86_64-with-glibc2.35 |
| NumPy | 1.26.4 |
| nbformat / nbclient | 5.11.1 / 0.11.0 |
| pymzML | 2.6.1（独立回读） |
| pyteomics | 5.0.2（独立回读，依赖 psims 1.4.0） |
| pyabf | 2.3.8（ABF1 回读） |
| matplotlib | 3.11.0 |
| lxml | 6.1.3 |

运行方式：nbclient `NotebookClient`，内核 `python3`，resources 路径指向克隆根目录；
环境变量 `AGILENT_RAW_NOTEBOOK_SYNTHETIC=1`，`AGILENT_RAW_NOTEBOOK_FETCH` 未设置。
未做 editable install；notebook 自行把克隆内 `src/` 加入 `sys.path`（该内部路径不写入输出）。

## 3. 方法

1. 从已提交 HEAD 建立本地干净 clone；工作树未提交改动、未跟踪 fixture 不复制进克隆。
2. 核对克隆内 fixture 清单：仅 `README.md`，无任何 `.D` 目录，`real_fixtures_present=false`。
3. 把待验收 notebook 放入克隆，fresh kernel 全单元执行（`allow_errors=False`），
   逐单元记录执行计数、错误输出、stdout/stderr 流。
4. 从真实执行输出中解析每个样本的模式、扫描数、native 色谱数、汇总表结局与独立回读行。
5. 剥离内存中的 PNG 输出后，把文本流与执行计数保存回 tracked notebook；
   证据 JSON 只记录标量结果，不提交二进制转换产物。
6. 对保存后的 notebook 与证据 JSON 重跑路径卫生正则审计。

## 4. 本次修复的路径泄漏

HEAD 基线的 committed notebook 在首单元 stdout 中打印了开发机绝对检出路径
（home 目录前缀 + 内部会话标识 + 本机仓库目录名，形如 `repo root: <absolute-checkout-root>`）。

该路径把本机 home 目录与会话标识写进了公开发布包。修复内容仅限 notebook 表现层：

- 源码不再打印绝对 `REPO_ROOT`，改为 repo-relative 占位标记
  `repo root: <repo-root> | tests/fixtures present: True`；
  仓库根仍在内部用于定位 `src/` 与 `tests/fixtures`，只是不进入任何输出文本。
- 保存输出在干净克隆重跑后重新生成，旧的绝对路径行被真实执行产出的占位行替换。
- 未改动 `src/` 下任何 reader / writer / converter 代码；fixture 引用保持 repo-relative
  （`tests/fixtures/<label>.D`），不构造绝对 fixture 路径。

## 5. 逐样本结果（离线合成模式）

| fixture | mode | scans | native 色谱 | mzML | MS1 | ABF strict | ABF resample |
|---|---|---:|---:|---|---|---|---|
| orange | synthetic | 12 | 1 | ok | ok | rejected（非等间隔网格） | ok |
| copper | synthetic | 5 | 1 | ok | ok | rejected（非等间隔网格） | ok |
| gold | synthetic | 4 | 1 | ok | ok | ok | - |

边界行为与既有合同一致：谱图载荷直接交 `write_abf` 抛
`UnsupportedFormatError`；严格模式与重采样模式均经 int16 量化，
旁车标记 `lossy=True`、`raw_intensities=False`；resample 轨迹为线性插值近似，
不是原始采集强度。

## 6. 独立回读证据

| 读者 | orange | copper | gold |
|---|---|---|---|
| pymzML 谱图数（源谱数） | 12（12） | 5（5） | 4（4） |
| pyteomics 首帧峰数 | 8 | 6 | 6 |
| pyabf gold ABF1 | — | — | 1 通道 `TIC` / `counts` / 4.000 Hz / 4 点 |

pymzML 的 `No index found` / `term not found (MS:1000031)` 为读者自身的索引与
受控词表提示，不影响谱图枚举与峰数核对；已作为 stderr 如实保留。

## 7. 路径卫生审计

审计覆盖 notebook 源码、保存流、元数据以及证据 JSON，禁止标记：

- home 目录绝对路径（构建机检出 / site-packages 前缀）
- 临时工作目录绝对路径
- agent 会话目录引用（`.sessions/…` 形式）
- agent_mode 工作区引用与 sandbox hostname 前缀

本轮审计结果：`forbidden_markers_remaining=[]`，`clean=true`。
证据 JSON 与 `tests/test_evidence_path_hygiene.py` 的 sanitizer 范围一致，
可通过 `python scripts/sanitize_public_evidence.py --check`。

## 8. 边界与不证明事项

- 本轮全部为内置确定性合成演示样本（`mode=synthetic`），**不是真实采集强度**；
  合成样本的峰位、RT 网格与包络仅用于演示 API 与写出/回读路径。
- 真实 fixture 路径（`open_raw` 读取 orange/copper/gold `.D`）由
  `tests/test_notebook.py::test_real_fixture_path_runs_when_present` 在本机持有
  fixture 时单独覆盖；干净克隆中该路径按设计 skip，不在本证据内伪造成通过。
- 本验收不证明所有 Agilent 变体的仪器科学正确性，不覆盖 MS2 activation 语义、
  profile/centroid 科学定量等未触及路径；ABF 轨迹为 lossy int16 量化结果。
- 证据只记录标量结局；mzML / MS1 / ABF 派生信号落在运行时临时目录，不入库。

## 9. 复现步骤

```bash
# 1. 从已提交 HEAD 建干净克隆（不复制工作树改动与未跟踪 fixture）
git clone <repo> /path/to/clean-clone
cd /path/to/clean-clone
git checkout <HEAD-sha>

# 2. 强制合成模式，fresh kernel 执行并回写输出
AGILENT_RAW_NOTEBOOK_SYNTHETIC=1 jupyter nbconvert --to notebook \
    --execute --inplace notebooks/quickstart.ipynb

# 3. 路径卫生与证据一致性静态验收
python -m pytest tests/test_notebook_path_hygiene.py -q
python scripts/sanitize_public_evidence.py --check
```

## 10. 反伪造与范围声明

- 证据来自干净克隆中的真实 fresh-kernel 执行：执行计数连续、0 错误、
  回读行由实际产物解析得到；**路径占位替换本身不计为运行通过**。
- 汇总表结局（mzML / MS1 / ABF strict / ABF resample）由测试与保存后的
  notebook 输出逐样本交叉核对，证据 JSON 不得脱离执行记录单独手改。
- 本次未修改 `src/`，未执行 commit，未推送 remote；新增文件仅限
  `notebooks/quickstart.ipynb`（输出与表现层）、`tests/test_notebook_path_hygiene.py`、
  本报告与 `artifacts/verification/notebook_clean_clone.json`。
