# validation extra 当前 HEAD 干净环境端到端核查

在隔离干净 venv 中，从仓库当前已提交 HEAD 导出无工作区污染的快照，仅以
`.[rainbow,lzf,validation]` 安装，经固定下载器重取 amber 固件，完成
MassHunter（rainbow 后端）解码 → mzML 写出 → pyteomics 独立回读的全链路核对：
500 谱图 / 103000 峰，m/z、强度、保留时间逐点一致；psims 由 validation extra
解析带入，无需手工安装。

## 1. 结论

| 核查项 | 结果 |
| --- | --- |
| HEAD 快照来源 | `git archive HEAD`，工作区未提交改动未纳入 |
| 隔离 venv 安装退出码 | 0，安装规格仅 `.[rainbow,lzf,validation]` |
| amber 固件清单核对 | 5/5 文件 SHA-256 与固定清单一致 |
| adapter 解码 vs 直接 rainbow | 500/500 谱图，逐点 m/z、强度、RT 一致 |
| mzML 写出 | 500 谱图 |
| pyteomics 回读 | 500 谱图 / 103000 峰，计数与预期一致 |
| 回读数值一致性 | m/z、强度逐点相等；RT 绝对容差 1e-9 s；载荷摘要解码前后一致 |
| pymzml 交叉计数 | 500 谱图，与 pyteomics 一致 |
| psims | 1.4.0，随 validation extra 解析带入，未执行手工 `pip install psims` |
| 旧结果复用 | 无；固件重新下载，mzML 与回读均为本轮新产出 |

## 2. 范围与约束

- 代码来源：仓库当前已提交 HEAD；工作区中其他 agent 的未提交 `src/` 改动通过
  `git archive HEAD` 排除，未进入快照与 venv。
- 本轮新增/写入的仓库内文件仅：
  - `docs/VALIDATION_EXTRA_CURRENT_HEAD.md`（本文件）
  - `artifacts/verification/validation_extra_current_head.json`（机器可读证据）
- 未修改 `src/**`、`tests/**`、`pyproject.toml`、`NOTICE.md`；未 commit，未 push，
  未访问 remote 写接口。
- 快照、venv、固件、mzML 与驱动脚本均落在仓库外的 scratch 目录；仓库内只保留
  标量证据 JSON 与本文档。
- 旧证据（`artifacts/verification/clean_clone_work/amber.mzML`、旧
  `amber_evidence.json`）未被读取用于推导本轮计数或数组；仅在非复用核对中记录其
  落盘哈希/字节数以证明新文件不同。

## 3. 环境与复现

### 3.1 快照与版本基线

| 项 | 值 |
| --- | --- |
| 仓库 | `<workspace-root>/uniconvert-public` |
| HEAD 全量 SHA | `ffc6f1e941519757ca66d430b9ffc54974d9e6c6` |
| HEAD 短 SHA | `ffc6f1e` |
| HEAD 主题 | `docs(verification): distinguish stale pytest cache from regressions` |
| HEAD 提交时间 | `Thu Dec 17 21:19:24 2026 +0800` |
| Python | CPython 3.12.11（Clang 20.1.4） |
| 平台 | Linux-6.6.95.bck.4-rc6-amd64-x86_64-with-glibc2.35 |
| venv | `<scratch>/ve-head`（`PYTHONNOUSERSITE=1`，不继承用户 site-packages） |
| 安装模式 | editable：`pip install -e '.[rainbow,lzf,validation]'`，来源为 HEAD 快照 |

Scratch 根目录：`<workspace-root>/scratch-validation-head`

### 3.2 实际命令

```bash
# 1) 从已提交 HEAD 导出干净快照（排除工作区未提交改动）
cd <workspace-root>/uniconvert-public
git archive HEAD | tar -x -C <scratch>

# 2) 独立干净 venv
/opt/python3.12/bin/python3 -m venv <scratch>/ve-head

# 3) 仅安装指定 extras（未单独点名 psims 或任何参考解析器）
PYTHONNOUSERSITE=1 <scratch>/ve-head/bin/pip install -e '.[rainbow,lzf,validation]'

# 4) 固定下载器重取 amber（清单固定到上游 commit，SHA-256 校验，--force 覆盖）
<scratch>/ve-head/bin/python <scratch>/scripts/fetch_rainbow_fixtures.py \
  --fixtures amber --root <scratch>/fixtures-amber --force

# 5) 解码 → 写 mzML → pyteomics/pymzml 回读核对，产出证据 JSON
<scratch>/ve-head/bin/python <scratch>/verify_current_head.py
```

### 3.3 日志路径

| 日志 | 绝对路径 |
| --- | --- |
| 安装日志 | `<scratch>/logs/install.log` |
| 固件下载日志 | `<scratch>/logs/fetch-amber.log` |
| 端到端核对日志 | `<scratch>/logs/verify-head.log` |
| pip freeze | `<scratch>/logs/pip-freeze.txt` |
| `pip show psims` | `<scratch>/logs/pip-show-psims.txt` |

## 4. 解析到的依赖版本

| 包 | 版本 | 来源 extra |
| --- | --- | --- |
| agilent-raw | 0.1.0 | 本地 HEAD 快照（editable） |
| rainbow-api | 1.10.0 | `rainbow` |
| python-lzf | 0.2.6 | `lzf` |
| pyteomics | 5.0.2 | `validation` |
| psims | 1.4.0 | `validation`（显式声明 `psims>=1.4`） |
| pymzml | 2.6.1 | `validation` |
| pyabf | 2.3.8 | `validation` |
| numpy | 2.5.5 | 核心依赖 |
| lxml | 6.2.1 | psims 传递依赖 |
| six | 1.17.0 | psims 传递依赖 |
| SQLAlchemy | 2.1.10 | psims 传递依赖 |
| pytest | 9.2.0 | pyabf 传递依赖 |

完整冻结清单见 `<scratch>/logs/pip-freeze.txt`。

## 5. amber 固件获取（固定下载器）

- 下载器：HEAD 快照内 `scripts/fetch_rainbow_fixtures.py`，仅用标准库。
- 上游仓库：`evanyeyeye/rainbow`，固定 commit
  `64d45b034f74b3f004f6419ca54057178a37a2f2`。
- 下载后逐文件比对内嵌 SHA-256 清单；本轮 5/5 一致：

| 文件（相对 `amber.D/`） | SHA-256 |
| --- | --- |
| `AcqData/DefaultMassCal.xml` | `b6986d0b32bb475d681cc8d940e50e653c4573af1a3e70eeb1bcca91808f64b8` |
| `AcqData/MSMassCal.bin` | `c09c3c7677599e5065c9d3feb7fa77263e765bcc64949daca0ccc54d8caca9a7` |
| `AcqData/MSProfile.bin` | `d4a48a0e09d996f23f77e4b7b7e261d6f19b2b65da6a349d05afe48d9af9f169` |
| `AcqData/MSScan.bin` | `f60c1647469b64fb5f241fa4ae69002f8d9476f8b2751a803054e542df100859` |
| `AcqData/MSScan.xsd` | `8f0dcaf911c440167f03c94972ac8ae18d7f0c2a1f504f05097164ae14992772` |

## 6. 解码 → mzML 写出 → 独立回读

### 6.1 MassHunter 解码（rainbow 后端）

- 直接 rainbow：`rb.read(fixture, hrms=True, centroid=True).get_file("MSProfile.bin")`。
- adapter：`open_raw(fixture, backend="rainbow")` 逐谱迭代。
- 比对结果：adapter 500 谱图 = 直接 rainbow 500 谱图；每谱 m/z 数组、强度数组
  `np.array_equal` 相等；RT（分钟→秒）`abs_tol=1e-12` 一致。
- 解码载荷 SHA-256：`ee55fe7682dcf30e52a1f0028614223c6eebe2178d823a1903e84ed5b52d941f`。

### 6.2 mzML 写出

- 输出：`<scratch>/out-head/amber_head.mzML`（本轮新写出）。
- 字节数：2,184,312；SHA-256：
  `203908f5c441df073a8d3970fb52f116f61cf23e03ea54a3b819396abfd4fc67`。
- 写出谱图数：500。

### 6.3 pyteomics 回读

| 指标 | 实测 | 预期 |
| --- | --- | --- |
| 谱图数 | 500 | 500 |
| 峰总数 | 103000 | 103000 |
| m/z 逐点相等 | 是 | — |
| 强度逐点相等 | 是 | — |
| RT 一致性 | `abs_tol=1e-9 s` | — |
| 回读载荷 SHA-256 | `ee55fe76…52d941f` | 与解码载荷一致 |

- pymzml 交叉回读：500 谱图，与 pyteomics 计数一致。
- 观察到的离线提示：`No index found and build_index_from_scratch is False`、
  `term not found (MS:1000031)`。500 谱图全部读完，判定为离线 CV 词表索引提示，
  不是回读失败。

## 7. psims 核查（无需手工安装）

- 本轮唯一安装命令：`pip install -e '.[rainbow,lzf,validation]'`；命令行未出现
  `psims`。
- 安装日志解析证据：`Collecting psims>=1.4 (from agilent-raw==0.1.0)`，即 psims 由
  `validation` extra 的显式声明带入，而非 pyteomics 传递拉取。
- HEAD 快照 `pyproject.toml` 的 `validation` extra 含 `psims>=1.4`；核心依赖仅
  `numpy>=1.26,<3`，psims 未进入核心依赖。
- 隔离 venv 内 `import psims` 成功，版本 1.4.0；pyteomics 回读在未补装 psims 的
  前提下完成。
- 说明：`pip show psims` 的 `Required-by` 字段为空，这是因为 extras 不填充该元数据
  字段；psims 是 validation extra 的直接声明依赖，不是悬空手工步骤。

## 8. 非复用核对

| 文件 | 字节 | SHA-256 |
| --- | --- | --- |
| 本轮新写出 `<scratch>/out-head/amber_head.mzML` | 2,184,312 | `203908f5…4fc67` |
| 既有 `artifacts/verification/clean_clone_work/amber.mzML` | 2,184,384 | `5aed44a1…3230ab` |

两份 mzML 哈希与字节数均不同；既有文件未被读取用于计数或数组比对。解码载荷摘要
`ee55fe76…` 与既有记录一致，这是固定固件 + 无损转换下的科学不变量，不构成结果
复用。

## 9. 边界与未决事项

- 本核查只覆盖 amber 这一公开 rainbow 固件的 MassHunter/rainbow 解码与 mzML 往返；
  未跑全量 `pytest` 套件，未做 wheel/sdist 构建，未在 macOS runner 执行。
- 证据绑定到 HEAD `ffc6f1e`；共享工作区后续若有新提交，需另行重跑本流程才能对应
  到新 HEAD。
- 固件数据再分发权利未决（见 `docs/FIXTURE_DATA_RIGHTS.md`），固件与本轮 mzML 均
  不入库、不提交。
- 科学结论边界：本核查证明固件身份、adapter 透明度与 mzML 无损转换；不证明对每种
  Agilent 变体的仪器级准确度。

机器可读证据：`artifacts/verification/validation_extra_current_head.json`。
