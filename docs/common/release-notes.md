# Saygo 1.0.4：Windows 与 Chrome 操作录制、元素定位回放及视觉用例生成

Saygo 1.0.4 面向 PyPI（`saygo-agent-control==1.0.4`）与 GitHub Release `v1.0.4` 发布；配套浏览器扩展升级至 `1.0.1`，由发布流水线自动上传并提交 Chrome 网上应用店审核（实际商店分发以 Google 审核通过后为准，发布前可从 GitHub Release 获取开发/商店 ZIP）。原生桌面安装包不在本轮发布范围内。

## 行为变化

- **新增操作录制与双目标编译（`saygo record`）。** 新增 `saygo record {start,stop,status,list,from-task,convert}`，录制经由 `saygo device` / `saygo task` 派发的操作、动作前后截图、高 DPI 标记裁剪图与控件定位信息（落盘于 `$SAYGO_HOME_DIR/recordings/<rec_id>/`），并支持编译为两类产物：
  - **元素定位脚本（`--target locator`）**：生成 `version: 2` `.locator.json`（不落盘录制坐标），保留元素树定位条件（`locator.tree`）、视觉裁剪/语义描述（`locator.image`）及结果检查（`element_check`）。
  - **中文视觉 BDD 用例（`--target visual-case`）**：自动合并连续点击输入与连续滚动，默认生成通过 `gherkin.parse_feature` 校验的 `# language: zh-CN` `.feature` 文件（亦支持 `--format md`、`--with-ref` 及可选视觉模型润色），零坐标、零 DOM ID。
- **新增双模式/混合回放（`saygo replay`）。** 新增 `saygo replay <file> [--mode tree|image|hybrid] [--session ...] [--input KEY=VAL]`。`saygo workflow` 保持严格 `version: 1` 校验；`saygo replay` 使用 `version: 2` 引擎与静态预检（`tree` 模式派发前拦截缺少元素树定位器或仅暴露画布的步骤，运行中目标缺失或歧义明确报错，绝不静默回退到旧坐标），并支持 `${VAR}` 敏感输入注入。
- **Windows 与 Chrome 真实控件定位能力。**
  - **Windows（UIA + MSAA 融合）**：`windows_runner.ps1` / `desktop_win.py` 新增 `inspect_point` 与 `locate_element`，结合 UIA 与 MSAA `AccessibleObjectFromWindow`、Win32 `EM_GETPASSWORDCHAR` / `ES_PASSWORD` 检测、纯数字句柄 `AutomationId` 过滤及最内层业务容器消歧。
  - **Chrome / 浏览器（扩展 1.0.1 + Playwright CDP + Selenium）**：`extensions/saygo-browser` 升至 `1.0.1`，新增固定隔离环境操作 `inspect_point` 与 `locate_element`（共享 `browser_dom_locator.py` 语义：支持 Shadow DOM、`<input type="password">` 与 `<canvas>` 识别、DFS 业务文本优先的最内层容器消歧及视口外 `scrollIntoView`）。同步更新公开隐私政策（`https://saygo.work/privacy.html`）披露该隔离定位操作。
- **输入脱敏与不确定动作隔离。** 密码框输入、`.env` / `_accounts.json` 凭据与邮箱在落盘前自动替换为 `${PASSWORD}` / `${EMAIL}` 占位符；派发前被拒绝的候选动作不进入有效步骤，`needs_review` 动作隔离存放直至 `resolve` 核对后再决定保留或剔除。

## 升级与已有会话

- **一键脚本托管安装升级：** 运行 `saygo update --apply`，升级后重启 Agent 客户端。
- **`pipx` 安装升级：** 运行 `pipx upgrade saygo-agent-control`，升级后重启 Agent 客户端。
- **浏览器扩展 1.0.1：** 扩展已随 `v1.0.4` 提交 Chrome 网上应用店审核；通过审核并由浏览器自动更新后即可在扩展后端使用录制与 `tree` 回放（升级 Python 运行时不会主动断开或重载现有扩展）。Playwright CDP 与 Windows 后端升级 Python 包后即可直接使用。
- **已有会话与工作流：** 既有会话、`version: 1` `saygo workflow` 与浏览器桥协议（protocol 1）保持兼容。

## 验证范围与限制

本版已完成离线单元测试、90 项浏览器扩展 JS 测试、638 条需求契约检查、MCP stdio 握手、sdist→wheel 构建与 `twine check --strict`、仓库外干净环境 `check_python_package.py` 与白名单归档检查；并在真实 Windows 11 x64 交互桌面会话完成零 Mock 端到端闭环（WinForms 真实窗口录制 → 双目标编译 → 窗口缩放及行序交换后 `tree` 回放 + 密码框脱敏 + 后台模式验证；Google Chrome 159 Playwright CDP 与 Chromium 161 真实加载 `extensions/saygo-browser` 扩展录制 → 双目标编译 → 跨尺寸/重排回放、Shadow DOM、密码框脱敏、画布严格模式预检拒绝及歧义拒绝）。

macOS、Android、iOS 的元素树定位尚未实现（`--mode tree` 预检会明确拒绝不支持的平台），原生桌面二进制包未在本轮发布。完整产物摘要、商店审核状态与验证明细见发布后归档的 `docs/common/history/release-1.0.4.md`。
