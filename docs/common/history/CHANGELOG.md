# 更新历史

本页记录产品行为变化、升级方式和验收边界；发布状态与构建成功分开记录。
浏览器扩展版本可独立于 Python 包版本。本次发布进度见 [1.0.4 记录](release-1.0.4.md)，上一版见 [1.0.3](release-1.0.3.md)，此前发布验证见 [1.0.2](release-1.0.2.md)、[1.0.1](release-1.0.1.md)、[1.0.0](release-1.0.0.md)、[0.4.21](release-0.4.21.md)，
先前的更新提醒修复见 [0.4.14 测试记录](release-0.4.14.md)。

## 1.0.4 — 2026-12-30（PyPI / GitHub Release / 官网已发布，扩展 1.0.1 待审核）

- 新增操作录制命令 `saygo record {start,stop,status,list,from-task,convert}` 与双模式/混合回放命令 `saygo replay <file> [--mode tree|image|hybrid]`：录制经由 `saygo device` / `saygo task` 派发的操作、高 DPI 标记裁剪图与控件定位特征，编译为无原始坐标的 `version: 2` `.locator.json`（保留 `locator.tree` / `locator.image` 与 `element_check`）以及通过 `gherkin.parse_feature` 校验的中文视觉 BDD `.feature` / `.md` 用例。
- 密码框输入、`.env` / `_accounts.json` 凭据与邮箱落盘前自动脱敏为 `${PASSWORD}` / `${EMAIL}`；被拒绝动作不入有效步骤，`needs_review` 动作隔离待 `resolve` 核对；`saygo workflow` 保持严格 `version: 1` 校验。
- Windows 平台（`windows_runner.ps1` / `desktop_win.py`）新增 UIA + MSAA 融合与 Win32 密码框检测、纯数字句柄 `AutomationId` 过滤及最内层业务容器消歧；浏览器平台新增共享 DOM 定位（`browser_dom_locator.py`），同步接入 **Saygo Browser 扩展 `1.0.1`**、Playwright CDP 与 Selenium（支持 Shadow DOM、密码框与 `<canvas>` 识别、DFS 语义文本优先的容器消歧与视口外滚动定位），并更新 `https://saygo.work/privacy.html` 披露隔离定位操作。
- 真实 Windows 11 x64 交互桌面会话已完成 WinForms、Google Chrome 159（Playwright CDP）与 Chromium 161（真实加载 `extensions/saygo-browser` 扩展）零 Mock 端到端录制/编译/跨尺寸重排回放验收；标签 `v1.0.4` 指向 `90b5375`，[PyPI 1.0.4](https://pypi.org/project/saygo-agent-control/1.0.4/)、[GitHub Release v1.0.4](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.4) 与官网隐私页均已公开核对摘要，浏览器扩展 `1.0.1` 已上传并处于 Chrome Web Store `PENDING_REVIEW`（正式分发仍为 `1.0.0` / 100%）。macOS/Android/iOS 元素树定位与原生桌面安装包不在本轮验收/发布范围；完整证据与限制见[本版记录](release-1.0.4.md)。

## 1.0.3 — 2026-12-18（PyPI / GitHub Release / 官网已发布）

- 原生支持 Google Antigravity（`agy` CLI / App / IDE）：新增 `plugins/saygo-device/.antigravity-plugin/plugin.json` 与 `mcp_config.json`，安装器与 `saygo setup` 新增 `--client agy`（兼容别名 `antigravity`，纳入 `auto`/`all`），安装至 `~/.gemini/config/plugins/saygo-device` 并仅在 `~/.gemini/antigravity-cli/settings.json` 中追加 `mcp(saygo-device_saygo/*)` 与 `mcp(saygo/*)` 授权；开发安装 `install_development.py` 同步配置项目级 `.agents/mcp_config.json` 与 `.agents/skills/device/SKILL.md`。
- 官网（`https://saygo.work/`）兼容工具栏与快速接入切换器新增 **Antigravity**（`--client agy`），同步更新中英文文案与小屏换行样式。
- 打包 `tests/_template` 公共模板进发布包（`saygo/_target_template`），将 `saygo new/list/run/probes` 与 MCP 发现改为按当前工作区动态解析 `tests/` 并加强 `--force` 安全替换；补充 Qoder CLI 细粒度 `/allow Bash(saygo ...)` 授权说明。
- 标签 `v1.0.3` 指向 `eeffaba`；[PyPI 1.0.3](https://pypi.org/project/saygo-agent-control/1.0.3/)、[GitHub Release v1.0.3](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.3) 与官网部署均已公开下载并核对摘要，本机真实 `agy` CLI 零 Mock 闭环与线上 `install.sh --client agy` 实装均已通过，浏览器扩展保持 `1.0.0`。完整证据与边界见[本版记录](release-1.0.3.md)。

## 1.0.2 — 2026-12-08（PyPI / GitHub Release / 官网已发布）

- 修复全局或 PEP 668 受管 Python（如 macOS Homebrew Python、Windows 全局 Python）执行 `saygo setup` 时无条件运行 `pip install` 报错并绑定全局解释器的问题：检测到非虚拟环境时自动建立独立托管 `venv`，不修改或绑定全局 Python。
- 虚拟环境（`pipx` / `uv tool` / `venv`）保留 `package` 模式绑定；已满足平台与可选 extras 依赖时跳过重复 `pip install`，仅缺依赖时在虚拟环境内补齐。
- 新增 `install.sh`（macOS/Linux/WSL）与 `install.ps1`（Windows PowerShell）一键隔离安装引导，以及托管模式用户级 `saygo` / `saygo-mcp` 启动器和 `active-python.txt` 运行时跟随；保留非托管同名命令，卸载仅移除自身启动器与 `PATH` 条目。
- 官网新增 `macOS / Linux` 与 `Windows` 安装命令切换并同步部署 `https://saygo.work/install.sh` 与 `install.ps1`。
- 标签 `v1.0.2` 指向 `d38468e`；[PyPI 1.0.2](https://pypi.org/project/saygo-agent-control/1.0.2/)、[GitHub Release v1.0.2](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.2) 与官网部署均已公开下载并逐字节核对，商店 API 同时确认浏览器扩展 `1.0.0` 已 `PUBLISHED` / 100%。完整证据与边界见[本版记录](release-1.0.2.md)。

## 1.0.1 — 2026-11-11（PyPI 已发布）

- 当前观察中的有限局部画面可供本地重复相位比较；目标上下文、新内容、身份变化及无证据情况仍拒绝，不做长期学习、不向模型发送中间帧。
- 画面拒绝正确要求重新观察，并返回实际比较帧；等待末帧、采集时间与操作日志复用。
- MCP 发现更新后暂停新业务输入，等待用户明确选择升级或本次继续；不自动安装，去重查询、观察与人工核对仍可用。
- Python/runtime/客户端插件为 1.0.1；扩展保持 1.0.0，发布仅面向 PyPI。固定标签 `pypi-1.0.1` 指向 `75b324f`，公开 wheel/sdist 未撤回，下载大小和 SHA256 已核对。完整证据与未验收项见 [本版记录](release-1.0.1.md)。

## 1.0.0 — 2026-11-10（PyPI/GitHub 已发布，扩展待审核）

- 按用户指令移除所有云端测试和校验任务，工作流只构建/上传/部署；本地脚本保留，Linux 持久安装失败及未执行项目如实记录。

- 浏览器选页只改变 Saygo 控制绑定，保留可见活动标签和桌面前台；原目标身份及过期页面拒绝保持有效。
- 新增 `open_link_background`：驱动按观察坐标仅取 HTTP(S) 链接 URL，在后台新建标签并返回 ID；模型不接收 DOM，普通点击语义不变，点击处理器和任意脚本弹窗不由此复刻。
- 共享 CLI/MCP/Runtime/桌面动作能力与操作协议同步；升级需要匹配 runtime 和浏览器实际加载的扩展，不自动重载用户扩展或关闭在线 host。
- 纳入 `d58f6c8` 的 Android 结构化依赖诊断、macOS/Windows/WSL 主机指引与 `--tools-only` 工具链准备，保留 dry-run、许可确认和已有连接。
- 升版前源码完成 90 项 JS、20 项桥接、25 项共享服务、10 项桌面决策及 1 项真实 macOS 扩展验收；Claude validator 本机不可用。1.0.0 本地构建、严格 twine 检查、macOS 预检包干净安装和重复 setup 通过；其他新版平台安装未验收。
- 升版后 1.0.0 源码在 macOS 27.0 arm64 / Chrome 157.0.8103.50 另行真实复验：1 通过、0 失败、0 跳过，85.637 秒；已查看连接弹窗与两页输入 PNG。这不是发布包安装验收。
- `v1.0.0` 指向 `b7cc0e6`；[PyPI 发布](https://github.com/WilliamSkyWalker/saygo/actions/runs/42805101211)与 [GitHub / 商店发布](https://github.com/WilliamSkyWalker/saygo/actions/runs/42805101224)成功。PyPI 两个未撤回文件、GitHub 六个文件已公开下载核对，与标签 CI 字节一致；公开 wheel 的独立 macOS 干净安装、doctor、MCP 和重复 setup 通过。
- 扩展 1.0.0 已上传并提交，状态 `PENDING_REVIEW`；正式分发仍是 0.4.21 `PUBLISHED` / 100%。用户安装未升级，原生桌面安装包不在本轮发布范围内；失败检查、产物摘要及边界见[本版记录](release-1.0.0.md)。

## 0.4.20 — 2026-10-14（PyPI 已发布）

- 补齐源码分发包遗漏的插件 `scripts/doctor.py`、`scripts/saygo_mcp.py` 与 `LICENSE`，并检查从 sdist 构建的 wheel、内嵌安装资源及首次/重复 setup 插件副本。
- 仅修改打包、相关检查、版本元数据和文档，沿用 0.4.19 的输入法与性能实现；Android 人工证据为上一版源码验收，iOS 仍仅离线覆盖。
- 已从缺文件的包准备插件者，升级后需按原客户端/目录再运行 setup 补齐文件并重启客户端；本轮未主动升级用户环境，收尾检测到本地已为 0.4.19，客户端重新加载状态未确认。
- 本轮仅发布 PyPI；完整文件清单、三平台安装/doctor/重复 setup 及公开下载校验均通过，见[本版验证](release-0.4.20.md)，不创建公开 GitHub Release、不发布桌面包或上传商店。

## 0.4.19 — 2026-10-14（PyPI 已发布）

- Android 接管恢复用户键盘，重连保留暂停与任务归属，恢复后重新观察；中文、英文自动输入及人工软/电脑键盘输入已在独立模拟器确认。
- iOS 新连接保留 Simulator 软/硬键盘偏好，仅完成离线验证。
- 统一 QA 发现逻辑，复用截图计算与 Runtime 历史读取；提供可复跑的性能基准。
- 纳入清空网络采集后的在途正文计数修复；包内源码不等于商店扩展已更新。
- 本次仅发布 Python 包；构建、三平台安装、公开索引及用户安装状态见[本版记录](release-0.4.19.md)。
- 发布后核查发现 sdist 与由其构建的 wheel 内嵌安装资源遗漏上述三个插件文件；输入法修复代码已发布，插件分发完整性由 0.4.20 修复。

## 0.4.18 — 2026-10-13（GitHub/PyPI/三平台桌面已发布）

- 用户在 0.4.17 发布启动后明确要求再升级一版；保留完整网络正文、流恢复、Unicode 分帧和统一输入安全修复。
- Python/native host、托管安装器、插件与桌面版本为 0.4.18。相同代码的扩展沿用 0.4.17；商店 API 已确认审核通过并全量发布，无需重复上传。
- 修正桥接测试对异步诊断状态的读取时序，不改变运行时行为；不改写已发布的 0.4.17 标签。

## 0.4.17 — 2026-10-13（GitHub/PyPI 已发布，扩展已审核上线）

- 普通设备输入强制观察，新增持久请求去重与人工核对；QA 接入相同动作保护，未知结果停止后续输入并保留证据。
- 修复 macOS 前台窗口恢复、移动帧龄与输入重放风险，统一滚动语义并收窄能力声明。
- 拒绝不足账号池、过滤 QA 账号日志、限制 Grid 清理所有权，补充负向、崩溃和并发回归。
- 移除网络记录与网络响应总长度限制，保存实时响应字节以恢复被浏览器缓存淘汰的正文，修复 Unicode 分帧。
- Python/插件/桌面/浏览器扩展采用 0.4.17。详情见[发布说明](../release-notes.md)与[本版验证](release-0.4.17.md)。

## 0.4.16 — 2026-10-12（已发布）

- 统一 Windows 桌面版、Windows Python 与 WSL 的浏览器 bridge 发现，保留在线旧目录。
- 同版本启动也检查实际注册和在线目录，修复升级后的目录漂移；不自动断开插件或换页面。
- 修复 Windows 状态文件共享冲突导致 native host 退出，错误提示显示实际原因。
- 发布原生桌面整机连接、应用发现与启动、按需浏览器观察、欢迎流程和模型配置反馈。
- 补充共享发现、升级、Windows 文件竞争及真实 MCP 重启测试；增加 Windows CI。
- Python/native host/桌面采用 0.4.16；浏览器扩展保持 0.4.13。详见
  [历史验证记录](release-0.4.16.md)。
- [GitHub 发布及三平台桌面下载](https://github.com/WilliamSkyWalker/saygo/releases/tag/v0.4.16)
  与 [PyPI 0.4.16](https://pypi.org/project/saygo-agent-control/0.4.16/) 均已核实公开可用。

## 0.4.14 — 2026-10-12（已发布）

### 更新提醒修复

- 将检查版本、通知客户端、应用升级分开。pipx/package 安装即使 `automatic=false`，也会检查并提示更新。
- package 启动 MCP 后在后台查询公共 PyPI，选择有未撤回文件的更高稳定版本。
- `device_sessions` 返回可用版本、链接和 `pipx upgrade saygo-agent-control` 提示。缓存缺失、损坏、过期或包版本改变时会后台刷新；首次可返回 `checking: true`，后续调用读取结果。
- `saygo update --check` 和无参数 `saygo update` 真正执行检查。Saygo 不替 pipx 下载或切换运行时。
- 已升级的版本不再重复提醒。离线、缓存写入失败和线程启动失败不会阻断设备操作。
- 新 MCP 模块可补偿旧 package 启动器跳过检查的缺口；仍须先升级安装包并重启客户端，仓库源码修改不会自动修复已运行的 0.4.12。

### 需求、文档与测试

- 普通说明集中到 `docs/`；当时根目录保留开发说明（现已合并到 [AGENTS.md](../../../AGENTS.md)），客户端 Skill、命令模板和 QA 运行资源保留加载路径。
- 新增 186 条全项目需求基线，覆盖跨端控制、任务、工作流、GUI、QA、Probe、安装、更新与发布。
- 新增 633 条有独立自动化测试对应的 BDD 场景，以及 66 条跨模块/真实环境验收场景。
- 修正文档入口、包元数据、源码打包白名单及发布 notes 引用，CI 检查 BDD 与测试定义同步。
- 工作区中的桌面应用在研改动不包含在本次发布中；浏览器扩展保持 0.4.13。

### 升级与验证

```sh
pipx upgrade saygo-agent-control
```

升级后重启 Agent。已使用 package 环境的安装不需要重复 setup；旧复制运行时安装仍需一次 setup 迁移。

干净实现提交本地回归：879 条 Python 测试，871 通过、8 条环境条件跳过；4 个 Node 测试文件通过。
Linux 本地干净 wheel 安装、MCP 导入及重复 setup 通过。发布 CI 的 Linux、Windows、macOS 安装验收全部通过；GitHub 6 项发布产物及 PyPI wheel/sdist、simple 安装索引均已核对。66 条环境场景不等于已完成真机验收。

[GitHub 0.4.14](https://github.com/WilliamSkyWalker/saygo/releases/tag/v0.4.14) · [PyPI 0.4.14](https://pypi.org/project/saygo-agent-control/0.4.14/) · [三平台安装与发布流水线](https://github.com/WilliamSkyWalker/saygo/actions/runs/38193691524)。

扩展 0.4.13 已核对为 `PUBLISHED`，本次商店步骤跳过重复上传；该状态来自 [发布流水线](https://github.com/WilliamSkyWalker/saygo/actions/runs/38193691549) 的商店日志。

## 0.4.13 — 已发布

- 修复非活动标签页首次截图后可能停滞的问题：在有界截图周期内预热页面绘制，完成或超时后停止。
- 保留目标页面身份、未完成请求保护、迟到图像丢弃和不自动重放输入的语义。
- 增加后台连续截图及截图生命周期回归，保留用户前台标签页。
- setup 保留已配置扩展 ID，显式参数才覆盖。
- 包含 package 环境安装架构：MCP 跟随 pipx 中的安装，不再复制另一份运行时。
- 该架构迁移漏掉 package 的独立检查与提醒，0.4.14 修复此回归。

## 0.4.12

- 改进后台标签页滚动，继续保留明确绑定目标及视觉结果验证。

## 0.4.11

- 增加截图超时说明及诊断，失败时明确返回限制与可用证据。

## 0.4.10

- 改进后台截图与诊断信息。

## 0.4.9

- 保留浏览器连接，改进滚动行为，避免用重新连接代替故障诊断。

## 0.4.8

- 增加浏览器指针操作。

## 0.4.7

- 增加指定区域滚动。

## 0.4.6

- 托管安装每次 MCP 启动后台检查新版，默认只提醒，自动应用更新需显式启用。
- 此时的实现针对 managed runtime；后续 package 分支迁移未保留该行为。

## 更早版本及撤回记录

更早的客户端接入、Qt 桌面版、持久任务、移动端配置与版本化安装器变更见 Git 提交历史。
此前误发布的 0.4.14/0.4.15 已撤回；它们不代表本次重新授权的 0.4.14 内容。
本次 0.4.14 使用新的修复提交与验收结果，旧草稿产物不能作为本次发布证据。
