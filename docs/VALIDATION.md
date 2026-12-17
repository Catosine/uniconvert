# 真实样本端到端黄金验证（real-sample golden tests）

- 验证日期：2026-12-17
- 仓库：`agilent-raw`（`/home/user/Doubao/chats/38461044007572994/agilent-raw`）
- 归属文件：`tests/test_real_samples.py`、`tests/golden_manifest.json`、本报告 `docs/VALIDATION.md`；证据日志 `docs/evidence/validation_real_samples_20261217.log`
- 合同基准：`INTERFACE_CONTRACT.md` —— Python 3.10+，Linux/macOS，公开 Python API，NumPy 1.26+，不执行下载的厂商二进制。

## 1. 分区与边界

本分区只负责**可复现的样本定位/校验与 pytest 集成断言**，不实现读器/写器/转换内核（归集成者与各读器 agent）。

- 样本研究 Agent 提供真实样本绝对路径；本测试独立复核代码与断言。
- 参考实现只读引用：`rainbow-api 1.10.0`（独立 oracle）、`openaraw 2.0.0`（状态对照）、`.research/OpenARaw` 源码与 `artifacts/samples/rainbow-src`；不修改这些目录中的任何文件。
- 仓库内只允许小体积回归副本（`tests/fixtures/`，归集成者按 `tests/fixtures/README.md` 管理）；大样本与外部 bundle 不进入 git，通过环境变量指向仓库外路径。
- 本文件**不**用合成谱冒充真实样本：`tests/fixtures` 之外没有任何在测试内构造的 m/z/强度数组充当“真实采集”。

## 2. 复现方式

```bash
# 默认：仓库内回归副本 tests/fixtures/；仓库外样本目录由
# AGILENT_RAW_SAMPLE_ROOT 或单样本环境变量显式指向。manifest 的
# sample_root_default 是仓库相对路径，相对仓库根解析，不依赖调用者 CWD。
python3 -m pytest tests/test_real_samples.py -v

# 指向仓库外样本目录
AGILENT_RAW_SAMPLE_ROOT=/path/to/inputs python3 -m pytest tests/test_real_samples.py

# 纳入默认关闭的大体积/次要样本（green.D，约 39 MB）
AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 python3 -m pytest tests/test_real_samples.py

# 显式关闭全部真实样本测试
AGILENT_RAW_RUN_REAL=0 python3 -m pytest tests/test_real_samples.py
```

### 环境变量

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `AGILENT_RAW_SAMPLE_ROOT` | 仓库外样本 bundle 根目录，显式配置 | 未设置时回退仓库相对 `tests/fixtures`（相对仓库根解析，不依赖调用者 CWD） |
| `AGILENT_RAW_SAMPLE_<SAMPLE_ID>` | 单 bundle 绝对路径覆盖（id 小写，`-` → `_`） | 无 |
| `AGILENT_RAW_SAMPLE_CACHE` | 下载缓存目录（仓库外） | `~/.cache/agilent-raw-samples` |
| `AGILENT_RAW_SAMPLE_DOWNLOAD` | `1` 时允许按 manifest URL 下载；否则缺样本即 skip | 关闭 |
| `AGILENT_RAW_SAMPLE_INCLUDE_ALL` | `1` 时运行 `default: false` 的大/次要 bundle | 关闭 |
| `AGILENT_RAW_RUN_REAL` | `0/false/no` 跳过全部真实样本测试 | 运行 |

路径解析优先级：单样本环境变量 → 仓库内 `tests/fixtures/<目录>` 副本 → `AGILENT_RAW_SAMPLE_ROOT/<目录>`；均未配置时，manifest 默认根（`tests/fixtures`）相对仓库根解析。

## 3. 断言契约

对每个 manifest 中的 MS recording，在 reader 上下文管理器**内部**取完谱图、色谱图与元数据后再断言：

1. **扫描数**：与参考 `n_scans` 精确相等。
2. **RT 单位与顺序**：`retention_time` 为秒、有限、非负；全流程单调非降；首末 RT 与参考（分钟 × 60）在 `rt_sec_atol=0.05 s` 内一致。
3. **首峰**：首帧第一个非零峰的 m/z 与强度在容差内一致（容差见 manifest `tolerances`）。
4. **TIC**：逐帧强度求和；最大 TIC、TIC 总和、TIC 最大帧索引与参考一致（强度相对容差 0.05）。
5. **数组形状**：m/z 与强度等长、一维、有限；不做通用非负断言（见 §6.3）。
6. **色谱图**：时间/强度等长、有限、非负、单调；TIC 通道点数属于允许的通道计数集合（混合模式 bundle 每通道一条 TIC）。
7. **mzML 回读**：`convert(..., output_format="mzML")` 写出后，用标准库 XML 回读谱图数、RT、TIC，与直接读取结果比对。
8. **混合模式覆盖**：多 recording bundle 断言目录总扫描数 = 各通道参考之和；按元数据选择器拆分后逐通道比对；覆盖守卫保证每一帧都被某个选择器命中，不丢通道。
9. **后端状态守卫**：manifest 中 OpenARaw `fails` 的条目必须带失败细节，绝不标记为通过；manifest 不得指向仓库内合成 fixture 目录。

### Skip 规则（明确原因，不静默放过）

- 样本目录/文件缺失：skip，提示设置根目录或单样本环境变量；
- 项目 `agilent_raw` 不可导入：skip；
- 读器抛出 `DependencyError`（缺可选依赖）：skip；
- 参考值不可得（依赖阻塞）：skip；
- 非默认大样本：skip，提示 `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1`。

## 4. 样本清单与参考证据

参考值由独立 oracle `rainbow-api 1.10.0 @ 64d45b0` 在 2026-12-17 实读捕获；OpenARaw 2.0.0 状态由本机绑定实测记录。扫描数为参考 MS recording 帧数。

| Sample ID | 族 | 默认 | 回读 | Recording（扫描数） | rainbow | OpenARaw |
| --- | --- | --- | --- | --- | --- | --- |
| `orange-chemstation-ms` | ChemStation | 是 | 是 | `MSD1.MS`（469） | parsed | unsupported_format（OpenARaw 只支持 AcqData） |
| `yellow-chemstation-gc-ms` | ChemStation | 是 | 否 | `data.ms` Scan（1307）；`dataSim.ms` SIM（1309）；目录合计 2616 | parsed | fails（AcqData 副本 stride 无法确定） |
| `green-chemstation-multi-ms` | ChemStation | 否 | 否 | `MSD1..4.MS`（147192 / 147217 / 147251 / 146020） | parsed | unsupported_format |
| `amber-masshunter-profile` | MassHunter AcqData | 是 | 是 | `MSProfile.bin`（500） | parsed | fails（stride 96000） |
| `cyan-masshunter-profile` | MassHunter AcqData | 是 | 否 | `MSProfile.bin`（3） | parsed | fails（stride 576） |
| `magenta-masshunter-profile` | MassHunter AcqData | 是 | 否 | `MSProfile.bin`（3） | parsed | fails（LZF invalid back reference，scanId 195402） |
| `silver-masshunter-icpms` | MassHunter AcqData | 是 | 否 | `MSProfile.bin`（1861） | parsed | fails（stride 253096） |
| `copper-masshunter-centroid` | MassHunter AcqData | 否 | 否 | 无参考（依赖阻塞） | blocked_dependency（缺 `python-lzf`） | fails（stride 1024） |
| `gold-masshunter-centroid` | MassHunter AcqData | 否 | 否 | 无参考（依赖阻塞） | blocked_dependency（缺 `python-lzf`） | fails（stride 768） |
| `bronze-masshunter-dad` | MassHunter AcqData | 否 | 否 | 无 MS（DAD UV） | parsed（no MS） | fails（I/O error，无 MS 文件） |
| `brown-chemstation-uv` | ChemStation | 否 | 否 | 无 MS（UV） | parsed（no MS） | unsupported_format |
| `pink-chemstation-uv` | ChemStation | 否 | 否 | 无 MS（UV） | parsed（no MS） | unsupported_format |
| `red-chemstation-uv-cad` | ChemStation | 否 | 否 | 无 MS（UV/CAD） | parsed（no MS） | unsupported_format |

非 MS bundle（bronze/brown/pink/red）列入 manifest 仅作覆盖记录，不在本分区产生 MS 断言；色谱/UV 读器覆盖归对应读器 agent。

## 5. 实测结果（2026-12-17，Linux，Python 3.12.11）

证据日志：`docs/evidence/validation_real_samples_20261217.log`。

默认样本根目录下：

```
11 passed, 4 skipped in 18.27s
```

- 通过：orange（含 mzML 回读）、yellow Scan、yellow SIM、amber（含 mzML 回读）、cyan、magenta、silver、manifest 后端守卫、rainbow oracle 快照复核。
- 跳过：green 四个 recording（非默认大样本）。

缺样本场景（`AGILENT_RAW_SAMPLE_ROOT=/nonexistent-root`）：orange/amber 走仓库内 fixture 副本通过；yellow×2、cyan、magenta、silver 明确 skip（“sample … not present and no manifest source URL configured”）；green 仍按非默认 skip。结果：`6 passed, 9 skipped`。

显式关闭（`AGILENT_RAW_RUN_REAL=0`）：11 个样本测试 skip；两个静态/守卫测试不依赖样本数据，保持通过。

### 已核对的关键事实

- yellow 目录流 2616 = 1307 Scan（`monitoring=False`, `scan_type=Scan`）+ 1309 SIM（`monitoring=True`, `scan_type=SIM`），是两类采集模式交织，**不是重复帧**；选择器两类条件同时匹配，覆盖守卫确认 2616 帧全部归属。
- orange 首峰：ChemStation 原始 0.05 Da 网格解码为 **m/z 150.2，强度 3083**；rainbow 快照中的 150.0 是其名义 1 Da 分箱标签，分箱差异已在 manifest 注明，未为迁就旧参考重新分箱或截精度。
- amber/cyan/magenta 的色谱图在 `reader.close()` 之前读取；关闭后不再触碰 reader。
- silver 三个负值（见 §6.3）逐点保真。
- committed fixture 副本（orange/amber/copper/gold）文件 sha256 与 manifest 记录逐一核对一致。

## 6. 科学判断与依据

### 6.1 orange 首峰 m/z：150.2（非 150.0）

真实二进制证据来自解码后的 `MSD1.MS`：首帧按升序排列前三峰为 150.2 / 151.1 / 151.3，强度 3083 / 2310 / 2133。rainbow 默认 1 Da 名义分箱把该峰记到 150.0 列。manifest `first_scan_nonzero_peak` 采用二进制证据值，并保留 `rainbow_bin_label=150.0` 与分箱说明。

### 6.2 yellow Scan/SIM 分通道

`data.ms` 为 Scan 模式（`scan_method=1`，`monitoring=False`），`dataSim.ms` 为 SIM 模式（`monitoring=True`）。目录打开时两类帧交织在同一流中；测试用元数据选择器拆分，分别对照各自参考，目录总数另作 2616 断言。读器侧混合 AcqData 优先级由路由 agent 修复（对应 BLOCKERS B09/B10）。

### 6.3 silver 强度 -1：原始基线/噪声负值，不裁剪、不丢帧

直接 rainbow `MSProfile.bin` 矩阵复核：仅 scan 174、177、178 各有一个 `m/z=12.0, intensity=-1.0`，矩阵最大元素 159125840.64。该负值存在于原始解码结果中，不是读器引入的错乱；**目前没有厂商文档证据表明 -1 是缺失值码**。因此：

- 模型允许有限负强度，测试不做通用非负断言；
- 不 clip、不置零、不删除对应扫描；
- 专门断言这三个负值逐点保真（m/z 12.0，强度 -1.0，精确相等）。

若后续厂商证据证明 -1 为缺失码，需回此修订该判断与断言。

### 6.4 后端状态对照（不作为通过证据）

OpenARaw 状态为本机绑定实测记录：MassHunter 样本中 amber/copper/cyan/gold/silver/yellow 报 stride 无法确定，magenta 报 LZF 无效回退；ChemStation 目录对 OpenARaw 属不支持格式。这些条目在 manifest 中标 `fails` / `unsupported_format` 并附细节，测试只把它们作为对照，**不**当作项目读器已通过的证据。

## 7. Manifest 结构（`tests/golden_manifest.json`）

```jsonc
{
  "schema_version": "1.0",
  "sample_root_default": "tests/fixtures",
  "sample_root_default_resolution": "relative_to_repo_root",
  "provenance": { "repo_url": "...", "commit": "64d45b0…", "license": "…", "caveats": ["…"] },
  "samples": [{
    "id": "…", "directory": "…", "family": "chemstation | masshunter_acqdata",
    "default": true, "roundtrip": true,
    "bundle_reference": { "n_scans_total": 2616, "rt_min_first": …, "rt_min_last": … },
    "ms_recordings": [{
      "name": "data.ms",
      "selector": { "all_of": { "scan_type": "Scan", "monitoring": false } },
      "reference": {
        "n_scans": 1307, "rt_min_first": …, "rt_min_last": …,
        "tic_max": …, "tic_max_scan_index": …, "tic_total": …,
        "first_scan_nonzero_peak": { "mz": …, "intensity": … },
        "negative_peaks": [{ "scan_index": 174, "mz": 12.0, "intensity": -1.0 }],
        "mz_axis": "shared_mz | per_scan_mz",
        "tolerances": { "scan_count": "exact", "rt_sec_atol": 0.05,
                        "mz_atol_da": …, "mz_rtol": 2e-5, "intensity_rtol": 0.05 }
      }
    }],
    "backend_status": {
      "rainbow":  { "status": "parsed | blocked_dependency | no_ms | error", "detail": "…" },
      "openaraw": { "status": "parsed | fails | unsupported_format", "detail": "…" }
    },
    "files": { "<relative path>": { "sha256": "…", "size": … } }
  }]
}
```

- `selector` 为 `null` 表示整个目录流即该 recording；多通道 bundle 用 `all_of` 元数据条件拆分。
- `files` 记录 bundle 内各文件 sha256/大小；副本缺失视为 bundle 不完整（skip），哈希不一致为硬失败。
- 下载字段 `source.url` / `source.sha256` 预留；当前 manifest 未配置公网直链，样本经路径/副本解析。

## 8. 阻塞与未完成项

| 项 | 状态 | 说明 |
| --- | --- | --- |
| copper.D / gold.D 独立数值真值 | 未覆盖 | 适配器与 rainbow 的 same-backend 透明度和 mzML 回读已通过，但没有厂商独立数值参考；不得外推为仪器科学正确性。 |
| green.D 大 bundle | 扩展已执行 | 默认套件 4 项按非默认规则 skip；`AGILENT_RAW_SAMPLE_INCLUDE_ALL=1` 扩展为 15 passed / 0 skipped，green 四 SIM/monitoring 通道合计 587,680 条。 |
| 真实样本下载 | opt-in | 4 个小型 fixture 由 `scripts/fetch_rainbow_fixtures.py` 按固定 commit + SHA-256 下载；完整外部语料通过 `AGILENT_RAW_SAMPLE_ROOT` 定位。 |
| fixture 数据公开历史 | B34 未关闭 | 分支 tip 已移除权利未决数据和派生信号；全部公开历史清理及 clean-clone 下载复验仍由主维护者完成。 |
| macOS 执行 | 未验证 | 本证据全部来自 Linux 沙箱；macOS 行为未执行。 |
| -1 缺失码判定 | 证据不足 | 无厂商规范表明 silver 的 -1 是缺失值码；厂商 CSV 佐证这些原始值应保留，后续取得规范需复核。 |
| 全量套件联动 | 0 failed | 最终 Linux 默认全套：942 passed / 0 failed / 5 skipped / 0 xfailed / 0 xpassed，稳定日志为 `logs/acceptance_full_suite_20261217.log`。 |
| 通道元数据键 G3 | 已闭合 | `source_file` / `native_file` 别名已统一，green/yellow 选择器按来源文件与 Scan/SIM 语义精确筛选。 |
| 过滤视图色谱图 G4 | 已闭合 | TIC 视图随谱流过滤，每通道点数对应该通道帧数；不再拿整流扫描数套单通道 TIC。 |

## 9. 证据边界

- 通过的断言只覆盖清单内这些 bundle 的仪器/固件变体；样本多为真实采集的切片或 m/z 窗口（见 manifest `provenance.caveats`），不代表全格式覆盖。
- oracle 快照捕获于指定 rainbow commit；上游 fixture 若变更，`test_rainbow_oracle_matches_manifest_snapshot` 会以扫描数/RT 漂移暴露快照过期。
- 本测试不执行任何厂商 DLL/SDK/可执行文件；读取的仅是数据二进制与 XML 伴随文件。
