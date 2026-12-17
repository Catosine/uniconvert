# MS2 activation / collision-energy 独立语义红队

日期：2026-12-18  
范围：合成 Spectrum、mzML writer、rainbow/OpenARaw 字段映射；**不是实际 Agilent 碎裂 MS/MS 科学验证**。

## 结论

红队发现两类“XML 看似有字段、语义却不正确”的缺陷，已按普通失败测试复现并修复：

1. `MS:1000133` 的 accession 虽被写出，名称却错误地写成父术语 `dissociation method`，而不是 PSI-MS 规定的 `collision-induced dissociation`。
2. `MS:1000045`（collision energy）在 PSI-MS 中通过 `has_units UO:0000266` 明确关联 electronvolt；旧 writer 对来源单位未知的数值也直接写该标准 CV，且不写单位，可能把 NCE 或未知单位误读为 eV。

规范来源：[HUPO-PSI psi-ms.obo](https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo)。

## 修复前普通失败

`tests/test_ms2_activation_semantics_redteam.py` 首轮为 **5 failed / 0 passed**，分别锁定：

- CID accession 的名称不等于精确 PSI-MS 名称；
- 未知 `MS:*` activation accession 未报错而被错误命名；
- 无单位碰撞能被写成标准 `MS:1000045`；
- 模型没有 `collision_energy_unit`；
- 非 eV 单位无法显式保留。

原始记录：主项目目录 `ms2_activation_semantics_redteam_before.log`。

## 当前契约

- 模型新增可选 `collision_energy_unit`，要求非空字符串或 `None`；不会从数值猜测单位。
- rainbow 从扫描表映射 `collision_energy_unit`；OpenARaw 从 precursor 或首个 collision-energy 记录的 `unit` / `unit_name` 映射。
- 已知的 `MS:1000133` 写为精确名称 `collision-induced dissociation`。
- 未知 PSI-MS activation accession 抛出 `FormatError`，不再编造通用名称；原生非 accession 标签仍保留为 `userParam`。
- 仅当单位显式为 `eV`、`electronvolt` 或 `electron volt` 时，写 `MS:1000045` 并携带 `unitAccession="UO:0000266"`、`unitName="electronvolt"`。
- 单位未知或非 eV 时，不写标准 eV CV；改用两个明确的扩展 `userParam`：`source collision energy` 与 `source collision energy unit`，单位未知时值为 `unknown`。这是一项方言边界，不声称下游会把它们识别为标准碰撞能。

## 验证

- 修复后 MS2 新红队、原 precursor 契约、claims guard、mzML writer 与核心 API 定向回归：**123 passed / 0 failed**。
- pyteomics 独立回读继续验证显式 eV 合成记录的 precursor、isolation、charge 和 collision energy；原始 XML 另由新红队核对 CID 精确名称与 UO 单位。
- 未知/非 eV 分支只验证来源值和单位字符串未丢失，不把它们计为标准 collision-energy 回读。

完整套件结果以本修复提交对应的干净 worktree 日志和 JUnit 为准；定向通过不等于真实碎裂样本、macOS 或全部 CEO 验收完成。
