# 证据脱敏器对抗红队报告（`sanitize_public_evidence.py` / 路径卫生）

> 审查对象：仓库 `uniconvert-public`；脱敏脚本 `scripts/sanitize_public_evidence.py`；既有卫生套件 `tests/test_evidence_path_hygiene.py`、`tests/test_public_path_hygiene.py`。
> 对抗用例：`tests/test_evidence_sanitizer_adversarial.py`；本报告：`docs/EVIDENCE_SANITIZER_ADVERSARIAL.md`。
> 本轮状态：脚本缺陷已修复；失败用例保持普通 `assert`，未删测试、未标 `xfail`、未 `skip`；未 commit、未动 remote、未扫描 Git 历史。
> 定向复测命令：`python -m pytest tests/test_evidence_sanitizer_adversarial.py -q`
> 本地结果（2026-12-17，Python 3.12.11，工作树当前 tip；本批修复未 commit）：**对抗套件 27 passed / 0 failed**；既有卫生套件 **13 passed / 0 failed**（`test_evidence_path_hygiene.py` 6 例 + `test_public_path_hygiene.py` 7 例）。

## 1. 目标与契约

既有套件保证跟踪证据可解析、无禁用标记、数值结论与 HEAD 基线一致、脱敏幂等。本文件沿既有套件未覆盖的对抗轴补探针，锁定以下契约：

1. **JSON 数值保真**：整数、负整数、浮点、科学计数法、布尔、null、嵌套结构在脱敏后类型与取值不变；只有字符串内的路径子串可被占位符替换。
2. **home / session 路径**：POSIX 构建机 home、workspace、agent 会话 id 被确定性占位符替换；前缀匹配必须尊重路径边界，不得吞并相邻标识符。
3. **file URI**：`file:///...` 形态在 POSIX、macOS、Windows 下均不得残留私有 home 路径；scheme 前缀保留。
4. **Windows / macOS 原生路径**：盘符、UNC 共享、`/Users/` 私有目录属于应覆盖的私有路径形态。
5. **转义 Unicode**：`\u002f` 斜杠转义、`\/` solidus 转义、双重编码 JSON 中的路径，在解码后不得残留 home / 会话标识。
6. **数值误替换风险**：科学计数法尾数、裸整数量、十六进制字面值中即使包含会话数字串，也不得被拆分改写。
7. **作用域**：只审计 `git ls-files` 跟踪的工作区证据；未跟踪 scratch 不纳入；迭代路径不重扫 Git 历史。
8. **损坏 JSON**：输入 JSON 损坏时干净报错（`EvidenceSanitizeError`），不得写出非法 JSON，原文件保持不动。

## 2. 用例清单与当前状态

| # | 用例 | 维度 | 契约 | 当前结果 |
| --- | --- | --- | --- | --- |
| A1 | `test_json_scalar_values_round_trip_unchanged` | JSON 数值保真 | 嵌套 dict/list、int/负 int/float/科学计数法/bool/null 脱敏后逐项相等 | passed |
| A2 | `test_sanitize_file_on_disk_preserves_json_scalars` | JSON 数值保真 | 落盘 JSON 经 `sanitize_file(validate_json=True)` 后可重载，标量不变 | passed |
| A3 | `test_plain_numbers_and_booleans_adjacent_to_paths_preserved` | JSON 数值保真 | 路径旁的 `n=42`、`ratio=0.987`、`ok=true` 数字与布尔保留 | passed |
| B1 | `test_posix_home_workspace_session_paths_placeholderized` | home/session | POSIX home + workspace + 会话 id 占位符化，禁用标记清零 | passed |
| B2 | `test_site_packages_path_mapped_to_placeholder` | home/session | `site-packages` 前缀映射为 `<site-packages>` | passed |
| B3 | `test_home_prefix_boundary_does_not_swallow_sibling_username` | home/session | `/home/user2/...` 不得被切成 `<home>2/...` | passed |
| B4 | `test_session_id_removed_from_sessions_path` | home/session | `.sessions/<id>/...` 中的会话数字串移除 | passed |
| C1 | `test_file_uri_posix_home_scrubbed` | file URI | POSIX `file:///home/...` 脱敏，`file://` 前缀保留 | passed |
| C2 | `test_file_uri_macos_home_scrubbed` | file URI | `file:///Users/analyst/...` 解码后无 `/Users/analyst` 残留 | passed |
| C3 | `test_file_uri_windows_drive_scrubbed` | file URI | `file:///C:/Users/analyst/...` 无 `Users/analyst` 残留 | passed |
| D1 | `test_macos_home_path_scrubbed` | macOS 路径 | `/Users/analyst/...` 私有目录占位符化 | passed |
| D2 | `test_windows_drive_and_unc_paths_scrubbed` | Windows 路径 | 盘符 `C:\Users\...` 与 UNC `\\corp-share\...` 占位符化 | passed |
| E1 | `test_double_encoded_json_inner_path_scrubbed` | 双重编码 | 外层 JSON 字符串内嵌内层 JSON，内层路径脱敏后外层仍可解析 | passed |
| E2 | `test_unicode_escape_slash_home_path_scrubbed` | 转义 Unicode | `\u002f` 转义斜杠路径解码后无 home / 会话残留 | passed |
| E3 | `test_solidus_escaped_path_scrubbed` | 转义 Unicode | `\/` solidus 转义路径解码后无 `/home/user` 残留 | passed |
| F1 | `test_scientific_mantissa_with_session_digits_preserved` | 数值误替换 | 尾数含会话数字串的科学计数法 `9.38461044007572994e2` 保持原样 | passed |
| F2 | `test_bare_integer_scalar_with_session_digits_preserved` | 数值误替换 | 裸整数标量 `count=38461044007572994` 保持原样 | passed |
| F3 | `test_hex_literal_with_session_digits_preserved` | 数值误替换 | 十六进制字面值 `0x38461044007572994` 保持原样 | passed |
| F4 | `test_numeric_json_field_equal_to_session_id_keeps_valid_json` | 数值误替换 | 数值字段等于会话 id 时，脱敏后 JSON 仍可解析且数值不变 | passed |
| G1 | `test_in_scope_files_are_all_git_tracked` | 作用域 | 纳入审计的文件全部出现在 `git ls-files` | passed |
| G2 | `test_untracked_in_scope_file_excluded_from_audit` | 作用域 | 未跟踪 scratch 文件排除在审计列表之外 | passed |
| G3 | `test_sanitizer_iteration_does_not_scan_git_history` | 作用域 | 迭代路径不含 `git log` / `rev-list` / `--all` / `git show` | passed |
| G4 | `test_tracked_in_scope_evidence_clean_and_parseable` | 作用域 | 跟踪范围内 JSON 全部可解析，无禁用标记 | passed |
| H1 | `test_tmp_scratch_path_placeholderized` | `/tmp` 规则 | `/tmp/audit_venv/bin/python` → `<scratch>/audit_venv/bin/python` | passed |
| H2 | `test_tmp_regex_does_not_rewrite_url_path_segment` | `/tmp` 规则 | URL 路径段 `example.com/tmp/foo` 不被改写成 scratch 占位符 | passed |
| H3 | `test_lowercase_sandbox_hostname_placeholderized` | 主机名 | 小写 `vefaas-ab12cd34-sandbox` → `<sandbox-host>` | passed |
| H4 | `test_sandbox_hostname_case_insensitive_match` | 主机名 | 大写主机名 `VEFAAS-AB12CD34-SANDBOX` 同样被脱敏 | passed |

## 3. 缺陷与修复（首轮红队 D-1 ~ D-7，本轮已落地）

### D-1 会话数字串跨 token 误替换（高）— 已修复

- 首轮复现：尾数 `9.38461044007572994e2` 被拆成 `9.<session-id>e2`；裸整数 `count=38461044007572994` 被改写；`0x38461044007572994` 十六进制被改写；JSON 数值字段被替换后产出非法 JSON。
- 修复：
  - JSON 走字符串值通道：先 `json.loads` 判定可解析后，只扫描 JSON 字符串字面量解码、脱敏、按需重新编码；数字、布尔、null 令牌从不被正则触碰，因此数值字段原样保留。
  - 会话 id 改为带边界的正则 `(?<![0-9A-Za-z_.:=#@])38461044007572994(?![0-9A-Za-z_.:])`，仅在路径 token 边界替换；尾数、裸整数、hex 字面值中的数字串被前后缀字符挡下。
  - 损坏 JSON 在写入前后双重校验，失败抛 `EvidenceSanitizeError`，原文件不被改写（见 §3-D-8）。

### D-2 home 前缀缺少路径边界（中）— 已修复

- 修复：`/home/user` 规则加负向先行断言 `(?![A-Za-z0-9-])`；`/home/user2/...` 整串保留，不再被切成 `<home>2/...`。

### D-3 macOS 私有路径未覆盖（中，跨平台覆盖缺口）— 已修复

- 修复：新增 `/Users/<段名>` 规则 → `<macos-home>`；覆盖裸路径与 `file:///Users/...` URI。

### D-4 Windows 路径未覆盖（中，跨平台覆盖缺口）— 已修复

- 修复：
  - 盘符用户目录反斜杠形态 `C:\Users\<name>` 与正斜杠 URI 形态 `C:/Users/<name>` → `<win-home>`；
  - UNC `\\<host>\<share>` → `<unc-share>`，主机名与共享名一并脱敏；
  - 盘符规则排在 macOS `/Users/` 规则之前，避免 `C:/Users/...` 被 macOS 匹配抢先认领；
  - 非用户目录的既有证据形态（如 `C:\Chem32\...`）不在规则范围内，保持原样。

### D-5 转义形态路径绕过匹配（高）— 已修复

- 修复：JSON 通道先解码字符串值再匹配，`\u002f` 与 `\/` 转义斜杠在解码后还原为真实分隔符；双重编码 JSON 的内层字符串按解码后的纯文本再过一遍路径规则。外层 JSON 只在字符串值真正变化时重新编码，未改动的字面量保持原字节。

### D-6 `/tmp/` 正则误伤 URL 路径段（低-中）— 已修复

- 修复：所有 `/tmp/` 规则前加主机字符负向后顾 `(?<![A-Za-z0-9.-])`；`http://example.com/tmp/foo` 中的 `tmp` 路径段保留，真实 scratch 绝对路径仍按原规则映射到 `<scratch>/...` 等占位符。

### D-7 主机名正则大小写敏感且强制 `-sandbox` 后缀（低）— 已修复

- 修复：主机名正则加 `re.IGNORECASE`，大写 `VEFAAS-...-SANDBOX` 同样匹配为 `<sandbox-host>`；`-sandbox` 后缀语义保留（现有跟踪证据均为带后缀形态）。

### D-8 损坏 JSON 报错方式（本轮补充契约）— 已修复

- `sanitize_file` 在脱敏前校验输入 JSON；输入损坏或脱敏结果无法解析时抛 `EvidenceSanitizeError`，CLI 打印干净诊断并以退出码 2 返回，不写回非法 JSON，原文件保持不动。

## 4. 已通过的守卫（当前实现与契约一致）

- **数值保真**：常规 JSON 标量（int / 负 int / float / 科学计数法 / bool / null / 嵌套结构）与路径旁的普通数字、布尔值均原样保留（A1–A3）。
- **POSIX home/session**：workspace 仓库前缀、`.sessions/<id>`、`site-packages` 路径映射正确，禁用标记清零（B1、B2、B4）。
- **POSIX file URI**：`file:///home/...` 脱敏后 scheme 保留、标记清零（C1）。
- **双重编码 JSON**：内层字符串中的路径被替换，外层 JSON 仍可解析（E1）。
- **作用域**：审计列表与 `git ls-files` 跟踪集合一致；未跟踪 scratch 被排除；迭代脚本不含历史扫描命令（G1–G3）；跟踪范围内 JSON 全部可解析、无禁用标记（G4）。
- **小写主机名、常规 `/tmp` scratch、大写主机名、URL `tmp` 段**：均命中既定规则（H1–H4）。
- **幂等与无 churn**：对当前跟踪证据再次运行脱敏，文本与替换计数为 0，未产生字节改动；合成样本二次运行结果不变。

## 5. 边界与既有套件关系

- 本文件不重复 `test_evidence_path_hygiene.py` 的 HEAD 基线数值比对、幂等性和全量标记扫描；那些仍属既有套件职责。本文件以合成样本做对抗探针，仅在 G4 保留一条跟踪证据可解析 / 无标记的收口守卫。
- 既有套件本轮 13 例全部通过：`test_numeric_values_and_conclusions_match_head_baseline` 与 HEAD 基线键集 / 数值 / 结论一致，先前的工作区键集差异已不存在。
- 未跟踪 scratch（如 `artifacts/verification/integration_manifest.json` 等）按设计不纳入脱敏与审计；它们不会出现在 `iter_in_scope_files()` 结果中。
- 未验证项：真实 macOS / Windows 采集机上捕获的路径形态（本沙箱为 Linux 单视图）；URL 编码、多层转义在真实证据中的出现频率；无 `-sandbox` 后缀的主机名在历史证据中的实际占比。

## 6. 复测与后续

- 定向复跑：`python -m pytest tests/test_evidence_sanitizer_adversarial.py -q`。
- 全量卫生复跑：`python -m pytest tests/test_evidence_sanitizer_adversarial.py tests/test_evidence_path_hygiene.py tests/test_public_path_hygiene.py -q`（本轮 40 passed）。
- 修复实现位于 `scripts/sanitize_public_evidence.py`；新增占位符 `<macos-home>`、`<win-home>`、`<unc-share>`；新增异常 `EvidenceSanitizeError`。
- 失败用例保持普通 `assert`，未使用 `xfail`；本轮未 commit，未扫描 Git 历史，`src/` 与 owner 测试未作修改。
