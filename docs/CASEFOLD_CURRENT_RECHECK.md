# Casefold 当前工作树复核查验（CASEFOLD CURRENT RECHECK）

- 日期：2026-12-17（Asia/Shanghai）
- 仓库：`uniconvert-public`，HEAD `40187479b69fa64cf6607ee7a2468d6baa53fb13`
- 环境：Linux x86_64，Python 3.12.11，numpy 1.26.4，pytest 9.2.0
- 责任分区：证据红队复核。只新增本报告、对应 JSON 与复跑日志；未修改 `src/`、D4 锁实现或其他 owner 文件；未 commit，未触碰 remote。

## 1. 复核范围

在静止当前工作树运行以下三个测试模块：

- `tests/test_casefold_redteam.py`
- `tests/test_darwin_static_portability.py`
- `tests/test_auxiliary_loose_suffix.py`

真实命令与完整输出保存于：`logs/casefold_current_recheck_20261217.log`。

## 2. 复跑结果

| 运行方式 | 命令 | 结果 |
| --- | --- | --- |
| 普通运行（缓存启用） | `python3 -m pytest <三模块> -q` | **71 passed**，exit 0 |
| 沿用 lastfailed 选择 | `python3 -m pytest <三模块> --lf -q` | **71 passed**，exit 0 |
| 禁用缓存干净选择 | `python3 -m pytest <三模块> -p no:cacheprovider -q` | **71 passed**，exit 0 |

分模块计数（禁用缓存）：

| 模块 | passed | failed | skipped |
| --- | --- | --- | --- |
| `test_casefold_redteam.py` | 13 | 0 | 0 |
| `test_darwin_static_portability.py` | 39 | 0 | 0 |
| `test_auxiliary_loose_suffix.py` | 19 | 0 | 0 |
| 合计 | 71 | 0 | 0 |

## 3. 失败归因区分：陈旧缓存 / 节点改名 vs 真实产品回归

### 3.1 观测到的缓存状态

- 复跑前 `.pytest_cache/v/cache/lastfailed` 共 49 条；其中属于本次三模块的仅 2 条，均在 `test_darwin_static_portability.py`：
  - `test_casefold_dir_variant_resolves[agilent_raw.readers.masshunter_rainbow]`
  - `test_casefold_dir_variant_resolves[agilent_raw.readers.masshunter_openaraw]`
- 复跑后 lastfailed 共 50 条；上述 2 条仍被保留（pytest 不会自动修剪已不存在的节点 ID），三模块内无任何新增实时失败条目。

### 3.2 节点改名证据

当前树中该用例为双参数化（`module` × `variant`），可收集节点 ID 为：

- `test_casefold_dir_variant_resolves[acqdata-agilent_raw.readers.masshunter_rainbow]`
- `test_casefold_dir_variant_resolves[ACQDATA-agilent_raw.readers.masshunter_rainbow]`
- `test_casefold_dir_variant_resolves[acqdata-agilent_raw.readers.masshunter_openaraw]`
- `test_casefold_dir_variant_resolves[ACQDATA-agilent_raw.readers.masshunter_openaraw]`

缓存中的两条旧 ID 只有 `module` 参数、缺少 `variant` 段，属于早先参数化版本遗留。按旧 ID 显式选择时 pytest 报（exit 4，收集期错误，非测试失败）：

```
no tests ran
ERROR: not found: ...::test_casefold_dir_variant_resolves
(no match in any of [<Module test_darwin_static_portability.py>])
```

即旧节点在当前树中不存在，是收集期的节点改名/缓存陈旧，不是产品行为失败。

### 3.3 是否存在真实产品回归

判定：**未发现**。

- 三种选择方式（普通、`--lf`、禁用缓存）下三模块均 71 passed，无 skip；
- casefold 目录/文件名解析、歧义拒绝、loose suffix 等用例在当前树全部通过；
- 缓存中其余 lastfailed 条目分属其他模块（日志解析对抗、并发锁旧 token 用例等），不在本次三模块范围内，未在本次复跑中执行，不能据本次结果判定其状态。

### 3.4 处置建议（不代改）

- 若后续在干净环境/干净克隆复跑，建议先清除 pytest 缓存（删除 `.pytest_cache/`），避免旧参数化 ID 造成 `--lf` 选择错位；
- 陈旧 lastfailed 不应作为产品回归证据；产品状态以本次三模块的实时收集与运行结果为准。

## 4. 边界与非目标

- 本次仅复核上述三个模块；未跑全量套件，未覆盖其他模块 lastfailed 条目的存活状态。
- 未修改任何源码、测试或 CI；未清理 `.pytest_cache/`（保留现场供归属 owner 判断）。
- macOS 执行状态不在本机结论内；Darwin 相关条目为静态/POSIX 核对。

## 5. 复现命令

```bash
python3 -m pytest tests/test_casefold_redteam.py \
  tests/test_darwin_static_portability.py \
  tests/test_auxiliary_loose_suffix.py -q

# 排除缓存影响的对照运行
python3 -m pytest tests/test_casefold_redteam.py \
  tests/test_darwin_static_portability.py \
  tests/test_auxiliary_loose_suffix.py -p no:cacheprovider -q
```
