# 测试隔离诊断：全套与单跑不一致 / 顺序污染

> 诊断范围：`tests/test_isolation_regressions.py` 与本文档。未改动 `src/`、
> 未改动其他测试文件，未触碰 remote。
> 诊断基线日志：`logs/integration_latest.log`（14 failed / 622 passed），
> 旁证：`artifacts/progress/raw/pytest_20261217_175625.log`、
> `pytest_20261217_175852.log`、`logs/core_real_latest.log`。

## 1. 结论先行

1. 基线日志里 14 个失败中，**没有一个能在当前工作树单跑复现**。按"全套失败、
   单跑通过"逐一复核后，分为三类：
   - **convert 包属性被子模块遮蔽**（3 个：1 个委托测试 + 2 个 mzML 回读）：
     当前 `agilent_raw/__init__.py` 的包装函数已经压住同名子模块属性；旧日志
     是修复前检出物（运行环境 `<scratch>/agilent-raw-verify`，该 venv 已不存在）。
   - **旧检出物的内容/解析漂移**（9 个：docs-license ×6、auxiliary y-label ×3、
     truncated msPeak ×1）：当前树单跑全部通过，对应源码已有兼容/校验修复。
   - **已知 writer 缺陷**（1 个：ABF 单点迹线）：当前为 xfail（RED-TEAM F6），
     属于源码缺口，不是顺序污染。
2. **未在当前树复现出存活的顺序污染**。但审计确认了若干"一旦写法回退就会泄漏
   到后续测试"的接缝，已用新回归测试把不变量锁死（见第 5 节）。
3. 全套运行与单跑的表面差异，有相当一部分是**环境缺口**（可选后端、外部夹具、
   notebook 内核 180s 超时）造成的，不能当作偶发顺序失败忽略，也不能误判为
   源码 bug：见第 6 节。

## 2. 逐项复核表

复核方式：在当前树用 `PYTHONPATH=src pytest <nodeid>` 单独跑；再按"疑似污染者
→ 受害者"的最小序列同进程复跑（命令见第 4 节）。

| # | nodeid（基线日志） | 套件中现象 | 当前树单跑 | 归类 | 根因类别 | Owner（按代码/测试区域） |
|---|---|---|---|---|---|---|
| 1 | `test_core_api.py::test_convert_is_lazy_delegation` | `TypeError: 'module' object is not callable` | 通过 | convert 包属性遮蔽（旧检出物） | convert 包属性 | Core API（`src/agilent_raw/__init__.py`、`convert.py`） |
| 2 | `test_real_samples.py::test_mzml_roundtrip_readback[orange-chemstation-ms:MSD1.MS]` | 同上 module 不可调用 | 通过 | 同 #1，受害者 | convert 包属性 | Core API；real-samples 测试作者 |
| 3 | `test_real_samples.py::test_mzml_roundtrip_readback[amber-masshunter-profile:MSProfile.bin]` | 同上 | 通过 | 同 #1，受害者 | convert 包属性 | Core API；real-samples 测试作者 |
| 4 | `test_docs_license.py::test_notice_records_python_lzf_extra` | NOTICE.md 缺 python-lzf | 通过 | 旧检出物文档漂移 | 文档/打包一致性 | Docs/packaging |
| 5 | `test_docs_license.py::test_readme_fixture_license_wording_matches_notice` | README 把夹具标成 LGPL | 通过 | 旧检出物文档漂移 | 文档/打包一致性 | Docs/packaging |
| 6 | `test_docs_license.py::test_notebook_shipping_statement_consistent` | RELEASE.md 称不随附 notebook | 通过 | 旧检出物文档漂移 | 文档/打包一致性 | Docs/packaging |
| 7 | `test_docs_license.py::test_benchmark_dir_statement_consistent` | TROUBLESHOOTING 称 benchmarks 为空 | 通过 | 旧检出物文档漂移 | 文档/打包一致性 | Docs/packaging |
| 8 | `test_docs_license.py::test_gitignore_covers_smoke_venv` | `.gitignore` 缺 `.venv-smoke` | 通过 | 旧检出物文档漂移 | 文档/打包一致性 | Docs/packaging |
| 9 | `test_docs_license.py::test_release_evidence_section_is_filled` | RELEASE.md §7 占位符未填 | 通过 | 旧检出物文档漂移 | 文档/打包一致性 | Docs/packaging |
| 10 | `test_redteam_auxiliary.py::test_regression_non_numeric_empty_ylabel_channel_decodes` | `ValueError: could not convert string to float: ''` | 通过 | 旧检出物解析漂移 | auxiliary 读取 | Auxiliary reader（`readers/auxiliary.py`） |
| 11 | `test_redteam_auxiliary.py::test_repo_orange_fixture_elds_channel_regression` | 同上（`np.str_('')`） | 通过 | 旧检出物解析漂移 | auxiliary 读取 | Auxiliary reader |
| 12 | `test_redteam_auxiliary.py::test_public_yellow_fid_channel_regression` | 同上 | 跳过/通过（外部夹具 yellow.D 缺席） | 环境缺口 + 旧解析漂移 | auxiliary 读取 / 外部夹具 | Auxiliary reader；测试夹具维护 |
| 13 | `test_redteam_binary.py::test_truncated_mspeak_bin_raises` | `DID NOT RAISE` | 通过 | 旧检出物校验漂移 | binary 读取校验 | MassHunter binary reader |
| 14 | `test_redteam_writers.py::test_abf_rejects_single_point_trace` | `ValueError: zero-size array to reduction maximum` | xpass（xfail RED-TEAM F6） | 已知 writer 源码缺口 | ABF 写校验 | ABF writer（`writers/abf.py`） |

旁证日志 `pytest_20261217_175625.log`（13 failed）与
`pytest_20261217_175852.log`（23 failed）的失败集合**彼此不一致**，且与基线
14 个也不一致：这本身说明失败集合随检出物/环境/后端可用性漂移，不能把某一次
全套里的红条当作稳定回归，也不能当作"偶发"一笔带过——需要单跑对照后再定性。

## 3. 六类隔离缺陷审计

### 3.1 convert 包属性（风险已由当前包装缓解，回归已锁定）

- 机制：`src/agilent_raw/__init__.py` 在 `from .convert import convert as
  _default_convert` 之后才 `def convert(...)` 包装函数，让公共属性压住同名子模块；
  包装函数每次调用再从 `sys.modules["agilent_raw.convert"]` 取实现委托。
- 残留风险：若有测试直接 `agilent_raw.convert = <module>`、或删掉公共属性后触发
  导入器重绑属性，公共入口会退化成子模块对象，后续所有 `agilent_raw.convert(...)`
  报 `module object is not callable`。
- 审计结论：当前树未见此类直接赋值；`test_cli*.py` 只改 CLI 自己的 `cli._API`
  字典，不碰包属性。
- Owner：Core API。回归：`test_public_convert_is_callable_function_not_submodule`、
  `test_submodule_reimport_does_not_shadow_public_convert`。

### 3.2 monkeypatch `sys.modules` 替换未恢复（重点核查项）

全仓测试中对 `sys.modules` 的写入共 5 处：

| 位置 | 写法 | 恢复方式 | 评估 |
|---|---|---|---|
| `test_core_api.py:495` | `monkeypatch.setitem(sys.modules, "agilent_raw.convert", fake_module)` | monkeypatch 自动撤销 | 正常；撤销后必须回到真实模块（回归已覆盖） |
| `test_auxiliary.py:281` | `monkeypatch.setitem(sys.modules, "rainbow", None)` | monkeypatch 自动撤销 | 正常 |
| `test_redteam_auxiliary.py:416` | 同上 | monkeypatch 自动撤销 | 正常 |
| `test_masshunter_rainbow.py:273` | `monkeypatch.setitem(sys.modules, "rainbow", None)`，`finally: sys.modules.pop("rainbow", None)` | monkeypatch + 手动 pop | 冗余但净效果正确；`finally` 里的 pop 发生在 monkeypatch 撤销之前，不会误删已恢复的真实后端 |
| `test_redteam_binary.py:518` | `monkeypatch.setitem(sys.modules, "agilent_raw.readers.masshunter_rainbow", fake_module)` | monkeypatch 自动撤销 | 正常；但这是最高危的一处：假模块顶替真实 reader 子模块，一旦撤销遗漏，后续 registry `import_module` 会拿到假类 |

- 未发现绕过 monkeypatch、手动塞 `sys.modules` 且不恢复的测试。
- 回归：`test_fake_sys_modules_convert_is_restored_after_undo` 显式做
  swap/undo 循环并断言真实模块回位；自动快照夹具断言已缓存模块**不会被就地替换**。
- Owner：对应测试文件作者；假 reader 模块的接缝归 MassHunter reader 维护者复核。

### 3.3 全局 registry / backend 缓存

- `registry.READER_ENTRY_POINTS` 是模块级 dict；`test_core_api.py:446/456`、
  `test_registry_real_layouts.py:234/251`、`test_redteam_core.py:215` 均用
  `monkeypatch.setitem`/`setattr` 注入临时条目，teardown 自动移除。
- reader 后端实例挂在实例属性（`self._backend` / `self._delegate`），**未见
  模块级或类级后端单例**；两次打开同一夹具互不共享状态（回归已覆盖）。
- 残留风险：未来若把后端对象缓存到模块级字典，"openaraw 失败回退 rainbow"
  的测试会把缓存后端带到后续用例。
- 回归：`test_registry_entry_points_have_no_stray_fake_keys`、
  `test_two_readers_on_same_fixture_are_independent`。
- Owner：Registry/reader 维护者。

### 3.4 真实 reader 的 close

- 契约：`base.RawReader.close()` 默认 no-op；`__exit__` 调 `close()`。
- 已核：chemstation MS 关闭后 `_require_open` 抛 `FormatError`；openaraw/rainbow
  关闭后置 `_closed` 并清后端引用；`MassHunterReader.close()` 委托 `_delegate.close()`。
- 风险点：`MassHunterReader` 在后端解析失败、`_delegate` 仍为 `None` 时 close
  走空路径（当前实现已判空，可接受）；测试里凡是手工 `open_raw(...)` 而未进入
  `with`、也未调 `close()` 的路径，会把句柄留到 GC（chemstation 用 `mmap` +
  `open(...,"rb")`，影响更明显）。
- 回归：`test_reader_releases_state_after_close`、
  `test_masshunter_bundle_reader_closes_cleanly`。
- Owner：各 reader 维护者；测试作者应优先用 `with open_raw(...)`。

### 3.5 ABF / mzML 写文件冲突

-  staged 命名：`convert.py` 用 `.<destination>.<pid>.partial`，成功后
  `os.replace` 到目标；失败路径在 `BaseException` 里 unlink partial。
- **实测残留证据**：`artifacts/verification/redteam_work/*/` 下遗留多个
  `.<bundle>.abf.<pid>.partial.json` 侧车文件（每个 pid 一份，跨 18:08/18:11/
  18:17/18:19/10736 多次运行累积）。根因：ABF 侧车按 staged partial 路径命名，
  主文件 `os.replace` 到终点后，侧车仍停在 partial 名上未迁移——即已知阻塞 B2
  （见 `test_notebook_acceptance.py` 的 xfail）。这不是测试顺序污染，但属于"写
  文件收尾不干净"，重复跑会在同目录累积孤儿侧车，并可能与下次转换撞名。
- mzML 路径未见固定输出目录冲突；测试输出基本走 `tmp_path`。
- 回归：`test_failed_conversion_leaves_no_partial_file`、
  `test_destination_exists_without_overwrite_is_rejected`。
- Owner：ABF writer / convert 流水线（侧车随主文件一起原子提交）。

### 3.6 环境变量未恢复

- 全仓测试未发现直接 `os.environ[...] = ...` 写操作；`test_cli_e2e.py:602` 只
  做 `os.environ.copy()` 派生子进程环境，不回写父进程。
- `AGILENT_RAW_SAMPLE_*` / `AGILENT_RAW_INCLUDE_ALL` 仅被读取用于跳过外部夹具。
- 回归：自动快照夹具在每个测试前后比对 `AGILENT_RAW_*` 键值，改动即失败。
- Owner：测试作者；如未来需要开关环境变量，必须走 `monkeypatch.setenv`。

## 4. 复现命令与最小 nodeid 序列

环境：`PYTHONPATH=src`，解释器 `/opt/python3.12/bin/python`（pytest 9.2.0）。

单跑对照（基线 14 个失败逐一）：

```bash
PYTHONPATH=src python -m pytest \
  tests/test_core_api.py::test_convert_is_lazy_delegation \
  tests/test_real_samples.py::test_mzml_roundtrip_readback \
  tests/test_redteam_auxiliary.py::test_regression_non_numeric_empty_ylabel_channel_decodes \
  tests/test_redteam_binary.py::test_truncated_mspeak_bin_raises \
  tests/test_redteam_writers.py::test_abf_rejects_single_point_trace \
  tests/test_docs_license.py -q
```

分段/顺序复现（污染者在前，受害者在后，同一进程）：

- 序列 S1（假后端 / 假 rainbow 模块 → convert 委托 → mzML 回读）：

```bash
PYTHONPATH=src python -m pytest \
  tests/test_redteam_binary.py::test_auto_falls_back_to_rainbow_when_openaraw_fails \
  tests/test_redteam_binary.py::test_both_backends_failing_raises_aggregated_error \
  tests/test_masshunter_rainbow.py::test_missing_backend_raises_dependency_error \
  tests/test_auxiliary.py::test_missing_rainbow_backend_raises_dependency_error \
  tests/test_core_api.py::test_convert_is_lazy_delegation \
  tests/test_real_samples.py::test_mzml_roundtrip_readback \
  -q
```

- 序列 S2（委托测试的 `sys.modules` 假交换 → 后续回读）：

```bash
PYTHONPATH=src python -m pytest \
  tests/test_core_api.py::test_convert_is_lazy_delegation \
  tests/test_auxiliary.py::test_missing_rainbow_backend_raises_dependency_error \
  tests/test_real_samples.py::test_mzml_roundtrip_readback \
  -q
```

当前树两条序列均全绿（S1：13 passed；S2：5 passed）。若未来 convert 遮蔽或
`sys.modules` 撤销回退，S1/S2 是最先应跑的最小序列；随机分段可用
`pytest --collect-only -q` 导出 nodeid 后按段拼接，本环境未装 `pytest-randomly`。

## 5. 本次新增的独立回归

文件：`tests/test_isolation_regressions.py`（9 项，单跑与上述序列均通过）。

| 测试 | 锁定的不变量 | 对应类别 |
|---|---|---|
| `test_public_convert_is_callable_function_not_submodule` | 公共 `agilent_raw.convert` 是函数，不被子模块对象顶替 | convert 包属性 |
| `test_submodule_reimport_does_not_shadow_public_convert` | 重复 import 子模块不重绑包属性 | convert 包属性 |
| `test_fake_sys_modules_convert_is_restored_after_undo` | 假 convert 模块 swap/undo 后真实模块回位 | sys.modules 恢复 |
| `test_registry_entry_points_have_no_stray_fake_keys` | registry 无残留 ghost/假 reader 键 | registry 缓存 |
| `test_reader_releases_state_after_close` | 关闭后拒绝继续迭代 | reader close |
| `test_two_readers_on_same_fixture_are_independent` | 同夹具两次打开互不共享后端/状态 | backend 缓存 |
| `test_masshunter_bundle_reader_closes_cleanly` | AcqData 后端关闭不泄漏句柄 | reader close |
| `test_failed_conversion_leaves_no_partial_file` | 失败转换不留 `.partial` 暂存文件 | 写文件冲突 |
| `test_destination_exists_without_overwrite_is_rejected` | 不覆盖既有输出，且报错路径不删原文件 | 写文件冲突 |

模块级自动夹具：每个测试前后快照 `agilent_raw.*` 模块缓存与 `AGILENT_RAW_*`
环境变量；不允许移除或就地替换已缓存模块，不允许改动环境变量（首次惰性导入
reader 模块属于允许的新增）。

## 6. 不能归为"顺序偶发"的环境/基础设施项

- 外部夹具缺席：`yellow.D` / `pink.D` / `brown.D` 等不在 `tests/fixtures/`，
  相关用例跳过或失败，属夹具供给问题，不是读取回归。
- 可选后端：本环境 `openaraw`、`rainbow`、`pyabf`、`pymzml`、`pyteomics`
  均已安装；CI/其他环境缺后端时，MassHunter 路径会以 `DependencyError` 跳过或
  失败，需与顺序污染区分。
- notebook 内核：`test_notebook_acceptance.py::test_notebook_reexecutes_in_fresh_kernel`
  在本环境因 nbclient 180s 超时失败，是基础设施/时长问题，隔离诊断未覆盖其内部。
- 证据计数测试：`test_acceptance_evidence.py::test_full_suite_counts_match_acceptance_log`
  把全套通过数与验收日志比对；套件构成或跳过量变化就会红，属证据一致性维护，
  不是运行时状态泄漏。

## 7. 边界与未决项

- 旧日志运行于已删除的 `<scratch>/agilent-raw-verify` 检出，无法逐帧回溯当时的
  源码状态；"旧检出物漂移"结论基于当前树单跑通过 + git 历史中对应修复提交
  （如 `9a3e248` 空 y-label 兼容、`7040708` 回归测试）旁证，非当时现场复现。
- 未对 notebook 重执行、性能基准、CLI 子进程做隔离审计；这些路径的进程内状态
  泄漏面有限，但子进程环境继承尚未逐项核对。
- ABF 侧车孤儿文件（3.5）属已知 B2 阻塞，本次只取证与锁定收尾不变量，未改
  writer 源码；修复归 ABF writer owner。
