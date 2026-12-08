# Saygo 1.0.2：跨平台一键隔离安装与全局 Python setup 修复

Saygo 1.0.2 已公开发布至 [PyPI 1.0.2](https://pypi.org/project/saygo-agent-control/1.0.2/)、[GitHub Release v1.0.2](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.2) 与官网一键安装入口（同时包含 `1.0.1` 的浏览器局部动态容忍与 MCP 显式更新确认策略）；浏览器扩展文件未变更，商店正式分发版本已核实为 `1.0.0`（`PUBLISHED` / 100%）。原生桌面安装包不在本轮发布范围内。

## 行为变化

- **跨平台一键隔离安装引导（无需预装 `pipx`）。** 新增 macOS / Linux / WSL 的 `install.sh`（`curl -fsSL https://saygo.work/install.sh | sh -s -- --client codex`）和 Windows PowerShell 的 `install.ps1`（`& ([scriptblock]::Create((irm https://saygo.work/install.ps1))) --client codex`）。脚本仅依赖 Python 3.10+ 标准库 `venv`，在 macOS 自动跳过旧版 3.9 解释器，在 Windows 支持 `py -3`、`PATH` 与默认安装目录并避开未配置的 Microsoft Store 别名。
- **托管模式自动暴露 `saygo` 与 `saygo-mcp` 用户级启动器。** 托管运行时安装会在 `~/.local/bin`（POSIX）或 `%LOCALAPPDATA%\Saygo\bin`（Windows，含 `.cmd` 与 POSIX 脚本）生成受归属标记保护的 CLI 启动器，并通过 `active-python.txt` 自动跟随 `saygo update --apply` 或空闲自动升级后的新运行时，不覆盖非本安装创建的同名命令。
- **全局 / PEP 668 Python 执行 `saygo setup` 自动改用隔离环境。** 从 Homebrew Python 等全局或受 PEP 668 保护的解释器运行 `saygo setup` 时，不再向全局解释器执行 `pip install` 或传递 `--break-system-packages`，也不再将 MCP 与浏览器本地桥绑定到全局解释器，而是自动在托管目录创建独立虚拟环境。
- **虚拟环境（`pipx` / `uv tool` / `venv`）跳过重复 `pip` 安装。** 包模式仍绑定该虚拟环境解释器；当请求的 `mcp`、`mac`/`windows`、`mobile`、`browser` 依赖与模块导入均已满足时跳过 `pip install`，仅在缺失额外依赖时在该虚拟环境内补齐。
- **包含 1.0.1 运行时改进。** 纳入观察局部重复动态相位比较、画面拒绝证据保留，以及 MCP 发现新版本后等待用户明确选择升级或本次继续的门禁策略。

## 升级与已有会话

- **一键脚本或托管安装：** 运行 `saygo update --apply`（或重新执行一键安装命令），升级后重启 Agent 客户端。
- **`pipx` / `uv tool` 安装：** 运行 `pipx upgrade saygo-agent-control`（或 `uv tool upgrade saygo-agent-control`），升级后重启 Agent 客户端；此前误装在全局 Python 的旧版本可卸载全局包后改用一键脚本或 `pipx`。
- **已有会话与浏览器扩展：** 会话、任务数据库与已有浏览器连接保持兼容，不要求清空。浏览器扩展保持 `1.0.0`，不因本次 Python 运行时升级主动断开在线 native host 或重载用户扩展。`saygo setup --uninstall` 仅清理本安装根目录拥有的注册、启动器与 `PATH` 条目。

## 验证范围与限制

本地在 macOS 27.0 arm64 / Python 3.15.2 / Node 26.14.0 基于最新 `main`（含 `1.0.1` 全部提交）完成安装、更新决策与本地动态回归、需求契约同步检查、sdist→wheel 构建、`twine check --strict`、仓库外干净环境 `check_python_package.py`（首次与重复 setup）、`build_release.py` 归档白名单校验及官网静态 HTML/i18n/DOM 校验。

Windows `install.ps1`、`.cmd` 启动器与用户 `PATH` 注册在本轮通过跨平台生成契约与模拟测试验证，未在原生 Windows 宿主执行实机安装测试；Linux 持久浏览器安装、Android/iOS 真机与原生桌面二进制未在本轮新增实机验收。详细记录见 [1.0.2 发布与验证记录](https://github.com/WilliamSkyWalker/saygo/blob/main/docs/common/history/release-1.0.2.md) 与 [1.0.1 发布记录](https://github.com/WilliamSkyWalker/saygo/blob/main/docs/common/history/release-1.0.1.md)。
