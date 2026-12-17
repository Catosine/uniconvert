# 在途集成失败分诊（convert_error_contract / darwin_static / docs_license）

分诊对象：上一轮全量快照 `pytest tests/ -q`（986 passed / 7 failed / 9 skipped）中的
7 个失败项。本次只重跑这 7 项及其所属定向套件，未跑全套，未改他人实现，未 commit、
未动 remote。

## 1. 结论

- **7 项当前全部通过**：定向重跑 `test_convert_error_contract.py`（16）+
  `test_darwin_static_portability.py`（39）+ `test_docs_license.py` 单测（1）=
  **56 passed**。
- **未确认到真实回归**：7 项均归类为**在途 WIP**（快照落在其他 worker 中途改码的
  对齐窗口），依据是当前独立 green、快照后源码/测试 mtime、以及 diff 内容与失败区域
  一一对应。
- 原始快照 traceback 未保留（pytest `lastfailed` 缓存已被后续并发运行覆盖），归因建立
  在当前状态、mtime 与 diff 之上；WIP 落定后需全套复跑确认无顺序/共享状态回归。
- amber mzML 的 **6 字节差异不是数据回归**：载荷摘要与基线逐点一致（500 scans /
  103000 peaks，m/z、强度、RT 全部匹配），差异来自写入元数据里的**绝对检出路径**。

## 2. 归属口径

| 标记 | 归属 | 范围 | 依据 |
| --- | --- | --- | --- |
| **A1** | MassHunter 两个 reader delegate 的 casefold 路径匹配 | `masshunter_rainbow.py`、`masshunter_openaraw.py` | `docs/DARWIN_BINARY_AUDIT.md` §3.1 / §6.2 |
| **D4** | 暂存名改用 `tempfile` 同目录唯一名 | `convert.py`、`writers/abf.py` | `docs/DARWIN_BINARY_AUDIT.md` §3.4 / §6.1 |
| **文档 owner** | 文档出处、厂商范围措辞、打包元数据一致性 | `tests/test_docs_license.py` 及其拥有的 docs | 测试文件头注释 |

## 3. 逐项分诊

### 3.1 D4 — convert 错误契约（4 项）

| 快照节点 | 当前状态 | 快照时原因 | 残留风险 / 建议 |
| --- | --- | --- | --- |
| `test_writer_without_staging_file_classified_as_format_error[mzml]` | passed | D4 暂存改名迁移中途：PID 式 `.partial` 正换成 `tempfile.mkstemp`，G7 契约断言跑到半迁移源码上 | `convert.py`/`abf.py` 20:47 仍在编辑；green 只对应当前工作区状态。WIP 落定后复跑错误契约 + 并发输出套件，确认失败 writer 不留 `.partial` |
| `test_writer_without_staging_file_classified_as_format_error[abf]` | passed | 同一迁移的 ABF 变体；sidecar 最终路径与回滚在改 | ABF 成对提交/回滚仍在活动修改；检查锁过期回收不会误删他人 sidecar |
| `test_missing_stage_error_names_writer_and_paths` | passed | writer/暂存/目标路径上下文中断重接，中间态丢字段或错命名 | 待 `convert.py` 静止后复核 FormatError 同时携带 writer 与两路路径，不泄漏裸 `FileNotFoundError` |
| `test_abf_missing_staged_file_leaves_no_committed_sidecar` | passed | sidecar 回滚随暂存兄弟文件重写，中间态残留或未清掉已提交 `.json` | 覆盖 writer 抛异常、writer 不落文件、sidecar 暂存后崩溃三种回滚，确认无孤儿 `.partial.json` |

**diff 指针**

- `src/agilent_raw/convert.py`：`_staged_sibling`（`mkstemp(dir=destination.parent,
  prefix=隐藏兄弟名, …)`，占位 fd 关闭后立即 unlink）；移除旧的 PID 命名与预清理分支。
- `src/agilent_raw/writers/abf.py`：主文件/sidecar 暂存走 mkstemp；新增同目录成对提交
  锁 `_pair_lock_path` / `_acquire_pair_lock`（`O_CREAT|O_EXCL`，5 s 超时，30 s 陈旧
  偷锁）。

**mtime 证据**（快照之后）：`convert.py` 20:37:31（20:47:25 又动）；`abf.py`
20:44:35（20:47:55 又动）；测试文件 `test_convert_error_contract.py` 自 20:08:05 未变。

### 3.2 A1 — Darwin casefold 解析（2 项）

| 快照节点 | 当前状态 | 快照时原因 | 残留风险 / 建议 |
| --- | --- | --- | --- |
| `test_casefold_dir_variant_resolves[…rainbow]` | passed（39 passed 内） | A1 casefold 助手先进入测试，rainbow delegate 尚未接入，落在测试/实现对齐窗口 | 两个 delegate 各自复制了一份 `_casefold_unique`，存在漂移风险；建议抽共享助手 |
| `test_casefold_dir_variant_resolves[…openaraw]` | passed（39 passed 内） | 同一对齐窗口 | 同上；保留双变体歧义抛 `FormatError` 的用例 |

**diff 指针**：两个 reader 新增 `_casefold_unique`（按 `str.casefold` 精确单匹配；
0 匹配返回 `None` 守住既有缺失边界；多匹配抛 `FormatError`）；`AcqData` 目录、
`MSScan.bin`、负载 bin 由字面量 `is_file()/is_dir()` 改为 casefold 单匹配；
`detect()` 同步为 casefold 目录扫描。

**参数化 ID 已变**：快照时 ID 为 `[…rainbow]` 单参数；当前为
`[acqdata-…rainbow]` / `[ACQDATA-…rainbow]` 两个变体（openaraw 同理）。

**mtime 证据**：rainbow reader 20:34:47、openaraw reader 20:35:05（均在快照后）；
`test_darwin_static_portability.py` 为未跟踪新文件，20:37:05 写入。

### 3.3 文档 owner — 厂商范围措辞（1 项）

| 快照节点 | 当前状态 | 快照时原因 | 残留风险 / 建议 |
| --- | --- | --- | --- |
| `test_docs_do_not_claim_other_vendor_formats` | passed | 并发改文档期间，某 docs 命中清单外厂商词守卫；当前扫描集合已干净 | 原始失败文档/关键词未能回收（traceback 未留、diff 中未见残留外词）；分类依据为当前 green + 文档在并发编辑。docs 冻结后复跑该套件；具体厂商名只允许出现在被排除的 `DOCUMENTATION_AUDIT.md` |

测试扫描范围排除 `DOCUMENTATION_AUDIT.md`（测试头 80–83 行），该报告可描述性提及
清单外厂商。

## 4. 未分诊的在途失败（缓存观察）

`.pytest_cache/v/cache/lastfailed`（20:45–20:46）另记 3 项，属 D4/A1 邻接区域，本次
**未执行、不归因**：

- `tests/test_atomic_output_redteam.py::test_concurrent_creators_do_not_clobber_each_other_without_overwrite`
- `tests/test_casefold_redteam.py::test_registry_ambiguous_acqdata_casefold_raises_format_error`
- `tests/test_casefold_redteam.py::test_registry_ambiguous_legacy_ms_casefold_raises_format_error`

建议 D4/A1 owner 在各自 WIP 收尾时优先核对这三项。

## 5. amber mzML 6 字节差异核查

| 项 | 值 |
| --- | --- |
| 基线报告 | `artifacts/verification/amber_evidence.json` |
| 磁盘文件 | `artifacts/verification/clean_clone_work/amber.mzML` |
| 基线字节数 | 2,184,378 |
| 磁盘字节数 | 2,184,384 |
| 差值 | **6 字节** |
| 谱图数 / 峰数 | 500 / 103,000（与基线一致） |
| 载荷摘要（磁盘） | `ee55fe7682dcf30e52a1f0028614223c6eebe2178d823a1903e84ed5b52d941f` |
| 基线载荷摘要 | `ee55fe7682dcf30e52a1f0028614223c6eebe2178d823a1903e84ed5b52d941f` |
| 载荷摘要匹配 | **是**（index、RT、m/z、强度逐点入摘要，口径同 `scripts/verify_amber_evidence.py`） |
| RT 区间 | 2.452 s → 252.154 s |

**定位结论**：差异在科学载荷之外。mzML writer 在
`sourceFileList/sourceFile/@location` 记录源 bundle 父目录的**绝对路径**
（`writers/mzml.py` 约 286 行 `location = str(path.parent)`）。基线文件生成于更早的检出
目录，其父路径短 6 个字符；`clean_clone_work` 再生成时用了当前 74 字符绝对路径。

排除项：文件内无 `dateTime`/创建时间戳（0 处）；software id/version、CV 参数、缩进、
1000 个 binary array 的 `encodedLength` 均为静态；解码数组一致，base64/压缩尺寸按固定
6 字节漂移的可能性很低。

**无法完全闭环的点**：基线 `artifacts/verification/amber.mzML` 已不存在，只剩整文件
sha256（`f848b57a…e6c7e186d`）与字节数，无法逐字节 diff 原始 location 串。6 字节归属
是对剩余可变头字段的排除法结论。

**建议**：mzML writer owner 考虑只记录 bundle 相对名（或脱敏 location），使导出 mzML
字节不依赖检出路径；若必须保留绝对路径，应在文档中说明跨克隆整文件 sha256 不可复现，
而载荷摘要可复现。

## 6. 边界与复现

- 未修改 `src/`、他人测试、他人 docs、`pyproject.toml`、`NOTICE.md`；未 commit、未
  push。
- 未跑全套；顺序依赖/共享状态回归需在并发 WIP 落定后全量复跑确认。
- 复现命令：

```bash
cd <workspace-root>/uniconvert-public

# 定向复跑本次分诊的三个套件
python3 -m pytest tests/test_convert_error_contract.py \
  tests/test_darwin_static_portability.py \
  tests/test_docs_license.py::test_docs_do_not_claim_other_vendor_formats -v

# amber 载荷摘要复核（口径同 scripts/verify_amber_evidence.py）
python3 - <<'EOF'
import hashlib, struct, numpy as np, json
from pyteomics import mzml
p = "artifacts/verification/clean_clone_work/amber.mzML"
d = hashlib.sha256(); n = peaks = 0
with mzml.read(p) as recs:
    for i, s in enumerate(recs):
        mz = np.ascontiguousarray(s["m/z array"], "<f8")
        it = np.ascontiguousarray(s["intensity array"], "<f8")
        rt = float(s["scanList"]["scan"][0]["scan start time"])
        d.update(struct.pack("<Q", i)); d.update(struct.pack("<d", rt))
        d.update(struct.pack("<Q", mz.size)); d.update(mz.tobytes())
        d.update(struct.pack("<Q", it.size)); d.update(it.tobytes())
        n += 1; peaks += mz.size
print(n, peaks, d.hexdigest())
EOF
```

机器可读证据：`artifacts/verification/integration_failure_triage.json`。
