# Validation extra psims 依赖链红队核查

独立红队核查：`validation` extra 是否在干净 runner 上解析到 pyteomics 解析 mzML
所必需的 `psims` PSI 受控词表层；NOTICE 中的上游许可/出处证据是否与打包声明一致。

## 1. 背景与问题

pyteomics 5.0 的 mzML 解析通过 `psims` 加载 PSI-MS 受控词表。干净解释器里缺少
`psims` 时，实例化读取器即抛：

```
PyteomicsError: Parsing PSI formats requires `psims`.
```

因此，即便 `pyteomics` 已列入 `validation` extra，只要未显式带上 `psims`，干净环境
下独立回读导出的 mzML 仍然会失败。本核查把该缺口在打包声明与 NOTICE 出处两处钉死，
并在隔离 venv 里做端到端实证。

## 2. 范围与约束

- 新增独立测试：`tests/test_validation_extra_redteam.py`（6 个静态断言，无 `xfail`、
  无 skip）。
- 未修改 `pyproject.toml`、`NOTICE.md`、Main workflow、`src/` 与其他测试。
- 未执行 commit，未访问/推送 remote。
- `pyproject.toml` 与 `NOTICE.md` 中 psims 相关行是 packaging owner 在共享工作区的
  未提交修复；本核查只读取核对，未回写、未代为提交。
- 静态断言只检查声明与出处一致性；隔离安装、import 与 mzML 回读在独立 venv 中取证。

## 3. 环境与复现

- 仓库：`<workspace-root>/uniconvert-public`，HEAD `9a14151`
- Python 3.12.11（Clang 20.1.4），Linux x86_64（glibc 2.35）
- 干净 E2E venv：`<scratch>/ve-rte`，`pip install -e '.[rainbow,lzf,validation]'`，退出码 0
- 阴性对照 venv：`<scratch>/ve-no-psims`，仅装 `pyteomics 5.0.2` + `numpy 2.5.5` +
  `lxml 6.2.1`，刻意不装 `psims`

复现命令：

```bash
cd <workspace-root>/uniconvert-public

# 静态守卫（共享解释器或任意带 pytest 的干净环境）
python -m pytest tests/test_validation_extra_redteam.py -v

# 干净隔离 venv 端到端
python3.12 -m venv <scratch>/ve-rte
<scratch>/ve-rte/bin/pip install -e '.[rainbow,lzf,validation]'
<scratch>/ve-rte/bin/python -c "import psims, importlib.metadata as m; print(m.version('psims'))"
<scratch>/ve-rte/bin/python -c \
  "from pyteomics import mzml; s=list(mzml.read('artifacts/verification/clean_clone_work/amber.mzML')); print(len(s), sum(len(x['m/z array']) for x in s))"

# 阴性对照（刻意缺 psims）
python3.12 -m venv <scratch>/ve-no-psims
<scratch>/ve-no-psims/bin/pip install pyteomics numpy lxml
<scratch>/ve-no-psims/bin/python -c \
  "from pyteomics import mzml; list(mzml.read('artifacts/verification/clean_clone_work/amber.mzML'))"
```

## 4. 打包声明核对（当前工作区）

`[project.optional-dependencies].validation`：

| 声明 | 用途 | NOTICE 出处 |
| --- | --- | --- |
| `pymzml>=2.6` | 独立 mzML 交叉解析 | MIT，validation only |
| `pyteomics>=5.0` | 独立 mzML 回读 | Apache-2.0，validation only |
| `pyabf>=2.3` | ABF 交叉解析 | MIT，validation only |
| `psims>=1.4` | pyteomics 所需 PSI 受控词表层 | Apache-2.0，validation only |

- `psims>=1.4` 已在 validation extra 中；下界不低于 1.4。
- 核心 `dependencies` 仅 `numpy>=1.26,<3`；`psims` 未进入核心依赖。
- NOTICE 中 psims 条目记录了 Apache-2.0 许可与上游 URL
  （https://github.com/mobiusklein/psims），并注明其传递依赖（lxml、six、
  SQLAlchemy、NumPy）保留各自上游许可。
- 隔离 venv 实测 `psims 1.4.0` 的许可证分类器为
  `License :: OSI Approved :: Apache Software License`，与 NOTICE 记录一致。

## 5. 静态测试结果

`tests/test_validation_extra_redteam.py`，pytest 9.2.0：

| 用例 | 断言 | 结果 |
| --- | --- | --- |
| `test_validation_extra_declares_psims_at_least_1_4` | validation 含 `psims>=1.4` | passed |
| `test_validation_extra_keeps_reference_parsers` | 保留 pymzml/pyteomics/pyabf | passed |
| `test_psims_is_not_a_core_dependency` | psims 不在核心依赖 | passed |
| `test_notice_records_psims_provenance_and_license` | NOTICE 含 psims、Apache-2.0、上游 URL | passed |
| `test_notice_covers_every_validation_dependency` | validation 每个包都有 NOTICE 出处行 | passed |
| `test_notice_psims_license_matches_upstream_classifier` | 已安装 psims 分类器与 NOTICE 一致 | passed |

两套解释器（共享工作区解释器、干净 venv `<scratch>/ve-rte`）均为 **6 passed / 0 failed /
0 skipped**。

## 6. 干净 venv 端到端实证

`<scratch>/ve-rte` 仅通过 `.[rainbow,lzf,validation]` 解析安装，解析到的关键版本：

| 包 | 版本 |
| --- | --- |
| psims | 1.4.0 |
| pyteomics | 5.0.2 |
| pymzml | 2.6.1 |
| pyabf | 2.3.8 |
| rainbow-api | 1.10.0 |
| python-lzf | 0.2.6 |
| numpy | 2.5.5 |
| lxml | 6.2.1 |

- `import psims`：成功，版本 1.4.0；Apache-2.0 分类器与 NOTICE 一致。
- pyteomics 回读 `artifacts/verification/clean_clone_work/amber.mzML`：**500 谱图 /
  103000 峰**，耗时 2.2922 s，无读取异常。
- pymzml 交叉回读同一文件：500 谱图。
- 与基线 `artifacts/verification/amber_evidence.json`（500 scans / 103000 peaks）计数
  一致。
- 观察到的离线提示：`term not found (MS:1000031)`、`No index found and
  build_index_from_scratch is False`。500 谱图全部读完，判定为离线 CV 词表索引提示，
  不是回读失败。

## 7. 阴性对照（缺口确实存在）

`<scratch>/ve-no-psims` 中 `psims` 不可导入（`find_spec('psims') == None`），安装
`pyteomics 5.0.2` + `numpy 2.5.5` + `lxml 6.2.1` 后打开同一 amber mzML：

```
PyteomicsError: Parsing PSI formats requires `psims`.
```

这说明 validation extra 显式声明 `psims>=1.4` 是承重守卫，而非冗余装饰；去掉该声明，
干净 runner 上的 mzML 独立回读会直接失败。

## 8. 边界与未决事项

- 未做 wheel/sdist 构建，未在 macOS runner 上执行。
- `clean_clone_work/amber.mzML` 为 2,184,384 字节；基线记录的
  `artifacts/verification/amber.mzML` 为 2,184,378 字节且该文件当前不存在。谱图/峰计数
  与基线一致，字节差异本核查未追因。
- 全量 `pytest tests/ -q` 快照：986 passed / 7 failed / 9 skipped。7 个失败集中在
  `test_convert_error_contract`、`test_darwin_static_portability`、`test_docs_license`，
  属共享工作区内其他 agent 仍在修复的范围，与本核查的 psims 守卫无关，也未在干净检出
  上复现归因；9 个 skip 为既有真实大样本/外部语料跳过，不计为通过证据。
- psims 声明与 NOTICE 条目目前是工作区未提交状态；是否进入 Main 由 packaging owner
  负责，本核查未代为提交。

机器可读证据：`artifacts/verification/validation_extra_redteam.json`。
