# 性能测量协议

本文描述 `tools/compare_performance.py` 所实现的、可复现的 UniConvert 与
MSConvert（ProteoWizard `msconvert`）性能对照口径。工具只负责按同一协议
采集数字；结论是否成立取决于样本、硬件和环境是否与本协议一致。

## 目标

- 在**同一台机器、同一批输入样本、同一种输出格式**下比较两个工具；
  当前只比较共同支持的 **mzML**，其他格式不纳入对照。
- 固定同一套**精度与压缩**（32/64 位浮点、zlib/不压缩），分别转发给
  两个工具；每一轮的完整命令行都记入报告，便于核对标志位是否等价。
- 把**只读解码**（打开采集、流式遍历谱图、不写文件）与**读+写转换**
  （完整产出 mzML）分开测量，避免把写出成本混进解码成本。
- 每一轮重复多次，报告**中位数**耗时、谱图/秒、点数/秒；并发数作为显式
  参数记录，不把单线程实现包装成并行。
- 先做**正确性校验**再采信速度：返回码、产物是否存在、mzML 是否可解析、
  谱图计数是否与源一致。任何一轮跳过写出或丢失谱图都会被标为无效，不
  进入中位数；不为速度降低数据完整性。

## 测量口径

| 项目 | 口径 |
| --- | --- |
| 输入 | 命令行给出的采集目录或文件；输入字节数递归统计 |
| 输出格式 | 仅 mzML；两个工具写同一格式 |
| 精度 | `--precision 32\|64`，转发为 UniConvert writer 选项与 MSConvert `--32/--64` |
| 压缩 | `--compression zlib\|none`，转发为 UniConvert writer 选项与 MSConvert `--zlib/--nocompress` |
| 并发 | `--concurrency N`；UniConvert 核心流程为单进程单线程，记录值不代表并行度；MSConvert 映射为 `--threads N` |
| 轮次 | `--rounds N`（默认 3）；指标取有效轮次的中位数 |
| 模式 | `read-write`（默认）、`read-only`、`both` |
| 计时 | 每一轮用 `time.perf_counter()` 包住一次独立进程调用 |
| 点数 | 谱图 `defaultArrayLength` 之和；为结构计数，不解码 base64 数组做数值核对 |

### 记录的环境与运行条件

报告 `environment` / `protocol` 段固定记录：Python 版本与解释器路径、
操作系统与平台、机器架构、CPU 数量、物理内存（读不到则为 `null`）、
UniConvert 版本、输入字节数、输出字节数、并发数、轮次、精度、压缩、
缓存标签、每轮命令行。结果按输入样本分组，每个样本各自带 `read_only` /
`read_write` 汇总与该样本的 `comparison` 块；倍率只附在对应样本上，不跨
样本合并。

## 缓存标签（诚实性约束）

缓存状态只能按**实际做过的操作**标注，禁止把未完成的 drop caches 写成
冷缓存：

| 标签 | 含义 |
| --- | --- |
| `warm-page-cache` | 各轮背靠背运行，OS 页缓存大概率处于温热状态；不主动清缓存 |
| `cold-process` | 每一轮都是全新 OS 进程（计入解释器启动、导入、地址空间冷启动），但**页缓存没有被清空** |
| `cold-page-cache` | 仅当 drop caches 真正写入成功时使用；Linux 下写 `/proc/sys/vm/drop_caches` 为 `3`，需要 root / `CAP_SYS_ADMIN` |

`--drop-caches` 请求清缓存但失败（权限不足、非 Linux、procfs 不可写）时，
标签**降级为 `cold-process`**，并在 `drop_caches` 记录里写明尝试与失败
原因；报告不会出现 `cold-page-cache` 字样。

## 正确性校验

每一轮记录 `correctness` 块：

- 返回码；超时或启动失败显式标记；
- 产物是否存在、产物字节数；
- mzML 是否可被标准库 XML 解析；
- 产物谱图计数、点数；
- 源谱图计数与产物谱图计数是否一致（`spectra_match`）。

`read-only` 轮次不写产物，校验返回码与解析出的谱图/点数计数；其计数
同时作为输入清单在计时之外先跑一遍，供写轮次做源/产物比对。

## 无对照（no-comparison）规则

出现以下任一情况，报告 `comparison.status` 为 `no-comparison`，**不输出
倍率、不写“更快”结论**：

- 未提供 `--msconvert`；
- 路径不存在、不可执行或探针无法启动；
- 某一方没有有效轮次；
- 没有可用于比值的有效吞吐数字。

对照成立时，比值也只是所录输入与环境下的描述性中位数（如
`elapsed_msconvert_over_uniconvert`、`spectra_per_second_uniconvert_over_msconvert`），
不是通用速度断言。

## 输出与数据安全

- 默认**不生成报告文件**，只在终端打印摘要；需要落盘时用 `--output PATH`
  指定。
- 工具**不读取历史报告**；每次运行只产出本次结果。
- 临时产物写到系统临时目录或 `--workdir` 指定位置；报告路径与临时目录
  若解析到本仓库 checkout 内部，工具拒绝写入。仓库 `artifacts/` 不被本
  工具使用。
- 结果 JSON 应保存在仓库之外；不要把基准结果提交进版本库。

## 用法示例

只跑 UniConvert 基线（无 MSConvert，`no-comparison`）：

```bash
PYTHONPATH=src python tools/compare_performance.py tests/fixtures/copper.D \
  --rounds 3 --mode both --precision 64 --compression zlib \
  --output /tmp/uniconvert-baseline.json
```

提供 MSConvert 做同机对照：

```bash
PYTHONPATH=src python tools/compare_performance.py /path/to/sample.d \
  --msconvert /path/to/msconvert --concurrency 4 \
  --precision 64 --compression zlib --rounds 5 \
  --output /tmp/perf-compare.json
```

## 未完成的边界

- 本仓库**不附带任何实测 MSConvert 对照数字**；仓库内也没有历史基准
  harness 或报告可供读取。任何“UniConvert 比 MSConvert 快/慢”的说法都
  必须来自按本协议在同一环境下跑出的对照报告。
- MSConvert 命令行标志（精度、压缩、线程）与 UniConvert writer 选项的
  等价性是尽力而为的映射；报告保留完整命令行，标志语义不一致时以命令
  行为准。
- 点数是 `defaultArrayLength` 的结构计数，不做峰强度/m/z 的数值级逐点
  核对；数值级一致性属于独立校验层，不在本性能协议内。
- `read-only` 模式不产出 mzML，因此没有产物字节数与写盘成本。
- 不同硬件、OS、Python 版本、样本量级之间的数字不能直接横向比较；
  跨环境对照必须连同 `environment` 段一起看。
- 物理内存、CPU 等硬件字段读不到时记 `null`，不推测。
- 工具仅用 Python 标准库；不依赖 pymzML/pyteomics 等参考解析器。
