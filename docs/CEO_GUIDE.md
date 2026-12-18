# UniConvert 一页指南（负责人视图）

**定位**：本地离线的 Agilent 采集文件读取与格式转换工具（Alpha）。界面在本机完成转换，
不上传样本与产物；当前面向 ChemStation / MassHunter 采集与色谱通道，输出 mzML、
MS1/MS2、MGF、MSP、CSV 与 ABF1。

## 体验验收清单

按下列路径在一台装好依赖的机器上走通，即视为界面体验本轮可验收：

- [ ] 安装：`pip install '.[ui]'` 成功；缺少界面依赖时给出明确安装提示而非报错栈。
- [ ] 启动：`uniconvert-ui`（或 `python -m uniconvert.ui.app`）打开主窗口。
- [ ] 加样本：拖入文件/目录，或用按钮选择；中文路径与空格路径可正常入队。
- [ ] 选格式与输出：选择输出格式、输出目录与格式选项；目标已存在且未勾选覆盖时明确提示。
- [ ] 开始与进度：点击开始后看到排队/读取/转换/写出状态、计数、耗时；总数不可信时显示待定，无虚假百分比。
- [ ] 结果：成功后可打开产物或在文件夹中定位；失败任务显示错误类别与消息，可重试。
- [ ] 反馈：右上角"反馈"可生成本地诊断 ZIP，清单可见，包内不含样本、产物与源码。
- [ ] 离线：全程无网络上传动作；样本与产物只出现在本机选定位置。

## 平台真实状态（不要对外夸大）

- 当前优先交付 macOS，并保留 Windows / Linux 的源码启动与打包路径；三者不能混同为“均已实测”。
- 目前只在 **Linux x86_64** 上做过源码导入、CLI 冒烟与离屏（offscreen）真实主窗口启动；
  macOS 与 Windows 尚未在真机上运行验证。离屏截图只能证明 Linux 离屏渲染，**不能**读作
  macOS 或任意桌面环境通过。
- 仓库内**没有**任何预编译下载包（无 `.app` / `.dmg` / `.exe` / `.msi` / `.deb` / `.AppImage`）。
- 可选后端（OpenARaw / Rainbow / LZF）的架构可用性以平台矩阵为准；wheel 存在不等于已在该平台验证运行。

## 性能口径（未做对照）

- 仓库不附带任何实测 MSConvert 对照数字，也没有历史基准报告。**不得宣称速度超过 MSConvert
  或任何同类工具**；任何"更快/更慢"结论都必须来自按性能协议在同机、同样本、同格式下跑出的
  对照报告。协议与无对照规则见 [PERFORMANCE.md](PERFORMANCE.md)。
- 界面速度/ETA 只反映当前任务的计数与墙钟耗时；不可信分母时不给出百分比与 ETA。

## 为什么暂时没有 `.app` / `.dmg`

- PyInstaller 不是交叉编译器：`.app` / `.dmg` 必须在真实 macOS 主机上构建，Linux 环境产不出、
  也无法验证 macOS 包。
- v1 规划仅为 arm64-native onedir；universal2 不在 v1 范围（Rainbow 无 macOS x86_64 切片，
  NumPy/OpenARaw 为薄 wheel，LZF 仅 sdist）。
- 未签名、未公证的包可能被 Gatekeeper 拦截，不适合直接公开分发；正式发布还需要
  Developer ID 签名、硬化运行时、公证与 staple，这些条件当前均未 provisioning。
- 打包脚本与边界见 [PLATFORMS.md](PLATFORMS.md) 与 [RELEASE.md](RELEASE.md)。

## 下一步（按依赖顺序）

1. 在 macOS 真机完成构建、启动、原生拖放与文件对话框验证，随后在 Windows 真机做同类验证。
2. 按性能协议在授权样本上跑同机 MSConvert 对照，再决定是否给出任何速度表述。
3. 签名/公证流程与分发渠道落地后，再发布预编译包。

界面功能、日志与反馈条目详见 [UI.md](UI.md)；架构分层见 [ARCHITECTURE.md](ARCHITECTURE.md)。
